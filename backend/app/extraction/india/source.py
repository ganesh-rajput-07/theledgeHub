"""Everything the reader looks at for one document: positioned text (layout) and the e-invoice QR, if any."""

import logging
from dataclasses import dataclass, field

import pymupdf

from app.core.config import get_settings
from app.extraction.india import einvoice, layout
from app.ingestion.ocr import ocr_page_boxes

log = logging.getLogger(__name__)
MAX_PAGES = 10  # invoices are short; a long PDF's first pages hold the header, the last ones the totals


@dataclass
class Source:
    layout: layout.Layout
    qr: dict | None = None
    hints: dict = field(default_factory=dict)  # e.g. {"client_gstin": ...}: the buyer, when the client is known

    @property
    def text(self) -> str:
        return self.layout.text

    @classmethod
    def from_text(cls, text: str, hints: dict | None = None) -> "Source":
        return cls(layout.from_text(text), None, hints or {})


def _pages_to_read(count: int) -> list[int]:
    if count <= MAX_PAGES:
        return list(range(count))
    return [*range(MAX_PAGES - 2), count - 2, count - 1]


def from_pdf(data: bytes, hints: dict | None = None) -> Source:
    settings = get_settings()
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        pages, heights = [], {}
        for index in _pages_to_read(doc.page_count):
            page = doc[index]
            heights[index] = page.rect.height
            cells = layout.from_pdf_page(page, index)
            text_chars = sum(len(c.text) for c in cells)
            if settings.ocr_enabled and text_chars < settings.ocr_min_text_chars and page.get_images():
                cells = layout.from_ocr(ocr_page_boxes(page, settings.ocr_dpi), index)
            pages.append(cells)
        try:
            qr = einvoice.read_pdf(doc)
        except Exception:
            log.warning("e-invoice QR could not be read", exc_info=True)
            qr = None
    return Source(layout.build(pages, heights), qr, hints or {})
