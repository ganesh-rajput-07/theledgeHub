"""Line items of an Indian invoice: description, HSN/SAC, quantity, rate, GST % and amount, read from the items
table by column position. When the items don't print their GST rate (Tally prints it only in the HSN summary),
the rate comes from the HSN-wise summary table.
"""

import re

from app.extraction.india import labels
from app.extraction.india.layout import Cell, Row
from app.extraction.values import parse_amount

_COLUMNS = {
    "gst_rate": re.compile(
        r"^\W*(?:gst|tax|igst|rate\s+of\s+tax|tax\s+rate|gst\s+rate)\s*(?:%|rate|\(%\))|"
        r"^\W*(?:gst|tax)\s*%|^\W*rate\s*of\s*(?:gst|tax)|^\W*%\s*(?:gst|tax)",
        re.I,
    ),
    "cgst_rate": re.compile(r"^\W*(?:cgst|c\.g\.s\.t\.?)\s*(?:%|rate)", re.I),
    "sgst_rate": re.compile(r"^\W*(?:sgst|utgst|s\.g\.s\.t\.?)\s*(?:%|rate)", re.I),
    "hsn": re.compile(r"^\W*(?:hsn|sac|hsn\s*/\s*sac|hsn\s*code|sac\s*code)\b", re.I),
    "qty": re.compile(r"^\W*(?:qty|quantity|nos|pcs|units?)\b", re.I),
    "rate": re.compile(r"^\W*(?:rate|price|unit\s*price|rate\s*per|mrp|unit\s*rate|rate\s*\(rs)", re.I),
    # Its own column, so a discount figure is never taken for the rate or the amount beside it.
    "discount": re.compile(r"^\W*(?:disc(?:ount)?\b|disc\.|less\s*:?\s*disc)", re.I),
    "amount": re.compile(
        r"^\W*(?:amount|amt|value|total|taxable\s*(?:value|amount)|net\s*amount|line\s*total)\b", re.I
    ),
    "description": re.compile(
        r"^\W*(?:description|particulars|item|items|product|goods|services|name\s+of|"
        r"description\s+of|details)\b",
        re.I,
    ),
}
_ORDER = ("gst_rate", "cgst_rate", "sgst_rate", "hsn", "qty", "discount", "rate", "amount", "description")
_STOP = re.compile(
    r"^\W*(?:sub\s*-?\s*total|total|grand|taxable|amount\s+chargeable|add\s*:|less\s*:|cgst|sgst|"
    r"igst|output|round|e\.?\s*&\s*o\.?e|declaration|in\s+words|rupees|inr\b|bank|terms|note)",
    re.I,
)
_HSN_IN_TEXT = re.compile(r"\((\d{4,8})\)|\bhsn\s*[:\-]?\s*(\d{4,8})\b", re.I)
_PERCENT = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*%")


def _kind(text: str) -> str | None:
    for kind in _ORDER:
        if _COLUMNS[kind].search(text):
            return kind
    return None


def _header(row: Row) -> dict[str, Cell] | None:
    columns: dict[str, Cell] = {}
    for cell in row.cells:
        kind = _kind(cell.text)
        if kind and kind not in columns:
            columns[kind] = cell
    if "description" in columns and "amount" in columns and len(columns) >= 3:
        return columns
    return None


def _column_of(cell: Cell, columns: dict[str, Cell]) -> str | None:
    """The header column this cell sits under: most horizontal overlap, else the nearest header (numbers are
    right-aligned under centred headers, so their right edges are compared)."""
    numeric = bool(re.fullmatch(r"[\d,.\s%/-]+", cell.text))
    best, best_score = None, float("-inf")
    for kind, header in columns.items():
        overlap = min(cell.x1, header.x1) - max(cell.x0, header.x0)
        if overlap > 0:
            score = overlap
        elif numeric:
            score = -abs(cell.x1 - header.x1)
        else:
            score = -abs((cell.x0 + cell.x1) / 2 - (header.x0 + header.x1) / 2)
        if score > best_score:
            best, best_score = kind, score
    return best


def _split_numbers(cell: Cell) -> list[Cell]:
    """'271 1,098.02' (two columns printed close together) -> two cells, positions shared out by length."""
    parts = cell.text.split()
    if len(parts) < 2 or not all(re.fullmatch(r"[\d,.%]+", p) for p in parts):
        return [cell]
    width = (cell.x1 - cell.x0) / max(1, len(cell.text))
    out, position = [], 0
    for part in parts:
        start = cell.text.index(part, position)
        position = start + len(part)
        out.append(Cell(part, cell.x0 + start * width, cell.y0, cell.x0 + position * width, cell.y1, cell.page))
    return out


