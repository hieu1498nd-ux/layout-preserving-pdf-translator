"""Complex layout, vector chart, table, and embedded raster OCR tests for pdf_engine."""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf
from app.pdf_engine import translate_pdf_document
from PIL import Image, ImageDraw

_DICT_VI = {
    "Annual Financial & Operations Report": "Báo cáo Tài chính & Vận hành Thường niên",
    "Executive Summary": "Tóm tắt Điều hành",
    "Revenue increased steadily across all core markets during the fourth quarter.": (
        "Doanh thu tăng trưởng ổn định tại tất cả các thị trường trọng điểm trong quý tư."
    ),
    "Operational Efficiency": "Hiệu quả Vận hành",
    "Automated workflows reduced processing latency while preserving accuracy.": (
        "Quy trình tự động giúp giảm độ trễ xử lý mà vẫn giữ độ chính xác cao."
    ),
    "Region": "Khu vực",
    "Growth": "Tăng trưởng",
    "North America": "Bắc Mỹ",
    "Asia Pacific": "Châu Á Thái Bình Dương",
    "Revenue ($M)": "Doanh thu (triệu $)",
    "Quarterly Chart": "Biểu đồ Hàng quý",
    "Target Met": "Đạt Mục tiêu",
    "Figure 2: Embedded raster chart with surrounding text.": (
        "Hình 2: Biểu đồ ảnh nhúng xen kẽ văn bản xung quanh."
    ),
}


class _DictTranslator:
    def translate(self, text: str) -> str:
        if text in _DICT_VI:
            return _DICT_VI[text]
        # Fuzzy match for minor OCR spacing differences
        normalized = " ".join(text.lower().split())
        for k, v in _DICT_VI.items():
            if k.lower().replace(" ", "") == normalized.replace(" ", ""):
                return v
        return f"Đã dịch: {text}"


def _build_complex_pdf(pdf_path: Path) -> None:
    doc = pymupdf.open()

    # Page 1: Dark banner + 2 columns + bordered shaded table
    p1 = doc.new_page(width=595, height=842)
    p1.draw_rect((36, 36, 559, 96), color=(0.12, 0.23, 0.54), fill=(0.12, 0.23, 0.54))
    p1.insert_text((52, 74), "Annual Financial & Operations Report", fontsize=19, color=(1, 1, 1))

    # Left column
    p1.insert_textbox(
        (36, 120, 280, 145),
        "Executive Summary",
        fontsize=13,
        fontname="hebo",
        color=(0.06, 0.09, 0.16),
    )
    p1.insert_textbox(
        (36, 148, 280, 230),
        "Revenue increased steadily across all core markets during the fourth quarter.",
        fontsize=10.5,
        color=(0.15, 0.15, 0.15),
    )

    # Right column
    p1.insert_textbox(
        (310, 120, 559, 145),
        "Operational Efficiency",
        fontsize=13,
        fontname="hebo",
        color=(0.06, 0.09, 0.16),
    )
    p1.insert_textbox(
        (310, 148, 559, 230),
        "Automated workflows reduced processing latency while preserving accuracy.",
        fontsize=10.5,
        color=(0.15, 0.15, 0.15),
    )

    # Shaded table
    p1.draw_rect((36, 260, 559, 290), color=(0.8, 0.84, 0.9), fill=(0.94, 0.96, 0.98))
    p1.draw_rect((36, 290, 559, 320), color=(0.8, 0.84, 0.9))
    p1.draw_rect((36, 320, 559, 350), color=(0.8, 0.84, 0.9))
    p1.draw_line((300, 260), (300, 350), color=(0.8, 0.84, 0.9))
    p1.insert_text((48, 280), "Region", fontsize=11, fontname="hebo")
    p1.insert_text((315, 280), "Growth", fontsize=11, fontname="hebo")
    p1.insert_text((48, 310), "North America", fontsize=10.5)
    p1.insert_text((315, 310), "18.5%", fontsize=10.5)
    p1.insert_text((48, 340), "Asia Pacific", fontsize=10.5)
    p1.insert_text((315, 340), "$1,250,000", fontsize=10.5)

    # Page 2: Vector bar chart with 90-degree Y-axis label + embedded raster chart image + caption
    p2 = doc.new_page(width=595, height=842)
    p2.draw_line((100, 300), (480, 300), color=(0.2, 0.2, 0.2), width=1.5)
    p2.draw_line((100, 120), (100, 300), color=(0.2, 0.2, 0.2), width=1.5)
    p2.draw_rect((140, 180, 200, 300), color=(0.23, 0.51, 0.96), fill=(0.23, 0.51, 0.96))
    p2.draw_rect((260, 140, 320, 300), color=(0.06, 0.72, 0.51), fill=(0.06, 0.72, 0.51))
    p2.insert_text((78, 250), "Revenue ($M)", fontsize=10.5, rotate=90)
    p2.insert_text((138, 318), "North America", fontsize=10)
    p2.insert_text((262, 318), "Asia Pacific", fontsize=10)
    p2.insert_text((72, 302), "0", fontsize=9)
    p2.insert_text((66, 130), "100", fontsize=9)

    # Embedded raster chart image
    img = Image.new("RGB", (360, 180), color=(248, 250, 252))
    draw = ImageDraw.Draw(img)
    draw.text((16, 12), "Quarterly Chart", fill=(15, 23, 42))
    draw.rectangle((30, 60, 100, 145), fill=(59, 130, 246))
    draw.rectangle((140, 45, 210, 145), fill=(16, 185, 129))
    draw.text((230, 80), "Target Met", fill=(15, 23, 42))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    p2.insert_image((100, 380, 460, 560), stream=buf.getvalue())
    p2.insert_textbox((100, 572, 460, 600), "Figure 2: Embedded raster chart with surrounding text.", fontsize=10.5)

    doc.save(str(pdf_path))
    doc.close()


