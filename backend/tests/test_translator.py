"""Unit tests for the local translation helper module."""

from __future__ import annotations

from pathlib import Path

import pytest
from app import translator


class _StubBackend:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def translate(self, text: str) -> str:
        self.calls.append(text)
        return f"[VI] {text}"


def test_language_resolution_and_normalization():
    assert translator.normalize_language("  Chinese   Simplified ") == "Chinese Simplified"
    assert translator.resolve_language_code("Vietnamese") == "vi"
    assert translator.resolve_language_code("Tiếng Việt") == "vi"
    assert translator.resolve_language_code("zh-CN") == "zh"
    assert translator.resolve_language_code("AUTO") == "auto"


def test_detect_language():
    assert translator.detect_language("Báo cáo tài chính quý 4 và doanh thu") == "vi"
    assert translator.detect_language("これは日本語のテスト文書です。") == "ja"
    assert translator.detect_language("한국어 문서 번역 테스트입니다.") == "ko"
    assert translator.detect_language("这是一份中文测试文档。") == "zh"
    assert translator.detect_language("Quarterly revenue growth across regions.") == "en"


def test_should_skip_translation():
    assert translator.should_skip_translation("1,250,000")
    assert translator.should_skip_translation("45.8%")
    assert translator.should_skip_translation("$12.5")
    assert translator.should_skip_translation("Q4")
    assert translator.should_skip_translation("https://example.com/report")
    assert not translator.should_skip_translation("Annual Revenue Report")


def test_join_lines_dehyphenates_and_merges():
    lines = ["This is a layout-pre-", "serving translation", "pipeline."]
    assert translator.join_lines_for_translation(lines, "en") == "This is a layout-preserving translation pipeline."
    cjk_lines = ["これは", "テストです。"]
    assert translator.join_lines_for_translation(cjk_lines, "ja") == "これはテストです。"


def test_cached_translator_skips_numbers_and_caches():
    backend = _StubBackend()
    cached = translator.CachedTranslator(backend)

    assert cached.translate("  100%  ") == "  100%  "
    assert cached.translate("  Hello World ") == "  [VI] Hello World "
    assert cached.translate("Hello World") == "[VI] Hello World"
    assert backend.calls == ["Hello World"]


def test_lookup_installed_returns_none_safely(monkeypatch):
    monkeypatch.setattr(translator.argostranslate.translate, "get_installed_languages", list)
    assert translator._lookup_installed_translation("en", "vi") is None


def test_ensure_package_index_handles_offline_without_recursion(tmp_path: Path, monkeypatch):
    missing_index = tmp_path / "missing_index.json"
    monkeypatch.setattr(translator.argostranslate.settings, "local_package_index", missing_index)

    def _fail_urlopen(*_args, **_kwargs):
        raise OSError("network disabled")

    monkeypatch.setattr(translator.urllib.request, "urlopen", _fail_urlopen)
    with pytest.raises(RuntimeError, match="package index"):
        translator._ensure_package_index()


def test_cached_translator_preserves_prefixes_and_guards_truncation():
    class _TruncatingBackend:
        def translate(self, text: str) -> str:
            if text == "Figure 2: Embedded chart.":
                return "Hình 2:"
            if "First sentence." in text and "Second sentence" in text:
                return "Câu 1."
            return f"Dịch({text})"

    cached = translator.CachedTranslator(_TruncatingBackend())
    assert cached.translate("Figure 2: Embedded chart.") == "Dịch(Figure 2): Dịch(Embedded chart.)"
    assert cached.translate("1. Executive summary") == "1. Dịch(Executive summary)"
    assert (
        cached.translate("First sentence. Second sentence with more words.")
        == "Dịch(First sentence.) Dịch(Second sentence with more words.)"
    )
