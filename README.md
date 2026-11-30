# Layout-Preserving PDF Translator

A local-development MVP for PDF uploads, background translation jobs, progress tracking, and output downloads. It translates native text blocks and attempts to retain page dimensions and non-text content. It is not production-ready: OCR, robust table reconstruction, authentication, antivirus scanning, authorization, and measured visual similarity are not implemented. Always review engineering translations.

## Run (Docker Desktop, Apple Silicon or Intel)

```bash
git pull origin main
cp -n .env.example .env
# Add OPENAI_API_KEY=... to .env; never commit or share the key
docker compose up --build
```

Open http://localhost:3000 (web), http://localhost:8000/docs (API), and http://localhost:8000/health. Press Ctrl-C to stop. Optional Celery monitor: `docker compose --profile monitoring up --build` at http://localhost:5555.

The default stack uses PostgreSQL and Redis images with ARM64 support and intentionally excludes MinIO and ClamAV. Local files use a Docker volume. Use managed object storage and malware scanning before production.

Extracted document text is sent to OpenAI when configured. Ensure document policy permits this. OpenAI API billing is separate from ChatGPT subscriptions.

Scanned/image text OCR, advanced layout reconstruction, reliable fonts and table preservation, auth, malware scanning, rate limiting, and tenant isolation are not implemented. Layout similarity is not measured. Do not expose this development stack publicly or rely on output without review.
