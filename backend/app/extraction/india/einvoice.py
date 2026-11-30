"""GST e-invoice QR codes: the signed QR printed on every e-invoice carries the exact supplier GSTIN, buyer GSTIN,
invoice number, date, total value and IRN. Reading it needs no OCR guesswork.

The QR holds a JWT signed by the Invoice Registration Portal; its payload's `data` is a JSON string. We read the
payload without verifying the NIC signature (that needs the portal's public key); values are still checked
(GSTIN check digit, date, amount) before use.
"""

import base64
import json
import logging
from datetime import datetime

import numpy as np
import pymupdf

from app.extraction.values import gstin_is_valid, parse_amount

log = logging.getLogger(__name__)
MAX_PAGES = 3


def _decode_images(images) -> list[str]:
    try:
        import zxingcpp
    except ImportError:  # optional dependency missing: fall back to OpenCV
        zxingcpp = None
    texts = []
    for image in images:
        if zxingcpp is not None:
            texts += [r.text for r in zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.QRCode) if r.text]
        else:
            import cv2

            text = cv2.QRCodeDetector().detectAndDecode(image)[0]
            if text:
                texts.append(text)
    return texts


def _page_images(doc: pymupdf.Document, page: pymupdf.Page, render: bool):
    """Embedded images first (sharpest), then (first page only) the rendered page in grey, for QR codes drawn
    as vector graphics or inside a scan."""
    for item in page.get_images(full=True)[:20]:
        try:
            pix = pymupdf.Pixmap(doc, item[0])
            if pix.n - pix.alpha != 1:
                pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
            if min(pix.width, pix.height) >= 60:
                yield np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[..., 0]
        except (RuntimeError, ValueError):
            continue
    for dpi in (200, 300) if render else ():
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
        yield np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)


def parse_payload(text: str) -> dict | None:
    """The e-invoice fields from a QR text, or None when it isn't a signed e-invoice QR."""
    parts = text.strip().split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        data = payload.get("data", payload)
        data = json.loads(data) if isinstance(data, str) else data
    except (ValueError, TypeError, AttributeError):
        return None
    if not isinstance(data, dict) or not any(k in data for k in ("SellerGstin", "DocNo", "Irn")):
        return None
    out: dict = {}
    seller, buyer = str(data.get("SellerGstin") or "").upper(), str(data.get("BuyerGstin") or "").upper()
    if gstin_is_valid(seller):
        out["vendor_gstin"] = seller
    if gstin_is_valid(buyer):
        out["buyer_gstin"] = buyer
    if data.get("DocNo"):
        out["invoice_number"] = str(data["DocNo"]).strip()
    if data.get("DocDt"):
        try:
            out["invoice_date"] = datetime.strptime(str(data["DocDt"]), "%d/%m/%Y").date().isoformat()
        except ValueError:
            pass
    if (total := parse_amount(data.get("TotInvVal"))) is not None:
        out["total"] = total
    if data.get("Irn"):
        out["irn"] = str(data["Irn"]).strip()
    out["document_type"] = str(data.get("DocTyp") or "")
    return out


def read_pdf(doc: pymupdf.Document) -> dict | None:
    """The first e-invoice QR found on the first pages, parsed; None when there is none."""
    for index in range(min(MAX_PAGES, doc.page_count)):
        page = doc[index]
        try:
            for image in _page_images(doc, page, render=index == 0):
                for text in _decode_images([image]):
                    if parsed := parse_payload(text):
                        return parsed
        except Exception:
            log.warning("QR reading failed on page %s", index + 1, exc_info=True)
    return None
