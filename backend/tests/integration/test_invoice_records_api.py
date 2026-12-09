"""The typed `invoices` rows follow every change to an invoice extraction, with exact NUMERIC money."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.database.session import SessionLocal
from app.models import Invoice
from tests.integration.test_export_api import INVOICES, TRUTH
from tests.integration.test_extraction_api import extract, upload


def _row(doc: str) -> tuple[Invoice | None, list]:
    with SessionLocal() as db:
        invoice = db.scalar(select(Invoice).where(Invoice.document_id == uuid.UUID(doc)))
        return invoice, [(line.hsn, line.gst_rate, line.amount) for line in invoice.lines] if invoice else []


def test_the_typed_row_follows_extraction_correction_approval_and_deletion(api):
    truth = TRUTH["inv_01.pdf"]
    doc = upload(api, (INVOICES / "inv_01.pdf").read_bytes(), "inv_01.pdf")
    extract(api, doc)
    invoice, lines = _row(doc)
    assert invoice.status == "needs_review" and invoice.approved_at is None
    assert invoice.total == Decimal(str(truth["total"])).quantize(Decimal("0.01"))  # NUMERIC, not float
    assert isinstance(invoice.total, Decimal) and invoice.invoice_date == date.fromisoformat(truth["invoice_date"])
    assert invoice.vendor_gstin == truth["vendor_gstin"] and invoice.invoice_number == truth["invoice_number"]
    assert lines == [
        (
            i["hsn"],
            Decimal(str(i["gst_rate"])).quantize(Decimal("0.01")),
            Decimal(str(i["amount"])).quantize(Decimal("0.01")),
        )
        for i in truth["items"]
    ]

    patch = {"values": {"invoice_number": "FIXED-1", "invoice_date": "not a date"}}
    assert api.patch(f"/api/v1/documents/{doc}/extraction", json=patch).status_code == 200
    invoice, _ = _row(doc)
    assert invoice.invoice_number == "FIXED-1" and invoice.invoice_date is None  # unreadable -> NULL, not a guess

    api.patch(f"/api/v1/documents/{doc}/extraction", json={"values": {"invoice_date": truth["invoice_date"]}})
    assert api.post(f"/api/v1/documents/{doc}/extraction/approve").status_code == 200
    invoice, _ = _row(doc)
    assert invoice.status == "approved" and invoice.approved_at is not None

    vendors = api.get(f"/api/v1/workspaces/{api.workspace_id}/vendors").json()
    assert [v["approved_total"] for v in vendors if v["gstin"] == truth["vendor_gstin"]] == [truth["total"]]

    assert api.delete(f"/api/v1/documents/{doc}").status_code == 204
    assert _row(doc) == (None, [])


def test_rejecting_and_re_running_keep_the_row_in_step(api):
    doc = upload(api, (INVOICES / "inv_02.pdf").read_bytes(), "inv_02.pdf")
    extract(api, doc)
    reject = api.post(f"/api/v1/documents/{doc}/extraction/reject", json={"reason": "Not this client's"})
    assert reject.status_code == 200 and _row(doc)[0].status == "rejected"
    extract(api, doc)
    assert _row(doc)[0].status == "needs_review"


def test_a_result_that_cannot_be_saved_ends_failed_not_stuck_processing(api, monkeypatch):
    from app.services import extraction_service

    real = extraction_service.invoice_service.sync

    def fails_when_saving_the_result(db, extraction, *args):
        if extraction.status != "processing":  # start() may sync; the run's own save fails
            raise RuntimeError("disk full")
        return real(db, extraction, *args)

    doc = upload(api, (INVOICES / "inv_05.pdf").read_bytes(), "inv_05.pdf")
    monkeypatch.setattr(extraction_service.invoice_service, "sync", fails_when_saving_the_result)
    result = extract(api, doc)
    assert result["status"] == "failed" and result["error_message"] == "The result could not be saved"
    monkeypatch.undo()
    assert extract(api, doc)["status"] == "needs_review"  # and it can simply be run again
