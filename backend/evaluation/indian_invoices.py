# ruff: noqa: S311, E501  (seeded test-data generator; HTML templates are long lines)
"""Realistic Indian GST invoices in many layouts and wordings, with ground truth, to measure the rule-based reader.

    python -m evaluation.indian_invoices [--count 40] [--out evaluation/indian_invoices_data]

Layouts: Tally-style grid (with e-invoice IRN + signed QR), Zoho-style modern, small-trader bill (religious header,
amounts without decimals), GST-portal style "Details of Receiver", and a compact one with combined labels. Every
label is drawn from a pool of real-world wordings, some deliberately NOT in the reader's vocabulary, so the score
shows how well it generalises. Every fourth invoice is rasterised as a noisy, skewed scan (OCR path).
"""

import argparse
import base64
import io
import json
import random
import string
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pymupdf
from PIL import Image, ImageFilter

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
STATES = {"24": "Gujarat", "27": "Maharashtra", "29": "Karnataka", "07": "Delhi", "33": "Tamil Nadu", "08": "Rajasthan"}
SUPPLIERS = [
    "SHREE GANESH TEXTILES",
    "Mehta Dyeing & Printing Mills",
    "Patel Packaging Industries",
    "Kumar Steel Traders",
    "Sunrise Chemicals Pvt. Ltd.",
    "Jain Diamond Tools LLP",
    "Rao Logistics Services",
    "Singh Office Supplies",
    "Desai Machine Tools LLP",
    "Nair Electricals",
    "Om Sai Enterprises",
    "Balaji Agencies",
    "Krishna Synthetics",
    "R. K. Polymers Private Limited",
    "Vardhman Yarn Agency",
]
BUYERS = [
    "Tapi Fabrics Pvt Ltd",
    "Bhavsar & Co.",
    "Orbit Retail LLP",
    "Shah Exports",
    "Laxmi Silk Mills",
    "Prime Garments Private Limited",
]
ITEMS = [
    ("Polyester fabric 60GSM", "5407", 5),
    ("Reactive dye - blue", "3204", 18),
    ("Corrugated box 5-ply", "4819", 12),
    ("MS flat bar 40x6mm", "7214", 18),
    ("Caustic soda flakes", "2815", 18),
    ("A4 copier paper 75GSM", "4802", 12),
    ("Freight charges", "9965", 18),
    ("CNC tool holder", "8466", 18),
    ("LED panel light 15W", "9405", 12),
    ("Viscose yarn 30s", "5510", 5),
    ("Annual maintenance charges", "9987", 18),
]
CHARS = string.digits + string.ascii_uppercase

# Label pools: real-world wordings. Entries marked * are NOT in the reader's vocabulary on purpose.
POOL = {
    "inv_no": [
        "Invoice No.",
        "Invoice No",
        "Invoice Number",
        "Inv. No.",
        "Bill No.",
        "Invoice #",
        "Tax Invoice No.",
        "Bill Number",
        "Voucher No.",
        "Invoice Serial No.",
        "Inv No",
        "Document No.",
        "Invoice Ref. No.",
    ],
    "date": [
        "Dated",
        "Invoice Date",
        "Date",
        "Inv. Date",
        "Bill Date",
        "Date of Invoice",
        "Invoice Dt.",
        "Dt.",
        "Billing Date",
        "Date of Issue",
    ],
    "buyer": [
        "Buyer (Bill to)",
        "Bill To",
        "Billed To",
        "Details of Receiver (Billed to)",
        "Customer",
        "Sold To",
        "Invoice To",
        "Party Details",
        "M/s.",
        "Customer Name",
        "Name of Buyer",
        "Bill to Party",
    ],
    "ship": [
        "Consignee (Ship to)",
        "Ship To",
        "Shipped To",
        "Details of Consignee (Shipped to)",
        "Delivery Address",
        "Deliver To",
    ],
    "sub": [
        "Sub Total",
        "Taxable Value",
        "Total Taxable Value",
        "Taxable Amount",
        "Total Before Tax",
        "Basic Amount",
        "Assessable Value",
        "Subtotal",
        "Taxable Amt.",
        "Value of Supply",
    ],
    "total": [
        "Grand Total",
        "Total Invoice Value",
        "Total Amount",
        "Net Amount",
        "Amount Payable",
        "Invoice Total",
        "Total Amount Payable",
        "Net Payable",
        "Bill Amount",
        "G. Total",
        "Total Amt. Payable",
        "Final Amount",
    ],
    "round": ["Round Off", "Rounding Off", "Round off (+/-)", "Rounded Off", "R/Off", "Less: Round Off"],
    "cgst": ["CGST", "Central Tax", "Output CGST", "CGST Amt", "C.G.S.T."],
    "sgst": ["SGST", "State Tax", "Output SGST", "SGST/UTGST", "S.G.S.T."],
    "igst": ["IGST", "Integrated Tax", "Output IGST", "IGST Amt", "I.G.S.T."],
    "words": [
        "Amount Chargeable (in words)",
        "Amount in Words",
        "Rupees",
        "Total in Words",
        "Total Invoice Value (In Words)",
    ],
    "pos": ["Place of Supply", "Place Of Supply", "POS", "State of Supply"],
    "gst_col": ["GST %", "GST Rate", "Tax %", "GST%", "Rate of Tax"],
}


