import os
from pathlib import Path
import fitz
import httpx
from .db import Base, SessionLocal, engine
from .models import TranslationJob
from .worker import celery_app

@celery_app.task(name="app.tasks.translate_pdf")
def translate_pdf(job_id: str) -> None:
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        job = db.get(TranslationJob, job_id)
        if job is None:
            return
        job.status = "processing"
        job.progress = 1
        db.commit()
        source, target = job.source_path, job.target_language
    output = str(Path(source).with_name(f"{job_id}-translated.pdf"))
    try:
        key = os.getenv("OPENAI_API_KEY", "").strip()
        if not key:
            raise RuntimeError("OPENAI_API_KEY is empty. Add a valid key to .env and recreate the stack.")
        model = os.getenv("LLM_MODEL", "gpt-4o")
        with fitz.open(source) as doc:
            page_count = len(doc)
            translated_pages = 0
            for page_index, page in enumerate(doc):
                blocks = [b for b in page.get_text("dict").get("blocks", []) if b.get("type") == 0]
                replacements = []
                for block in blocks:
                    lines = block.get("lines", [])
                    original = "\n".join("".join(span.get("text", "") for span in line.get("spans", [])) for line in lines).strip()
                    if not original:
                        continue
                    translated = _translate(original, target, key, model)
                    span = next((s for line in lines for s in line.get("spans", []) if s.get("text", "").strip()), {})
                    font_size = max(5, min(12, float(span.get("size", 10))))
                    replacements.append((fitz.Rect(block["bbox"]), translated, font_size))
                for rect, _, _ in replacements:
                    page.add_redact_annot(rect, fill=(1, 1, 1), cross_out=False)
                if replacements:
                    page.apply_redactions(images=0, graphics=0, text=0)
                    for rect, translated, font_size in replacements:
                        page.insert_textbox(rect, translated, fontsize=font_size, fontname="helv", color=(0, 0, 0), overlay=True)
                    translated_pages += 1
                with SessionLocal() as db:
                    job = db.get(TranslationJob, job_id)
                    job.progress = min(95, int((page_index + 1) * 95 / max(1, page_count)))
                    job.pages = page_count
                    job.translated_pages = translated_pages
                    db.commit()
            doc.save(output, garbage=3, deflate=True)
        with SessionLocal() as db:
            job = db.get(TranslationJob, job_id)
            job.status = "completed"
            job.progress = 100
            job.pages = page_count
            job.translated_pages = translated_pages
            job.coverage = (translated_pages / page_count * 100) if page_count else 0
            job.output_path = output
            db.commit()
    except Exception as exc:
        with SessionLocal() as db:
            job = db.get(TranslationJob, job_id)
            if job:
                job.status = "failed"
                job.error = str(exc)[:2000]
                db.commit()

def _translate(text: str, target: str, key: str, model: str) -> str:
    prompt = f"Translate this PDF text faithfully into {target}. Do not summarize, add, omit, or explain. Preserve identifiers, variables, part numbers, units, URLs and emails. Return only the translation.\n\n{text}"
    response = httpx.post("https://api.openai.com/v1/chat/completions", headers={"Authorization": f"Bearer {key}"}, json={"model": model, "temperature": 0, "messages": [{"role": "user", "content": prompt}]}, timeout=120)
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"].strip()
