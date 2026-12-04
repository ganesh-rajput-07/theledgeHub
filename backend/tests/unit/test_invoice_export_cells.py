"""Export cells: text that isn't a finite number stays text, so JSON stays valid."""

import json

from app.extraction.export import Column, _cell, _csv_safe, to_json
from app.extraction.schema import INVOICE


def test_cells_keep_numbers_dates_and_text_apart():
    amount, day = Column("total", "Total", "amount"), Column("invoice_date", "Date", "date")
    assert _cell(amount, "1,180.50") == 1180.5 and _cell(amount, -45.0) == -45.0
    assert (
        _cell(amount, "nan") == "nan" and _cell(amount, "Infinity") == "Infinity" and _cell(amount, "1_000") == "1_000"
    )
    assert _cell(amount, float("nan")) is None and _cell(amount, None) is None and _cell(amount, "") is None
    assert _cell(day, "2026-10-07").isoformat() == "2026-10-07" and _cell(day, "07/10/2026") == "07/10/2026"
    assert _csv_safe("-cmd") == "'-cmd" and _csv_safe(-5.0) == "-5" and _csv_safe(100.0) == "100"


def test_json_export_is_always_valid_json():
    rows = [("a.pdf", {"total": "Infinity", "subtotal": float("nan")}, None)]
    [record] = json.loads(to_json(INVOICE, rows, [[]], None))  # strict parse: no NaN / Infinity tokens
    assert record["total"] == "Infinity" and record["subtotal"] is None
