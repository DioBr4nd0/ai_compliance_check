import uuid
import json
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from starlette.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.services.checker import run_compliance_check
from app.core.queue import get_queue, Job, JobStatus
from app.services.events import event_bus


class CheckRequest(BaseModel):
    policy_url: str = Field(..., examples=["https://stripe.com/docs/treasury/marketing-treasury"])
    target_url: str = Field(..., examples=["https://mercury.com"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    queue = get_queue()
    queue.set_handler(run_compliance_check)
    await queue.start()
    print("[APP] ✓ API + SSE ready")
    yield
    await queue.stop()
    print("[APP] ✓ Shutdown complete")


app = FastAPI(
    title="Compliance Checker API",
    version="2.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory="static"), name="static")


# ── SSE Endpoint ─────────────────────────────────────────────────────────────

@app.get("/events")
async def sse_endpoint(request: Request):
    """
    Server-Sent Events stream.
    Browser opens ONE persistent connection.
    Server pushes job updates instantly — no polling.
    """

    async def event_stream():
        client_id, queue = event_bus.subscribe()

        try:
            # Send initial "connected" event
            yield f"event: connected\ndata: {json.dumps({'client_id': client_id})}\n\n"

            while True:
                # Check if browser disconnected
                if await request.is_disconnected():
                    break

                try:
                    # Wait for next event (15s timeout for heartbeat)
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)

                    event_type = msg["event"]
                    data = json.dumps(msg["data"])
                    yield f"event: {event_type}\ndata: {data}\n\n"

                except asyncio.TimeoutError:
                    # Keepalive — prevents proxies from killing the connection
                    yield f": heartbeat\n\n"

        except (asyncio.CancelledError, GeneratorExit):
            pass
        finally:
            event_bus.unsubscribe(client_id)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Prevents nginx buffering
        },
    )


# ── Job Endpoints ────────────────────────────────────────────────────────────

@app.post("/check", status_code=202)
async def submit_check(req: CheckRequest):
    queue = get_queue()
    job_id = str(uuid.uuid4())
    job = Job(job_id=job_id, policy_url=req.policy_url, target_url=req.target_url)
    await queue.enqueue(job)
    return {
        "job_id": job_id,
        "status": "queued",
        "message": "Job submitted. Results will stream via SSE.",
    }


@app.get("/check/{job_id}")
async def get_check_status(job_id: str):
    """Fallback endpoint — use SSE instead of polling this."""
    queue = get_queue()
    job = queue.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    resp = job.to_dict()
    if job.status != JobStatus.COMPLETED:
        resp.pop("result", None)
    return resp


@app.post("/check/sync")
async def check_sync(req: CheckRequest):
    """Blocking endpoint for testing."""
    try:
        return await run_compliance_check(
            policy_url=req.policy_url,
            target_url=req.target_url,
        )
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/queue/stats")
async def queue_stats():
    return get_queue().get_stats()


@app.get("/health")
async def health():
    import httpx
    ollama_ok = False
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get("http://localhost:11434/api/tags")
            ollama_ok = r.status_code == 200
    except Exception:
        pass

    stats = get_queue().get_stats()
    return {
        "status": "healthy" if ollama_ok else "degraded",
        "ollama": "ok" if ollama_ok else "unavailable",
        "sse_clients": stats["sse_clients"],
        "workers": stats["workers_active"],
        "queue": stats["queue_size"],
    }