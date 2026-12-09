"""The rule-based Indian invoice reader: wordings, layouts, OCR slips and arithmetic, with no AI involved."""

import base64
import json
from datetime import date

import pytest

from app.extraction.extractor import extract_values
from app.extraction.india import labels
from app.extraction.india.einvoice import parse_payload
from app.extraction.india.layout import Cell, _group_rows, clean
from app.extraction.india.reader import amounts_in, read
from app.extraction.india.source import Source
from app.extraction.rules import _gst_split, _total_matches
from app.extraction.schema import INVOICE, validate
from app.extraction.values import find_dates, parse_amount, parse_date, repair_gstin, state_code, words_to_amount

SUPPLIER, BUYER = "24AAACR5055K1ZD", "27AAPFU0939F1ZV"


# ---------------------------------------------------------------- values


@pytest.mark.parametrize(
    ("text", "iso"),
    [("12-Apr-24", "2024-04-12"), ("12/04/2024", "2024-04-12"), ("12.04.24", "2024-04-12"),
     ("12th April, 2024", "2024-04-12"), ("April 12, 2024", "2024-04-12"), ("2024-04-12", "2024-04-12"),
     ("1 Sept 2025", "2025-09-01"), ("Dated 05/09/2026", "2026-09-05")],
)  # fmt: skip
def test_indian_date_formats(text, iso):
    assert parse_date(text) == iso


def test_dates_are_not_found_inside_invoice_numbers():
    assert find_dates("SG/24-25/0012") == []
    assert parse_date("31/02/2024") is None


@pytest.mark.parametrize(
    ("text", "value"),
    [("INR One Lakh Eighteen Thousand One Only", 118001.0), ("Rupees Eleven Thousand Eight Hundred Only", 11800.0),
     ("Indian Rupee Four Lakh Two Thousand Seven Hundred Sixty Five Only", 402765.0),
     ("Rs. Twelve Crore Five Lakh Only", 120500000.0),
     ("INR Eight Lakh Fifty Eight Thousand and Seventy Four Paise Only", 858000.74),
     ("Indian Rupee One Thousand and Paise Fifty Only", 1000.5)],
)  # fmt: skip
def test_amount_in_words(text, value):
    assert words_to_amount(text) == value


def test_amounts_skip_rates_dates_and_handle_indian_grouping():
    assert amounts_in("CGST @ 9% on 10,000.00 = 900.00") == [10000.0, 900.0]
    assert amounts_in("Rs.19,98,194.78") == [1998194.78]
    assert amounts_in("Total 1,05,000/-") == [105000.0]
    assert amounts_in("Due 12/04/2024 Round off (-)0.40") == [-0.4]
    assert parse_amount("(-) 0.40") == -0.4


def test_gstin_ocr_slips_are_repaired_only_when_the_check_digit_agrees():
    assert repair_gstin("24AAACR5O55K1ZD") == SUPPLIER  # O read for 0
    assert repair_gstin("24 AAACR 5055 K1ZD") == SUPPLIER
    assert repair_gstin("24AAACR5055K1ZA") is None  # wrong check digit is never "fixed" by guessing


def test_state_codes():
    assert state_code("Gujarat (24)") == "24"
    assert state_code("27-Maharashtra") == "27"
    assert state_code("Place of supply: Tamil Nadu") == "33"
    assert state_code("Orissa") == "21"


def test_ligatures_and_ocr_accents_are_cleaned():
    assert clean("Rounded Oﬀ") == "Rounded Off"
    assert clean("Rao Logístícs") == "Rao Logistics"


# ---------------------------------------------------------------- label wordings


@pytest.mark.parametrize(
    "label",
    ["Invoice No.", "Invoice Number", "Inv. No.", "Bill No", "Invoice #", "Tax Invoice No.", "Voucher No.",
     "Invoice Serial No.", "Document No.", "lnvoice No", "Invoice SerialNo.", "INV NO:", "Bill Number", "Memo No."],
)  # fmt: skip
def test_invoice_number_wordings(label):
    assert labels.find("invoice_number", f"{label} SG/24-25/101") is not None


