"""Task queue configuration supporting both local threads (Mac/Windows) and Celery (Docker)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from celery import Celery

from .config import CELERY_BROKER_URL, USE_CELERY

celery_app = Celery(
    "pdftranslator",
    broker=CELERY_BROKER_URL,
    include=["app.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_track_started=True,
    broker_connection_retry_on_startup=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
)

_LOCAL_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pdf-worker")


def submit_translation_job(job_id: str) -> None:
    """Dispatch a translation job to Celery (Docker mode) or the local thread pool."""
    from .tasks import translate_pdf

    if USE_CELERY:
        translate_pdf.delay(job_id)
    else:
        _LOCAL_EXECUTOR.submit(translate_pdf.run, job_id)
