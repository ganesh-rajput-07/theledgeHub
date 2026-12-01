"""Vendor memory: learn where each confirmed value sits on a vendor's invoice layout, and read the next invoice
from the same vendor (same GSTIN) the same way. No AI: positions and anchor labels from approved invoices.

A template is plain JSON:
    {"vendor_name": "...", "fields": {field: {"anchor": "invoice no", "where": "right"|"below"|"same",
                                              "x": 0.71, "y": 0.12, "page": "first"|"last"}}}
`anchor` is the (normalised) label text the value follows; `where` says how the value relates to it; x/y are the
value's position on the page (0-1), used when the anchor is not found or appears more than once.
"""

import re
from difflib import SequenceMatcher

from app.extraction.india.layout import Cell, Layout, Row
from app.extraction.values import find_dates, gstin_is_valid, normalize, parse_amount, parse_date, repair_gstin

AMOUNTS = {"subtotal", "cgst", "sgst", "igst", "tax_total", "round_off", "total"}
LEARNED = ("vendor_name", "buyer_name", "invoice_number", "invoice_date", "place_of_supply", *sorted(AMOUNTS))
MAX_ANCHOR = 40


# ---------------------------------------------------------------- layout snapshots (stored with each extraction)


def snapshot(layout: Layout) -> dict:
    """A compact copy of the layout to keep with the extraction, so learning at approval needs no re-reading."""
    return {
        "heights": {str(k): v for k, v in layout.page_heights.items()},
        "rows": [[[c.text, round(float(c.x0), 1), round(float(c.y0), 1), round(float(c.x1), 1), round(float(c.y1), 1),
                   int(c.page)] for c in row.cells]
                 for row in layout.rows],
    }  # fmt: skip


def restore(data: dict) -> Layout:
    rows = [Row([Cell(t, x0, y0, x1, y1, page) for t, x0, y0, x1, y1, page in cells]) for cells in data.get("rows", [])]
    return Layout([r for r in rows if r.cells], {int(k): v for k, v in data.get("heights", {}).items()})


# ---------------------------------------------------------------- matching values to cells


def _matches(field: str, value, text: str) -> bool:
    if value in (None, ""):
        return False
    if field in AMOUNTS:
        from app.extraction.india.reader import amounts_in

        want = abs(float(value))
        return any(abs(abs(a) - want) <= 0.01 for a in amounts_in(text))
    if field == "invoice_date":
        return any(iso == value for iso, _s, _e in find_dates(text))
    if field == "invoice_number":  # a whole token: "677" must not match inside "1,36,677.00"
        return re.search(r"(?<![\w/.,-])" + re.escape(str(value)) + r"(?![\w/-]|[.,]\d)", text) is not None
    key = normalize(value)
    return len(key) >= 2 and key in normalize(text)


_CURRENCY = {"inr", "rs", "rupees", "rupee", "amt"}


def _anchor_text(text: str) -> str:
    words = [w for w in re.findall(r"[a-z]+", text.lower()) if w not in _CURRENCY]
    return " ".join(words)[:MAX_ANCHOR].strip()


def _page_width(layout: Layout, page: int) -> float:
    return max((c.x1 for r in layout.rows if r.page == page for c in r.cells), default=1.0) or 1.0


def _position(layout: Layout, row: Row, cell: Cell) -> dict:
    last = layout.page_count() - 1
    return {
        "x": round(float((cell.x0 + cell.x1) / 2 / _page_width(layout, cell.page)), 3),
        "y": round(float(layout.relative_y(row)), 3),
        "page": "last" if cell.page == last and last > 0 else "first",
    }


def _value_before(cell_text: str, field: str, value) -> str:
    """Text in the same cell before the value: 'Invoice No: SG/12' -> 'Invoice No'."""
    if field in AMOUNTS or field == "invoice_date":
        match = re.search(r"\d", cell_text)
        return cell_text[: match.start()] if match else ""
    index = normalize(cell_text).find(normalize(value))
    if index <= 0:
        return ""
    # map the normalised offset back to the original text: count kept characters
    kept = 0
    for i, ch in enumerate(cell_text):
        if re.match(r"[a-z0-9]", ch.casefold()):
            if kept == index:
                return cell_text[:i]
            kept += 1
    return ""


