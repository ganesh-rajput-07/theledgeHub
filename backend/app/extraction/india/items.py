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
    "cgst_rate": re.compile(r"^\W*(?:cgst|c\.g\.s\.t\.?|central\s*tax)\s*(?:%|rate)", re.I),
    "sgst_rate": re.compile(r"^\W*(?:sgst|utgst|s\.g\.s\.t\.?|state\s*tax)\s*(?:%|rate)", re.I),
    # Tax amounts per line ("CGST Amount", "GST Amt."): their own columns, never the line's amount.
    "tax_amount": re.compile(
        r"^\W*(?:c|s|i|ut)?gst\s*(?:amt|amount)|^\W*(?:central|state|integrated)?\s*tax\s*(?:amt|amount)", re.I
    ),
    # A bare "GST" / "Tax" / "CGST" column: a percentage under it is the line's rate, anything else a tax amount.
    "tax": re.compile(r"^\W*(?:(?:c|s|i|ut)?gst|tax|central\s*tax|state\s*tax|integrated\s*tax)\W*$", re.I),
    "hsn": re.compile(r"^\W*(?:hsn|sac|hsn\s*/\s*sac|hsn\s*code|sac\s*code)\b", re.I),
    "qty": re.compile(r"^\W*(?:qty|quantity|nos|pcs|units?)\b", re.I),
    "rate": re.compile(r"^\W*(?:rate|price|unit\s*price|rate\s*per|mrp|unit\s*rate|rate\s*\(rs)", re.I),
    # Its own column, so a discount figure is never taken for the rate or the amount beside it.
    "discount": re.compile(r"^\W*(?:disc(?:ount)?\b|disc\.|less\s*:?\s*disc)", re.I),
    "taxable": re.compile(r"^\W*taxable\b", re.I),
    "amount": re.compile(r"^\W*(?:amount|amt|value|net\s*amount)\b", re.I),
    "total": re.compile(r"^\W*(?:total|line\s*total)\b", re.I),
    "description": re.compile(
        r"^\W*(?:description|particulars|item|items|product|goods|services|name\s+of|"
        r"description\s+of|details)\b",
        re.I,
    ),
}
_ORDER = (
    "gst_rate",
    "cgst_rate",
    "sgst_rate",
    "tax_amount",
    "tax",
    "hsn",
    "qty",
    "discount",
    "rate",
    "taxable",
    "amount",
    "total",
    "description",
)
_AMOUNT_KINDS = ("taxable", "amount", "total")  # the line's amount: the taxable value when printed, else "Amount"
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


def _header(row: Row) -> list[tuple[str | None, Cell]] | None:
    """The row's header cells with their kinds (None: a column we don't read, such as Sr. No. or UOM; it is kept
    so its values are never taken for a neighbouring column). None when the row isn't an items header."""
    columns = [(_kind(cell.text), cell) for cell in row.cells]
    kinds = {kind for kind, _ in columns if kind}
    if "description" in kinds and kinds & set(_AMOUNT_KINDS) and len(kinds) >= 3:
        return columns
    return None


def _words(cell: Cell) -> list[Cell]:
    """A header cell's words with estimated positions ('RateAmount Rate Amount' over three columns)."""
    text = re.sub(r"(?<=[a-z.])(?=[A-Z])", " ", cell.text)
    width = (cell.x1 - cell.x0) / max(1, len(text))
    out, position = [], 0
    for word in text.split():
        start = text.index(word, position)
        position = start + len(word)
        out.append(Cell(word, cell.x0 + start * width, cell.y0, cell.x0 + position * width, cell.y1, cell.page))
    return out


def _joined_kind(parent: str, child: str) -> str | None:
    """Kind of a two-line heading: 'Taxable' over 'Value', or a word OCR split in two ('Amou' / 'nt')."""
    return _kind(f"{parent} {child}") or _kind(parent + child)


def _gap(word: Cell, heading: Cell) -> float:
    """Horizontal distance from a word's centre to a heading (0 when the centre is under it)."""
    centre = (word.x0 + word.x1) / 2
    if heading.x0 - 4 <= centre <= heading.x1 + 4:
        return 0.0
    return min(abs(centre - heading.x0), abs(centre - heading.x1))


