"""Vendor directory: suppliers by GSTIN with counts, totals, aliases and vendor memory; rename and forget."""

from tests.factories import make_pdf
from tests.integration.test_extraction_api import VENDOR_INVOICE, extract, upload

GSTIN = "24AAACR5055K1ZD"


def _invoice(api, ref: str, total: str, name_line: str = "Acme Cloud Services Pvt Ltd") -> str:
    text = VENDOR_INVOICE.format(ref=ref, date="07/10/2026", sub="10,000.00", tax="1,800.00", total=total)
    return upload(api, make_pdf([text.replace("Acme Cloud Services Pvt Ltd", name_line)]), f"{ref}.pdf")


def _approve(api, doc: str, ref: str, total: float) -> None:
    patch = {
        "invoice_number": ref,
        "total": total,
        "subtotal": total - 1800.0,
        "tax_total": 1800.0,
        "buyer_name": "Tapi Fabrics Pvt Ltd",
        "invoice_date": "2026-10-07",
    }
    assert api.patch(f"/api/v1/documents/{doc}/extraction", json={"values": patch}).status_code == 200
    assert api.post(f"/api/v1/documents/{doc}/extraction/approve").status_code == 200


def test_directory_counts_invoices_totals_aliases_and_memory(api):
    first = _invoice(api, "E1", "11,800.00")
    extract(api, first)
    _approve(api, first, "E1", 11800.0)
    second = _invoice(api, "E2", "11,800.00", name_line="ACME CLOUD SERVICES PRIVATE LIMITED")
    extract(api, second)

    vendors = api.get(f"/api/v1/workspaces/{api.workspace_id}/vendors").json()
    assert len(vendors) == 1
    vendor = vendors[0]
    assert vendor["gstin"] == GSTIN and vendor["invoices"] == 2 and vendor["approved"] == 1
    assert vendor["approved_total"] == 11800.0 and vendor["last_invoice_date"] == "2026-10-07"
    assert vendor["memory_samples"] == 1 and "invoice_number" in vendor["memory_fields"]

    invoices = api.get(f"/api/v1/workspaces/{api.workspace_id}/vendors/{GSTIN}/invoices").json()
    assert {i["invoice_number"] for i in invoices} >= {"E1"} and len(invoices) == 2


def test_rename_is_used_on_the_next_invoice_and_forget_clears_memory(api):
    doc = _invoice(api, "E1", "11,800.00")
    extract(api, doc)
    _approve(api, doc, "E1", 11800.0)
    renamed = api.put(f"/api/v1/workspaces/{api.workspace_id}/vendors/{GSTIN}/name", json={"name": "Acme Cloud"})
    assert renamed.status_code == 204
    nxt = _invoice(api, "E2", "2,360.00")
    assert extract(api, nxt)["values"]["vendor_name"] == "Acme Cloud"

    assert api.delete(f"/api/v1/workspaces/{api.workspace_id}/vendors/{GSTIN}/memory").status_code == 204
    assert api.delete(f"/api/v1/workspaces/{api.workspace_id}/vendors/{GSTIN}/memory").status_code == 404
    third = _invoice(api, "E3", "2,360.00")
    assert extract(api, third)["vendor_memory"] is None


def test_members_cannot_rename_or_forget_and_other_firms_see_nothing(api, make_tenant):
    doc = _invoice(api, "E1", "11,800.00")
    extract(api, doc)
    member = make_tenant("vendor-member")
    added = api.post(f"/api/v1/organizations/{api.org_id}/members", json={"email": member.email})
    assert added.status_code == 201
    ws = api.workspace_id
    assert member.get(f"/api/v1/workspaces/{ws}/vendors").status_code == 200
    assert member.put(f"/api/v1/workspaces/{ws}/vendors/{GSTIN}/name", json={"name": "X"}).status_code == 403
    assert member.delete(f"/api/v1/workspaces/{ws}/vendors/{GSTIN}/memory").status_code == 403

    outsider = make_tenant("vendor-outsider")
    assert outsider.get(f"/api/v1/workspaces/{ws}/vendors").status_code == 404
    assert outsider.get(f"/api/v1/workspaces/{ws}/vendors/{GSTIN}/invoices").status_code == 404
    assert outsider.get(f"/api/v1/workspaces/{outsider.workspace_id}/vendors").json() == []
    assert api.get(f"/api/v1/workspaces/{ws}/vendors/NOT-A-GSTIN/invoices").status_code == 422