_UNITS = {
    "pcs",
    "pc",
    "nos",
    "no",
    "kg",
    "kgs",
    "mtr",
    "mtrs",
    "ltr",
    "units",
    "unit",
    "set",
    "sets",
    "box",
    "bags",
    "qty",
    "sqft",
    "sq",
    "ft",
    "per",
}


def _anchor_score(field: str, anchor: str, raw: str) -> int:
    """How much an anchor looks like the label of this field: 3 = a known label of this field, 1 = a short
    'Label:' style text, 0 = something else (an address, a unit, a sentence)."""
    from app.extraction.india import labels

    words = anchor.split()
    if not words or all(w in _UNITS for w in words):
        return 0
    label_field = {"buyer_name": "buyer"}.get(field, field)
    if label_field in labels.VOCABULARY and labels.find(label_field, anchor) is not None:
        return 3
    if len(words) <= 4 and not re.search(r"\d", raw):  # a short label ("Amt to be paid", "Payment Ref:")
        return 1
    return 0


def _anchor_options(layout: Layout, r: int, c: int, field: str, value) -> list[tuple[dict, str]]:
    """The three places a label can be: before the value in its cell, to its left, or above it."""
    row, cell = layout.rows[r], layout.rows[r].cells[c]
    options = []
    before = _value_before(cell.text, field, value)
    if _anchor_text(before):
        options.append(({"anchor": _anchor_text(before), "where": "same"}, before))
    left = next((o for o in reversed(row.cells[:c]) if _anchor_text(o.text)), None)  # skips rate cells like "9%"
    if left is not None:
        options.append(({"anchor": _anchor_text(left.text), "where": "right"}, left.text))
    above = next(
        (o for rr in reversed(layout.rows[max(0, r - 3) : r]) for o in rr.cells
         if o.page == cell.page and o.overlaps_x(cell, 6) and _anchor_text(o.text)), None,
    )  # fmt: skip
    if above is not None:
        options.append(({"anchor": _anchor_text(above.text), "where": "below"}, above.text))
    return options


def _shape(value: str) -> str:
    """'2021-22-D-0152' -> '9999-99-A-9999': the pattern later invoice numbers of this vendor should follow."""
    return re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", str(value)))


def learn(layout: Layout, values: dict) -> dict:
    """A template from a layout and its confirmed values. A field is learned only from a trustworthy anchor:
    amounts never by position alone, never next to a unit; anything printed in several places only next to a
    real label, so memory can't lock on to the wrong copy and mislead every later invoice."""
    fields: dict = {}
    for field in LEARNED:
        value = values.get(field)
        if value in (None, "") or field == "vendor_name":
            continue
        hits = [(r, c) for r, row in enumerate(layout.rows) for c, cell in enumerate(row.cells)
                if _matches(field, value, cell.text)]  # fmt: skip
        scored = [
            (_anchor_score(field, entry["anchor"], raw), r, entry, c)
            for r, c in hits
            for entry, raw in _anchor_options(layout, r, c, field, value)
        ]
        # If any copy sits next to a real label for this field, only such a copy may be learned; otherwise a short
        # "Label:" anchor will do. Anything weaker (address lines, units, sentences, bare positions) is never learned.
        needed = 3 if any(score == 3 for score, *_ in scored) else 1
        usable = [item for item in scored if item[0] >= needed]
        best = None
        if usable:
            score, r, entry, c = max(usable, key=lambda item: (item[0], item[1]))
            best = ((score, r), {**entry, **_position(layout, layout.rows[r], layout.rows[r].cells[c])})
        if best:
            if field == "invoice_number":
                best[1]["shape"] = _shape(value)
            fields[field] = best[1]
    return {"vendor_name": values.get("vendor_name"), "fields": fields}


def merge(old: dict | None, new: dict) -> dict:
    """The latest approval wins per field; fields not seen this time are kept."""
    if not old:
        return {**new, "samples": 1}
    return {
        "vendor_name": new.get("vendor_name") or old.get("vendor_name"),
        "fields": {**old.get("fields", {}), **new.get("fields", {})},
        "samples": int(old.get("samples", 1)) + 1,
    }


# ---------------------------------------------------------------- reading with a template


def _similar(a: str, b: str) -> float:
    return 1.0 if a == b else SequenceMatcher(None, a, b).ratio()


