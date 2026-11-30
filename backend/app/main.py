import os
import uuid
from pathlib import Path
import fitz
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import select
from .db import Base, SessionLocal, engine
from .models import TranslationJob
from .tasks import translate_pdf

app = FastAPI(title="Layout-Preserving PDF Translator API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"], allow_methods=["GET", "POST"], allow_headers=["*"])
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "/data/uploads"))
MAX_BYTES = int(os.getenv("MAX_UPLOAD_MB", "100")) * 1024 * 1024

@app.on_event("startup")
def startup():
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/api/jobs", status_code=202)
async def create_job(file: UploadFile = File(...), target_language: str = Form(...)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Upload a .pdf file")
    target_language = target_language.strip()
    if not target_language or len(target_language) > 64:
        raise HTTPException(400, "Provide a target language up to 64 characters")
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
        with fitz.open(path) as pdf:
            if not len(pdf):
                raise HTTPException(400, "PDF has no pages")
            pages = len(pdf)
        with SessionLocal() as db:
            db.add(TranslationJob(id=job_id, filename=Path(file.filename).name[:255], source_path=str(path), target_language=target_language, pages=pages))
            db.commit()
        translate_pdf.delay(job_id)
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
        return [{"id": job.id, "filename": job.filename, "status": job.status, "progress": job.progress} for job in db.scalars(select(TranslationJob).order_by(TranslationJob.created_at.desc()).limit(50))]

@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        return {"id": job.id, "filename": job.filename, "status": job.status, "progress": job.progress, "pages": job.pages, "translated_pages": job.translated_pages, "missing_blocks": job.missing_blocks, "coverage": job.coverage, "error": job.error, "target_language": job.target_language}

@app.get("/api/jobs/{job_id}/download")
def download(job_id: str):
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        output_path, filename, status = job.output_path, job.filename, job.status
    if status != "completed" or not output_path or not Path(output_path).is_file():
        raise HTTPException(409, "Translation is not ready")
    return FileResponse(output_path, media_type="application/pdf", filename=f"{Path(filename).stem}-translated.pdf")

@app.get("/api/jobs/{job_id}/report")
def report(job_id: str):
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        return {"pages": job.pages, "translated_pages": job.translated_pages, "missing_blocks": job.missing_blocks, "coverage": job.coverage, "layout_score": None, "note": "Layout similarity has not been measured."}
