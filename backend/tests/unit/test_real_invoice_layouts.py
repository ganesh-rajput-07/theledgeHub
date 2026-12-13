"""Real-world invoice layouts, read end to end as a customer uploads them: photo -> PDF -> OCR -> reader (+ QR).

Each fixture is a sample invoice image found in the wild, chosen for a layout the generated benchmark doesn't have:
- tally-einvoice.jpg: TallyPrime e-invoice. Signed QR, IRN wrapped over two lines, CGST/SGST printed inside the
  items table above an HSN summary whose 'Taxable / Value' heading spans two lines.
- eight-items-two-line-header.png: 'GST' heading over '% | Amt.', separate Taxable and Total columns, and a
  'Sub-Total' row holding four column totals.
- discount-and-tax-columns.jpeg: Amount, Discount and Taxable Value columns, 'CGST / SGST / IGST' over
  'Rate Amount', a UOM column, empty Freight rows and an empty 'Invoice No:' field.
- tax-percent-column.png: a bare 'Tax' column holding the GST %, and a 'Client ID' box that is not the buyer.
"""

from pathlib import Path

import pytest

from app.documents.pdf_tools import image_to_pdf
from app.extraction.extractor import extract
from app.extraction.india.source import from_pdf
from app.extraction.schema import INVOICE, validate

FIXTURES = Path(__file__).parent.parent / "fixtures" / "invoices"


def _read(name: str) -> tuple[dict, list[dict]]:
    return extract(INVOICE, from_pdf(image_to_pdf((FIXTURES / name).read_bytes())))


def _lines(items: list[dict]) -> list[tuple]:
    return [(i["hsn"], i["qty"], i["rate"], i["gst_rate"], i["amount"]) for i in items]


@pytest.fixture(scope="module")
def tally():
    pytest.importorskip("zxingcpp")
    return _read("tally-einvoice.jpg")


def test_tally_einvoice(tally):
    values, items = tally
    assert values["vendor_name"] == "Surabhi Hardwares, Bangalore"
    assert values["buyer_name"] == "Kiran Enterprises"
    assert values["buyer_gstin"] == "29AAFFC8126N1ZZ"
    assert values["invoice_number"] == "SHB/456/20"
    assert values["invoice_date"] == "2020-12-20"
    assert values["irn"] == "fef1df90406b928db26a62f816debc9bb5256d9375e60dc4226653cc23a8c595"
    assert values["place_of_supply"] == "Karnataka (29)"
    assert (values["subtotal"], values["cgst"], values["sgst"], values["tax_total"], values["total"]) == (
        3500.0, 315.0, 315.0, 630.0, 4130.0,
    )  # fmt: skip
    assert _lines(items) == [("1005", 7.0, 500.0, 18.0, 3500.0)]
    # This sample's supplier GSTIN is itself invalid (also in its QR): kept as printed and flagged, nothing else.
    assert values["vendor_gstin"] == "29AACCT3705E000"
    assert {i.code for i in validate(INVOICE, values, items=items)} == {"invalid_gstin"}


def test_two_line_header_and_column_totals():
    values, items = _read("eight-items-two-line-header.png")
    assert (values["vendor_name"], values["invoice_number"], values["invoice_date"]) == (
        "SUNRISE ENTERPRISE", "Inv-5", "2025-01-10",
    )  # fmt: skip
    assert (values["subtotal"], values["cgst"], values["sgst"], values["round_off"], values["total"]) == (
        32898.0, 2563.92, 2563.92, 0.16, 38026.0,
    )  # fmt: skip
    assert values["place_of_supply"] == "Delhi (07)"
    assert _lines(items) == [
        ("1495", 2.0, 10.0, 12.0, 20.0),
        ("1256", 8.0, 590.0, 12.0, 4720.0),
        ("1258", 2.0, 630.0, 12.0, 1260.0),
        ("4589", 9.0, 520.0, 18.0, 4680.0),
        ("4587", 5.0, 420.0, 12.0, 2100.0),
        ("1248", 9.0, 570.0, 12.0, 5130.0),
        ("1256", 12.0, 999.0, 18.0, 11988.0),
        ("2536", 4.0, 750.0, 18.0, 3000.0),
    ]
    assert items[0]["description"] == "Best Ball Pen"
    # Only the masked supplier GSTIN is flagged: every line, rate and total adds up.
    assert {i.code for i in validate(INVOICE, values, items=items)} == {"invalid_gstin"}


def test_discount_and_tax_sub_columns():
    values, items = _read("discount-and-tax-columns.jpeg")
    assert values.get("invoice_number") is None  # 'Invoice No:' is left blank on this template
    assert (values["subtotal"], values["cgst"], values["sgst"], values["tax_total"], values["total"]) == (
        87100.0, 7839.0, 7839.0, 15678.0, 102778.0,
    )  # fmt: skip
    assert _lines(items) == [
        ("8517", 5.0, 5000.0, 18.0, 23000.0),
        ("8544", 3.0, 3200.0, 18.0, 8600.0),
        ("8471", 7.0, 4500.0, 18.0, 29500.0),
        ("8528", 2.0, 6000.0, 18.0, 11000.0),
        ("8504", 4.0, 4000.0, 18.0, 15000.0),
    ]  # the taxable value is the line's amount; 'PCS' is not part of the description; empty rows are dropped
    assert [i["description"] for i in items] == ["Product A", "Product B", "Product C", "Product D", "Product E"]
    assert [i.get("discount") for i in items] == [2000.0, 1000.0, 2000.0, 1000.0, 1000.0]


def test_tax_percent_column_and_buyer_block():
    values, items = _read("tax-percent-column.png")
    assert values["buyer_name"] == "CS COMPUTERS"
    assert (values["invoice_number"], values["invoice_date"]) == ("INV/19-20/111", "2019-11-26")
    assert (values["subtotal"], values["tax_total"], values["round_off"], values["total"]) == (
        599.0, 107.82, 0.18, 707.0,
    )  # fmt: skip
    assert [(i["qty"], i["gst_rate"], i["amount"]) for i in items] == [(1.0, 18.0, 599.0)]