@pytest.mark.parametrize(
    "decoy",
    ["E-Way Bill No.", "Ack No.", "Buyer's Order No.", "PO No.", "Challan No.", "Sl. No.", "S. No.", "Mobile No.",
     "Vehicle No.", "LR No.", "Delivery Note No.", "GSTIN No.", "A/c No."],
)  # fmt: skip
def test_other_numbers_are_not_the_invoice_number(decoy):
    assert labels.find("invoice_number", decoy) is None


@pytest.mark.parametrize("decoy", ["Ack Date", "Due Date", "Order Date", "E-Way Bill Date", "Date of Removal"])
def test_other_dates_are_not_the_invoice_date(decoy):
    assert labels.find("invoice_date", decoy) is None


@pytest.mark.parametrize(
    ("field", "text"),
    [("cgst", "C.G.S.T."), ("cgst", "Central Tax"), ("sgst", "SGST/UTGST"), ("sgst", "S. G. S. T."),
     ("igst", "Integrated Tax"), ("total", "G. Total"), ("total", "GRAND T0TAL"), ("total", "Net Amt. Payable"),
     ("subtotal", "Total Taxable Value"), ("subtotal", "Assessable Value"), ("round_off", "R/Off"),
     ("place_of_supply", "PlaceofSupply"), ("buyer", "Details of Receiver (Billed to)"), ("buyer", "M/s."),
     ("consignee", "Consignee (Ship to)")],
)  # fmt: skip
def test_amount_and_party_wordings(field, text):
    assert labels.find(field, text) is not None


# ---------------------------------------------------------------- whole invoices (text layouts)

TEMPLATE = """{supplier_line}
Ring Road, Surat 395002
GSTIN: {supplier}
{number_label}: SG/{n}          {date_label}: 12-04-2024
E-Way Bill No: 341009876543     Ack Date: 15-04-2024
{buyer_label}
Patel Fabrics Pvt Ltd
GSTIN: {buyer}
Sl No.   Description   HSN   Qty   Amount
1        Fabric        5407  100   10,000.00
{sub_label}          10,000.00
{igst_label} @ 18%      1,800.00
{total_label}          Rs. 11,800.00
Rupees Eleven Thousand Eight Hundred Only
for {supplier_name}
Authorised Signatory
"""


@pytest.mark.parametrize(
    "words",
    [
        dict(number_label="Invoice No.", date_label="Dated", buyer_label="Buyer (Bill to)", sub_label="Taxable Value",
             igst_label="IGST", total_label="Grand Total"),
        dict(number_label="Bill No", date_label="Bill Date", buyer_label="Billed To", sub_label="Sub Total",
             igst_label="Integrated Tax", total_label="Amount Payable"),
        dict(number_label="Inv #", date_label="Inv. Dt.", buyer_label="Details of Receiver", sub_label="Basic Amount",
             igst_label="I.G.S.T.", total_label="Total Invoice Value"),
        dict(number_label="Voucher No.", date_label="Date of Invoice", buyer_label="Sold To",
             sub_label="Assessable Value", igst_label="Output IGST", total_label="Net Payable"),
    ],
)  # fmt: skip
def test_the_same_invoice_in_different_wordings(words):
    text = TEMPLATE.format(
        supplier_line="|| Shree Ganeshay Namah ||\nKRISHNA TRADERS",
        supplier=SUPPLIER,
        buyer=BUYER,
        n=77,
        supplier_name="KRISHNA TRADERS",
        **words,
    )
    values = extract_values(INVOICE, text)
    assert values["vendor_name"] == "KRISHNA TRADERS"
    assert (values["vendor_gstin"], values["buyer_gstin"]) == (SUPPLIER, BUYER)
    assert values["buyer_name"] == "Patel Fabrics Pvt Ltd"
    assert values["invoice_number"] == "SG/77"
    assert values["invoice_date"] == "2024-04-12"
    assert (values["subtotal"], values["igst"], values["tax_total"], values["total"]) == (10000, 1800, 1800, 11800)


