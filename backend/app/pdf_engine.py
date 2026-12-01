"""Layout-preserving PDF translation engine with unified Unicode fonts, baseline lock, and OCR."""

from __future__ import annotations

import html
import io
import math
import re
import statistics
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from PIL import Image

from .translator import (
    TextTranslator,
    detect_language,
    join_lines_for_translation,
    should_skip_translation,
)

_OCR_LOCK = threading.Lock()
_OCR_ENGINE = None

_FONT_LOCK = threading.Lock()
_FONT_ARCHIVE: pymupdf.Archive | None = None

_SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")

_UNIFIED_FONT_CSS = """
@font-face { font-family: 'DocSans'; src: url(NotoSans-Regular.ttf); font-weight: normal; font-style: normal; }
@font-face { font-family: 'DocSans'; src: url(NotoSans-Bold.ttf); font-weight: bold; font-style: normal; }
@font-face { font-family: 'DocSans'; src: url(NotoSans-Italic.ttf); font-weight: normal; font-style: italic; }
@font-face { font-family: 'DocSans'; src: url(NotoSans-BoldItalic.ttf); font-weight: bold; font-style: italic; }
@font-face { font-family: 'DocMono'; src: url(Cascadia-Regular.ttf); font-weight: normal; font-style: normal; }
@font-face { font-family: 'DocMono'; src: url(Cascadia-Bold.ttf); font-weight: bold; font-style: normal; }
@font-face { font-family: 'DocMono'; src: url(Cascadia-Italic.ttf); font-weight: normal; font-style: italic; }
@font-face { font-family: 'DocMono'; src: url(Cascadia-BoldItalic.ttf); font-weight: bold; font-style: italic; }
* { font-family: 'DocSans', sans-serif; }
"""


def _get_font_archive() -> pymupdf.Archive:
    """Build a reusable in-memory font archive so all Unicode/Vietnamese text renders in one font family."""
    global _FONT_ARCHIVE
    if _FONT_ARCHIVE is not None:
        return _FONT_ARCHIVE
    with _FONT_LOCK:
        if _FONT_ARCHIVE is None:
            import pymupdf_fonts  # noqa: F401

            archive = pymupdf.Archive()
            font_map = [
                ("notos", "NotoSans-Regular.ttf"),
                ("notosbo", "NotoSans-Bold.ttf"),
                ("notosit", "NotoSans-Italic.ttf"),
                ("notosbi", "NotoSans-BoldItalic.ttf"),
                ("cascadia", "Cascadia-Regular.ttf"),
                ("cascadiab", "Cascadia-Bold.ttf"),
                ("cascadiai", "Cascadia-Italic.ttf"),
                ("cascadiabi", "Cascadia-BoldItalic.ttf"),
            ]
            for key, filename in font_map:
                archive.add(pymupdf.Font(key).buffer, filename)
            _FONT_ARCHIVE = archive
    return _FONT_ARCHIVE


@dataclass
class LineInfo:
    bbox: pymupdf.Rect
    origin_x: float
    origin_y: float
    text: str
    rotate: int
    font_size: float
    color_hex: str
    is_bold: bool
    is_italic: bool
    font_family: str


@dataclass
class TextGroup:
    lines: list[LineInfo] = field(default_factory=list)
    bbox: pymupdf.Rect = field(default_factory=pymupdf.Rect)
    origin_x: float = 0.0
    origin_y: float = 0.0
    line_height_ratio: float = 1.15
    rotate: int = 0
    font_size: float = 10.0
    color_hex: str = "#000000"
    is_bold: bool = False
    is_italic: bool = False
    font_family: str = "DocSans"
    align: str = "left"

    @property
    def line_rects(self) -> list[pymupdf.Rect]:
        return [line.bbox for line in self.lines]

    def merged_text(self, source_code: str) -> str:
        return join_lines_for_translation([line.text for line in self.lines], source_code=source_code)


@dataclass
class TranslationMetrics:
    pages: int = 0
    translated_pages: int = 0
    total_blocks: int = 0
    translated_blocks: int = 0
    missing_blocks: int = 0
    ocr_blocks: int = 0
    coverage: float = 0.0
    layout_score: float = 100.0
    detected_source_language: str = "en"
    warnings: list[str] = field(default_factory=list)


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is not None:
        return _OCR_ENGINE
    with _OCR_LOCK:
        if _OCR_ENGINE is None:
            from rapidocr_onnxruntime import RapidOCR

            _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _int_to_hex(color_int: int | None) -> str:
    if color_int is None:
        return "#000000"
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return f"#{r:02x}{g:02x}{b:02x}"


