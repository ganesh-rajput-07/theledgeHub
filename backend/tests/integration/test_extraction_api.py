import io

import fitz
import openpyxl
import pytest

from tests.factories import make_invoice_pdf, make_pdf


def upload(api, pdf: bytes, name: str = "inv.pdf") -> str:
    response = api.post(
        f"/api/v1/workspaces/{api.workspace_id}/documents", files={"file": (name, pdf, "application/pdf")}
    )
    assert response.status_code == 202, response.text
    return response.json()["document_id"]


def upload_response(api, data: bytes, name: str = "doc.pdf", mime: str = "application/pdf") -> dict:
    response = api.post(f"/api/v1/workspaces/{api.workspace_id}/documents", files={"file": (name, data, mime)})
    assert response.status_code == 202, response.text
    return response.json()


def extract(api, doc_id: str, **body):
    response = api.post(f"/api/v1/documents/{doc_id}/extraction", json=body)
    assert response.status_code == 202, response.text
    # TestClient runs background tasks before returning, so the run has finished.
    return api.get(f"/api/v1/documents/{doc_id}/extraction").json()


@pytest.mark.parametrize("seed, scanned", [(1, False), (2, False), (3, True), (5, True)])
def test_invoice_values_are_read_and_valid(api, seed, scanned):
    pdf, truth = make_invoice_pdf(seed, scanned)
    result = extract(api, upload(api, pdf))
    values = result["values"]
    assert result["status"] == "needs_review", result
    assert result["issues"] == [], result["issues"]
    for key in ("vendor_name", "vendor_gstin", "buyer_name", "buyer_gstin", "invoice_number", "invoice_date"):
        assert values[key] == truth[key], key
    for key in ("subtotal", "tax_total", "total"):
        assert abs(values[key] - truth[key]) <= 0.02, key
    assert [round(i["amount"], 2) for i in result["line_items"]] == [line["amount"] for line in truth["lines"]]


def test_wrong_total_is_flagged_and_blocks_approval(api):
    truth = make_invoice_pdf(4)[1]
    # Print a total that does not add up.
    import random

    from evaluation.invoices import draw, make_invoice

    invoice = make_invoice(4, random.Random(4))
    invoice["total"] += 500
    doc = draw(invoice, 4 % 3)
    doc_id = upload(api, doc.tobytes())
    result = extract(api, doc_id)
    assert [i["code"] for i in result["issues"]] == ["total_mismatch"]
    blocked = api.post(f"/api/v1/documents/{doc_id}/extraction/approve")
    assert blocked.status_code == 409 and "total" in blocked.json()["detail"].lower()

    # The reviewer fixes the number; the problem disappears and approval works.
    fixed = api.patch(f"/api/v1/documents/{doc_id}/extraction", json={"values": {"total": truth["total"]}})
    assert fixed.json()["issues"] == []
    assert api.post(f"/api/v1/documents/{doc_id}/extraction/approve").json()["status"] == "approved"


def test_editing_an_approved_extraction_reopens_review(api):
    pdf, _ = make_invoice_pdf(1)
    doc_id = upload(api, pdf)
    extract(api, doc_id)
    assert api.post(f"/api/v1/documents/{doc_id}/extraction/approve").json()["status"] == "approved"
    edited = api.patch(f"/api/v1/documents/{doc_id}/extraction", json={"values": {"invoice_number": "X-1"}}).json()
    assert edited["status"] == "needs_review" and edited["reviewed_at"] is None
    assert edited["values"]["invoice_number"] == "X-1"


def test_duplicate_invoice_is_detected_across_documents(api):
    pdf, _ = make_invoice_pdf(1)
    first, second = upload(api, pdf, "a.pdf"), upload(api, pdf, "b.pdf")
    assert extract(api, first)["issues"] == []
    issues = extract(api, second)["issues"]
    assert [i["code"] for i in issues] == ["duplicate"] and "a.pdf" in issues[0]["message"]


def test_the_same_file_uploaded_again_is_reported_and_flagged_even_without_an_invoice_number(api):
    pdf = make_pdf(["Delivery challan\nGoods sent for job work, no invoice number on this page."])
    first = upload(api, pdf, "challan.pdf")
    response = api.post(
        f"/api/v1/workspaces/{api.workspace_id}/documents", files={"file": ("challan (1).pdf", pdf, "application/pdf")}
    ).json()
    assert response["duplicate_of"]["document_id"] == first and response["duplicate_of"]["filename"] == "challan.pdf"
    assert response["message"] == "Same file as challan.pdf, already uploaded"
    assert upload_response(api, make_pdf(["Something else entirely"]))["duplicate_of"] is None

    assert "duplicate" not in [i["code"] for i in extract(api, first)["issues"]]
    issues = extract(api, response["document_id"])["issues"]
    assert {"code": "duplicate", "message": "Same file as challan.pdf, uploaded again"}.items() <= next(
        i for i in issues if i["code"] == "duplicate"
    ).items()


