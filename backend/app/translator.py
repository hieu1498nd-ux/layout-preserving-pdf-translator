"""Local translation engine using Argos Translate with safe indexing, pivot routing, and caching."""

from __future__ import annotations

import re
import threading
import urllib.request
from typing import Protocol

from .config import ensure_argos_dirs

ensure_argos_dirs()

import argostranslate.package
import argostranslate.settings
import argostranslate.translate

_INSTALL_LOCK = threading.Lock()

SUPPORTED_LANGUAGES: list[dict[str, str]] = [
    {"code": "en", "name": "English"},
    {"code": "vi", "name": "Vietnamese"},
    {"code": "ja", "name": "Japanese"},
    {"code": "ko", "name": "Korean"},
    {"code": "zh", "name": "Chinese (Simplified)"},
    {"code": "zt", "name": "Chinese (Traditional)"},
    {"code": "fr", "name": "French"},
    {"code": "de", "name": "German"},
    {"code": "es", "name": "Spanish"},
    {"code": "pt", "name": "Portuguese"},
    {"code": "it", "name": "Italian"},
    {"code": "ru", "name": "Russian"},
    {"code": "th", "name": "Thai"},
    {"code": "id", "name": "Indonesian"},
    {"code": "ar", "name": "Arabic"},
    {"code": "hi", "name": "Hindi"},
    {"code": "nl", "name": "Dutch"},
    {"code": "pl", "name": "Polish"},
    {"code": "tr", "name": "Turkish"},
    {"code": "uk", "name": "Ukrainian"},
]

LANGUAGE_CODES: dict[str, str] = {
    "auto": "auto",
    "english": "en",
    "en": "en",
    "en-us": "en",
    "en-gb": "en",
    "vietnamese": "vi",
    "tieng viet": "vi",
    "tiếng việt": "vi",
    "vi": "vi",
    "japanese": "ja",
    "ja": "ja",
    "jp": "ja",
    "korean": "ko",
    "ko": "ko",
    "kr": "ko",
    "chinese": "zh",
    "chinese simplified": "zh",
    "chinese (simplified)": "zh",
    "zh-cn": "zh",
    "zh-hans": "zh",
    "zh": "zh",
    "chinese traditional": "zt",
    "chinese (traditional)": "zt",
    "zh-tw": "zt",
    "zh-hant": "zt",
    "zt": "zt",
    "french": "fr",
    "fr": "fr",
    "german": "de",
    "de": "de",
    "spanish": "es",
    "es": "es",
    "portuguese": "pt",
    "pt": "pt",
    "italian": "it",
    "it": "it",
    "russian": "ru",
    "ru": "ru",
    "thai": "th",
    "th": "th",
    "indonesian": "id",
    "id": "id",
    "arabic": "ar",
    "ar": "ar",
    "hindi": "hi",
    "hi": "hi",
    "dutch": "nl",
    "nl": "nl",
    "polish": "pl",
    "pl": "pl",
    "turkish": "tr",
    "tr": "tr",
    "ukrainian": "uk",
    "uk": "uk",
}

_CJK_CODES = {"zh", "zt", "ja"}
_VIET_SPECIFIC = set("ăâđêôơưĂÂĐÊÔƠƯáàảãạắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ")
_URL_EMAIL_RE = re.compile(r"^(https?://\S+|www\.\S+|\S+@\S+\.\S+)$", re.IGNORECASE)
_NUMERIC_CODE_RE = re.compile(
    r"^[\s\d.,:/+\-–—%$€£¥₫°()\[\]{}#*×÷=<>~·•|]+$"
)
_SHORT_CODE_RE = re.compile(r"^(?:Q[1-4]|H[12]|FY\d{2,4}|v?\d+(?:\.\d+)+|[A-Z]{1,3}-\d{1,5})$")


class TextTranslator(Protocol):
    def translate(self, text: str) -> str: ...


class IdentityTranslator:
    def translate(self, text: str) -> str:
        return text


def normalize_language(value: str) -> str:
    """Collapse internal whitespace and strip outer spaces."""
    return re.sub(r"\s+", " ", value).strip()


def resolve_language_code(language: str) -> str:
    """Normalize a language name or ISO code into an Argos Translate code."""
    normalized = normalize_language(language).lower()
    return LANGUAGE_CODES.get(normalized, normalized)