def _dir_to_rotate(direction: tuple[float, float] | list[float] | None) -> int:
    if not direction or len(direction) < 2:
        return 0
    dx, dy = float(direction[0]), float(direction[1])
    if abs(dx) >= abs(dy):
        return 0 if dx >= 0 else 180
    return 90 if dy < 0 else 270


def _strip_subset_prefix(font_name: str) -> str:
    return _SUBSET_PREFIX_RE.sub("", font_name or "").strip()


def _classify_font_family(font_name: str) -> str:
    cleaned = _strip_subset_prefix(font_name).lower()
    if any(tok in cleaned for tok in ("courier", "consolas", "mono", "menlo", "cascadia", "fira code", "source code")):
        return "'DocMono', 'DocSans', sans-serif"
    return "'DocSans', sans-serif"


def _analyze_line(raw_line: dict) -> LineInfo | None:
    spans = raw_line.get("spans", [])
    text = "".join(span.get("text", "") for span in spans)
    if not text.strip():
        return None
    bbox = pymupdf.Rect(raw_line["bbox"])
    if bbox.is_empty or bbox.width <= 0 or bbox.height <= 0:
        return None

    size_weights: dict[float, int] = {}
    color_weights: dict[str, int] = {}
    family_weights: dict[str, int] = {}
    bold_chars = 0
    italic_chars = 0
    total_chars = 0
    first_origin: tuple[float, float] | None = None

    for span in spans:
        stext = span.get("text", "")
        weight = len(stext.strip())
        if weight == 0:
            continue
        if first_origin is None and span.get("origin"):
            first_origin = (float(span["origin"][0]), float(span["origin"][1]))
        total_chars += weight
        fsize = round(float(span.get("size", 10.0)), 1)
        size_weights[fsize] = size_weights.get(fsize, 0) + weight

        chex = _int_to_hex(span.get("color"))
        color_weights[chex] = color_weights.get(chex, 0) + weight

        fname = str(span.get("font", ""))
        ffam = _classify_font_family(fname)
        family_weights[ffam] = family_weights.get(ffam, 0) + weight

        flags = int(span.get("flags", 0))
        lower_fname = _strip_subset_prefix(fname).lower()
        if (flags & 16) or any(tok in lower_fname for tok in ("bold", "black", "semibold", "heavy", "demi", "hebo", "hebi", "tibo", "tibi")):
            bold_chars += weight
        if (flags & 2) or any(tok in lower_fname for tok in ("italic", "oblique", "slant", "heit", "hebi", "tiit", "tibi")):
            italic_chars += weight

    if total_chars == 0:
        return None

    dom_size = max(size_weights.items(), key=lambda kv: kv[1])[0]
    dom_color = max(color_weights.items(), key=lambda kv: kv[1])[0]
    dom_family = max(family_weights.items(), key=lambda kv: kv[1])[0]
    origin_x = first_origin[0] if first_origin else bbox.x0
    origin_y = first_origin[1] if first_origin else (bbox.y1 - max(1.0, dom_size * 0.2))
    return LineInfo(
        bbox=bbox,
        origin_x=origin_x,
        origin_y=origin_y,
        text=text,
        rotate=_dir_to_rotate(raw_line.get("dir")),
        font_size=max(4.0, min(120.0, dom_size)),
        color_hex=dom_color,
        is_bold=(bold_chars / total_chars) >= 0.5,
        is_italic=(italic_chars / total_chars) >= 0.5,
        font_family=dom_family,
    )


def _crosses_separator(prev_rect: pymupdf.Rect, curr_rect: pymupdf.Rect, drawing_rects: list[pymupdf.Rect]) -> bool:
    """Detect whether a table border or panel edge sits between two consecutive lines."""
    if curr_rect.y0 > prev_rect.y1:
        gap_top = prev_rect.y1 - 0.5
        gap_bot = curr_rect.y0 + 0.5
        x_left = min(prev_rect.x0, curr_rect.x0)
        x_right = max(prev_rect.x1, curr_rect.x1)
        for d in drawing_rects:
            if d.height <= 4.0 and d.width >= (x_right - x_left) * 0.4:
                if gap_top <= d.y0 <= gap_bot and d.x0 <= x_right and d.x1 >= x_left:
                    return True
            elif (
                d.height > 8.0
                and (d.y0 <= prev_rect.y1 <= d.y1) != (d.y0 <= curr_rect.y0 <= d.y1)
                and d.x0 <= x_right
                and d.x1 >= x_left
            ):
                return True
    return False


