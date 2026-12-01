import logging
import math
from functools import lru_cache

import pymupdf

from app.core.config import get_settings

MIN_LINE_CONFIDENCE = 0.5


@lru_cache
def _engine():
    # Imported lazily: loading the ONNX models takes a moment and most PDFs never need OCR.
    from rapidocr import RapidOCR

    engine = RapidOCR(
        params={
            # The 0/180-degree line classifier flips correct lines on clean scans and garbles them.
            "Global.use_cls": False,
            "Global.log_level": "warning",
            # Detection cost grows with pixel count; cap the long side. Recognition still reads
            # text crops from the full-resolution render, so accuracy is kept.
            "Det.limit_type": "max",
            "Det.limit_side_len": get_settings().ocr_max_side_len,
            "EngineConfig.onnxruntime.enable_cpu_mem_arena": True,
        }
    )
    logging.getLogger("RapidOCR").setLevel(logging.WARNING)
    return engine


def ocr_page_boxes(page: pymupdf.Page, dpi: int) -> list[tuple[str, tuple[float, float, float, float]]]:
    """OCR text lines with their bounding boxes in page points (x0, y0, x1, y1), low-confidence lines dropped."""
    image = page.get_pixmap(dpi=dpi, alpha=False).tobytes("png")
    result = _engine()(image)
    scale = 72.0 / dpi
    boxes = result.boxes if result.boxes is not None else ()
    lines = [
        (t, b)
        for t, sc, b in zip(result.txts or (), result.scores or (), boxes, strict=False)
        if sc >= MIN_LINE_CONFIDENCE
    ]
    # Skewed scans: straighten the boxes by the median angle of the wide text lines, so a value at the far right
    # of a line stays on the same row as its label at the far left.
    angles = sorted(
        math.atan2(b[1][1] - b[0][1], b[1][0] - b[0][0])
        for _t, b in lines
        if (b[1][0] - b[0][0]) > 3 * abs(b[3][1] - b[0][1])
    )
    angle = angles[len(angles) // 2] if angles and abs(angles[len(angles) // 2]) < 0.15 else 0.0
    cos, sin = math.cos(-angle), math.sin(-angle)
    out = []
    for text, box in lines:
        points = [(x * cos - y * sin, x * sin + y * cos) for x, y in box]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        # plain floats: numpy numbers can't be stored as JSON (layout snapshots)
        out.append(
            (text, (float(min(xs) * scale), float(min(ys) * scale), float(max(xs) * scale), float(max(ys) * scale)))
        )
    return out


def ocr_page(page: pymupdf.Page, dpi: int) -> str:
    """Render a page to an image and read its text, dropping low-confidence lines."""
    return "\n".join(text for text, _box in ocr_page_boxes(page, dpi))