def test_side_by_side_bill_to_and_ship_to_are_told_apart():
    text = (f"Acme Traders\nGSTIN {SUPPLIER}\nInvoice No: A-1   Date: 01/05/2025\n"
            "Bill To                         Ship To\n"
            "Orbit Retail LLP                Orbit Warehouse\n"
            f"GSTIN {BUYER}           GSTIN 27AAACR5055K1Z7\n"
            "Sub Total 1,000.00\nIGST 180.00\nTotal 1,180.00\n")  # fmt: skip
    values = extract_values(INVOICE, text)
    assert values["buyer_name"] == "Orbit Retail LLP"
    assert values["buyer_gstin"] == BUYER


def test_the_client_gstin_hint_marks_the_buyer():
    text = f"Acme Traders\nGSTIN {BUYER}\nGSTIN {SUPPLIER}\nInvoice No: A-1\nTotal 100.00\n"
    values = extract_values(INVOICE, text, hints={"client_gstin": BUYER})
    assert (values["vendor_gstin"], values["buyer_gstin"]) == (SUPPLIER, BUYER)


def test_amounts_are_chosen_so_they_add_up():
    # "Total" appears three times (items, tax table, grand total); only one combination adds up.
    text = (
        "Taxable Value 50,000.00\nTotal 50,000.00 9,000.00\nCGST 4,500.00\nSGST 4,500.00\n"
        "Round Off (-)0.40\nTotal 59,000.00\nAmount Chargeable (in words): INR Fifty Nine Thousand Only\n"
    )
    values = read(Source.from_text(text)).values
    assert (values["subtotal"], values["tax_total"], values["total"]) == (50000.0, 9000.0, 59000.0)
    assert (values["cgst"], values["sgst"]) == (4500.0, 4500.0)


def test_combined_gst_line_is_split_by_state():
    intra = f"GSTIN {SUPPLIER}\nBill To\nX Ltd\nGSTIN 24AAPFU0939F1Z1\nSub Total 1,000.00\nGST 180.00\nTotal 1,180.00"
    values = read(Source.from_text(intra)).values
    assert values["tax_total"] == 180.0
    assert values.get("igst") is None
    inter = intra.replace("24AAPFU0939F1Z1", BUYER)
    assert read(Source.from_text(inter)).values["igst"] == 180.0


def test_combined_invoice_number_and_date_label():
    values = extract_values(INVOICE, "Kumar Steel\nInvoice No. & Date: KS/101 dt. 05/09/2026\nTotal 10.00")
    assert (values["invoice_number"], values["invoice_date"]) == ("KS/101", "2026-09-05")


# ---------------------------------------------------------------- layout and e-invoice QR


def test_rows_do_not_snowball_into_the_next_lines():
    # Each cell overlaps the one before by half a line: grouping by overlap with a growing row would chain all
    # four lines into one row (what happened on skewed scans); grouping by line centre keeps them apart.
    cells = [Cell(t, 10 + 100 * i, 100 + 5 * i, 60 + 100 * i, 110 + 5 * i) for i, t in enumerate("ABCD")]
    assert len(_group_rows(cells)) == 4
    same_line = [Cell("Label", 10, 100, 60, 110), Cell("Value", 400, 102, 460, 112)]
    assert [[c.text for c in r.cells] for r in _group_rows(same_line)] == [["Label", "Value"]]


def _token(data: dict) -> str:
    def b64(obj) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return b64({"alg": "RS256"}) + "." + b64({"data": json.dumps(data), "iss": "NIC"}) + ".c2ln"


