"""Score the invoice reader on public datasets of real Indian invoices (no AI).

    python -m evaluation.real_invoices            # downloads once into evaluation/real_invoices_data/, then scores
    python -m evaluation.real_invoices --show     # also prints every miss

Datasets (Hugging Face, downloaded on demand, never committed: they are real invoices of real businesses and
carry no licence, so we use them only to measure):
  - adityaeucloid/test_dataset: 30 invoice images (LinkedIn, Microsoft, Amazon, Tally and others) with answers
  - Ddarktruth/invoices: 24 invoices, 17 of them with OCR boxes (no images) and answers

Images go through exactly what the app does with an uploaded photo (image -> PDF -> OCR -> reader). The OCR-box
set is read straight from its boxes. The answer keys contain mistakes (GSTINs failing their own check digit,
month-first dates), which the scoring tolerates: broken key GSTINs are repaired, either date order is accepted.
Dataset D's "Gross Amount" is the grand total and its "Tax Amount" one tax type (CGST), so CGST + SGST counts.

Measured 30 Nov 2026: 78% of 342 answer-key fields (57% before the real-invoice fixes).
With --memory (1 Dec 2026): repeat-vendor invoices 86% -> 89% (invoice number 62% -> 69%, total 64% -> 82%).
"""

import argparse
import json
from datetime import date
from pathlib import Path

from app.documents.pdf_tools import image_to_pdf
from app.extraction.extractor import extract
from app.extraction.india import layout
from app.extraction.india.source import Source, from_pdf
from app.extraction.schema import INVOICE
from app.extraction.values import normalize, parse_amount, parse_date, repair_gstin

DATA = Path(__file__).parent / "real_invoices_data"
DATASETS = ("adityaeucloid/test_dataset", "Ddarktruth/invoices")
FIELDS = [
    "vendor_name",
    "vendor_gstin",
    "buyer_name",
    "buyer_gstin",
    "invoice_number",
    "invoice_date",
    "subtotal",
    "tax_total",
    "total",
]
_KEYS = {"invoicenumber": "invoice_number", "invoiceno": "invoice_number", "invoicedate": "invoice_date",
         "suppliername": "vendor_name", "suppliergstin": "vendor_gstin", "customername": "buyer_name",
         "customergstin": "buyer_gstin", "grossamount": "total", "taxableamount": "subtotal",
         "taxablevalue": "subtotal", "subtotal": "subtotal", "totaltax": "tax_total", "taxamount": "tax_total",
         "netamount": "total", "totalamount": "total", "grandtotal": "total", "invoicetotal": "total"}  # fmt: skip


def download() -> list[dict]:
    """Images and answers into DATA (once)."""
    import pandas as pd
    from huggingface_hub import snapshot_download

    index = DATA / "index.json"
    if index.is_file():
        return json.loads(index.read_text())
    rows = []
    for repo in DATASETS:
        local = snapshot_download(
            repo, repo_type="dataset", revision="refs/convert/parquet", local_dir=DATA / repo.replace("/", "__")
        )
        for parquet in sorted(Path(local).rglob("*.parquet")):
            frame = pd.read_parquet(parquet)
            for i, record in frame.iterrows():
                name = f"{'A' if 'aditya' in repo else 'D'}{parquet.parent.name[:2]}_{i:02d}"
                image = record["image"]
                data = image.get("bytes") if isinstance(image, dict) else None
                if data:
                    (DATA / f"{name}.jpg").write_bytes(data)
                if "ground_truth" in record:
                    answer, boxes = record["ground_truth"], None
                else:
                    answer = record["parsed_data"]["json"]
                    raw = record["raw_data"]["ocr_boxes"] if record["raw_data"] is not None else []
                    boxes = _boxes(raw[0]) if len(raw) else None
                rows.append({"name": name, "image": bool(data), "answer": answer, "boxes": boxes})
    index.write_text(json.dumps(rows))
    return rows


def _boxes(text: str):
    for candidate in (text, "[" + text, "[" + text + "]"):
        try:
            return json.loads(candidate, strict=False)
        except ValueError:
            continue
    return None


def answers(raw) -> dict:
    data = json.loads(raw) if isinstance(raw, str) else raw
    if isinstance(data, dict) and "gt_parse" in data:
        g = data["gt_parse"]
        return {
            "vendor_name": g.get("supplier_name"),
            "vendor_gstin": g.get("supplier_gst"),
            "buyer_name": g.get("customer_name"),
            "buyer_gstin": g.get("customer_gst"),
            "invoice_number": g.get("invoice_number"),
            "invoice_date": g.get("purchase_date"),
            "subtotal": g.get("total_net"),
            "tax_total": g.get("total_tax"),
            "total": g.get("total_amount"),
        }
    if isinstance(data, dict) and "invoices" in data:
        data = data["invoices"][0]
    out: dict = {}

    def walk(obj: dict) -> None:
        for key, value in obj.items():
            if isinstance(value, dict):
                walk(value)
            elif (field := _KEYS.get(normalize(key))) and field not in out:
                out[field] = value

    walk(data)
    return out