def _with_second_line(columns: list[tuple[str | None, Cell]], row: Row) -> list[tuple[str | None, Cell]]:
    """Headings printed on two lines: each word of the second line belongs to the heading above it. One word
    completes that heading ('Product' / 'Description'); several split it into sub-columns ('CGST' over 'Rate' and
    'Amount', 'GST' over '%' and 'Amt.')."""
    children: dict[int, list[Cell]] = {}
    for word in [w for cell in row.cells for w in _words(cell)]:
        index = min(range(len(columns)), key=lambda i, w=word: _gap(w, columns[i][1]))
        if _gap(word, columns[index][1]) <= 30:
            children.setdefault(index, []).append(word)
    out: list[tuple[str | None, Cell]] = []
    for index, (kind, parent) in enumerate(columns):
        words = children.get(index, [])
        if len(words) <= 1:
            joined = _joined_kind(parent.text, words[0].text) if words else None
            text = f"{parent.text} {words[0].text}" if words else parent.text
            out.append((joined or kind, Cell(text, parent.x0, parent.y0, parent.x1, parent.y1, parent.page)))
            continue
        for word in words:
            text = f"{parent.text} {word.text}"
            cell = Cell(text, word.x0, parent.y0, word.x1, word.y1, word.page)
            out.append((_joined_kind(parent.text, word.text), cell))
    return out


def _column_of(cell: Cell, columns: list[tuple[str | None, Cell]]) -> str | None:
    """The header column this cell sits under: the one it overlaps most (a real overlap, not a touching edge).
    Otherwise numbers go to the nearest right edge (right-aligned under centred headers) and text to the
    description (left-aligned under a centred heading), else to the nearest heading."""
    best, best_share = None, 0.0
    for kind, heading in columns:
        overlap = min(cell.x1, heading.x1) - max(cell.x0, heading.x0)
        share = overlap / max(1.0, min(cell.x1 - cell.x0, heading.x1 - heading.x0))
        if share > best_share:
            best, best_share = kind, share
    if best_share >= 0.4:
        return best
    if re.fullmatch(r"[\d,.\s%/-]+", cell.text):
        return min(columns, key=lambda item: abs(cell.x1 - item[1].x1))[0]
    if any(k == "description" for k, _ in columns) and re.search(r"[A-Za-z]", cell.text):
        return "description"
    centre = (cell.x0 + cell.x1) / 2
    return min(columns, key=lambda item: abs(centre - (item[1].x0 + item[1].x1) / 2))[0]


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
    cleaned = re.sub(r"(?i)\b(?:nos?|pcs|kgs?|mtrs?|units?|ltrs?|sets?|bags?|box(?:es)?|pkts?)\b\.?", "", text)
    if not re.search(r"\d", cleaned):
        return None
    if precise and (match := re.search(r"\d[\d,]*(?:\.\d+)?", cleaned)):
        return float(match.group().replace(",", ""))
    return parse_amount(cleaned)


def _is_heading_line(row: Row) -> bool:
    """A header's second line: short words, no figures ('Rate | Amount', '% | Amt.')."""
    return all(not re.search(r"\d", c.text) and len(c.text) <= 30 for c in row.cells) and not _STOP.match(
        row.cells[0].text
    )


def read_items(rows: list[Row]) -> list[dict]:
    items: list[dict] = []
    r = 0
    while r < len(rows):
        columns = _header(rows[r])
        if columns is None:
            r += 1
            continue
        r += 1
        if r < len(rows) and rows[r].page == rows[r - 1].page and _is_heading_line(rows[r]):
            columns = _with_second_line(columns, rows[r])
            r += 1
        kinds = {kind for kind, _ in columns}
        amount_kind = next(kind for kind in _AMOUNT_KINDS if kind in kinds)
        discount_percent = any(kind == "discount" and "%" in cell.text for kind, cell in columns)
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
                if kind == "description":
                    item["description"] = (item.get("description", "") + " " + cell.text).strip()
                elif kind == "hsn":
                    if digits := re.search(r"\b(\d{4,8})\b", cell.text):
                        item["hsn"] = digits.group(1)
                elif kind in ("gst_rate", "cgst_rate", "sgst_rate") or (kind == "tax" and "%" in cell.text):
                    if match := _PERCENT.search(cell.text) or re.search(r"(\d{1,2}(?:\.\d{1,2})?)", cell.text):
                        item["gst_rate" if kind == "tax" else kind] = float(match.group(1))
                elif kind == "discount":
                    if (value := _number(cell.text.replace("%", ""))) is not None:
                        item["discount_pct" if discount_percent or "%" in cell.text else "discount"] = value
                elif kind in ("qty", "rate") or kind == amount_kind:
                    if (value := _number(cell.text, precise=kind in ("qty", "rate"))) is not None:
                        item["amount" if kind == amount_kind else kind] = value
            if "description" in item and not item.get("hsn"):
                if found := _HSN_IN_TEXT.search(item["description"]):
                    item["hsn"] = found.group(1) or found.group(2)
                    item["description"] = _HSN_IN_TEXT.sub("", item["description"]).strip(" -")
            if item.get("amount") is not None and item.get("description"):
                if "gst_rate" not in item and "cgst_rate" in item:
                    item["gst_rate"] = item["cgst_rate"] + item.get("sgst_rate", item["cgst_rate"])
                item.pop("cgst_rate", None)
                item.pop("sgst_rate", None)
                if item["amount"] or item.get("qty") or item.get("rate"):  # empty 'Freight 0' rows of a template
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