def is_cjk_language(code: str) -> bool:
    return resolve_language_code(code) in _CJK_CODES


def detect_language(text: str, fallback: str = "en") -> str:
    """Heuristically detect source language from sampled document text."""
    sample = (text or "").strip()
    if not sample:
        return fallback

    if any("\u3040" <= ch <= "\u30ff" for ch in sample):
        return "ja"
    if any("\uac00" <= ch <= "\ud7af" for ch in sample):
        return "ko"
    if any("\u4e00" <= ch <= "\u9fff" for ch in sample):
        return "zh"
    if any("\u0e00" <= ch <= "\u0e7f" for ch in sample):
        return "th"
    if any("\u0600" <= ch <= "\u06ff" for ch in sample):
        return "ar"
    if any("\u0400" <= ch <= "\u04ff" for ch in sample):
        return "ru"

    viet_hits = sum(1 for ch in sample if ch in _VIET_SPECIFIC)
    if viet_hits >= 2:
        return "vi"

    lowered = f" {sample.lower()} "
    if any(ch in sample for ch in "äöüßÄÖÜ") or sum(
        w in lowered for w in (" und ", " der ", " die ", " das ", " für ")
    ) >= 2:
        return "de"
    if sum(w in lowered for w in (" le ", " la ", " les ", " des ", " avec ", " pour ")) >= 2:
        return "fr"
    if any(ch in sample for ch in "¿¡ñÑ") or sum(
        w in lowered for w in (" el ", " la ", " los ", " las ", " para ", " con ")
    ) >= 2:
        return "es"
    return fallback


def should_skip_translation(text: str) -> bool:
    """Return True for pure numbers, chart tick labels, URLs, emails, and codes."""
    stripped = text.strip()
    if not stripped:
        return True
    if _URL_EMAIL_RE.match(stripped):
        return True
    if _NUMERIC_CODE_RE.match(stripped):
        return True
    return bool(_SHORT_CODE_RE.match(stripped))


def join_lines_for_translation(lines_text: list[str], source_code: str = "en") -> str:
    """Merge visually wrapped PDF lines into coherent sentences for accurate NMT."""
    cleaned = [line.strip() for line in lines_text if line and line.strip()]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]

    cjk = is_cjk_language(source_code)
    result = cleaned[0]
    for nxt in cleaned[1:]:
        if not cjk and result.endswith("-") and len(result) > 1 and result[-2].isalpha() and nxt[0].islower():
            result = result[:-1] + nxt
        elif cjk:
            result += nxt
        else:
            result += " " + nxt
    return re.sub(r"[ \t]+", " ", result).strip()


_LIST_PREFIX_RE = re.compile(r"^((?:\d+(?:\.\d+)*[.)]|[•\-–—▪◦]|\[?\d+\]?)\s+)(.+)$", re.DOTALL)
_CAPTION_COLON_RE = re.compile(
    r"^([A-Za-zÀ-ỹ][A-Za-zÀ-ỹ0-9.\s]{0,30}\d+\s*:\s+)(.+)$",
    re.DOTALL,
)


class CachedTranslator:
    """Wraps a translator with non-translatable filtering, prefix/truncation protection, and caching."""

    def __init__(self, backend: TextTranslator) -> None:
        self._backend = backend
        self._cache: dict[str, str] = {}

    def _translate_raw(self, core: str) -> str:
        if core in self._cache:
            return self._cache[core]
        if should_skip_translation(core):
            return core

        # Preserve leading bullet/numbering (e.g. "1. ", "2.1 ", "• ") so NMT never drops it
        list_match = _LIST_PREFIX_RE.match(core)
        if list_match:
            prefix, rest = list_match.group(1), list_match.group(2).strip()
            if rest:
                out = f"{prefix}{self._translate_raw(rest)}"
                self._cache[core] = out
                return out

        translated = (self._backend.translate(core) or core).strip()

        # Guard against severe NMT early-EOS truncation (e.g. stopping at "Figure 2:" or dropping trailing clauses)
        if len(core) >= 20 and len(translated) < len(core) * 0.40:
            cap_match = _CAPTION_COLON_RE.match(core)
            if cap_match:
                label_clean = cap_match.group(1).rstrip().rstrip(":").strip()
                body = cap_match.group(2).strip()
                if label_clean and body:
                    t_label = self._translate_raw(label_clean).rstrip(":").strip()
                    t_body = self._translate_raw(body)
                    translated = f"{t_label}: {t_body}"
            else:
                parts = [p.strip() for p in re.split(r"(?<=[.;:!?])\s+", core) if p.strip()]
                if len(parts) > 1:
                    translated = " ".join(self._translate_raw(p) for p in parts)

        self._cache[core] = translated
        return translated

    def translate(self, text: str) -> str:
        if not text or not text.strip():
            return text
        leading = text[: len(text) - len(text.lstrip())]
        trailing = text[len(text.rstrip()) :]
        core = text.strip()
        if should_skip_translation(core):
            return text
        translated = self._translate_raw(core)
        return f"{leading}{translated}{trailing}"


