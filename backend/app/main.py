"""FastAPI application and HTTP endpoints."""

from __future__ import annotations

import unicodedata
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

import pymupdf
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy import select

from .config import (
    DEFAULT_SOURCE_LANGUAGE,
    MAX_BYTES,
    UPLOAD_DIR,
    USE_CELERY,
    ensure_runtime_dirs,
)
from .db import SessionLocal, ensure_schema
from .models import TranslationJob
from .translator import SUPPORTED_LANGUAGES, get_installed_pairs
from .worker import submit_translation_job

_STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_runtime_dirs()
    ensure_schema()
    yield


app = FastAPI(title="Layout-Preserving PDF Translator", version="0.3.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


def _serialize_job(job: TranslationJob) -> dict:
    return {
        "id": job.id,
        "filename": job.filename,
        "status": job.status,
        "progress": job.progress,
        "pages": job.pages,
        "translated_pages": job.translated_pages,
        "missing_blocks": job.missing_blocks,
        "ocr_blocks": job.ocr_blocks,
        "coverage": job.coverage,
        "layout_score": job.layout_score,
        "error": job.error,
        "warnings": job.warnings,
        "source_language": job.source_language,
        "target_language": job.target_language,
        "ocr_images": job.ocr_images,
        "created_at": job.created_at.isoformat() if job.created_at else None,
    }


@app.get("/", response_class=HTMLResponse)
def index():
    html_path = _STATIC_DIR / "index.html"
    if not html_path.is_file():
        raise HTTPException(404, "Web UI not found")
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/health")
def health():
    return {"status": "ok", "mode": "celery" if USE_CELERY else "local"}


@app.get("/api/languages")
def list_languages():
    return {
        "default_source": DEFAULT_SOURCE_LANGUAGE,
        "languages": SUPPORTED_LANGUAGES,
        "installed_pairs": get_installed_pairs(),
    }


@app.post("/api/jobs", status_code=202)
async def create_job(
    file: Annotated[UploadFile, File(...)],
    target_language: Annotated[str, Form(...)],
    source_language: Annotated[str, Form()] = DEFAULT_SOURCE_LANGUAGE,
    ocr_images: Annotated[bool, Form()] = True,
):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Upload a .pdf file")

    target_language = target_language.strip()
    source_language = (source_language or DEFAULT_SOURCE_LANGUAGE).strip() or "auto"
    if not target_language or len(target_language) > 64:
        raise HTTPException(400, "Provide a target language up to 64 characters")
    if len(source_language) > 64:
        raise HTTPException(400, "Provide a source language up to 64 characters")

    ensure_runtime_dirs()
    job_id = str(uuid.uuid4())
    path = UPLOAD_DIR / f"{job_id}.pdf"
    size = 0
    try:
        with path.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(413, f"File exceeds {MAX_BYTES // (1024 * 1024)} MB limit")
                output.write(chunk)
        with path.open("rb") as pdf_file:
            if size < 5 or pdf_file.read(5) != b"%PDF-":
                raise HTTPException(400, "File does not have a PDF signature")
        with pymupdf.open(path) as pdf:
            if not len(pdf):
                raise HTTPException(400, "PDF has no pages")
            pages = len(pdf)
        with SessionLocal() as db:
            db.add(
                TranslationJob(
                    id=job_id,
                    filename=Path(file.filename).name[:255],
                    source_path=str(path),
                    source_language=source_language,
                    target_language=target_language,
                    ocr_images=ocr_images,
                    pages=pages,
                )
            )
            db.commit()
        submit_translation_job(job_id)
        return {"id": job_id, "status": "queued", "pages": pages}
    except HTTPException:
        path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        path.unlink(missing_ok=True)
        raise HTTPException(400, f"Could not process PDF: {exc}") from exc


@app.get("/api/jobs")
def list_jobs():
    with SessionLocal() as db:
        jobs = db.scalars(select(TranslationJob).order_by(TranslationJob.created_at.desc()).limit(50))
        return [_serialize_job(job) for job in jobs]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        return _serialize_job(job)


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        src = job.source_path
        out = job.output_path
        db.delete(job)
        db.commit()
    if src:
        Path(src).unlink(missing_ok=True)
    if out:
        Path(out).unlink(missing_ok=True)
    return {"deleted": job_id}


def _inline_pdf_headers(raw_filename: str) -> dict[str, str]:
    clean_name = Path(raw_filename).name
    ascii_name = (
        unicodedata.normalize("NFKD", clean_name)
        .encode("ascii", "ignore")
        .decode("ascii")
        .replace('"', "")
        .strip()
        or "document.pdf"
    )
    return {
        "Content-Disposition": f'inline; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(clean_name)}'
    }


@app.get("/api/jobs/{job_id}/source")
def view_source(job_id: str):
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        source_path, filename = job.source_path, job.filename
    if not source_path or not Path(source_path).is_file():
        raise HTTPException(404, "Source PDF not found")
    return FileResponse(
        source_path,
        media_type="application/pdf",
        headers=_inline_pdf_headers(filename),
    )


@app.get("/api/jobs/{job_id}/download")
def download(job_id: str, inline: bool = Query(default=False)):
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        output_path, filename, status = job.output_path, job.filename, job.status
    if status != "completed" or not output_path or not Path(output_path).is_file():
        raise HTTPException(409, "Translation is not ready")
    out_name = f"{Path(filename).stem}-translated.pdf"
    if inline:
        return FileResponse(
            output_path,
            media_type="application/pdf",
            headers=_inline_pdf_headers(out_name),
        )
    return FileResponse(output_path, media_type="application/pdf", filename=out_name)


@app.get("/api/jobs/{job_id}/report")
def report(job_id: str):
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        return {
            "pages": job.pages,
            "translated_pages": job.translated_pages,
            "missing_blocks": job.missing_blocks,
            "ocr_blocks": job.ocr_blocks,
            "coverage": job.coverage,
            "layout_score": job.layout_score,
            "warnings": job.warnings,
            "note": (
                "Layout score combines media/vector preservation, text bounding-box fit ratio, and block coverage."
                if job.layout_score is not None
                else "Translation is not completed yet."
            ),
        }
