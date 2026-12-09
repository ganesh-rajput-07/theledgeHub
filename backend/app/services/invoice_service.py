"""Keeps the typed `invoices` / `invoice_line_items` rows in step with each invoice extraction.

Called wherever an extraction's values or status change (extracted, corrected, approved, rejected, failed).
Text the reader could not turn into a number or date is stored as NULL here, never guessed."""

import re
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.extraction.values import parse_amount, parse_date
from app.models import Extraction
from app.models.invoice import Invoice, InvoiceLineItem

MONEY_FIELDS = ("subtotal", "cgst", "sgst", "igst", "tax_total", "round_off", "total")
TEXT_FIELDS = ("vendor_name", "buyer_name", "invoice_number", "place_of_supply")
CODE_FIELDS = {"vendor_gstin": 15, "buyer_gstin": 15, "irn": 64}


def decimal(value, places: int = 2) -> Decimal | None:
    """Exact decimal from what the reader or reviewer stored (a JSON number or text like '1,38,095.05')."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        if isinstance(value, int | float):
            # repr() of a float is the shortest text that reads back as it: 0.1 -> "0.1" (not 0.1000000000000000055)
            exact = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
        else:
            # Text is read digit by digit, never through a float: "12.345" kg keeps its third decimal.
            match = re.search(r"\d[\d,]*(?:\.\d+)?", str(value))
            if match is None:
                return None
            exact = Decimal(match.group().replace(",", ""))
            if (parse_amount(value) or 0) < 0:
                exact = -exact
        if not exact.is_finite():
            return None
        exact = exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None
    # A misread run of digits too big for NUMERIC(18, places) is not stored rather than failing the save.
    return exact if abs(exact) < Decimal(10) ** (18 - places) else None


def percent(value) -> Decimal | None:
    """A rate in per cent; anything outside 0-100 is a misread and is not stored (it would not fit NUMERIC(5,2))."""
    number = decimal(value)
    return number if number is not None and 0 <= number <= 100 else None


def _date(value) -> date | None:
    text = parse_date(value) if isinstance(value, str) and value else None
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def _text(value, limit: int | None = None) -> str | None:
    text = str(value).strip() if value is not None else ""
    if not text:
        return None
    return text if limit is None or len(text) <= limit else None


def sync(db: Session, extraction: Extraction, workspace_id: uuid.UUID, organization_id: uuid.UUID) -> Invoice | None:
    """Create or rewrite the typed row for an invoice extraction; another document type has none."""
    if extraction.id is None:
        db.flush()  # a new extraction gets its ID on flush
    invoice = db.scalar(select(Invoice).where(Invoice.extraction_id == extraction.id))
    if extraction.schema_key != "invoice":
        if invoice is not None:
            db.delete(invoice)
        return None
    if invoice is None:
        invoice = Invoice(
            extraction_id=extraction.id,
            document_id=extraction.document_id,
            workspace_id=workspace_id,
            organization_id=organization_id,
        )
        db.add(invoice)
    values = extraction.values or {}
    invoice.status = extraction.status
    invoice.approved_at = extraction.reviewed_at if extraction.status == "approved" else None
    for key in TEXT_FIELDS:
        setattr(invoice, key, _text(values.get(key)))
    for key, limit in CODE_FIELDS.items():
        text = _text(values.get(key), limit)
        setattr(invoice, key, text.upper() if text and key != "irn" else text)
    for key in MONEY_FIELDS:
        setattr(invoice, key, decimal(values.get(key)))
    invoice.invoice_date = _date(values.get("invoice_date"))
    # Old lines are deleted before the new ones are inserted (SQLAlchemy would insert first and clash on line_no).
    invoice.lines.clear()
    db.flush()
    invoice.lines = [
        InvoiceLineItem(
            line_no=number,
            description=_text(line.get("description")),
            hsn=_text(line.get("hsn"), 8),
            qty=decimal(line.get("qty"), 3),
            rate=decimal(line.get("rate"), 4),
            discount=decimal(line.get("discount")),
            discount_pct=percent(line.get("discount_pct")),
            gst_rate=percent(line.get("gst_rate")),
            amount=decimal(line.get("amount")),
        )
        for number, line in enumerate(extraction.line_items or [], start=1)
    ]
    return invoice
