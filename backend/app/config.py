"""Cross-platform runtime configuration for Windows, macOS, and Docker."""

from __future__ import annotations

import os
import sys
from pathlib import Path

_PACKAGE_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _PACKAGE_DIR.parent
_PROJECT_ROOT = _BACKEND_DIR.parent


def _os_user_data_dir() -> Path:
    if sys.platform.startswith("win"):
        base = Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return (base / "LayoutPDFTranslator").resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / "LayoutPDFTranslator").resolve()
    base = Path(os.getenv("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return (base / "layout-pdf-translator").resolve()


def _is_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _default_data_dir() -> Path:
    env_dir = os.getenv("APP_DATA_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    upload_env = os.getenv("UPLOAD_DIR")
    if upload_env and upload_env == "/data/uploads":
        return Path("/data")
    local_data = (_PROJECT_ROOT / "data").resolve()
    if _is_writable_dir(local_data):
        return local_data
    return _os_user_data_dir()


APP_DATA_DIR = _default_data_dir()
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(APP_DATA_DIR / "uploads"))).expanduser()
MAX_BYTES = int(os.getenv("MAX_UPLOAD_MB", "100")) * 1024 * 1024
DEFAULT_SOURCE_LANGUAGE = os.getenv("SOURCE_LANGUAGE", "auto")


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


USE_CELERY = _truthy(os.getenv("USE_CELERY"))
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")


def get_database_url() -> str:
    env_url = os.getenv("DATABASE_URL")
    if env_url:
        return env_url
    db_path = (APP_DATA_DIR / "translator.db").resolve()
    return f"sqlite:///{db_path.as_posix()}"


def ensure_argos_dirs() -> None:
    """Ensure Argos Translate XDG directories point to a writable location."""
    argos_root = APP_DATA_DIR / "argos"
    defaults = {
        "XDG_DATA_HOME": argos_root / "share",
        "XDG_CONFIG_HOME": argos_root / "config",
        "XDG_CACHE_HOME": argos_root / "cache",
    }
    for env_key, fallback_dir in defaults.items():
        current = os.getenv(env_key)
        if not current:
            home = Path.home()
            std_path = (
                home / ".local" / "share"
                if env_key == "XDG_DATA_HOME"
                else home / ".config"
                if env_key == "XDG_CONFIG_HOME"
                else home / ".local" / "cache"
            )
            if _is_writable_dir(std_path):
                continue
            fallback_dir.mkdir(parents=True, exist_ok=True)
            os.environ[env_key] = str(fallback_dir)
        else:
            Path(current).mkdir(parents=True, exist_ok=True)


def ensure_runtime_dirs() -> None:
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ensure_argos_dirs()
