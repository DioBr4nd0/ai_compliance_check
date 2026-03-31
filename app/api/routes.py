from __future__ import annotations

import uuid
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter, HTTPException

from app.core.queue import get_queue, Job, JobStatus as QueueJobStatus
from app.models import (
    ComplianceCheckRequest,
    ComplianceResult,
    JobAccepted,
    JobStatus,
    HealthResponse,
)
from app.services.llm import call_ollama

log = structlog.get_logger()
router = APIRouter(prefix="/api/v1", tags=["compliance"])


@router.post("/check", response_model=JobAccepted, status_code=202)
async def submit_compliance_check(req: ComplianceCheckRequest):
    job_id = str(uuid.uuid4())

    log.info("api.new_check",
             job_id=job_id,
             policy_url=req.policy_url,
             target_url=req.target_url)

    queue = get_queue()
    job = Job(
        job_id=job_id,
        policy_url=req.policy_url,
        target_url=req.target_url,
    )
    await queue.enqueue(job)

    return JobAccepted(job_id=job_id, status=JobStatus.QUEUED)


@router.get("/check/{job_id}", response_model=ComplianceResult)
async def get_compliance_result(job_id: str):
    log.info("api.poll", job_id=job_id)
    queue = get_queue()
    job = queue.get_job(job_id)
    if job is None:
        raise HTTPException(404, detail="Job not found")
    log.info("api.poll_result", job_id=job_id, status=job.status)
    return ComplianceResult(
        job_id=job.job_id,
        status=JobStatus(job.status.value),
        policy_url=job.policy_url,
        target_url=job.target_url,
        created_at=job.created_at,
        completed_at=job.completed_at,
        result=job.result,
        error=job.error,
    )


@router.get("/health", response_model=HealthResponse)
async def healthcheck():
    import httpx
    ollama_ok = False
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get("http://localhost:11434/api/tags")
            ollama_ok = r.status_code == 200
    except Exception:
        pass

    queue = get_queue()
    stats = queue.get_stats()
    queue_ok = "ok" if stats["workers_active"] > 0 else "unavailable"

    status = "healthy" if queue_ok == "ok" and ollama_ok else "degraded"
    return HealthResponse(status=status, queue=queue_ok, ollama="ok" if ollama_ok else "unavailable")