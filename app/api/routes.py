from __future__ import annotations

import uuid
from datetime import datetime, timezone

import structlog
from arq.connections import ArqRedis, create_pool, RedisSettings
from fastapi import APIRouter, HTTPException

from app.config import settings
from app.core.queue import get_redis, store_job, load_job
from app.models import (
    ComplianceCheckRequest,
    ComplianceResult,
    JobAccepted,
    JobStatus,
    HealthResponse,
)
from app.services.llm import OllamaLLM

log = structlog.get_logger()
router = APIRouter(prefix="/api/v1", tags=["compliance"])

_arq: ArqRedis | None = None


async def _get_arq() -> ArqRedis:
    global _arq
    if _arq is None:
        log.info("arq.creating_pool",
                 host=settings.redis_host, port=settings.redis_port)
        _arq = await create_pool(RedisSettings(
            host=settings.redis_host,
            port=settings.redis_port,
            database=settings.redis_db,
            password=settings.redis_password,
        ))
        log.info("arq.pool_created")
    return _arq


@router.post("/check", response_model=JobAccepted, status_code=202)
async def submit_compliance_check(req: ComplianceCheckRequest):
    job_id = str(uuid.uuid4())

    log.info("api.new_check",
             job_id=job_id,
             policy_url=req.policy_url,
             target_url=req.target_url)

    job = ComplianceResult(
        job_id=job_id,
        status=JobStatus.QUEUED,
        policy_url=req.policy_url,
        target_url=req.target_url,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    await store_job(job)
    log.info("api.job_stored", job_id=job_id)

    pool = await _get_arq()
    arq_job = await pool.enqueue_job(
        "check_compliance_task",
        job_id,
        req.policy_url,
        req.target_url,
        _job_id=f"cc:{job_id}",
    )
    log.info("api.job_enqueued", job_id=job_id, arq_job_id=arq_job.job_id if arq_job else "NONE/DUPLICATE")

    return JobAccepted(job_id=job_id, status=JobStatus.QUEUED)


@router.get("/check/{job_id}", response_model=ComplianceResult)
async def get_compliance_result(job_id: str):
    log.info("api.poll", job_id=job_id)
    job = await load_job(job_id)
    if job is None:
        raise HTTPException(404, detail="Job not found")
    log.info("api.poll_result", job_id=job_id, status=job.status)
    return job


@router.get("/health", response_model=HealthResponse)
async def healthcheck():
    redis_ok = "ok"
    try:
        r = await get_redis()
        await r.ping()
    except Exception as exc:
        log.error("health.redis_failed", error=str(exc))
        redis_ok = "unavailable"

    llm = OllamaLLM()
    ollama_ok = "ok" if await llm.health() else "unavailable"

    status = "healthy" if redis_ok == "ok" and ollama_ok == "ok" else "degraded"
    log.info("health.checked", status=status, redis=redis_ok, ollama=ollama_ok)
    return HealthResponse(status=status, redis=redis_ok, ollama=ollama_ok)