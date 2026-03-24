"""
In-memory async job queue with SSE event broadcasting.
When any job status changes, an SSE event is pushed to all connected browsers.
"""

import asyncio
import traceback
from datetime import datetime, timezone
from typing import Dict, Optional, Callable, Any
from enum import Enum
from dataclasses import dataclass

from app.services.events import event_bus


class JobStatus(str, Enum):
    QUEUED = "queued"
    SCRAPING_POLICY = "scraping_policy"
    SCRAPING_TARGET = "scraping_target"
    ANALYZING = "analyzing"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class Job:
    job_id: str
    policy_url: str
    target_url: str
    status: JobStatus = JobStatus.QUEUED
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: str = ""
    completed_at: Optional[str] = None
    started_at: Optional[str] = None

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "policy_url": self.policy_url,
            "target_url": self.target_url,
            "status": self.status.value,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "started_at": self.started_at,
        }


class JobQueue:

    def __init__(self, num_workers: int = 2):
        self.queue: asyncio.Queue = asyncio.Queue()
        self.jobs: Dict[str, Job] = {}
        self.num_workers = num_workers
        self._workers: list[asyncio.Task] = []
        self._handler: Optional[Callable] = None
        self._running = False
        print(f"[QUEUE] Initialized with {num_workers} worker slots")

    def set_handler(self, handler: Callable):
        self._handler = handler
        print(f"[QUEUE] Handler set: {handler.__name__}")

    async def start(self):
        if self._running:
            return
        if not self._handler:
            raise ValueError("No handler set")
        self._running = True
        print(f"[QUEUE] Starting {self.num_workers} worker(s)...")
        for i in range(self.num_workers):
            task = asyncio.create_task(self._worker_loop(i))
            self._workers.append(task)
        print(f"[QUEUE] ✓ All workers started")

    async def stop(self):
        if not self._running:
            return
        self._running = False
        for task in self._workers:
            task.cancel()
        for task in self._workers:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._workers.clear()
        print(f"[QUEUE] ✓ Workers stopped")

    async def enqueue(self, job: Job) -> str:
        self.jobs[job.job_id] = job
        await self.queue.put(job)
        print(f"[QUEUE] Job {job.job_id[:8]}... enqueued | Queue: {self.queue.qsize()}")

        # Broadcast "queued" event immediately
        await event_bus.publish("job_update", job.to_dict())

        return job.job_id

    def get_job(self, job_id: str) -> Optional[Job]:
        return self.jobs.get(job_id)

    async def update_job_status(self, job_id: str, status: JobStatus, **updates):
        """Update job and broadcast SSE event to all connected clients."""
        job = self.jobs.get(job_id)
        if not job:
            return

        job.status = status
        for key, value in updates.items():
            if hasattr(job, key):
                setattr(job, key, value)

        print(f"[QUEUE] Job {job_id[:8]}... → {status.value}")

        # Push to all SSE clients instantly
        await event_bus.publish("job_update", job.to_dict())

    def get_stats(self) -> dict:
        completed = sum(1 for j in self.jobs.values() if j.status == JobStatus.COMPLETED)
        failed = sum(1 for j in self.jobs.values() if j.status == JobStatus.FAILED)
        processing = sum(1 for j in self.jobs.values()
                         if j.status not in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.QUEUED))
        return {
            "queue_size": self.queue.qsize(),
            "total_jobs": len(self.jobs),
            "completed": completed,
            "failed": failed,
            "processing": processing,
            "workers_active": len([w for w in self._workers if not w.done()]),
            "workers_total": self.num_workers,
            "sse_clients": event_bus.client_count,
        }

    async def _worker_loop(self, worker_id: int):
        print(f"[WORKER-{worker_id}] Ready")

        while self._running:
            try:
                try:
                    job = await asyncio.wait_for(self.queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue

                print(f"\n[WORKER-{worker_id}] Picked up job {job.job_id[:8]}...")

                await self.update_job_status(
                    job.job_id,
                    JobStatus.SCRAPING_POLICY,
                    started_at=datetime.now(timezone.utc).isoformat(),
                )

                try:
                    async def status_callback(status_str: str):
                        await self.update_job_status(
                            job.job_id, JobStatus(status_str)
                        )

                    result = await self._handler(
                        policy_url=job.policy_url,
                        target_url=job.target_url,
                        on_status=status_callback,
                    )

                    # Set result BEFORE updating status so the SSE event includes it
                    job.result = result

                    await self.update_job_status(
                        job.job_id,
                        JobStatus.COMPLETED,
                        completed_at=datetime.now(timezone.utc).isoformat(),
                    )
                    print(f"[WORKER-{worker_id}] ✓ Job {job.job_id[:8]}... COMPLETED")

                except Exception as exc:
                    tb = traceback.format_exc()
                    job.error = f"{type(exc).__name__}: {str(exc)}"

                    await self.update_job_status(
                        job.job_id,
                        JobStatus.FAILED,
                        error=job.error,
                        completed_at=datetime.now(timezone.utc).isoformat(),
                    )
                    print(f"[WORKER-{worker_id}] ✗ FAILED: {exc}")
                    print(tb)

                finally:
                    self.queue.task_done()

            except asyncio.CancelledError:
                break
            except Exception as exc:
                print(f"[WORKER-{worker_id}] Unexpected: {exc}")
                await asyncio.sleep(0.5)


_queue_instance: Optional[JobQueue] = None


def get_queue() -> JobQueue:
    global _queue_instance
    if _queue_instance is None:
        _queue_instance = JobQueue(num_workers=4)
    return _queue_instance