def test_only_the_later_copy_is_called_uploaded_again_whatever_the_order(api):
    pdf = make_pdf(["Delivery challan\nGoods sent for job work, no invoice number on this page."])
    original, copy = upload(api, pdf, "original.pdf"), upload(api, pdf, "copy.pdf")
    flagged = [i["message"] for i in extract(api, copy)["issues"] if i["code"] == "duplicate"]
    assert flagged == []  # the original hasn't been extracted yet
    assert [i for i in extract(api, original)["issues"] if i["code"] == "duplicate"] == []  # extracted after the copy
    patch = {"values": {"buyer_name": "Edited later"}}
    assert api.patch(f"/api/v1/documents/{original}/extraction", json=patch).status_code == 200
    assert [
        i for i in api.get(f"/api/v1/documents/{original}/extraction").json()["issues"] if i["code"] == "duplicate"
    ] == []
    assert api.patch(f"/api/v1/documents/{copy}/extraction", json=patch).status_code == 200
    issues = api.get(f"/api/v1/documents/{copy}/extraction").json()["issues"]
    assert [i["message"] for i in issues if i["code"] == "duplicate"] == ["Same file as original.pdf, uploaded again"]


def test_a_photo_sent_twice_is_the_same_file_and_other_firms_never_match(api, make_tenant):
    with fitz.open(stream=make_invoice_pdf(1)[0], filetype="pdf") as d:
        png = d[0].get_pixmap(dpi=100).tobytes("png")
    first = upload_response(api, png, "IMG_1.png", "image/png")
    again = upload_response(api, png, "IMG_1 copy.png", "image/png")  # its PDF conversion differs every time
    assert first["duplicate_of"] is None and again["duplicate_of"]["document_id"] == first["document_id"]

    other = make_tenant("same-file-elsewhere")
    assert upload_response(other, png, "IMG_1.png", "image/png")["duplicate_of"] is None


def test_model_that_returns_garbage_falls_back_to_rules(api):
    provider = api.post(
        f"/api/v1/organizations/{api.org_id}/providers",
        json={"provider": "mock", "label": "mock", "default_model": "mock-1"},
    ).json()["id"]
    pdf, truth = make_invoice_pdf(2)
    result = extract(api, upload(api, pdf), provider_id=provider, model="mock-1")
    assert result["status"] == "needs_review" and result["values"]["invoice_number"] == truth["invoice_number"]


def test_request_validation(api):
    doc_id = upload(api, make_invoice_pdf(1)[0])
    base = f"/api/v1/documents/{doc_id}/extraction"
    assert api.post(base, json={"schema_key": "nope"}).status_code == 422
    assert api.post(base, json={"model": "x"}).status_code == 422  # model without provider
    assert api.get(base).status_code == 404  # nothing run yet
    other_provider = "00000000-0000-0000-0000-000000000000"
    assert api.post(base, json={"provider_id": other_provider, "model": "x"}).status_code == 404


def test_document_without_invoice_fields_needs_review_with_missing_issues(api):
    result = extract(api, upload(api, make_pdf(["Minutes of the staff meeting. Nothing financial here."])))
    assert result["status"] == "needs_review"
    assert {i["code"] for i in result["issues"]} >= {"missing"}


def test_list_and_excel_export_contain_approved_only(api):
    approved, pending = upload(api, make_invoice_pdf(1)[0], "ok.pdf"), upload(api, make_invoice_pdf(2)[0], "wait.pdf")
    extract(api, approved)
    extract(api, pending)
    api.post(f"/api/v1/documents/{approved}/extraction/approve")
    ws = f"/api/v1/workspaces/{api.workspace_id}/extractions"
    assert {e["filename"] for e in api.get(ws).json()} == {"ok.pdf", "wait.pdf"}
    assert [e["filename"] for e in api.get(ws, params={"status": "approved"}).json()] == ["ok.pdf"]

    response = api.get(f"{ws}/export")
    assert response.status_code == 200 and "spreadsheetml" in response.headers["content-type"]
    sheet = openpyxl.load_workbook(io.BytesIO(response.content)).active
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[0][:3] == ("Vendor name", "Vendor GSTIN", "Buyer name")
    assert len(rows) == 2 and rows[1][-2] == "ok.pdf"
    assert isinstance(rows[1][rows[0].index("Total")], float)


