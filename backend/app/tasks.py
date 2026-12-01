"""Background translation task definition."""

from __future__ import annotations

from pathlib import Path

from .db import SessionLocal, ensure_schema
from .models import TranslationJob
from .pdf_engine import TranslationMetrics, translate_pdf_document
from .worker import celery_app


@celery_app.task(
    name="app.tasks.translate_pdf",
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def translate_pdf(job_id: str) -> None:
    ensure_schema()
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if job is None:
            return
        job.status = "processing"
        job.progress = 2
        job.error = None
        db.commit()
        source_path = job.source_path
        source_language = job.source_language
        target_language = job.target_language
        ocr_images = bool(job.ocr_images)

    output_path = str(Path(source_path).with_name(f"{job_id}-translated.pdf"))

    def _on_progress(pct: int, m: TranslationMetrics) -> None:
        with SessionLocal() as db:
            current = db.get(TranslationJob, job_id)
            if current is None:
                return
            current.progress = pct
            current.pages = m.pages
            current.translated_pages = m.translated_pages
            current.missing_blocks = m.missing_blocks
            current.ocr_blocks = m.ocr_blocks
            current.source_language = m.detected_source_language
            db.commit()

    try:
        metrics = translate_pdf_document(
            source_path=source_path,
            output_path=output_path,
            target_language=target_language,
            source_language=source_language,
            ocr_images=ocr_images,
            progress_callback=_on_progress,
        )
        with SessionLocal() as db:
            current = db.get(TranslationJob, job_id)
            if current is None:
                return
            current.status = "completed"
            current.progress = 100
            current.pages = metrics.pages
            current.translated_pages = metrics.translated_pages
            current.missing_blocks = metrics.missing_blocks
            current.ocr_blocks = metrics.ocr_blocks
            current.coverage = metrics.coverage
            current.layout_score = metrics.layout_score
            current.source_language = metrics.detected_source_language
            current.output_path = output_path
            current.warnings = "\n".join(metrics.warnings) if metrics.warnings else None
            db.commit()
    except Exception as exc:  # noqa: BLE001
        with SessionLocal() as db:
            current = db.get(TranslationJob, job_id)
            if current is not None:
                current.status = "failed"
                current.error = str(exc)[:2000]
                db.commit()