def _should_split_lines(
    prev: LineInfo,
    curr: LineInfo,
    drawing_rects: list[pymupdf.Rect],
    image_rects: list[pymupdf.Rect],
) -> bool:
    if prev.rotate != curr.rotate:
        return True
    if abs(prev.font_size - curr.font_size) / max(prev.font_size, curr.font_size, 1.0) > 0.22:
        return True
    if prev.color_hex != curr.color_hex:
        return True

    if prev.rotate == 0:
        line_h = max(prev.bbox.height, curr.bbox.height, prev.font_size)
        if abs(curr.bbox.y0 - prev.bbox.y0) <= line_h * 0.45 and (
            curr.bbox.x0 - prev.bbox.x1 > prev.font_size * 0.8 or curr.bbox.x1 < prev.bbox.x0
        ):
            return True
        if curr.bbox.y0 < prev.bbox.y0 - line_h * 0.5:
            return True
        v_gap = curr.bbox.y0 - prev.bbox.y1
        if v_gap > max(4.0, line_h * 0.55):
            return True
        if prev.is_bold and not curr.is_bold and len(prev.text.strip()) < 65:
            return True
        if abs(curr.bbox.x0 - prev.bbox.x0) > max(36.0, prev.font_size * 3.0) and curr.bbox.x0 > prev.bbox.x0:
            return True
    elif abs(curr.bbox.x0 - prev.bbox.x0) > prev.font_size * 1.5 and abs(curr.bbox.y0 - prev.bbox.y0) > prev.font_size * 1.5:
        return True

    union_gap = pymupdf.Rect(
        min(prev.bbox.x0, curr.bbox.x0),
        min(prev.bbox.y1, curr.bbox.y1),
        max(prev.bbox.x1, curr.bbox.x1),
        max(prev.bbox.y0, curr.bbox.y0),
    )
    for img_r in image_rects:
        if union_gap.intersects(img_r):
            return True

    return _crosses_separator(prev.bbox, curr.bbox, drawing_rects)


def _finalize_group(lines: list[LineInfo], page_rect: pymupdf.Rect, container_rects: list[pymupdf.Rect]) -> TextGroup:
    bbox = pymupdf.Rect(lines[0].bbox)
    for ln in lines[1:]:
        bbox |= ln.bbox

    total_w = 0
    size_w: dict[float, int] = {}
    color_w: dict[str, int] = {}
    fam_w: dict[str, int] = {}
    bold_w = 0
    italic_w = 0
    for ln in lines:
        w = max(1, len(ln.text.strip()))
        total_w += w
        size_w[ln.font_size] = size_w.get(ln.font_size, 0) + w
        color_w[ln.color_hex] = color_w.get(ln.color_hex, 0) + w
        fam_w[ln.font_family] = fam_w.get(ln.font_family, 0) + w
        if ln.is_bold:
            bold_w += w
        if ln.is_italic:
            italic_w += w

    dom_size = max(size_w.items(), key=lambda kv: kv[1])[0]
    if len(lines) >= 2 and lines[0].rotate == 0:
        avg_dy = (lines[-1].origin_y - lines[0].origin_y) / max(1, len(lines) - 1)
        lh_ratio = max(1.08, min(1.55, avg_dy / max(1.0, dom_size)))
    else:
        lh_ratio = 1.15

    align = "left"
    enclosing = None
    for box in container_rects:
        if (
            box.contains(bbox)
            and box.width < page_rect.width * 0.92
            and (enclosing is None or box.get_area() < enclosing.get_area())
        ):
            enclosing = box
    ref_box = enclosing if enclosing is not None else page_rect
    left_margin = abs(bbox.x0 - ref_box.x0)
    right_margin = abs(ref_box.x1 - bbox.x1)
    if len(lines) == 1:
        if (
            ref_box is enclosing
            and abs(left_margin - right_margin) <= max(10.0, ref_box.width * 0.08)
            or ref_box is page_rect
            and abs((bbox.x0 + bbox.x1) / 2 - page_rect.width / 2) <= 18.0
            and left_margin > 60
        ):
            align = "center"
        elif enclosing is not None and right_margin < left_margin * 0.4 and right_margin < 18.0:
            align = "right"
    else:
        right_edges = [ln.bbox.x1 for ln in lines[:-1]]
        left_edges = [ln.bbox.x0 for ln in lines]
        if len(right_edges) >= 2 and max(right_edges) - min(right_edges) <= 6.0 and max(left_edges) - min(left_edges) <= 6.0:
            align = "justify"

    return TextGroup(
        lines=lines,
        bbox=bbox,
        origin_x=lines[0].origin_x,
        origin_y=lines[0].origin_y,
        line_height_ratio=lh_ratio,
        rotate=lines[0].rotate,
        font_size=dom_size,
        color_hex=max(color_w.items(), key=lambda kv: kv[1])[0],
        is_bold=(bold_w / total_w) >= 0.5,
        is_italic=(italic_w / total_w) >= 0.5,
        font_family=max(fam_w.items(), key=lambda kv: kv[1])[0],
        align=align,
    )