def test_einvoice_qr_payload():
    parsed = parse_payload(
        _token(
            {
                "SellerGstin": SUPPLIER,
                "BuyerGstin": BUYER,
                "DocNo": "SG/12",
                "DocTyp": "INV",
                "DocDt": "12/04/2024",
                "TotInvVal": 11800.5,
                "Irn": "ab" * 32,
            }
        )
    )
    assert parsed["vendor_gstin"] == SUPPLIER and parsed["invoice_date"] == "2024-04-12"
    assert parsed["total"] == 11800.5 and parsed["irn"] == "ab" * 32
    assert parse_payload("upi://pay?pa=shop@upi&am=10") is None
    assert parse_payload(_token({"SellerGstin": "24AAACR5055K1ZA"})) == {"document_type": ""}  # bad GSTIN dropped


def test_qr_values_override_ocr_mistakes():
    source = Source.from_text("Acme\nInvoice No: SG/l2\nTotal 11,800.00")
    source.qr = {"invoice_number": "SG/12", "vendor_gstin": SUPPLIER, "total": 11800.0}
    values = read(source).values
    assert values["invoice_number"] == "SG/12" and values["vendor_gstin"] == SUPPLIER


# ---------------------------------------------------------------- rules on the new fields


def test_printed_round_off_satisfies_the_total_check():
    values = {"subtotal": 100.0, "tax_total": 18.0, "round_off": -0.4, "total": 117.6}
    assert _total_matches(values, {"max_round_off": 1.0}, date.today()) == []


def test_gst_type_must_match_the_supply():
    assert (
        _gst_split({"vendor_gstin": SUPPLIER, "buyer_gstin": "24X", "igst": 180, "tax_total": 180}, {}, date.today())[
            0
        ].code
        == "wrong_tax_type"
    )
    assert (
        _gst_split(
            {"vendor_gstin": SUPPLIER, "place_of_supply": "Maharashtra (27)", "cgst": 90, "sgst": 90, "tax_total": 180},
            {},
            date.today(),
        )[0].code
        == "wrong_tax_type"
    )
    assert _gst_split({"cgst": 90, "sgst": 80, "tax_total": 170}, {}, date.today())[0].code == "cgst_sgst_differ"
    assert (
        _gst_split(
            {"vendor_gstin": SUPPLIER, "buyer_gstin": "24X", "cgst": 90, "sgst": 90, "tax_total": 180}, {}, date.today()
        )
        == []
    )


# ---------------------------------------------------------------- real PDFs: digital, scanned, e-invoice QR


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    pytest.importorskip("segno")
    from evaluation.indian_invoices import generate

    out = tmp_path_factory.mktemp("indian_invoices")
    return out, generate(10, out, seed=11)


def test_generated_pdfs_are_read_without_ai(generated):
    from app.extraction.india.source import from_pdf
    from evaluation.indian_benchmark import FIELDS, same

    out, truths = generated
    wrong = []
    for truth in truths:
        values = extract_values(INVOICE, from_pdf((out / truth["file"]).read_bytes()))
        wrong += [(truth["file"], f, values.get(f), truth[f]) for f in FIELDS if not same(f, values.get(f), truth[f])]
    total = len(truths) * len(FIELDS)
    assert len(wrong) <= total * 0.02, wrong  # at least 98% of fields, scans and all 5 layouts included


# ---------------------------------------------------------------- line items and per-rate tax


ITEMS_TEXT = """Desai Machine Tools LLP
Sl No.   Description of Goods        HSN/SAC   Quantity   Rate       GST %   Amount
1        Freight - road transport    9965      72         1,777.74   5%      1,27,997.28
2        LED panel light 15W         9405      92         1,719.50   12%     1,58,194.00
Sub Total   2,86,191.28
CGST   19,037.35
SGST   19,037.35
Grand Total   3,24,265.99
"""