def test_other_tenant_gets_404_on_every_extraction_route(api, make_tenant):
    doc_id = upload(api, make_invoice_pdf(1)[0])
    extract(api, doc_id)
    intruder = make_tenant("mallory")
    base = f"/api/v1/documents/{doc_id}/extraction"
    ws = f"/api/v1/workspaces/{api.workspace_id}/extractions"
    attempts = [
        intruder.get(base),
        intruder.post(base, json={}),
        intruder.patch(base, json={"values": {"total": 1}}),
        intruder.post(f"{base}/approve"),
        intruder.get(ws),
        intruder.get(f"{ws}/export"),
    ]
    assert [r.status_code for r in attempts] == [404] * len(attempts)
    assert api.get(base).json()["status"] == "needs_review"


def test_deleting_the_document_removes_its_extraction(api):
    doc_id = upload(api, make_invoice_pdf(1)[0])
    extract(api, doc_id)
    assert api.delete(f"/api/v1/documents/{doc_id}").status_code == 204
    assert api.get(f"/api/v1/workspaces/{api.workspace_id}/extractions").json() == []


def test_corrections_are_audited_with_before_and_after(api):
    pdf, _ = make_invoice_pdf(2)
    doc_id = upload(api, pdf)
    extract(api, doc_id)
    original_number = api.get(f"/api/v1/documents/{doc_id}/extraction").json()["values"]["invoice_number"]

    api.patch(f"/api/v1/documents/{doc_id}/extraction", json={"values": {"invoice_number": "INV-FIXED-1"}})
    api.patch(f"/api/v1/documents/{doc_id}/extraction", json={"values": {"invoice_number": "INV-FIXED-1"}})  # no-op

    entries = api.get(f"/api/v1/organizations/{api.org_id}/audit-logs", params={"action": "extraction.update"}).json()
    assert len(entries) == 1  # an edit that changes nothing is not logged
    entry = entries[0]
    assert entry["actor_email"] == api.email and entry["target_id"] == doc_id
    assert entry["details"]["changes"] == {"invoice_number": {"from": original_number, "to": "INV-FIXED-1"}}


VENDOR_INVOICE = """Acme Cloud Services Pvt Ltd
GSTIN 24AAACR5055K1ZD
Payment Ref: {ref}            Statement Date: {date}
Sold-To
Tapi Fabrics Pvt Ltd
Charges                          {sub}
IGST 18%                         {tax}
Amt to be paid                   INR {total}
"""


def test_approving_teaches_vendor_memory_for_the_next_invoice(api):
    """'Payment Ref' and 'Amt to be paid' are not wordings the rules know. After one corrected, approved invoice,
    the next invoice from the same vendor GSTIN is read with the learned layout."""
    first = upload(
        api,
        make_pdf(
            [
                VENDOR_INVOICE.format(
                    ref="E0400G0SDF", date="07/10/2026", sub="10,000.00", tax="1,800.00", total="11,800.00"
                )
            ]
        ),
        "a.pdf",
    )
    result = extract(api, first)
    assert result["values"]["invoice_number"] != "E0400G0SDF" and result["vendor_memory"] is None
    patch = {
        "invoice_number": "E0400G0SDF",
        "total": 11800.0,
        "subtotal": 10000.0,
        "tax_total": 1800.0,
        "buyer_name": "Tapi Fabrics Pvt Ltd",
        "invoice_date": "2026-10-07",
    }
    assert api.patch(f"/api/v1/documents/{first}/extraction", json={"values": patch}).status_code == 200
    approved = api.post(f"/api/v1/documents/{first}/extraction/approve")
    assert approved.status_code == 200, approved.text

    second = upload(
        api,
        make_pdf(
            [
                VENDOR_INVOICE.format(
                    ref="E0400H8IAU", date="07/12/2026", sub="1,58,400.00", tax="28,512.00", total="1,86,912.00"
                )
            ]
        ),
        "b.pdf",
    )
    result = extract(api, second)
    values = result["values"]
    assert result["vendor_memory"] == 1
    assert values["invoice_number"] == "E0400H8IAU"
    assert values["invoice_date"] == "2026-12-07"
    assert (values["subtotal"], values["total"]) == (158400.0, 186912.0)