def _lookup_installed_translation(source: str, target: str) -> TextTranslator | None:
    """Safely look up an installed direct or pivot translation without Argos NoneType crash."""
    installed = argostranslate.translate.get_installed_languages()
    from_lang = next((lang for lang in installed if lang.code == source), None)
    to_lang = next((lang for lang in installed if lang.code == target), None)
    if from_lang is None or to_lang is None:
        return None
    return from_lang.get_translation(to_lang)


def _ensure_package_index(timeout_seconds: int = 20) -> list:
    """Safely load Argos available packages without triggering Argos's offline RecursionError."""
    index_path = argostranslate.settings.local_package_index
    if not index_path.exists():
        try:
            req = urllib.request.Request(
                argostranslate.settings.remote_package_index,
                headers={"User-Agent": "layout-pdf-translator/0.3"},
            )
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                data = resp.read()
            index_path.parent.mkdir(parents=True, exist_ok=True)
            index_path.write_bytes(data)
        except Exception as exc:
            raise RuntimeError(
                "Could not fetch Argos Translate package index. "
                "Connect to the internet once to download the required language model."
            ) from exc
    return argostranslate.package.get_available_packages()


def _install_pair(packages: list, from_code: str, to_code: str) -> bool:
    pkg = next((p for p in packages if p.from_code == from_code and p.to_code == to_code), None)
    if pkg is None:
        return False
    if _lookup_installed_translation(from_code, to_code) is not None:
        return True
    downloaded_path = pkg.download()
    argostranslate.package.install_from_path(downloaded_path)
    argostranslate.translate.get_installed_languages.cache_clear()
    return True


def get_local_translation(source: str, target: str) -> TextTranslator:
    """Return a ready local Argos translator for source -> target, downloading models if needed."""
    source_code = resolve_language_code(source)
    target_code = resolve_language_code(target)
    if source_code == target_code:
        return IdentityTranslator()

    with _INSTALL_LOCK:
        translation = _lookup_installed_translation(source_code, target_code)
        if translation is not None:
            return translation

        packages = _ensure_package_index()
        if not _install_pair(packages, source_code, target_code):
            # Try 2-hop pivot via English (or any intermediate language)
            pivot_installed = False
            candidates = ["en"] + sorted(
                {p.to_code for p in packages if p.from_code == source_code and p.to_code != "en"}
            )
            for mid in candidates:
                has_hop1 = any(p.from_code == source_code and p.to_code == mid for p in packages)
                has_hop2 = any(p.from_code == mid and p.to_code == target_code for p in packages)
                if has_hop1 and has_hop2:
                    _install_pair(packages, source_code, mid)
                    _install_pair(packages, mid, target_code)
                    pivot_installed = True
                    break
            if not pivot_installed:
                raise RuntimeError(
                    f"No Argos Translate model is available for {source_code} -> {target_code}. "
                    "Choose a supported language pair."
                )

        argostranslate.translate.get_installed_languages.cache_clear()
        translation = _lookup_installed_translation(source_code, target_code)
        if translation is None:
            raise RuntimeError(f"Local translation model installation failed for {source_code} -> {target_code}.")
        return translation


def get_installed_pairs() -> list[str]:
    """Return currently installed direct Argos language pairs like ['en->vi']."""
    try:
        installed = argostranslate.package.get_installed_packages()
        return sorted(f"{pkg.from_code}->{pkg.to_code}" for pkg in installed if getattr(pkg, "type", "translate") == "translate")
    except OSError:
        return []
