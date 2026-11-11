"""Celery worker/beat entrypoint; only the worker uses the E2B control API."""

import asyncio
import time

from celery import Celery
from celery.exceptions import SoftTimeLimitExceeded

from .analysis_runner import AnalysisFailure, execute_analysis
from .config import Settings
from .jobs import JobStore
from .storage import Store

settings = Settings()
celery_app = Celery("meridian", broker=settings.redis_url)
celery_app.conf.update(
    task_serializer="json", accept_content=["json"], result_serializer="json",
    task_ignore_result=True, task_acks_late=True, worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True, broker_connection_timeout=3,
    broker_transport_options={"visibility_timeout": 900, "socket_connect_timeout": 3, "socket_timeout": 3},
    task_soft_time_limit=510, task_time_limit=540, task_default_queue="analysis",
    beat_schedule={"dispatch-saved-jobs": {"task": "meridian.dispatch", "schedule": 30.0}},
    timezone="UTC",
)


@celery_app.task(bind=True, name="meridian.analysis", max_retries=2)
def run_analysis(self, key):
    store = Store(settings.data_dir)
    jobs = JobStore(store)
    claimed = jobs.claim(key)
    if not claimed:
        store.close()
        return
    job, token = claimed
    try:
        asyncio.run(execute_analysis(settings, jobs, job, token))
    except (AnalysisFailure, SoftTimeLimitExceeded) as exc:
        transient = isinstance(exc, AnalysisFailure) and exc.transient
        message = str(exc) if isinstance(exc, AnalysisFailure) else "Worker time limit reached. Retry a shorter analysis."
        if transient and job["attempts"] < 3:
            delay = 10 * 2 ** (job["attempts"] - 1)
            changed = jobs.update(key, token=token, allowed={"running"}, status="retrying", error=message,
                                 stage=f"Retrying in {delay}s", retry_at=time.time() + delay,
                                 event=f"Transient provider failure; retry {job['attempts']}/2 scheduled")
            if changed:
                raise self.retry(countdown=delay, max_retries=2) from None
        else:
            jobs.update(key, token=token, allowed={"running"}, status="failed", error=message,
                        stage="Failed", event=message)
    except Exception:
        jobs.update(key, token=token, allowed={"running"}, status="failed",
                    error="The worker could not complete this analysis. Inspect local worker logs and retry.", stage="Failed")
    finally:
        store.close()


@celery_app.task(name="meridian.dispatch")
def dispatch_saved():
    """Recover unsent IDs and expose abandoned executions instead of hanging forever."""
    store = Store(settings.data_dir)
    jobs = JobStore(store)
    try:
        from redis import Redis
        with Redis.from_url(settings.redis_url, socket_connect_timeout=3, socket_timeout=3) as client:
            client.set("meridian:worker-heartbeat", time.time(), ex=90)
        rows = jobs.db.execute("SELECT id, status, updated FROM analysis_jobs WHERE status IN ('queued','retrying','running')").fetchall()
        for key, status, updated in rows:
            if status == "running" and time.time() - updated > settings.sandbox_timeout + 120:
                jobs.update(key, allowed={"running"}, status="failed", stage="Worker interrupted",
                            error="Worker stopped before saving a result. The sandbox expires automatically; retry this analysis.",
                            event="Abandoned execution detected")
            elif status in ("queued", "retrying") and time.time() - updated > 20:
                job = jobs.get(key)
                if job and job.get("retry_at", 0) <= time.time():
                    celery_app.send_task("meridian.analysis", args=[key], retry=False)
    finally:
        store.close()