def test_vendor_memory_is_not_shared_between_organizations(api, make_tenant):
    pdf = make_pdf([VENDOR_INVOICE.format(ref="E1", date="07/10/2026", sub="10.00", tax="1.80", total="11.80")])
    doc = upload(api, pdf, "a.pdf")
    extract(api, doc)
    api.patch(
        f"/api/v1/documents/{doc}/extraction",
        json={
            "values": {
                "invoice_number": "E1",
                "total": 11.8,
                "subtotal": 10.0,
                "tax_total": 1.8,
                "buyer_name": "X",
                "invoice_date": "2026-10-07",
            }
        },
    )
    assert api.post(f"/api/v1/documents/{doc}/extraction/approve").status_code == 200

    other = make_tenant("memory-other")
    response = other.post(
        f"/api/v1/workspaces/{other.workspace_id}/documents", files={"file": ("b.pdf", pdf, "application/pdf")}
    )
    other_doc = response.json()["document_id"]
    other.post(f"/api/v1/documents/{other_doc}/extraction", json={})
    assert other.get(f"/api/v1/documents/{other_doc}/extraction").json()["vendor_memory"] is None


def test_evidence_is_returned_and_corrections_are_marked_manual(api):
    pdf, _truth = make_invoice_pdf(1)
    doc = upload(api, pdf)
    result = extract(api, doc)
    evidence = result["evidence"]
    assert evidence["total"]["page"] == 1 and evidence["total"]["source"] == "rules"
    assert 0 < evidence["invoice_number"]["confidence"] <= 1
    corrected = api.patch(f"/api/v1/documents/{doc}/extraction", json={"values": {"invoice_number": "FIXED-1"}})
    after = corrected.json()["evidence"]
    assert after["invoice_number"] == {"confidence": 1.0, "source": "manual"}
    assert after["total"] == evidence["total"]  # untouched fields keep their evidence


def test_history_keeps_every_run_and_every_decision(api):
    pdf, truth = make_invoice_pdf(1)
    doc = upload(api, pdf)
    first = extract(api, doc)
    api.patch(f"/api/v1/documents/{doc}/extraction", json={"values": {"invoice_number": "CORRECTED-1"}})
    assert api.post(f"/api/v1/documents/{doc}/extraction/approve").status_code == 200
    extract(api, doc)  # re-running starts a new run; the first stays as it was

    history = api.get(f"/api/v1/documents/{doc}/extraction/history").json()
    assert [e["action"] for e in history["events"]][::-1] == ["extracted", "corrected", "approved", "extracted"]
    corrected = next(e for e in history["events"] if e["action"] == "corrected")
    assert corrected["changes"]["invoice_number"] == {"from": truth["invoice_number"], "to": "CORRECTED-1"}
    assert corrected["user_email"] == api.email
    assert len(history["runs"]) == 2
    oldest = history["runs"][-1]
    assert oldest["values"] == first["values"] and oldest["engine"] == "rules" and oldest["schema_version"]


def test_reject_needs_a_reason_is_never_exported_and_editing_reopens(api):
    pdf, _truth = make_invoice_pdf(2)
    doc = upload(api, pdf)
    extract(api, doc)
    assert api.post(f"/api/v1/documents/{doc}/extraction/reject", json={"reason": " "}).status_code == 409
    rejected = api.post(f"/api/v1/documents/{doc}/extraction/reject", json={"reason": "Another client's bill"})
    assert rejected.json()["status"] == "rejected"

    exceptions = api.get(f"/api/v1/workspaces/{api.workspace_id}/extractions", params={"status": "exceptions"})
    assert [e["document_id"] for e in exceptions.json()] == [doc]
    book = openpyxl.load_workbook(
        io.BytesIO(api.get(f"/api/v1/workspaces/{api.workspace_id}/extractions/export").content)
    )
    assert book.active.max_row == 1  # header only: rejected invoices are never exported

    reopened = api.patch(f"/api/v1/documents/{doc}/extraction", json={"values": {"invoice_number": "X-1"}})
    assert reopened.json()["status"] == "needs_review"
    events = api.get(f"/api/v1/documents/{doc}/extraction/history").json()["events"]
    assert next(e for e in events if e["action"] == "rejected")["note"] == "Another client's bill"


def test_history_is_private_to_the_organization(api, make_tenant):
    pdf, _truth = make_invoice_pdf(1)
    doc = upload(api, pdf)
    extract(api, doc)
    other = make_tenant("history-other")
    assert other.get(f"/api/v1/documents/{doc}/extraction/history").status_code == 404
    assert other.post(f"/api/v1/documents/{doc}/extraction/reject", json={"reason": "x"}).status_code == 404
