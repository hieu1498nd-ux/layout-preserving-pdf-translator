"""FastAPI integration tests for upload, job lifecycle, report, preview, and deletion."""

from __future__ import annotations

import io
import time
from pathlib import Path

import pymupdf
from app import config, main, tasks
from app import db as db_mod
from fastapi.testclient import TestClient


def _make_sample_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((40, 60), "Quarterly Revenue Report", fontsize=14)
    page.insert_text((40, 90), "Growth stayed strong in every region.", fontsize=11)
    buf = io.BytesIO()
    doc.save(buf)
    doc.close()
    return buf.getvalue()


def test_api_end_to_end(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(config, "APP_DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")

    test_engine = db_mod.create_engine(
        f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    monkeypatch.setattr(db_mod, "engine", test_engine)
    monkeypatch.setattr(db_mod, "SessionLocal", db_mod.sessionmaker(bind=test_engine, expire_on_commit=False))
    monkeypatch.setattr(main, "SessionLocal", db_mod.SessionLocal)
    monkeypatch.setattr(tasks, "SessionLocal", db_mod.SessionLocal)

    class _MockTr:
        def translate(self, txt: str) -> str:
            return f"Đã dịch: {txt}"

    orig_translate_doc = tasks.translate_pdf_document

    def _patched_translate_doc(*args, **kwargs):
        kwargs["translator_factory"] = lambda _s, _t: _MockTr()
        return orig_translate_doc(*args, **kwargs)

    monkeypatch.setattr(tasks, "translate_pdf_document", _patched_translate_doc)

    with TestClient(main.app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/health").json()["status"] == "ok"
        assert "languages" in client.get("/api/languages").json()

        bad = client.post(
            "/api/jobs",
            files={"file": ("notes.txt", b"hello", "text/plain")},
            data={"target_language": "vi"},
        )
        assert bad.status_code == 400

        fake_pdf = client.post(
            "/api/jobs",
            files={"file": ("fake.pdf", b"not-a-pdf", "application/pdf")},
            data={"target_language": "vi"},
        )
        assert fake_pdf.status_code == 400

        res = client.post(
            "/api/jobs",
            files={"file": ("Báo cáo tài chính.pdf", _make_sample_pdf_bytes(), "application/pdf")},
            data={"source_language": "en", "target_language": "vi", "ocr_images": "false"},
        )
        assert res.status_code == 202
        job_id = res.json()["id"]

        for _ in range(40):
            job = client.get(f"/api/jobs/{job_id}").json()
            if job["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert job["status"] == "completed", job
        assert job["coverage"] == 100.0
        assert job["layout_score"] is not None

        rep = client.get(f"/api/jobs/{job_id}/report").json()
        assert rep["layout_score"] == job["layout_score"]

        dl = client.get(f"/api/jobs/{job_id}/download")
        assert dl.status_code == 200
        assert dl.content.startswith(b"%PDF-")

        inline = client.get(f"/api/jobs/{job_id}/download?inline=1")
        assert inline.status_code == 200
        assert "inline" in inline.headers["content-disposition"]

        src = client.get(f"/api/jobs/{job_id}/source")
        assert src.status_code == 200

        deleted = client.delete(f"/api/jobs/{job_id}")
        assert deleted.status_code == 200
        assert client.get(f"/api/jobs/{job_id}").status_code == 404
