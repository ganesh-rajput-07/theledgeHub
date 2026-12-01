"""Field accuracy of the invoice reader on realistic Indian layouts (no AI).

    python -m evaluation.indian_invoices                       # once: generate the invoices
    python -m evaluation.indian_benchmark [--show] [--data DIR]

Measured 30 Nov 2026 (rules only): 100% of fields on the 40-invoice set and on a held-out set of 60
(seed 2026), against 35% for the previous line-by-line reader (which had 9 fields).
"""

import argparse
import json
import re
import time
from collections import defaultdict
from pathlib import Path

from app.extraction.extractor import extract
from app.extraction.india.source import from_pdf
from app.extraction.schema import INVOICE, validate
from app.extraction.values import parse_amount, parse_date

DATA = Path(__file__).parent / "indian_invoices_data"
FIELDS = [
    "vendor_name",
    "vendor_gstin",
    "buyer_name",
    "buyer_gstin",
    "invoice_number",
    "invoice_date",
    "subtotal",
    "cgst",
    "sgst",
    "igst",
    "tax_total",
    "round_off",
    "total",
    "irn",
]
AMOUNTS = {"subtotal", "cgst", "sgst", "igst", "tax_total", "round_off", "total"}


def same(field: str, got, want) -> bool:
    if want in (None, "") or (field in AMOUNTS and want == 0):
        return got in (None, "") or (field in AMOUNTS and parse_amount(got) in (0, None))
    if got in (None, ""):
        return False
    if field in AMOUNTS:
        value = parse_amount(got)
        return value is not None and abs(value - float(want)) <= 0.02
    if field == "invoice_date":
        return (parse_date(got) or str(got)) == want
    return re.sub(r"[^a-z0-9]", "", str(got).casefold()) == re.sub(r"[^a-z0-9]", "", str(want).casefold())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", action="store_true", help="print every wrong field")
    parser.add_argument("--data", type=Path, default=DATA)
    args = parser.parse_args()
    data_dir = args.data
    truths = json.loads((data_dir / "truth.json").read_text())
    score, per_layout, traps = defaultdict(int), defaultdict(lambda: [0, 0]), defaultdict(int)
    seconds = 0.0
    for t in truths:
        data = (data_dir / t["file"]).read_bytes()
        start = time.perf_counter()
        values, items = extract(INVOICE, from_pdf(data))
        item_ok = len(items) == len(t["items"]) and all(
            abs(float(i["amount"]) - w["amount"]) <= 0.02
            and i.get("hsn") == w["hsn"]
            and (i.get("gst_rate") is not None and abs(float(i["gst_rate"]) - w["gst_rate"]) < 0.01)
            for i, w in zip(items, t["items"], strict=False)
        )
        score["line_items"] += item_ok
        if not item_ok and args.show:
            print(
                f"{t['file']:11} {t['layout']:8}{' scan' if t['scanned'] else '     '} line_items      "
                f"got {[(i.get('hsn'), i.get('gst_rate'), i.get('amount')) for i in items]}"
            )
        flagged = any(i.code == "tax_rate_mismatch" for i in validate(INVOICE, values, items=items))
        traps[
            "caught"
            if t.get("trap") and flagged
            else "missed"
            if t.get("trap")
            else "false alarm"
            if flagged
            else "clean"
        ] += 1
        seconds += time.perf_counter() - start
        for field in FIELDS:
            ok = same(field, values.get(field), t[field])
            score[field] += ok
            per_layout[t["layout"] + (" (scan)" if t["scanned"] else "")][0] += ok
            per_layout[t["layout"] + (" (scan)" if t["scanned"] else "")][1] += 1
            if not ok and args.show:
                print(
                    f"{t['file']:11} {t['layout']:8}{' scan' if t['scanned'] else '     '} {field:15} "
                    f"got {values.get(field)!r:40.40} want {t[field]!r:.40}"
                )
    n = len(truths)
    print(f"\n{n} invoices, {seconds / n:.2f} s each (rules only, no AI)\n")
    for field in FIELDS:
        print(f"{field:16} {score[field] / n:6.0%}")
    print(f"{'ALL FIELDS':16} {sum(score[f] for f in FIELDS) / (n * len(FIELDS)):6.0%}")
    print(f"{'line items':16} {score['line_items'] / n:6.0%}  (every item's HSN, GST rate and amount right)")
    print(
        f"wrong-GST-rate trap: caught {traps['caught']}, missed {traps['missed']}, "
        f"false alarms {traps['false alarm']} (on {traps['clean'] + traps['false alarm']} correct invoices)"
    )
    print("\nby layout:")
    for name, (ok, total) in sorted(per_layout.items()):
        print(f"  {name:16} {ok / total:6.0%}")


if __name__ == "__main__":
    main()
