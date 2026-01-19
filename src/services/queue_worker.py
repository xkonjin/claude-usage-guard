"""Background worker for processing queued jobs."""

import asyncio
import logging
from datetime import datetime
from typing import Optional

from ..config import get_config
from ..database import get_database
from ..models import JobStatus
from .anthropic_client import get_anthropic_client
from .budget_policy import get_budget_policy
from .usage_tracker import get_usage_tracker

logger = logging.getLogger(__name__)


class QueueWorker:
    """Background worker that processes queued jobs when budget allows."""

    def __init__(self):
        self._running = False
        self._task: Optional[asyncio.Task] = None

    async def start(self):
        """Start the background worker."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run())
        logger.info("Queue worker started")

    async def stop(self):
        """Stop the background worker."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Queue worker stopped")

    async def _run(self):
        """Main worker loop."""
        config = get_config()
        interval = config.queue.worker_interval_seconds

        while self._running:
            try:
                await self._process_pending_jobs()
            except Exception as e:
                logger.error(f"Queue worker error: {e}")

            await asyncio.sleep(interval)

    async def _process_pending_jobs(self):
        """Process any pending jobs if budget allows."""
        db = await get_database()
        policy = get_budget_policy()
        client = get_anthropic_client()
        tracker = get_usage_tracker()

        # Get pending jobs
        jobs = await db.get_pending_jobs(limit=5)

        for job in jobs:
            # Check if we have budget
            decision = await policy.check_budget(job.estimated_tokens)

            if not decision.allowed:
                logger.debug(f"Job {job.job_id} waiting: {decision.reason}")
                continue

            # Process the job
            logger.info(f"Processing job {job.job_id}")
            await db.update_job_status(job.job_id, JobStatus.RUNNING)

            try:
                status_code, response_body, _ = await client.messages(
                    job.request_body,
                    job.request_headers,
                )

                if status_code == 200:
                    # Record usage
                    usage = response_body.get("usage", {})
                    await tracker.record_usage(
                        model=job.request_body.get("model", "unknown"),
                        input_tokens=usage.get("input_tokens", 0),
                        output_tokens=usage.get("output_tokens", 0),
                        cache_creation_tokens=usage.get(
                            "cache_creation_input_tokens", 0
                        ),
                        cache_read_tokens=usage.get("cache_read_input_tokens", 0),
                        source=job.source,
                    )

                    await db.update_job_status(
                        job.job_id,
                        JobStatus.COMPLETED,
                        response_body=response_body,
                        response_status=status_code,
                    )
                    logger.info(f"Job {job.job_id} completed successfully")

                    # TODO: Send webhook callback if configured

                else:
                    error_msg = response_body.get("error", {}).get(
                        "message", str(response_body)
                    )
                    await db.update_job_status(
                        job.job_id,
                        JobStatus.FAILED,
                        response_body=response_body,
                        response_status=status_code,
                        error_message=error_msg,
                    )
                    logger.error(f"Job {job.job_id} failed: {error_msg}")

            except Exception as e:
                await db.update_job_status(
                    job.job_id,
                    JobStatus.FAILED,
                    error_message=str(e),
                )
                logger.error(f"Job {job.job_id} exception: {e}")


# Global worker instance
_worker: Optional[QueueWorker] = None


def get_queue_worker() -> QueueWorker:
    global _worker
    if _worker is None:
        _worker = QueueWorker()
    return _worker