def _collect_page_geometry(
    page: pymupdf.Page,
) -> tuple[list[pymupdf.Rect], list[pymupdf.Rect], list[pymupdf.Rect], list[pymupdf.Rect], list[pymupdf.Rect]]:
    image_rects: list[pymupdf.Rect] = []
    for info in page.get_image_info(xrefs=True):
        r = pymupdf.Rect(info["bbox"])
        if not r.is_empty and r.width > 1 and r.height > 1:
            image_rects.append(r)

    drawing_rects: list[pymupdf.Rect] = []
    container_rects: list[pymupdf.Rect] = []
    v_dividers: list[pymupdf.Rect] = []
    h_dividers: list[pymupdf.Rect] = []
    page_area = page.rect.get_area()

    for d in page.get_drawings():
        r = pymupdf.Rect(d["rect"])
        if r.is_empty:
            continue
        if r.get_area() > page_area * 0.90:
            continue
        drawing_rects.append(r)
        if r.width >= 20 and r.height >= 12:
            container_rects.append(r)
        if r.width <= 3.5 and r.height >= 12:
            v_dividers.append(r)
        if r.height <= 3.5 and r.width >= 15:
            h_dividers.append(r)

    return image_rects, drawing_rects, container_rects, v_dividers, h_dividers


def _extract_text_groups(
    page: pymupdf.Page,
    image_rects: list[pymupdf.Rect],
    drawing_rects: list[pymupdf.Rect],
    container_rects: list[pymupdf.Rect],
) -> list[TextGroup]:
    text_dict = page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT, sort=True)
    groups: list[TextGroup] = []

    for block in text_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        raw_lines = block.get("lines", [])
        analyzed = [ln for raw in raw_lines if (ln := _analyze_line(raw)) is not None]
        if not analyzed:
            continue

        current_batch: list[LineInfo] = [analyzed[0]]
        for nxt in analyzed[1:]:
            if _should_split_lines(current_batch[-1], nxt, drawing_rects, image_rects):
                groups.append(_finalize_group(current_batch, page.rect, container_rects))
                current_batch = [nxt]
            else:
                current_batch.append(nxt)
        if current_batch:
            groups.append(_finalize_group(current_batch, page.rect, container_rects))

    return groups


def _compute_render_rect(
    group: TextGroup,
    all_groups: list[TextGroup],
    page_rect: pymupdf.Rect,
    image_rects: list[pymupdf.Rect],
    container_rects: list[pymupdf.Rect],
    v_dividers: list[pymupdf.Rect],
    h_dividers: list[pymupdf.Rect],
    effective_font_size: float | None = None,
) -> pymupdf.Rect:
    rect = pymupdf.Rect(group.bbox)
    fsize = effective_font_size if effective_font_size is not None else group.font_size
    other_rects = [g.bbox for g in all_groups if g is not group]

    bound = pymupdf.Rect(page_rect.x0 + 6, page_rect.y0 + 6, page_rect.x1 - 6, page_rect.y1 - 6)
    for c in container_rects:
        if c.contains(group.bbox) and c.width < page_rect.width * 0.92:
            inset = pymupdf.Rect(c.x0 + 2, c.y0 + 1, c.x1 - 2, c.y1 - 1)
            if inset.contains(group.bbox) and inset.get_area() < bound.get_area():
                bound = inset

    if group.rotate in (90, 270):
        pad_x = max(1.5, fsize * 0.16)
        rect.x0 = max(bound.x0, rect.x0 - pad_x)
        rect.x1 = min(bound.x1, rect.x1 + pad_x)
        top_limit = bound.y0
        bot_limit = bound.y1
        for obs in other_rects + image_rects + h_dividers:
            if obs.x1 > rect.x0 and obs.x0 < rect.x1:
                if obs.y1 <= group.bbox.y0:
                    top_limit = max(top_limit, obs.y1 + 2.0)
                if obs.y0 >= group.bbox.y1:
                    bot_limit = min(bot_limit, obs.y0 - 2.0)
        extra_v = max(16.0, group.bbox.height * 0.35)
        rect.y0 = max(top_limit, rect.y0 - extra_v / 2)
        rect.y1 = min(bot_limit, rect.y1 + extra_v / 2)
        return rect

    # Align top of HTML box so the first line's baseline matches original origin_y cleanly
    baseline_offset = (0.88 + (group.line_height_ratio - 1.0) * 0.53) * fsize
    target_y0 = group.origin_y - baseline_offset
    rect.y0 = max(bound.y0, min(rect.y0, target_y0))

    # Compensate MuPDF Story's ~1pt internal horizontal inset so left edge stays flush
    if group.align == "left":
        rect.x0 = max(bound.x0, group.bbox.x0 - 1.0)

    if len(group.lines) == 1:
        right_limit = bound.x1
        left_limit = bound.x0
        for obs in other_rects + image_rects + v_dividers:
            if obs.y1 > group.bbox.y0 and obs.y0 < group.bbox.y1:
                if obs.x0 >= group.bbox.x1 - 1.0:
                    right_limit = min(right_limit, obs.x0 - 3.0)
                if obs.x1 <= group.bbox.x0 + 1.0:
                    left_limit = max(left_limit, obs.x1 + 3.0)

        max_grow = max(36.0, group.bbox.width * 0.55)
        if group.align == "center":
            grow_each = max_grow * 0.5
            rect.x0 = max(left_limit, rect.x0 - grow_each)
            rect.x1 = min(right_limit, rect.x1 + grow_each)
        elif group.align == "right":
            rect.x0 = max(left_limit, rect.x0 - max_grow)
            rect.x1 = min(right_limit, group.bbox.x1 + 1.0)
        else:
            rect.x1 = min(right_limit, rect.x1 + max_grow)

        # Ensure enough vertical height for descenders + single-line wrap margin
        bot_limit = bound.y1
        for obs in other_rects + image_rects + h_dividers:
            if obs.x1 > rect.x0 and obs.x0 < rect.x1 and obs.y0 >= group.bbox.y1 - 1.0:
                bot_limit = min(bot_limit, obs.y0 - 2.0)
        min_single_h = fsize * group.line_height_ratio * 1.15 + 3.0
        rect.y1 = min(bot_limit, max(rect.y1 + 2.0, rect.y0 + min_single_h))
    else:
        bot_limit = bound.y1
        for obs in other_rects + image_rects + h_dividers:
            if obs.x1 > group.bbox.x0 and obs.x0 < group.bbox.x1 and obs.y0 >= group.bbox.y1 - 1.0:
                bot_limit = min(bot_limit, obs.y0 - 3.0)
        available_gap = max(0.0, bot_limit - rect.y1)
        rect.y1 = min(bot_limit, rect.y1 + min(available_gap * 0.75, max(8.0, fsize * 1.6)))

    return rect