def same(field: str, got, want) -> bool | None:
    """None when the answer key has nothing to compare with."""
    if want in (None, "") or str(want).strip().lower() in ("nan", "na", "n/a"):
        return None
    if got in (None, ""):
        return False
    if field in ("subtotal", "tax_total", "total"):
        a, b = parse_amount(got), parse_amount(want)
        return a is not None and b is not None and (abs(a - b) <= 1 or (field == "tax_total" and abs(a - 2 * b) <= 1))
    if field == "invoice_date":
        iso = parse_date(want)
        swapped = None
        if iso:
            y, m, d = map(int, iso.split("-"))
            try:
                swapped = date(y, d, m).isoformat()
            except ValueError:
                swapped = None
        return (parse_date(got) or got) in (iso, swapped, want)
    if field.endswith("gstin"):
        return normalize(got).upper() == (repair_gstin(str(want)) or normalize(want).upper())
    a, b = normalize(got), normalize(want)
    return a == b or (field.endswith("name") and len(b) > 3 and (a in b or b in a))


def source_for(row: dict) -> Source | None:
    if row["image"]:
        return from_pdf(image_to_pdf((DATA / f"{row['name']}.jpg").read_bytes()))
    if row["boxes"]:
        items = [
            (
                b[1][0],
                (
                    min(p[0] for p in b[0]) / 2,
                    min(p[1] for p in b[0]) / 2,
                    max(p[0] for p in b[0]) / 2,
                    max(p[1] for p in b[0]) / 2,
                ),
            )
            for b in row["boxes"]
        ]
        cells = layout.from_ocr(items, 0)
        return Source(layout.build([cells], {0: max(c.y1 for c in cells)}))
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--memory", action="store_true", help="replay in order with vendor memory (see memory())")
    args = parser.parse_args()
    if args.memory:
        memory_replay(args.show)
        return
    score = {field: [0, 0] for field in FIELDS}
    for row in download():
        source = source_for(row)
        if source is None:
            continue
        values, _items = extract(INVOICE, source)
        truth = answers(row["answer"])
        for field in FIELDS:
            ok = same(field, values.get(field), truth.get(field))
            if ok is None:
                continue
            score[field][0] += ok
            score[field][1] += 1
            if not ok and args.show:
                got, want = str(values.get(field))[:38], str(truth.get(field))[:38]
                print(f"{row['name']:8} {field:15} got {got!r:42} want {want!r}")
    print()
    for field, (ok, n) in score.items():
        print(f"{field:16} {ok:3}/{n:<3} {ok / n if n else 0:6.0%}")
    ok, n = sum(o for o, _ in score.values()), sum(m for _, m in score.values())
    print(f"{'ALL':16} {ok:3}/{n:<3} {ok / n:6.0%}")


def memory_replay(show: bool) -> None:
    """Replay the invoices in order like a firm would: read each one (with the memory learned so far), then
    'approve' it with the answer key, which teaches vendor memory. Scores repeat-vendor invoices with and without
    memory. Only answer-key values that are actually printed on the page can be learned."""
    from app.extraction.india import memory as vendor_memory

    templates: dict[str, dict] = {}
    totals = {"rules": [0, 0], "memory": [0, 0]}
    per_field = {field: [0, 0, 0] for field in FIELDS}  # rules ok, memory ok, compared
    for row in download():
        source = source_for(row)
        if source is None:
            continue
        truth = answers(row["answer"])
        known = [templates[g] for g in vendor_memory.gstins_in(source.layout) if g in templates]
        rules_values, _ = extract(INVOICE, source)
        if known:
            memory_values, _ = extract(INVOICE, source, template=max(known, key=lambda t: t.get("samples", 1)))
            for field in FIELDS:
                plain, remembered = (
                    same(field, rules_values.get(field), truth.get(field)),
                    same(field, memory_values.get(field), truth.get(field)),
                )
                if plain is None:
                    continue
                totals["rules"][0] += plain
                totals["memory"][0] += remembered
                totals["rules"][1] += 1
                totals["memory"][1] += 1
                per_field[field][0] += plain
                per_field[field][1] += remembered
                per_field[field][2] += 1
                if show and not remembered:
                    print(
                        f"{row['name']:8} {field:15} got {str(memory_values.get(field))[:38]!r:42} "
                        f"want {str(truth.get(field))[:38]!r}"
                    )
        # approve with the correct values: GSTINs repaired, dates as ISO, amounts as numbers
        confirmed = dict(rules_values)
        for field, value in truth.items():
            if value in (None, "") or str(value).strip().lower() in ("nan", "na", "n/a"):
                continue
            if field.endswith("gstin"):
                value = repair_gstin(str(value)) or rules_values.get(field)
            elif field == "invoice_date":
                value = parse_date(value) or rules_values.get(field)
            elif field in ("subtotal", "tax_total", "total"):
                value = parse_amount(value)
            confirmed[field] = value
        gstin = confirmed.get("vendor_gstin")
        if gstin:
            templates[gstin] = vendor_memory.merge(templates.get(gstin), vendor_memory.learn(source.layout, confirmed))
    n = totals["rules"][1]
    print(f"\nRepeat-vendor invoices: {n} answer-key fields")
    for field, (plain, remembered, count) in per_field.items():
        if count:
            print(f"{field:16} rules {plain / count:5.0%}   with memory {remembered / count:5.0%}   ({count})")
    print(f"{'ALL':16} rules {totals['rules'][0] / n:5.0%}   with memory {totals['memory'][0] / n:5.0%}")


if __name__ == "__main__":
    main()