def _number(text: str, precise: bool = False) -> float | None:
    """The number in a cell, units dropped. `precise` keeps every decimal (quantities like 0.125 kg, rates like
    41.1856); amounts are rounded to paise."""
    cleaned = re.sub(r"(?i)\b(?:nos?|pcs|kgs?|mtrs?|units?|ltrs?|sets?|bags?|boxes?)\b\.?", "", text)
    if not re.search(r"\d", cleaned):
        return None
    if precise and (match := re.search(r"\d[\d,]*(?:\.\d+)?", cleaned)):
        return float(match.group().replace(",", ""))
    return parse_amount(cleaned)


def read_items(rows: list[Row]) -> list[dict]:
    items: list[dict] = []
    r = 0
    while r < len(rows):
        columns = _header(rows[r])
        if columns is None:
            r += 1
            continue
        r += 1
        while r < len(rows):
            row = rows[r]
            first = row.cells[0].text
            if _STOP.match(first) or _header(row):
                break
            if any(
                labels.find(f, c.text) for c in row.cells[1:] for f in ("subtotal", "total", "tax_total")
            ) and not _number(row.cells[0].text):
                break
            if any(
                (hit := labels.find(f, first, anywhere=False)) and hit.weight >= 9
                for f in ("subtotal", "total", "tax_total", "cgst", "sgst", "igst", "round_off")
            ):
                break
            item: dict = {}
            for cell in [part for c in row.cells for part in _split_numbers(c)]:
                kind = _column_of(cell, columns)
                if kind is None:
                    continue
                if kind == "description":
                    item["description"] = (item.get("description", "") + " " + cell.text).strip()
                elif kind == "hsn":
                    if digits := re.search(r"\b(\d{4,8})\b", cell.text):
                        item["hsn"] = digits.group(1)
                elif kind in ("gst_rate", "cgst_rate", "sgst_rate"):
                    if match := _PERCENT.search(cell.text) or re.search(r"(\d{1,2}(?:\.\d{1,2})?)", cell.text):
                        item[kind] = float(match.group(1))
                elif kind == "discount":
                    if (value := _number(cell.text.replace("%", ""))) is not None:
                        percent = "%" in cell.text or "%" in columns["discount"].text
                        item["discount_pct" if percent else "discount"] = value
                elif (value := _number(cell.text, precise=kind in ("qty", "rate"))) is not None:
                    item[kind] = value
            if "description" in item and not item.get("hsn"):
                if found := _HSN_IN_TEXT.search(item["description"]):
                    item["hsn"] = found.group(1) or found.group(2)
                    item["description"] = _HSN_IN_TEXT.sub("", item["description"]).strip(" -")
            if item.get("amount") is not None and item.get("description"):
                if "gst_rate" not in item and "cgst_rate" in item:
                    item["gst_rate"] = item["cgst_rate"] + item.get("sgst_rate", item["cgst_rate"])
                item.pop("cgst_rate", None)
                item.pop("sgst_rate", None)
                items.append(item)
            elif items and item.get("description") and len(item) == 1:
                items[-1]["description"] += " " + item["description"]  # wrapped description line
            r += 1
        if items:
            break
    return [_tidy(i) for i in items]


def _tidy(item: dict) -> dict:
    description = re.sub(r"^\d{1,3}\s+", "", item.get("description", "")).strip()  # "1 Polyester..." -> "Polyester..."
    return {
        "description": description,
        "hsn": item.get("hsn"),
        "qty": item.get("qty"),
        "rate": item.get("rate"),
        "gst_rate": item.get("gst_rate"),
        "amount": abs(item["amount"]),
        **{key: item[key] for key in ("discount", "discount_pct") if item.get(key)},
    }


def hsn_rates(rows: list[Row]) -> dict[str, float]:
    """HSN -> GST % from the HSN-wise summary ('9405 | 1,58,194.00 | 6% | 9,491.64 | 6% | 9,491.64'): the
    percentages on the row add up to the GST rate (CGST 6% + SGST 6% = 12%; IGST 12% alone)."""
    rates: dict[str, float] = {}
    for row in rows:
        first = row.cells[0].text.strip()
        if not re.fullmatch(r"\d{4,8}", first):
            continue
        percents = [float(p) for c in row.cells[1:] for p in _PERCENT.findall(c.text)]
        if percents:
            rates[first] = round(sum(percents), 2)
    return rates


def with_rates(items: list[dict], rates: dict[str, float]) -> list[dict]:
    for item in items:
        if item.get("gst_rate") is None and item.get("hsn") in rates:
            item["gst_rate"] = rates[item["hsn"]]
    return items