def _render_html_box(
    page: pymupdf.Page,
    rect: pymupdf.Rect,
    text: str,
    font_size: float,
    color_hex: str,
    is_bold: bool,
    is_italic: bool,
    font_family: str,
    align: str,
    rotate: int,
    line_height_ratio: float = 1.15,
    scale_low: float = 0.0,
) -> tuple[float, float]:
    weight = "bold" if is_bold else "normal"
    fstyle = "italic" if is_italic else "normal"
    escaped = html.escape(text).replace("\n", "<br/>")
    snippet = (
        f'<div style="font-family: {font_family}; font-size: {font_size:.2f}pt; '
        f"line-height: {line_height_ratio:.2f}; color: {color_hex}; font-weight: {weight}; "
        f'font-style: {fstyle}; text-align: {align}; margin: 0; padding: 0;">'
        f"{escaped}</div>"
    )
    spare, scale = page.insert_htmlbox(
        rect,
        snippet,
        css=_UNIFIED_FONT_CSS,
        archive=_get_font_archive(),
        scale_low=scale_low,
        rotate=rotate,
        overlay=True,
    )
    return float(spare), float(scale)


def _harmonize_sibling_scales(
    items: list[tuple[TextGroup, str, pymupdf.Rect, float]],
) -> list[float]:
    """Harmonize font scaling across sibling cells in the same row and matching roles on the page."""
    scales = [item[3] for item in items]
    n = len(items)
    if n <= 1:
        return scales

    # Pass 1: Synchronize scales across elements sharing the same horizontal row (e.g., table row / 2 columns)
    for i in range(n):
        gi, _, _, _ = items[i]
        if gi.rotate != 0:
            continue
        row_indices = [i]
        for j in range(n):
            if i == j:
                continue
            gj = items[j][0]
            if (
                gj.rotate == 0
                and abs(gi.origin_y - gj.origin_y) <= max(4.0, gi.font_size * 0.45)
                and abs(gi.font_size - gj.font_size) <= 1.2
            ):
                row_indices.append(j)
        if len(row_indices) > 1:
            row_min = min(scales[idx] for idx in row_indices)
            for idx in row_indices:
                scales[idx] = min(scales[idx], row_min)

    # Pass 2: Harmonize matching typographic roles across the page when scales are close
    role_groups: dict[tuple[float, bool, int], list[int]] = {}
    for idx, (g, _, _, _) in enumerate(items):
        key = (round(g.font_size, 1), g.is_bold, g.rotate)
        role_groups.setdefault(key, []).append(idx)

    for indices in role_groups.values():
        if len(indices) < 2:
            continue
        role_max = max(scales[idx] for idx in indices)
        near = [scales[idx] for idx in indices if scales[idx] >= role_max * 0.80]
        if near:
            target = min(near)
            for idx in indices:
                scales[idx] = min(scales[idx], target)

    return scales