def test_complex_pdf_preserves_layout_charts_tables_and_vietnamese(tmp_path: Path):
    src = tmp_path / "complex_input.pdf"
    out = tmp_path / "complex_output.pdf"
    _build_complex_pdf(src)

    metrics = translate_pdf_document(
        source_path=src,
        output_path=out,
        target_language="vi",
        source_language="en",
        ocr_images=True,
        translator_factory=lambda _s, _t: _DictTranslator(),
    )

    assert out.is_file()
    assert metrics.pages == 2
    assert metrics.translated_pages == 2
    assert metrics.missing_blocks == 0
    assert metrics.coverage == 100.0
    assert metrics.layout_score >= 85.0
    assert metrics.ocr_blocks >= 1

    with pymupdf.open(src) as orig_doc, pymupdf.open(out) as out_doc:
        assert len(out_doc) == 2
        for i in range(2):
            assert out_doc[i].rect == orig_doc[i].rect

        p1_text = out_doc[0].get_text()
        assert "Báo cáo Tài chính" in p1_text
        assert "Tóm tắt Điều hành" in p1_text
        assert "Hiệu quả Vận hành" in p1_text
        assert "18.5%" in p1_text
        assert "$1,250,000" in p1_text
        # Vector drawings (banner + table cells) preserved
        assert len(out_doc[0].get_drawings()) >= len(orig_doc[0].get_drawings())

        p2_text = out_doc[1].get_text()
        assert "Doanh thu (triệu $)" in p2_text
        assert "Hình 2: Biểu đồ ảnh nhúng" in p2_text
        # Embedded raster image preserved
        assert len(out_doc[1].get_images()) == 1
        # Verify rotated Y-axis label stayed vertical (dir ~ (0, -1))
        rotated_lines = [
            ln
            for blk in out_doc[1].get_text("dict")["blocks"]
            for ln in blk.get("lines", [])
            if "Doanh thu" in "".join(s["text"] for s in ln["spans"])
        ]
        assert rotated_lines
        assert rotated_lines[0]["dir"][1] < -0.9

        # Verify unified Noto Sans font embedding (no Nimbus/Charis/NotoSerif mismatch)
        font_names = {f[3] for f in out_doc[0].get_fonts()}
        assert any("NotoSans" in name or "Noto Sans" in name for name in font_names), font_names
        assert not any("Nimbus" in name for name in font_names), font_names

        # Verify left & right column headings share synchronized baseline and font size
        p1_lines = [
            ln
            for blk in out_doc[0].get_text("dict")["blocks"]
            for ln in blk.get("lines", [])
        ]
        left_h = next(ln for ln in p1_lines if "Tóm tắt" in "".join(s["text"] for s in ln["spans"]))
        right_h = next(ln for ln in p1_lines if "Hiệu quả" in "".join(s["text"] for s in ln["spans"]))
        assert abs(left_h["spans"][0]["origin"][1] - right_h["spans"][0]["origin"][1]) <= 1.0
        assert abs(left_h["spans"][0]["size"] - right_h["spans"][0]["size"]) <= 0.5
