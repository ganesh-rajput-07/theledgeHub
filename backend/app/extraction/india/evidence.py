"""Evidence for extracted values: where on the page each value was found, so a reviewer can check it quickly and
anyone can later answer "why did Ledger Hub extract this value?"."""

from app.extraction.india.layout import Layout
from app.extraction.india.memory import _anchor_options, _anchor_score, _matches


def locate(layout: Layout, field: str, value) -> dict | None:
    """The printed occurrence of `value` most likely to be the one that was read: next to a label for this field if
    possible, else the lowest on the page (totals sit at the bottom). None when the value is not printed."""
    best, best_rank = None, None
    for r, row in enumerate(layout.rows):
        for c, cell in enumerate(row.cells):
            if not _matches(field, value, cell.text):
                continue
            options = _anchor_options(layout, r, c, field, value)
            scored = [(_anchor_score(field, e["anchor"], raw), {"same": 2, "right": 1}.get(e["where"], 0), raw)
                      for e, raw in options]  # fmt: skip
            score, closeness, label = max(scored, default=(0, 0, ""))
            rank = (score, closeness, r)  # a label in the same cell or just left beats one in the row above
            if best_rank is None or rank > best_rank:
                snippet = cell.text if not label or label in cell.text else f"{label.strip()} {cell.text}"
                best_rank = rank
                best = {
                    "page": int(cell.page) + 1,
                    "box": [round(float(v), 1) for v in (cell.x0, cell.y0, cell.x1, cell.y1)],
                    "snippet": snippet[:160],
                }
    return best


def build(layout: Layout | None, values: dict, confidence: dict, sources: dict) -> dict:
    """{field: {confidence, source, page, box, snippet}} for every field that has a value."""
    out = {}
    for field, value in values.items():
        if value in (None, ""):
            continue
        entry = {"confidence": round(float(confidence.get(field, 0.5)), 2), "source": sources.get(field, "rules")}
        if layout is not None:
            found = locate(layout, field, value)
            if found:
                entry.update(found)
        out[field] = entry
    return out