def _sample_patch_colors(pil_img: Image.Image, box_px: tuple[int, int, int, int]) -> tuple[tuple[float, float, float], str]:
    """Sample local background color around an OCR box and pick a high-contrast text color."""
    w, h = pil_img.size
    x0, y0, x1, y1 = box_px
    pad = 3
    sx0, sy0 = max(0, x0 - pad), max(0, y0 - pad)
    sx1, sy1 = min(w - 1, x1 + pad), min(h - 1, y1 + pad)

    border_pixels: list[tuple[int, int, int]] = []
    for x in range(sx0, sx1 + 1, max(1, (sx1 - sx0) // 12)):
        border_pixels.append(pil_img.getpixel((x, sy0))[:3])
        border_pixels.append(pil_img.getpixel((x, sy1))[:3])
    for y in range(sy0, sy1 + 1, max(1, (sy1 - sy0) // 6)):
        border_pixels.append(pil_img.getpixel((sx0, y))[:3])
        border_pixels.append(pil_img.getpixel((sx1, y))[:3])

    if not border_pixels:
        return (1.0, 1.0, 1.0), "#000000"

    bg_r = int(statistics.median(p[0] for p in border_pixels))
    bg_g = int(statistics.median(p[1] for p in border_pixels))
    bg_b = int(statistics.median(p[2] for p in border_pixels))

    best_dist = -1
    fg_rgb = (0, 0, 0)
    step_x = max(1, (x1 - x0) // 16)
    step_y = max(1, (y1 - y0) // 8)
    for x in range(max(0, x0), min(w, x1), step_x):
        for y in range(max(0, y0), min(h, y1), step_y):
            pr, pg, pb = pil_img.getpixel((x, y))[:3]
            dist = abs(pr - bg_r) + abs(pg - bg_g) + abs(pb - bg_b)
            if dist > best_dist:
                best_dist = dist
                fg_rgb = (pr, pg, pb)

    if best_dist < 45:
        luminance = 0.299 * bg_r + 0.587 * bg_g + 0.114 * bg_b
        fg_rgb = (15, 23, 42) if luminance > 135 else (255, 255, 255)

    bg_norm = (bg_r / 255.0, bg_g / 255.0, bg_b / 255.0)
    fg_hex = f"#{fg_rgb[0]:02x}{fg_rgb[1]:02x}{fg_rgb[2]:02x}"
    return bg_norm, fg_hex


def _process_image_ocr(
    document: pymupdf.Document,
    page: pymupdf.Page,
    native_rects: list[pymupdf.Rect],
    translator: TextTranslator,
) -> tuple[int, int, list[float]]:
    """Run local OCR on embedded raster images/charts and overlay crisp Unicode translations."""
    infos = page.get_image_info(xrefs=True)
    if not infos:
        return 0, 0, []

    ocr_engine = _get_ocr_engine()
    total_ocr = 0
    ok_ocr = 0
    scales: list[float] = []
    seen_boxes: list[pymupdf.Rect] = []

    for info in infos:
        xref = int(info.get("xref", 0))
        if xref <= 0:
            continue
        img_rect = pymupdf.Rect(info["bbox"])
        if img_rect.is_empty or img_rect.width < 36 or img_rect.height < 20:
            continue

        extracted = document.extract_image(xref)
        img_bytes = extracted.get("image")
        if not img_bytes:
            continue

        with Image.open(io.BytesIO(img_bytes)) as raw_im:
            pil_img = raw_im.convert("RGB")
            img_w, img_h = pil_img.size
            if img_w < 48 or img_h < 24:
                continue

            results, _ = ocr_engine(img_bytes)
            if not results:
                continue

            sx = img_rect.width / img_w
            sy = img_rect.height / img_h

            for poly, detected_text, conf in results:
                if float(conf) < 0.62:
                    continue
                text_clean = (detected_text or "").strip()
                if len(text_clean) < 2 or should_skip_translation(text_clean):
                    continue

                xs = [pt[0] for pt in poly]
                ys = [pt[1] for pt in poly]
                px0, py0, px1, py1 = int(min(xs)), int(min(ys)), math.ceil(max(xs)), math.ceil(max(ys))
                if px1 <= px0 or py1 <= py0:
                    continue

                pdf_rect = pymupdf.Rect(
                    img_rect.x0 + px0 * sx,
                    img_rect.y0 + py0 * sy,
                    img_rect.x0 + px1 * sx,
                    img_rect.y0 + py1 * sy,
                )

                if any((pdf_rect & nr).get_area() > 0.25 * pdf_rect.get_area() for nr in native_rects if nr.intersects(pdf_rect)):
                    continue
                if any((pdf_rect & sb).get_area() > 0.35 * pdf_rect.get_area() for sb in seen_boxes if sb.intersects(pdf_rect)):
                    continue

                seen_boxes.append(pdf_rect)
                total_ocr += 1

                translated = translator.translate(text_clean)
                is_vertical = pdf_rect.height > pdf_rect.width * 1.6 and len(text_clean) <= 40
                rotate = 90 if is_vertical else 0
                est_size = max(6.0, min(36.0, (pdf_rect.width if is_vertical else pdf_rect.height) * 0.72))

                bg_norm, fg_hex = _sample_patch_colors(pil_img, (px0, py0, px1, py1))
                patch_rect = pymupdf.Rect(
                    max(img_rect.x0, pdf_rect.x0 - 1.0),
                    max(img_rect.y0, pdf_rect.y0 - 1.0),
                    min(img_rect.x1, pdf_rect.x1 + 1.0),
                    min(img_rect.y1, pdf_rect.y1 + 1.0),
                )
                page.draw_rect(patch_rect, color=bg_norm, fill=bg_norm, overlay=True)

                render_rect = pymupdf.Rect(patch_rect)
                if not is_vertical:
                    render_rect.x1 = min(img_rect.x1 - 2.0, render_rect.x1 + max(16.0, render_rect.width * 0.35))
                    render_rect.y0 = max(img_rect.y0, render_rect.y0 - 1.5)
                    render_rect.y1 = min(img_rect.y1, render_rect.y1 + 2.0)

                spare, scale = _render_html_box(
                    page=page,
                    rect=render_rect,
                    text=translated,
                    font_size=est_size,
                    color_hex=fg_hex,
                    is_bold=False,
                    is_italic=False,
                    font_family="'DocSans', sans-serif",
                    align="left",
                    rotate=rotate,
                )
                scales.append(scale)
                if spare >= -0.5:
                    ok_ocr += 1

    return total_ocr, ok_ocr, scales


def _detect_document_language(document: pymupdf.Document, fallback: str = "en") -> str:
    samples: list[str] = []
    for i in range(min(5, len(document))):
        txt = document[i].get_text("text").strip()
        if txt:
            samples.append(txt[:1500])
    return detect_language("\n".join(samples), fallback=fallback)


def translate_pdf_document(
    source_path: str | Path,
    output_path: str | Path,
    target_language: str,
    source_language: str = "auto",
    ocr_images: bool = True,
    translator_factory: Callable[[str, str], TextTranslator] | None = None,
    progress_callback: Callable[[int, TranslationMetrics], None] | None = None,
) -> TranslationMetrics:
    """Translate a PDF while preserving layout, unified typography, baselines, charts, and images."""
    from .translator import (
        CachedTranslator,
        get_local_translation,
        resolve_language_code,
    )

    src_path = Path(source_path)
    out_path = Path(output_path)
    metrics = TranslationMetrics()

    with pymupdf.open(src_path) as document:
        page_count = len(document)
        metrics.pages = page_count

        if source_language.strip().lower() == "auto":
            resolved_source = _detect_document_language(document, fallback="en")
        else:
            resolved_source = resolve_language_code(source_language)
        resolved_target = resolve_language_code(target_language)
        metrics.detected_source_language = resolved_source

        factory = translator_factory or get_local_translation
        raw_translator = factory(resolved_source, resolved_target)
        translator = CachedTranslator(raw_translator)

        fit_scales: list[float] = []
        orig_media_assets = 0
        kept_media_assets = 0

        for page_index, page in enumerate(document):
            image_rects, drawing_rects, container_rects, v_dividers, h_dividers = _collect_page_geometry(page)
            orig_page_assets = len(image_rects) + len(drawing_rects)
            orig_media_assets += orig_page_assets

            groups = _extract_text_groups(page, image_rects, drawing_rects, container_rects)
            translatable_groups: list[tuple[TextGroup, str]] = []
            for group in groups:
                merged = group.merged_text(resolved_source)
                if not merged or should_skip_translation(merged):
                    continue
                translated = translator.translate(merged)
                translatable_groups.append((group, translated))

            metrics.total_blocks += len(translatable_groups)

            # Pass 1: Pre-measure fit scales on an offscreen scratch page to harmonize sibling sizes
            measured: list[tuple[TextGroup, str, pymupdf.Rect, float]] = []
            if translatable_groups:
                with pymupdf.open() as scratch_doc:
                    scratch_page = scratch_doc.new_page(width=page.rect.width, height=page.rect.height)
                    for group, translated in translatable_groups:
                        r_rect = _compute_render_rect(
                            group, groups, page.rect, image_rects, container_rects, v_dividers, h_dividers
                        )
                        _, est_scale = _render_html_box(
                            page=scratch_page,
                            rect=r_rect,
                            text=translated,
                            font_size=group.font_size,
                            color_hex=group.color_hex,
                            is_bold=group.is_bold,
                            is_italic=group.is_italic,
                            font_family=group.font_family,
                            align=group.align,
                            rotate=group.rotate,
                            line_height_ratio=group.line_height_ratio,
                        )
                        measured.append((group, translated, r_rect, est_scale))

            harmonized_scales = _harmonize_sibling_scales(measured)

            # Transparent per-line redaction preserves underlying images, vector charts, and backgrounds
            for group, _ in translatable_groups:
                for line_rect in group.line_rects:
                    page.add_redact_annot(line_rect, fill=None, cross_out=False)

            page_translated_any = False
            if measured:
                page.apply_redactions(images=0, graphics=0, text=0)
                for (group, translated, _, _), h_scale in zip(measured, harmonized_scales, strict=True):
                    eff_size = max(4.0, group.font_size * min(1.0, h_scale))
                    render_rect = _compute_render_rect(
                        group,
                        groups,
                        page.rect,
                        image_rects,
                        container_rects,
                        v_dividers,
                        h_dividers,
                        effective_font_size=eff_size,
                    )
                    spare, final_scale = _render_html_box(
                        page=page,
                        rect=render_rect,
                        text=translated,
                        font_size=eff_size,
                        color_hex=group.color_hex,
                        is_bold=group.is_bold,
                        is_italic=group.is_italic,
                        font_family=group.font_family,
                        align=group.align,
                        rotate=group.rotate,
                        line_height_ratio=group.line_height_ratio,
                    )
                    combined_scale = min(1.0, h_scale * final_scale)
                    fit_scales.append(combined_scale)
                    if spare >= -0.5:
                        metrics.translated_blocks += 1
                        page_translated_any = True
                    else:
                        metrics.missing_blocks += 1

            if ocr_images and image_rects:
                native_rects = [g.bbox for g in groups]
                try:
                    ocr_total, ocr_ok, ocr_scales = _process_image_ocr(
                        document=document,
                        page=page,
                        native_rects=native_rects,
                        translator=translator,
                    )
                    metrics.total_blocks += ocr_total
                    metrics.translated_blocks += ocr_ok
                    metrics.ocr_blocks += ocr_total
                    metrics.missing_blocks += max(0, ocr_total - ocr_ok)
                    fit_scales.extend(ocr_scales)
                    if ocr_ok > 0:
                        page_translated_any = True
                except (RuntimeError, ValueError, OSError) as ocr_exc:
                    metrics.warnings.append(f"Page {page_index + 1} OCR skipped: {ocr_exc}")

            if page_translated_any:
                metrics.translated_pages += 1

            after_imgs = len(page.get_image_info(xrefs=True))
            after_draws = len(
                [
                    d
                    for d in page.get_drawings()
                    if not pymupdf.Rect(d["rect"]).is_empty and pymupdf.Rect(d["rect"]).get_area() <= page.rect.get_area() * 0.90
                ]
            )
            kept_media_assets += min(orig_page_assets, after_imgs + after_draws)

            if progress_callback is not None:
                pct = min(95, int((page_index + 1) * 95 / max(1, page_count)))
                progress_callback(pct, metrics)

        metrics.coverage = round((metrics.translated_blocks / metrics.total_blocks * 100.0) if metrics.total_blocks else 100.0, 2)

        asset_ratio = (kept_media_assets / orig_media_assets) if orig_media_assets else 1.0
        fit_ratio = (sum(min(1.0, max(0.0, s)) for s in fit_scales) / len(fit_scales)) if fit_scales else 1.0
        coverage_ratio = (metrics.translated_blocks / metrics.total_blocks) if metrics.total_blocks else 1.0
        metrics.layout_score = round((0.40 * asset_ratio + 0.35 * fit_ratio + 0.25 * coverage_ratio) * 100.0, 2)

        shrunk_count = sum(1 for s in fit_scales if s < 0.7)
        if shrunk_count:
            metrics.warnings.append(
                f"{shrunk_count} text region(s) were scaled below 70% to fit tightly within their original boundaries."
            )

        out_path.parent.mkdir(parents=True, exist_ok=True)
        document.subset_fonts()
        document.save(str(out_path), garbage=3, deflate=True)

    return metrics
