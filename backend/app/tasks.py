import os
import re
import threading
from pathlib import Path

import argostranslate.package
import argostranslate.translate
import fitz
from .db import Base, SessionLocal, engine
from .models import TranslationJob
from .worker import celery_app

_INSTALL_LOCK = threading.Lock()

LANGUAGE_CODES = {
    "english": "en", "en": "en", "vietnamese": "vi", "vi": "vi",
    "japanese": "ja", "ja": "ja", "korean": "ko", "ko": "ko",
    "chinese": "zh", "chinese simplified": "zh", "zh-cn": "zh", "zh": "zh",
    "chinese traditional": "zt", "zh-tw": "zt", "zh-hant": "zt",
    "french": "fr", "fr": "fr", "german": "de", "de": "de",
    "spanish": "es", "es": "es", "portuguese": "pt", "pt": "pt",
    "italian": "it", "it": "it", "thai": "th", "th": "th",
}


def _code(language: str) -> str:
    normalized = language.strip().lower()
    return LANGUAGE_CODES.get(normalized, normalized)


def _get_local_translation(source: str, target: str):
    with _INSTALL_LOCK:
        translation = argostranslate.translate.get_translation_from_codes(source, target)
        if translation:
            return translation
        packages = argostranslate.package.get_available_packages()
        package = next((p for p in packages if p.from_code == source and p.to_code == target), None)
        if package is None:
            raise RuntimeError(
                f"No Argos Translate model is available for {source} -> {target}. "
                "Choose a supported language pair or set SOURCE_LANGUAGE/TARGET_LANGUAGE using language codes."
            )
        downloaded_path = package.download()
        argostranslate.package.install_from_path(downloaded_path)
        translation = argostranslate.translate.get_translation_from_codes(source, target)
        if not translation:
            raise RuntimeError(f"Local translation model installation failed for {source} -> {target}.")
        return translation


@celery_app.task(name="app.tasks.translate_pdf", autoretry_for=(ConnectionError, TimeoutError), retry_backoff=True, retry_kwargs={"max_retries": 3})
def translate_pdf(job_id: str) -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if job is None:
            return
        job.status = "processing"
        job.progress = 1
        db.commit()
        source_path, target_name = job.source_path, job.target_language

    output_path = str(Path(source_path).with_name(f"{job_id}-translated.pdf"))
    try:
        source_code = _code(os.getenv("SOURCE_LANGUAGE", "en"))
        target_code = _code(target_name)
        translator = _get_local_translation(source_code, target_code)
        with fitz.open(source_path) as document:
            page_count = len(document)
            translated_pages = 0
            translated_blocks = 0
            total_blocks = 0
            for page_index, page in enumerate(document):
                replacements = []
                for block in page.get_text("dict").get("blocks", []):
                    if block.get("type") != 0:
                        continue
                    lines = block.get("lines", [])
                    original = "\n".join("".join(span.get("text", "") for span in line.get("spans", [])) for line in lines).strip()
                    if not original:
                        continue
                    total_blocks += 1
                    translated = translator.translate(original)
                    span = next((s for line in lines for s in line.get("spans", []) if s.get("text", "").strip()), {})
                    replacements.append((fitz.Rect(block["bbox"]), translated, max(5, min(12, float(span.get("size", 10))))))
                # Preserve page dimensions and images/vector content where possible. Text underneath
                # a redaction is removed; overlapping artwork and translated overflow need review.
                for rect, _, _ in replacements:
                    page.add_redact_annot(rect, fill=(1, 1, 1), cross_out=False)
                if replacements:
                    page.apply_redactions(images=0, graphics=0, text=0)
                    for rect, translated, font_size in replacements:
                        page.insert_textbox(rect, translated, fontsize=font_size, fontname="helv", color=(0, 0, 0), overlay=True)
                    translated_pages += 1
                    translated_blocks += len(replacements)
                with SessionLocal() as db:
                    current = db.get(TranslationJob, job_id)
                    current.progress = min(95, int((page_index + 1) * 95 / max(1, page_count)))
                    current.pages = page_count
                    current.translated_pages = translated_pages
                    current.missing_blocks = max(0, total_blocks - translated_blocks)
                    db.commit()
            document.save(output_path, garbage=3, deflate=True)
        with SessionLocal() as db:
            current = db.get(TranslationJob, job_id)
            current.status = "completed"
            current.progress = 100
            current.pages = page_count
            current.translated_pages = translated_pages
            current.missing_blocks = max(0, total_blocks - translated_blocks)
            current.coverage = (translated_blocks / total_blocks * 100) if total_blocks else 0.0
            current.output_path = output_path
            db.commit()
    except Exception as exc:
        with SessionLocal() as db:
            current = db.get(TranslationJob, job_id)
            if current:
                current.status = "failed"
                current.error = str(exc)[:2000]
                db.commit()


def normalize_language(value: str) -> str:
    """Exposed for tests and language-name cleanup."""
    return re.sub(r"\s+", " ", value).strip()