def _parse(field: str, text: str):
    text = text.strip(" :-|")
    if not text:
        return None
    if field in AMOUNTS:
        from app.extraction.india.reader import amounts_in

        found = amounts_in(text)
        return found[-1] if found else None
    if field == "invoice_date":
        dates = find_dates(text)
        return dates[0][0] if dates else None
    if field == "invoice_number":
        from app.extraction.india.reader import _clean_invoice_number

        return _clean_invoice_number(text)
    if field == "buyer_name":
        from app.extraction.india.reader import _clean_name, _name_like

        return _clean_name(text) if _name_like(text) else None
    return text


def _after_anchor(text: str, anchor: str) -> str | None:
    """The cell text after its anchor words ('Payment Ref: E0400G0SDF' -> 'E0400G0SDF'), allowing OCR slips."""
    words = anchor.split()
    if not words:
        return None
    exact = re.match(r"\W*" + r"[^a-z]+".join(map(re.escape, words)) + r"\b", text, re.I)
    if exact:
        return re.sub(r"^[\s:;\-#.|=]+", "", text[exact.end() :])
    head = _anchor_text(text)[: len(anchor)]
    if _similar(head, anchor) >= 0.85:
        cut = re.search(r"[:#]\s*", text)
        return text[cut.end() :] if cut else re.sub(r"^\D*?(?=\d)", "", text)
    return None


def apply(template: dict, layout: Layout) -> dict:
    """{field: value} read with the template. A field is returned only when its anchor (or position) yields a
    value of the right type; everything else is left to the rule-based reader."""
    out: dict = {}
    if template.get("vendor_name"):
        out["vendor_name"] = template["vendor_name"]
    last_page = layout.page_count() - 1
    for field, spec in template.get("fields", {}).items():
        page = last_page if spec.get("page") == "last" else 0
        candidates = []
        for r, row in enumerate(layout.rows):
            if row.page != page and spec.get("where") != "position":
                continue
            for c, cell in enumerate(row.cells):
                distance = abs(layout.relative_y(row) - spec.get("y", 0)) + abs(
                    ((cell.x0 + cell.x1) / 2) / _page_width(layout, cell.page) - spec.get("x", 0)
                )
                if spec.get("where") == "position":
                    if row.page == page and distance < 0.06:
                        candidates.append((distance, cell.text))
                    continue
                text = _anchor_text(cell.text)
                anchor = spec["anchor"]
                if spec["where"] == "same":
                    rest = _after_anchor(cell.text, anchor)
                    if rest is not None:
                        candidates.append((distance, rest))
                elif _similar(text, anchor) >= 0.85:
                    if spec["where"] == "right" and c + 1 < len(row.cells):
                        after = row.cells[c + 1 :]
                        # amounts: the last value on the row (after any rate column); text: the next cell
                        ordered = list(reversed(after)) if field in AMOUNTS else after
                        candidates += [(distance + 0.001 * i, o.text) for i, o in enumerate(ordered)]
                    elif spec["where"] == "below":
                        below = next(
                            (
                                o
                                for rr in layout.rows[r + 1 : r + 4]
                                for o in rr.cells
                                if o.page == cell.page and o.overlaps_x(cell, 6)
                            ),
                            None,
                        )
                        if below is not None:
                            candidates.append((distance, below.text))
        for _distance, text in sorted(candidates, key=lambda item: item[0]):
            value = _parse(field, text)
            if value in (None, ""):
                continue
            if spec.get("shape") and SequenceMatcher(None, _shape(value), spec["shape"]).ratio() < 0.7:
                continue  # 'Net2source' is not shaped like this vendor's numbers ('9999-99-A-9999')
            out[field] = value
            break
    return out


def gstins_in(layout: Layout) -> set[str]:
    """Every GSTIN printed on the page, OCR slips repaired: the keys to look a vendor template up by."""
    found = set()
    for token in re.findall(r"(?<![A-Za-z0-9])[0-9A-Za-z]{15}(?![A-Za-z0-9])", layout.text):
        fixed = repair_gstin(token)
        if fixed and gstin_is_valid(fixed):
            found.add(fixed)
    return found


def coerce(field: str, value):
    """Template values in the same form as the reader's."""
    if field in AMOUNTS:
        return parse_amount(value)
    if field == "invoice_date":
        return parse_date(value) or value
    return value
