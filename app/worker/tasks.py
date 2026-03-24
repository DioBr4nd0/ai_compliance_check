"""
arq worker tasks.

Start with:  python run_worker.py
"""

from __future__ import annotations

import traceback
from datetime import datetime, timezone

import structlog
from arq.connections import RedisSettings

from app.config import settings
from app.core.logging_setup import setup_logging
from app.core.queue import patch_job, close_redis
from app.services.checker import ComplianceChecker

# Setup logging immediately at module level so we see import errors
setup_logging()
log = structlog.get_logger()

log.info("worker.module_loaded", msg="tasks.py imported successfully")


async def check_compliance_task(
    ctx: dict,
    job_id: str,
    policy_url: str,
    target_url: str,
) -> None:
    log.info(
        "task.picked_up",
        job_id=job_id,
        policy_url=policy_url,
        target_url=target_url,
    )

    checker: ComplianceChecker = ctx.get("checker")
    if checker is None:
        log.error("task.no_checker", msg="ComplianceChecker not in context!")
        await patch_job(job_id, status="failed", error="Worker misconfigured: no checker")
        return

    async def on_status(status: str):
        log.info("task.status_update", job_id=job_id, status=status)
        await patch_job(job_id, status=status)

    try:
        policy_text, target_text, findings, summary = await checker.run(
            policy_url=policy_url,
            target_url=target_url,
            on_status=on_status,
        )

        log.info(
            "task.completed",
            job_id=job_id,
            findings_count=len(findings),
            policy_chars=len(policy_text),
            target_chars=len(target_text),
        )

        await patch_job(
            job_id,
            status="completed",
            policy_content_length=len(policy_text),
            target_content_length=len(target_text),
            findings=[f.model_dump() for f in findings],
            summary=summary,
            completed_at=datetime.now(timezone.utc).isoformat(),
        )

    except Exception as exc:
        tb = traceback.format_exc()
        log.error("task.failed", job_id=job_id, error=str(exc), traceback=tb)
        await patch_job(
            job_id,
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
            completed_at=datetime.now(timezone.utc).isoformat(),
        )


async def startup(ctx: dict) -> None:
    log.info("worker.startup", msg="Initializing ComplianceChecker...")
    try:
        ctx["checker"] = ComplianceChecker()
        log.info("worker.startup_done", msg="Worker ready to process jobs")
    except Exception as exc:
        log.error("worker.startup_failed", error=str(exc), traceback=traceback.format_exc())
        raise


async def shutdown(ctx: dict) -> None:
    log.info("worker.shutdown")
    await close_redis()


class WorkerSettings:
    functions = [check_compliance_task]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings(
        host=settings.redis_host,
        port=settings.redis_port,
        database=settings.redis_db,
        password=settings.redis_password,
    )
    max_jobs = 4
    job_timeout = 600
    keep_result = 3600
    poll_delay = 0.5
    log_results = True  # arq will log task results