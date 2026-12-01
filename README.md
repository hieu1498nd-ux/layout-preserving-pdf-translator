# Layout-Preserving PDF Translator

Local development MVP that extracts native PDF text, translates locally with Argos Translate, queues work through Celery, and provides job status/download endpoints. It does not use a paid AI API or require an OpenAI key. On the first translation of a language pair, the worker downloads the open-source language model package; subsequent translations use the cached local model. Internet is needed for that first model download. Translation quality and supported pairs vary; review all technical output.

## Run (Docker Desktop, Apple Silicon or Intel)

```bash
git pull origin main
cp -n .env.example .env
docker compose up --build
```

Open http://localhost:3000, API docs http://localhost:8000/docs. `cp -n` preserves an existing `.env`; the old `OPENAI_API_KEY` entry is ignored by the local engine. The default source language is English (`SOURCE_LANGUAGE=en`); change it in `.env` if the PDF source is different. Choose a target language in the UI. Model availability depends on an Argos model for the exact source/target pair. On first use, allow time and disk space for the model download.

## Limitations

This MVP processes native text only; OCR for scanned/image text, reliable complex tables, authentication, malware scanning, measured layout similarity, and production controls are not implemented. Replacing text can affect layout, font rendering and overlapping artwork. Do not rely on the result for safety-critical work without expert review. It is not production-ready.

Extracted text stays on your machine during translation, but the first-use language model is downloaded from Argos package infrastructure. Keep the service private and configure retention before production.