def test_line_items_are_read_by_column():
    from app.extraction.extractor import extract

    values, items = extract(INVOICE, ITEMS_TEXT)
    assert [(i["hsn"], i["qty"], i["rate"], i["gst_rate"], i["amount"]) for i in items] == [
        ("9965", 72.0, 1777.74, 5.0, 127997.28),
        ("9405", 92.0, 1719.5, 12.0, 158194.0),
    ]
    assert items[0]["description"] == "Freight - road transport"
    # every total adds up, but 5% and 12% on these items is 25,383.14 of tax, not 38,074.70
    codes = [i.code for i in validate(INVOICE, values, items=items)]
    assert "tax_rate_mismatch" in codes and "total_mismatch" not in codes


def test_gst_rates_come_from_the_hsn_summary_when_items_have_none():
    from app.extraction.india.items import hsn_rates, read_items, with_rates
    from app.extraction.india.layout import from_text

    text = (
        "Description        HSN     Qty    Amount\nViscose yarn       5510    10     1,000.00\n"
        "Total  1,000.00\nHSN/SAC   Taxable Value   Central Tax   State Tax\n5510   1,000.00   2.5%   2.5%\n"
    )
    rows = from_text(text).rows
    assert with_rates(read_items(rows), hsn_rates(rows))[0]["gst_rate"] == 5.0


def test_item_rules():
    from app.extraction.rules import _item_rates, _items_add_up

    items = [{"amount": 1000.0, "gst_rate": 18.0}, {"amount": 500.0, "gst_rate": 5.0}]
    ok = {"tax_total": 205.0, "subtotal": 1500.0, "line_items": items}
    assert _item_rates(ok, {"tolerance": 1.0}, date.today()) == []
    assert _items_add_up(ok, {"tolerance": 1.0}, date.today()) == []
    assert _item_rates({**ok, "tax_total": 270.0}, {"tolerance": 1.0}, date.today())[0].code == "tax_rate_mismatch"
    assert _items_add_up({**ok, "subtotal": 1600.0}, {"tolerance": 1.0}, date.today())[0].code == "items_mismatch"
    unrated = {**ok, "line_items": [{"amount": 1000.0, "gst_rate": None}]}
    assert _item_rates(unrated, {}, date.today()) == []  # no rate printed: nothing to check against


def test_each_line_must_be_quantity_times_rate():
    from app.extraction.rules import _line_amounts

    def check(**item):
        return _line_amounts({"line_items": [{"description": "Cotton yarn", **item}]}, {}, date.today())

    assert check(qty=10, rate=450.0, amount=4500.0) == []
    assert check(qty=10, rate=450.0, discount=200.0, amount=4300.0) == []  # discount in rupees
    assert check(qty=10, rate=450.0, discount_pct=10.0, amount=4050.0) == []  # discount in per cent
    assert check(qty=10, rate=450.0, gst_rate=18.0, amount=5310.0) == []  # amount column includes GST
    assert check(qty=3, rate=33.33, amount=100.0) == []  # rate printed rounded, line rounded to the rupee
    assert check(qty=None, rate=450.0, amount=4500.0) == []  # nothing to check against
    assert check(qty=0.125, rate=4000.0, amount=500.0) == []  # 3-decimal quantity (kg) kept exactly
    assert check(qty="12.345", rate=850.0, amount=10493.25) == []
    assert check(qty=1, rate=100.5, amount=101.0) == []  # rounded half up, not to the even rupee
    assert check(qty=5, rate=0.5, amount=3.0) == []
    assert check(qty=10, rate=118.0, gst_rate=18.0, amount=1000.0) == []  # rate includes GST, amount doesn't
    assert check(qty=10, rate=500.0, discount=10.0, amount=4500.0) == []  # "Disc" figures are per cent
    [problem] = check(qty=10, rate=450.0, amount=4850.0)  # one digit misread
    assert problem.code == "line_amount_mismatch"
    assert problem.message == "Line 1 (Cotton yarn): 10 x 450.00 = 4,500.00, but the amount reads 4,850.00"


