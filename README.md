# Layout-Preserving PDF Translator

Production-oriented monorepo for translating PDF documents while preserving layout, tables, images, and document structure.

## Quick start

Requirements: Docker Engine + Docker Compose v2.

```bash
cp .env.example .env
# Edit OPENAI_API_KEY, DATABASE_URL, and storage settings if needed
docker compose up --build
```

Open:

- Frontend: http://localhost:3000
- API: http://localhost:8000
- API docs: http://localhost:8000/docs
- Flower: http://localhost:5555

## Local development

```bash
docker compose up --build postgres redis minio
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

cd ../frontend
npm install
npm run dev
```

## Documentation

- `docs/ARCHITECTURE.md`
- `docs/DATABASE.md`
- `docs/API.md`
- `docs/DEPLOYMENT.md`