def checksum(body: str) -> str:
    total = 0
    for i, char in enumerate(body):
        product = CHARS.index(char) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return CHARS[(36 - total % 36) % 36]


def gstin(state: str, rng: random.Random) -> str:
    pan = (
        "".join(rng.choice(string.ascii_uppercase) for _ in range(5))
        + f"{rng.randint(0, 9999):04d}"
        + rng.choice(string.ascii_uppercase)
    )
    body = f"{state}{pan}{rng.choice('123')}Z"
    return body + checksum(body)


def indian(value: float, decimals: bool = True) -> str:
    whole, frac = divmod(round(abs(value) * 100), 100)
    digits = str(whole)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        digits = ",".join([head, *parts, tail]) if head else ",".join([*parts, tail])
    text = f"{digits}.{frac:02d}" if decimals or frac else digits  # whole rupees may drop the ".00"
    return ("-" if value < 0 else "") + text


_ONES = [
    "",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two(n: int) -> str:
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))


def _three(n: int) -> str:
    return (_ONES[n // 100] + " Hundred" + (" " + _two(n % 100) if n % 100 else "")) if n >= 100 else _two(n)


def words(value: float) -> str:
    rupees, paise = int(value), round((value - int(value)) * 100)
    parts, n = [], rupees
    for unit, size in (("Crore", 10_000_000), ("Lakh", 100_000), ("Thousand", 1000)):
        if n >= size:
            parts.append(f"{_three(n // size) if unit == 'Crore' else _two(n // size)} {unit}")
            n %= size
    if n:
        parts.append(_three(n))
    text = " ".join(parts) or "Zero"
    return text + (f" and {_two(paise)} Paise" if paise else "")


@dataclass
class Inv:
    n: int
    layout: str
    supplier: str
    supplier_gstin: str
    buyer: str
    buyer_gstin: str
    consignee_gstin: str | None
    number: str
    day: date
    lines: list
    subtotal: float
    cgst: float
    sgst: float
    igst: float
    round_off: float
    total: float
    pos_code: str
    irn: str | None
    labels: dict = field(default_factory=dict)
    scanned: bool = False
    trap: str | None = None


def make(n: int, layout: str, rng: random.Random) -> Inv:
    s_state, b_state = rng.choice(list(STATES)), rng.choice(list(STATES))
    if rng.random() < 0.6:
        b_state = s_state
    supplier, buyer = rng.choice(SUPPLIERS), rng.choice(BUYERS)
    lines = []
    for item, hsn, rate in rng.sample(ITEMS, rng.randint(1, 5)):
        qty = rng.randint(1, 300)
        price = round(rng.uniform(20, 3000), 2)
        lines.append((item, hsn, rate, qty, price, round(qty * price, 2)))
    subtotal = round(sum(line[5] for line in lines), 2)
    intra = s_state == b_state
    # Trap (1 in 8): the first item is taxed at a wrong rate. Every total still adds up, so only the per-item
    # rate check can catch it.
    wrong_gst = rng.random() < 0.125
    tax: dict[float, float] = {}
    for i, line in enumerate(lines):
        charged = (line[2] + 6 if line[2] < 28 else line[2] - 10) if wrong_gst and i == 0 else line[2]
        tax[charged] = tax.get(charged, 0.0) + line[5] * charged / 100
    if intra:
        cgst = sgst = round(sum(round(v / 2, 2) for v in tax.values()), 2)
        igst = 0.0
    else:
        cgst = sgst = 0.0
        igst = round(sum(round(v, 2) for v in tax.values()), 2)
    raw = round(subtotal + cgst + sgst + igst, 2)
    rounded = rng.random() < 0.6
    total = float(round(raw)) if rounded else raw
    year = rng.choice([2024, 2025, 2026])
    prefix = rng.choice(["SG/", "INV-", "", "GT/", "T-", "RLS/"])
    fy = f"{year % 100}-{year % 100 + 1}"
    number = rng.choice(
        [
            f"{prefix}{rng.randint(1, 9999)}",
            f"{prefix}{fy}/{rng.randint(1, 999):03d}",
            f"{rng.randint(1, 999)}",
            f"{prefix.strip('/-') or 'A'}{rng.randint(100, 99999)}",
        ]
    )
    day = date(year, 4, 1) + timedelta(days=rng.randint(0, 300))
    labels = {k: rng.choice(v) for k, v in POOL.items()}
    if labels["round"].startswith("Less") and round(total - raw, 2) > 0:
        labels["round"] = "Round Off"
    irn = (
        "".join(rng.choice("0123456789abcdef") for _ in range(64)) if layout == "tally" and rng.random() < 0.7 else None
    )
    return Inv(
        n,
        layout,
        supplier,
        gstin(s_state, rng),
        buyer,
        gstin(b_state, rng),
        gstin(b_state, rng) if rng.random() < 0.4 else None,
        number,
        day,
        lines,
        subtotal,
        cgst,
        sgst,
        igst,
        round(total - raw, 2),
        total,
        b_state,
        irn,
        labels,
        trap="wrong_gst" if wrong_gst else None,
    )


def ro(inv: "Inv") -> str:
    """Round-off as printed: 'Less: Round Off 0.48' shows the amount without a sign."""
    return indian(abs(inv.round_off)) if inv.labels["round"].startswith("Less") else indian(inv.round_off)


def fmt_date(d: date, rng: random.Random) -> str:
    return rng.choice(
        [
            d.strftime("%d-%b-%y"),
            d.strftime("%d/%m/%Y"),
            d.strftime("%d.%m.%Y"),
            d.strftime("%d-%m-%Y"),
            d.strftime("%d %b %Y"),
            d.strftime("%d %B, %Y"),
            d.isoformat(),
        ]
    )


CSS = """
* {font-family: dv, sans-serif; font-size: 9px;}
table {border-collapse: collapse; width: 100%;}
td, th {border: 0.6px solid #444; padding: 3px; vertical-align: top;}
.nb td {border: none;}
.r {text-align: right;} .c {text-align: center;} .b {font-weight: bold;}
.big {font-size: 15px; font-weight: bold;} .title {font-size: 12px; font-weight: bold; text-align: center;}
.small {font-size: 7px;}
"""


def gst_col(inv: Inv) -> bool:
    """Every layout except Tally prints a GST % column (Tally shows rates in its HSN summary)."""
    return inv.layout != "tally"


def _items(inv: Inv, d: bool) -> str:
    head = inv.labels.get("gst_col", "GST %")
    rows = "".join(
        f"<tr><td>{i}</td><td>{item}</td><td>{hsn}</td><td class=r>{qty}</td><td class=r>{indian(price)}</td>"
        + (f"<td class=r>{rate}%</td>" if gst_col(inv) else "")
        + f"<td class=r>{indian(amount, d)}</td></tr>"
        for i, (item, hsn, rate, qty, price, amount) in enumerate(inv.lines, 1)
    )
    return (
        "<table><tr><th>Sl No.</th><th>Description of Goods</th><th>HSN/SAC</th><th>Quantity</th><th>Rate</th>"
        + (f"<th>{head}</th>" if gst_col(inv) else "")
        + f"<th>Amount</th></tr>{rows}"
    )


def _tax_rows(inv: Inv, rng: random.Random, d: bool, cols: int = 5) -> str:
    L = inv.labels
    rows = ""
    if inv.igst:
        rows += (
            f"<tr><td colspan={cols - 1}></td><td class=r>{L['igst']}</td><td class=r>{indian(inv.igst, d)}</td></tr>"
        )
    else:
        rows += (
            f"<tr><td colspan={cols - 1}></td><td class=r>{L['cgst']}</td><td class=r>{indian(inv.cgst, d)}</td></tr>"
        )
        rows += (
            f"<tr><td colspan={cols - 1}></td><td class=r>{L['sgst']}</td><td class=r>{indian(inv.sgst, d)}</td></tr>"
        )
    if inv.round_off:
        rows += f"<tr><td colspan={cols - 1}></td><td class=r>{L['round']}</td><td class=r>{ro(inv)}</td></tr>"
    return rows


def html_tally(inv: Inv, rng: random.Random) -> str:
    L = inv.labels
    irn = (
        (
            f"<p class=small>IRN : {inv.irn}<br>Ack No. : {rng.randint(10**14, 10**15)}<br>Ack Date : "
            f"{fmt_date(inv.day, rng)}</p>"
        )
        if inv.irn
        else ""
    )

    def rates(rate: float) -> str:
        return f"<td class=r>{rate}%</td>" if inv.igst else f"<td class=r>{rate / 2}%</td><td class=r>{rate / 2}%</td>"

    hsn_rows = "".join(
        f"<tr><td>{hsn}</td><td class=r>{indian(amount)}</td>{rates(rate)}</tr>"
        for _i, hsn, rate, _q, _p, amount in inv.lines
    )
    tax_head = "Integrated Tax" if inv.igst else "Central Tax</th><th>State Tax"
    tax_tot = (
        f"<td class=r>{indian(inv.igst)}</td>"
        if inv.igst
        else f"<td class=r>{indian(inv.cgst)}</td><td class=r>{indian(inv.sgst)}</td>"
    )
    return f"""
<p class=title>Tax Invoice</p>{irn}<p>&nbsp;</p><p>&nbsp;</p>
<table>
<tr><td width="50%"><span class=big>{inv.supplier}</span><br>Ring Road, Surat 395002</td>
<td width="25%">{L["inv_no"]}<br><b>{inv.number}</b></td><td width="25%">{L["date"]}<br><b>{fmt_date(inv.day, rng)}</b></td></tr>
<tr><td>GSTIN/UIN: {inv.supplier_gstin}<br>State Name : {STATES[inv.supplier_gstin[:2]]}, Code : {inv.supplier_gstin[:2]}</td>
<td>Delivery Note<br>&nbsp;</td><td>Mode/Terms of Payment<br>30 Days</td></tr>
<tr><td>E-Mail : accounts@example.in</td><td>Buyer's Order No.<br>PO-{rng.randint(100, 999)}</td>
<td>Dated<br>{fmt_date(inv.day - timedelta(days=9), rng)}</td></tr>
<tr><td>{L["ship"]}<br><b>{inv.buyer}</b><br>Plot 12, GIDC Estate<br>GSTIN/UIN : {inv.consignee_gstin or inv.buyer_gstin}<br>
State Name : {STATES[inv.pos_code]}, Code : {inv.pos_code}</td><td colspan=2></td></tr>
<tr><td>{L["buyer"]}<br><b>{inv.buyer}</b><br>12, Textile Market, Ring Road<br>GSTIN/UIN : {inv.buyer_gstin}<br>
State Name : {STATES[inv.buyer_gstin[:2]]}, Code : {inv.buyer_gstin[:2]}<br>{L["pos"]} : {STATES[inv.pos_code]}</td><td colspan=2></td></tr>
</table>
{_items(inv, True)}
{_tax_rows(inv, rng, True)}
<tr><td></td><td class=b>Total</td><td></td><td class=r>{sum(line[3] for line in inv.lines)} Nos</td><td></td><td class="r b">Rs. {indian(inv.total)}</td></tr>
</table>
<p>{L["words"]}<br><b>INR {words(inv.total)} Only</b></p>
<table><tr><th>HSN/SAC</th><th>Taxable Value</th><th>{tax_head}</th></tr>{hsn_rows}
<tr><td class=b>Total</td><td class=r>{indian(inv.subtotal)}</td>{tax_tot}</tr></table>
<p>Tax Amount (in words) : INR {words(round(inv.cgst + inv.sgst + inv.igst, 2))} Only</p>
<table class=nb><tr><td>Declaration<br>We declare that this invoice shows the actual price of the goods described.</td>
<td class=r>for {inv.supplier}<br><br><br>Authorised Signatory</td></tr></table>
<p class="c small">This is a Computer Generated Invoice</p>"""


def html_zoho(inv: Inv, rng: random.Random) -> str:
    L = inv.labels
    d = rng.random() < 0.8
    taxes = (
        f"<tr><td>{L['igst']} ({inv.lines[0][2]}%)</td><td class=r>{indian(inv.igst, d)}</td></tr>"
        if inv.igst
        else f"<tr><td>{L['cgst']}9 (9%)</td><td class=r>{indian(inv.cgst, d)}</td></tr>"
        f"<tr><td>{L['sgst']}9 (9%)</td><td class=r>{indian(inv.sgst, d)}</td></tr>"
    )
    rnd = f"<tr><td>{L['round']}</td><td class=r>{ro(inv)}</td></tr>" if inv.round_off else ""
    ship_gst = inv.consignee_gstin or inv.buyer_gstin
    return f"""
<table class=nb><tr><td><span class=big>{inv.supplier}</span><br>402, Business Hub, Ahmedabad 380015<br>GSTIN {inv.supplier_gstin}<br>
Phone: 98250 12345</td><td class=r><span class=big>TAX INVOICE</span><br>{L["inv_no"]} : {inv.number}<br>
{L["date"]} : {fmt_date(inv.day, rng)}<br>Due Date : {fmt_date(inv.day + timedelta(days=15), rng)}<br>
{L["pos"]} : {STATES[inv.pos_code]} ({inv.pos_code})</td></tr></table>
<table class=nb><tr><td><b>{L["buyer"]}</b><br>{inv.buyer}<br>12 Main Road<br>GSTIN {inv.buyer_gstin}</td>
<td><b>{L["ship"]}</b><br>{inv.buyer} Warehouse<br>Survey No 45, Sachin GIDC<br>GSTIN {ship_gst}</td></tr></table>
{_items(inv, d)}</table>
<table class=nb><tr><td style="width:55%">Thanks for your business.</td><td><table>
<tr><td>{L["sub"]}</td><td class=r>{indian(inv.subtotal, d)}</td></tr>{taxes}{rnd}
<tr><td class=b>{L["total"]}</td><td class="r b">Rs.{indian(inv.total, d)}</td></tr></table></td></tr></table>
<p>{L["words"]}: Indian Rupee {words(inv.total)} Only</p><p class=r>Authorized Signature</p>"""


def html_trader(inv: Inv, rng: random.Random) -> str:
    L = inv.labels
    span = 6 if gst_col(inv) else 5
    d = rng.random() < 0.4
    tax = (
        f"<tr><td colspan={span} class=r>Add: {L['igst']} @ {inv.lines[0][2]}%</td><td class=r>{indian(inv.igst, d)}</td></tr>"
        if inv.igst
        else f"<tr><td colspan={span} class=r>Add: {L['cgst']} @ {inv.lines[0][2] / 2}%</td><td class=r>{indian(inv.cgst, d)}</td></tr>"
        f"<tr><td colspan={span} class=r>Add: {L['sgst']} @ {inv.lines[0][2] / 2}%</td><td class=r>{indian(inv.sgst, d)}</td></tr>"
    )
    rnd = f"<tr><td colspan={span} class=r>{L['round']}</td><td class=r>{ro(inv)}</td></tr>" if inv.round_off else ""
    return f"""
<p class=c>|| Shree Ganeshay Namah ||</p>
<p class=c><span class=big>{inv.supplier}</span><br>Manufacturers &amp; Suppliers of All Kinds of Fabrics<br>
45, Salabatpura, Surat - 395003 &nbsp; Mob: 98765 43210<br>GSTIN : {inv.supplier_gstin}</p>
<p class=title>TAX INVOICE</p>
<table class=nb><tr><td>{L["inv_no"]} {inv.number}</td><td class=r>{L["date"]} {fmt_date(inv.day, rng)}</td></tr>
<tr><td colspan=2>M/s. {inv.buyer}<br>GSTIN : {inv.buyer_gstin}</td></tr></table>
{_items(inv, d)}
<tr><td colspan={span} class=r>Total</td><td class=r>{indian(inv.subtotal, d)}</td></tr>{tax}{rnd}
<tr><td colspan={span} class="r b">{L["total"]}</td><td class="r b">{indian(inv.total, d)}</td></tr></table>
<p>Rs. {words(inv.total)} Only</p>
<table class=nb><tr><td>E. &amp; O.E.<br>Subject to Surat Jurisdiction</td><td class=r>For, {inv.supplier}<br><br>Proprietor</td></tr></table>"""


def html_portal(inv: Inv, rng: random.Random) -> str:
    L = inv.labels
    taxes = (
        f"<tr><td>{L['igst']} @ 18%</td><td class=r>{indian(inv.igst)}</td></tr>"
        if inv.igst
        else f"<tr><td>{L['cgst']} @ 9%</td><td class=r>{indian(inv.cgst)}</td></tr><tr><td>{L['sgst']} @ 9%</td>"
        f"<td class=r>{indian(inv.sgst)}</td></tr>"
    )
    rnd = f"<tr><td>{L['round']}</td><td class=r>{ro(inv)}</td></tr>" if inv.round_off else ""
    return f"""
<p class=title>TAX INVOICE<br><span class=small>(Original for Recipient)</span></p>
<table><tr><td>Name of Supplier: <b>{inv.supplier}</b><br>Address: 7 Industrial Area, Bengaluru 560058<br>GSTIN: {inv.supplier_gstin}</td>
<td>{L["inv_no"]}: {inv.number}<br>{L["date"]}: {fmt_date(inv.day, rng)}<br>{L["pos"]}: {inv.pos_code}-{STATES[inv.pos_code]}<br>Reverse Charge: No</td></tr>
<tr><td>{L["buyer"]}<br>Name: {inv.buyer}<br>Address: 22 Ring Road<br>GSTIN: {inv.buyer_gstin}<br>State Code: {inv.buyer_gstin[:2]}</td>
<td>{L["ship"]}<br>Name: {inv.buyer}<br>GSTIN: {inv.consignee_gstin or inv.buyer_gstin}</td></tr></table>
{_items(inv, True)}</table>
<table><tr><td>{L["sub"]}</td><td class=r>{indian(inv.subtotal)}</td></tr>{taxes}{rnd}
<tr><td class=b>{L["total"]} (In Figures)</td><td class="r b">{indian(inv.total)}</td></tr>
<tr><td>{L["words"]}</td><td>Rupees {words(inv.total)} Only</td></tr></table>
<p class=r>For {inv.supplier}<br><br>Authorised Signatory</p>"""


def html_compact(inv: Inv, rng: random.Random) -> str:
    L = inv.labels
    tax = inv.cgst + inv.sgst + inv.igst
    kind = "IGST" if inv.igst else "CGST+SGST"
    return f"""
<table class=nb><tr><td><span class=big>{inv.supplier}</span><br>GST No.: {inv.supplier_gstin}</td>
<td class=r>Invoice No. &amp; Date: {inv.number} dt. {fmt_date(inv.day, rng)}</td></tr></table>
<p>To,<br>{inv.buyer}<br>GST No.: {inv.buyer_gstin}</p>
{_items(inv, True)}</table>
<table class=nb><tr><td style="width:60%"></td><td><table>
<tr><td>{L["sub"]}</td><td class=r>{indian(inv.subtotal)}</td></tr>
<tr><td>GST ({kind})</td><td class=r>{indian(tax)}</td></tr>
{f"<tr><td>{L['round']}</td><td class=r>{ro(inv)}</td></tr>" if inv.round_off else ""}
<tr><td class=b>{L["total"]}</td><td class="r b">{indian(inv.total)}</td></tr></table></td></tr></table>
<p class=r>for {inv.supplier}<br><br>Authorised Signatory</p>"""


TEMPLATES = {
    "tally": html_tally,
    "zoho": html_zoho,
    "trader": html_trader,
    "portal": html_portal,
    "compact": html_compact,
}


def _qr_png(inv: Inv) -> bytes:
    import segno

    data = {
        "SellerGstin": inv.supplier_gstin,
        "BuyerGstin": inv.buyer_gstin,
        "DocNo": inv.number,
        "DocTyp": "INV",
        "DocDt": inv.day.strftime("%d/%m/%Y"),
        "TotInvVal": inv.total,
        "ItemCnt": len(inv.lines),
        "MainHsnCode": inv.lines[0][1],
        "Irn": inv.irn,
        "IrnDt": f"{inv.day} 11:20:00",
    }

    def b64(obj) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    token = (
        b64({"alg": "RS256", "typ": "JWT"})
        + "."
        + b64({"data": json.dumps(data), "iss": "NIC"})
        + "."
        + base64.urlsafe_b64encode(bytes(range(256))).decode().rstrip("=")
    )
    buf = io.BytesIO()
    segno.make(token, error="m").save(buf, kind="png", scale=3, border=2)
    return buf.getvalue()


def render(inv: Inv, rng: random.Random) -> bytes:
    html = TEMPLATES[inv.layout](inv, rng)
    archive = pymupdf.Archive(str(FONT_DIR)) if FONT_DIR.is_dir() else pymupdf.Archive()
    css = CSS
    if FONT_DIR.is_dir():
        css = (
            "@font-face {font-family: dv; src: url(DejaVuSans.ttf);} @font-face {font-family: dv; src: url(DejaVuSans-Bold.ttf); font-weight: bold;}"
            + CSS
        )
    story = pymupdf.Story(html=html, user_css=css, archive=archive)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    box = pymupdf.paper_rect("a4")
    more = True
    while more:
        device = writer.begin_page(box)
        more, _ = story.place(box + (28, 28, -28, -28))  # noqa: RUF005 - pymupdf Rect arithmetic
        story.draw(device)
        writer.end_page()
    writer.close()
    doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    if inv.irn:
        doc[0].insert_image(pymupdf.Rect(470, 22, 568, 120), stream=_qr_png(inv))
    doc.subset_fonts()  # embed only the glyphs used: ~40 KB per invoice instead of ~1.5 MB
    return doc.tobytes(garbage=3, deflate=True)


def scan(pdf: bytes, rng: random.Random) -> bytes:
    """A noisy, slightly skewed phone/flatbed scan of the first page."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    out = pymupdf.open()
    for page in doc:
        img = Image.open(io.BytesIO(page.get_pixmap(dpi=170).tobytes("png"))).convert("L")
        img = img.rotate(rng.uniform(-1.2, 1.2), expand=True, fillcolor=255).filter(ImageFilter.GaussianBlur(0.5))
        px = img.load()
        for _ in range(img.width * img.height // 600):
            px[rng.randrange(img.width), rng.randrange(img.height)] = rng.randint(60, 160)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=70)
        out.new_page(width=595, height=842).insert_image(pymupdf.Rect(0, 0, 595, 842), stream=buf.getvalue())
    return out.tobytes()


def truth(inv: Inv) -> dict:
    return {
        "file": f"inv_{inv.n:02d}.pdf",
        "layout": inv.layout,
        "scanned": inv.scanned,
        "labels": inv.labels,
        "vendor_name": inv.supplier,
        "vendor_gstin": inv.supplier_gstin,
        "buyer_name": inv.buyer,
        "buyer_gstin": inv.buyer_gstin,
        "invoice_number": inv.number,
        "invoice_date": inv.day.isoformat(),
        "subtotal": inv.subtotal,
        "cgst": inv.cgst or None,
        "sgst": inv.sgst or None,
        "igst": inv.igst or None,
        "tax_total": round(inv.cgst + inv.sgst + inv.igst, 2),
        "round_off": inv.round_off or None,
        "total": inv.total,
        "irn": inv.irn,
        "trap": inv.trap,
        "items": [
            {"description": d, "hsn": h, "qty": q, "rate": p, "gst_rate": g, "amount": a}
            for d, h, g, q, p, a in inv.lines
        ],
    }


def generate(count: int, out: Path, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for n in range(1, count + 1):
        inv = make(n, list(TEMPLATES)[(n - 1) % len(TEMPLATES)], rng)
        pdf = render(inv, rng)
        if n % 4 == 0:
            inv.scanned = True
            pdf = scan(pdf, rng)
        (out / f"inv_{n:02d}.pdf").write_bytes(pdf)
        rows.append(truth(inv))
    (out / "truth.json").write_text(json.dumps(rows, indent=1))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=40)
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "indian_invoices_data")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    rows = generate(args.count, args.out, args.seed)
    print(f"Wrote {len(rows)} invoices to {args.out}")


if __name__ == "__main__":
    main()