def test_quantities_and_rates_keep_every_printed_decimal():
    from app.extraction.extractor import extract

    text = (
        "Description        HSN     Qty      Rate       Amount\n"
        "Cotton yarn        5205    0.125    4,000.00   500.00\n"
        "Viscose yarn       5510    12.345   41.1856    508.43\n"
        "Sub Total   1,008.43\nIGST   50.42\nGrand Total   1,058.85\n"
    )
    _values, items = extract(INVOICE, text)
    assert [(i["qty"], i["rate"]) for i in items] == [(0.125, 4000.0), (12.345, 41.1856)]


def test_a_discount_column_is_read_and_never_taken_for_the_amount():
    from app.extraction.extractor import extract

    text = (
        "Description        HSN     Qty    Rate      Disc %   Amount\n"
        "Polyester fabric   5407    10     500.00    10%      4,500.00\n"
        "Viscose yarn       5510    4      250.00    0        1,000.00\n"
        "Sub Total   5,500.00\nIGST   275.00\nGrand Total   5,775.00\n"
    )
    values, items = extract(INVOICE, text)
    assert [(i["qty"], i["rate"], i["amount"], i.get("discount_pct")) for i in items] == [
        (10.0, 500.0, 4500.0, 10.0),
        (4.0, 250.0, 1000.0, None),
    ]
    assert "line_amount_mismatch" not in [i.code for i in validate(INVOICE, values, items=items)]


def test_excel_export_has_a_line_items_sheet():
    import io

    from openpyxl import load_workbook

    from app.extraction.export import to_xlsx

    values = {"invoice_number": "SG/1", "vendor_name": "=HYPERLINK(1)", "vendor_gstin": SUPPLIER}
    data = to_xlsx(
        INVOICE,
        [("a.pdf", values, None)],
        [[{"description": "Yarn", "hsn": "5510", "qty": 2, "rate": 50.0, "gst_rate": 5.0, "amount": 100.0}]],
    )
    sheet = load_workbook(io.BytesIO(data))["Line items"]
    assert [c.value for c in sheet[2]] == ["SG/1", "=HYPERLINK(1)", SUPPLIER, "Yarn", "5510", 2, 50, 5, 100, "a.pdf"]
    assert sheet["B2"].data_type == "s"  # a formula-looking vendor name stays plain text


# ---------------------------------------------------------------- lessons from real invoices (real_invoices.py)


def test_real_world_value_formats():
    assert words_to_amount("Six Thousand One Hundred Fifty-three Point Six Five only") == 6153.65  # Amazon
    assert parse_date("8/29/2021") == "2021-08-29"  # LinkedIn: only a month-first reading is a real date
    assert parse_date("05/09/2026") == "2026-09-05"  # ambiguous dates stay day-first (Indian)
    assert repair_gstin("06AAGCE1154J17S") == "06AAGCE1154J1ZS"  # OCR read the fixed 'Z' as 7
    from app.extraction.values import gstin_is_valid

    assert gstin_is_valid("9917SGP29002OSR")  # foreign online-service supplier (OIDAR) format


def test_ocr_glue_and_quantities():
    assert amounts_in("50,583.451,01,166.90") == [50583.45, 101166.9]
    assert amounts_in("Grand Total | 1.00 Pcs. | 28,350.00") == [28350.0]
    assert amounts_in("Total 1,792.00 Sqft 3,72,408.00") == [372408.0]


def test_tax_in_a_sentence_is_not_a_tax_label():
    text = "Subtotal: 2,400.00\nGST: 18%   432.00\nYou'll pay 2,832.00 each month (tax included)   Balance: 0.00\n"
    assert read(Source.from_text(text)).values["tax_total"] == 432.0


def test_labels_and_address_lines_are_not_party_names():
    from app.extraction.india.reader import _name_like

    for text in (
        "Bill From / Ship From",
        "Reference No. & Date.",
        "Due Date",
        "Address",
        "72, Gurugram",
        "D-64,SPAZE PRIVY",
        "S.A.C Code",
    ):
        assert not _name_like(text), text
    assert _name_like("Microsoft Corporation (India) Private Limited")


# ---------------------------------------------------------------- vendor memory


