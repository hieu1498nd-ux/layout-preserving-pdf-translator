# Layout-Preserving PDF Translator

Cross-platform local application (**macOS Apple Silicon/Intel & Windows 10/11**) that translates complex PDFs—including multi-column layouts, tables, vector charts, colored banners, and text inside raster images—while preserving layout, fonts, and graphics. Powered 100% locally by PyMuPDF, Argos Translate, and RapidOCR (no paid AI API key required).

## One-Click Installers (Works on Any Fresh Windows or Mac Machine)

No Python, Git, or Docker pre-installation is required.

- **Windows 10 / 11**: Download and double-click [`installers/Install-PDF-Translator-Windows.bat`](installers/Install-PDF-Translator-Windows.bat) (creates a Desktop shortcut **Layout PDF Translator** and launches the app).
- **macOS (Apple Silicon & Intel)**: Download [`installers/Install-PDF-Translator-macOS.command`](installers/Install-PDF-Translator-macOS.command), make it executable if needed (`chmod +x Install-PDF-Translator-macOS.command`), and double-click (or right-click → **Open** on first run). It creates **Layout PDF Translator.app** on your Desktop and launches the app.

## Run From Cloned Repository

### Windows
Double-click `start_windows.bat` or run:
```powershell
backend\.venv\Scripts\python.exe run_local.py
```

### macOS (Apple Silicon & Intel)
```bash
chmod +x start_mac.command
./start_mac.command
```

Open **http://127.0.0.1:8000** in your browser (API docs at **http://127.0.0.1:8000/docs**).

## Run with Docker Compose (Optional)

```bash
cp -n .env.example .env
docker compose up --build
```
Open **http://localhost:3000** (or **http://localhost:8000**).

## Key Capabilities

- **Cross-platform standalone mode**: Uses local SQLite (`data/translator.db`, or OS app data directory if app folder is read-only) and background worker threads on Windows and macOS with zero external services.
- **Unicode & Vietnamese/CJK support**: Renders via MuPDF `insert_htmlbox` (Nimbus/Noto/Droid fonts) with automatic bounding-box fitting—no broken Base14 Helvetica glyphs.
- **Complex layout & chart preservation**: Line-level layout splitting, rotated axis label preservation (`90°`/`180°`/`270°`), color & bold/italic preservation, transparent per-line redaction (`fill=None`) so shaded panels, images, and vector chart bars stay untouched.
- **Local Image & Scanned Chart OCR**: Optional `RapidOCR` pass detects and translates text inside embedded raster charts/images with local background color matching.
- **Automatic Pivot Translation & Anti-Truncation**: Supports `auto` source detection, 2-hop pivot chains via English when a direct Argos pair does not exist, and numbered-caption/list-prefix protection.

## Running Tests

```bash
cd backend
.venv/Scripts/python -m pytest -v   # Windows
.venv/bin/python -m pytest -v       # macOS
```