def _vendor_layout(ref, total, extra_line=""):
    from app.extraction.india.layout import from_text

    return from_text(
        f"Acme Cloud Services\nPayment Ref: {ref}\n{extra_line}\nCharges      1,000.00\n"
        f"Amt to be paid      INR {total}\n"
    )


def test_vendor_memory_learns_unknown_wordings():
    from app.extraction.india import memory

    template = memory.merge(
        None,
        memory.learn(
            _vendor_layout("E0400G0SDF", "1,180.00"),
            {"vendor_name": "Acme Cloud Services Pvt Ltd", "invoice_number": "E0400G0SDF", "total": 1180.0},
        ),
    )
    read_back = memory.apply(template, _vendor_layout("E0400H8IAU", "2,360.00", "Order 677"))
    assert read_back["invoice_number"] == "E0400H8IAU" and read_back["total"] == 2360.0
    assert read_back["vendor_name"] == "Acme Cloud Services Pvt Ltd"


def test_vendor_memory_never_learns_from_unsafe_positions():
    from app.extraction.india import memory
    from app.extraction.india.layout import from_text

    # '677' appears inside an amount and as a token: only the whole token is a match.
    layout = from_text("Shop No B9 Nirvana Courtyard   677\nTotal   1,36,677.00\n")
    learned = memory.learn(layout, {"invoice_number": "677"})["fields"]
    assert learned.get("invoice_number", {}).get("anchor") != "total"  # here: nothing trustworthy to learn from
    # an amount printed twice: never learned from the unit ('12 pcs') or a bare position, only from a label
    twice = from_text("12 pcs   500.00\nSomething   500.00\n")
    learned = memory.learn(twice, {"subtotal": 500.0})["fields"]["subtotal"]
    assert learned["anchor"] == "something" and learned["where"] == "right"
    only_unit = from_text("12 pcs   500.00\n")
    assert "subtotal" not in memory.learn(only_unit, {"subtotal": 500.0})["fields"]


def test_vendor_memory_checks_the_shape_of_invoice_numbers():
    from app.extraction.india import memory

    template = {
        "fields": {
            "invoice_number": {
                "anchor": "invoice",
                "where": "right",
                "x": 0.5,
                "y": 0.2,
                "page": "first",
                "shape": "9999-99-A-9999",
            }
        }
    }
    from app.extraction.india.layout import from_text

    assert "invoice_number" not in memory.apply(template, from_text("Invoice   Net2source\n"))
    assert memory.apply(template, from_text("Invoice   2021-22-D-0152\n"))["invoice_number"] == "2021-22-D-0152"


# ---------------------------------------------------------------- confidence and evidence


def test_every_value_carries_confidence_source_and_where_it_was_found():
    from app.extraction.extractor import extract_detailed

    result = extract_detailed(
        INVOICE,
        TEMPLATE.format(
            supplier_line="KRISHNA TRADERS",
            supplier=SUPPLIER,
            buyer=BUYER,
            n=77,
            supplier_name="KRISHNA TRADERS",
            number_label="Invoice No.",
            date_label="Dated",
            buyer_label="Buyer (Bill to)",
            sub_label="Taxable Value",
            igst_label="IGST",
            total_label="Grand Total",
        ),
    )
    total = result.evidence["total"]
    assert total["source"] == "rules" and total["confidence"] >= 0.9
    assert total["page"] == 1 and "Grand Total" in total["snippet"] and len(total["box"]) == 4
    assert "CGST" not in result.evidence  # no value, no evidence


def test_qr_values_are_marked_as_coming_from_the_qr():
    from app.extraction.extractor import extract_detailed

    source = Source.from_text("Acme\nInvoice No: SG/l2\nTotal 11,800.00")
    source.qr = {"invoice_number": "SG/12", "vendor_gstin": SUPPLIER}
    evidence = extract_detailed(INVOICE, source).evidence
    assert evidence["invoice_number"]["source"] == "qr" and evidence["invoice_number"]["confidence"] == 1.0
