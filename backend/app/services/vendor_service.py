"""Vendor directory: every supplier of a workspace (client), built from its invoices, plus this organization's vendor
memory for that GSTIN. Vendors are identified by GSTIN; names seen on invoices are kept as aliases."""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.extraction.values import gstin_is_valid, normalize
from app.models import Document, Extraction, ExtractionStatus, Invoice, VendorTemplate


@dataclass
class Vendor:
    gstin: str
    name: str | None = None
    aliases: list[str] = field(default_factory=list)
    invoices: int = 0
    approved: int = 0
    approved_total: float = 0.0
    last_invoice_date: str | None = None
    memory_samples: int = 0
    memory_fields: list[str] = field(default_factory=list)


def _workspace_extractions(db: Session, workspace_id: uuid.UUID) -> list[tuple[Extraction, Document]]:
    rows = db.execute(
        select(Extraction, Document)
        .join(Document, Document.id == Extraction.document_id)
        .where(Document.workspace_id == workspace_id, Extraction.schema_key == "invoice")
    ).all()
    return [(e, d) for e, d in rows]


def _templates(db: Session, organization_id: uuid.UUID) -> dict[str, VendorTemplate]:
    rows = db.scalars(
        select(VendorTemplate).where(
            VendorTemplate.organization_id == organization_id, VendorTemplate.schema_key == "invoice"
        )
    ).all()
    return {row.vendor_gstin: row for row in rows}


def directory(db: Session, workspace_id: uuid.UUID, organization_id: uuid.UUID) -> list[Vendor]:
    vendors: dict[str, Vendor] = {}
    names: dict[str, dict[str, str]] = defaultdict(dict)  # gstin -> {normalised name: name as printed}
    for extraction, _document in _workspace_extractions(db, workspace_id):
        values = extraction.values or {}
        gstin = str(values.get("vendor_gstin") or "").upper()
        if not gstin_is_valid(gstin) or extraction.status == ExtractionStatus.REJECTED:
            continue
        vendor = vendors.setdefault(gstin, Vendor(gstin))
        vendor.invoices += 1
        if extraction.status == ExtractionStatus.APPROVED:
            vendor.approved += 1
        date = values.get("invoice_date")
        if isinstance(date, str) and (vendor.last_invoice_date is None or date > vendor.last_invoice_date):
            vendor.last_invoice_date = date
        if values.get("vendor_name"):
            names[gstin].setdefault(normalize(values["vendor_name"]), str(values["vendor_name"]))
    # Summed in the database over NUMERIC(18,2): exact to the paisa, however many invoices.
    totals = dict(
        db.execute(
            select(Invoice.vendor_gstin, func.sum(Invoice.total))
            .where(Invoice.workspace_id == workspace_id, Invoice.status == ExtractionStatus.APPROVED)
            .group_by(Invoice.vendor_gstin)
        ).all()
    )
    templates = _templates(db, organization_id)
    for gstin, vendor in vendors.items():
        template = templates.get(gstin)
        if template is not None:
            vendor.memory_samples = int(template.template.get("samples", 1))
            vendor.memory_fields = sorted(template.template.get("fields", {}))
        seen = list(names[gstin].values())
        vendor.name = (template.template.get("vendor_name") if template else None) or (seen[0] if seen else None)
        vendor.aliases = [n for n in seen if normalize(n) != normalize(vendor.name or "")]
        vendor.approved_total = float(totals.get(gstin) or 0)
    return sorted(vendors.values(), key=lambda v: (-v.invoices, v.name or ""))


def invoices(db: Session, workspace_id: uuid.UUID, gstin: str) -> list[dict]:
    out = []
    for extraction, document in _workspace_extractions(db, workspace_id):
        values = extraction.values or {}
        if str(values.get("vendor_gstin") or "").upper() != gstin:
            continue
        out.append(
            {
                "document_id": document.id,
                "filename": document.filename,
                "status": extraction.status,
                "invoice_number": values.get("invoice_number"),
                "invoice_date": values.get("invoice_date"),
                "total": values.get("total"),
            }
        )
    return sorted(out, key=lambda i: str(i["invoice_date"] or ""), reverse=True)


def template_for(db: Session, organization_id: uuid.UUID, gstin: str) -> VendorTemplate | None:
    return db.scalar(
        select(VendorTemplate).where(
            VendorTemplate.organization_id == organization_id,
            VendorTemplate.schema_key == "invoice",
            VendorTemplate.vendor_gstin == gstin,
        )
    )


def rename(db: Session, organization_id: uuid.UUID, gstin: str, name: str) -> None:
    """The name to use for this vendor on future invoices (stored in vendor memory)."""
    template = template_for(db, organization_id, gstin)
    if template is None:
        template = VendorTemplate(
            organization_id=organization_id,
            schema_key="invoice",
            vendor_gstin=gstin,
            template={"fields": {}, "samples": 0},
        )
        db.add(template)
    template.template = {**template.template, "vendor_name": name}
    db.commit()


def forget(db: Session, organization_id: uuid.UUID, gstin: str) -> bool:
    template = template_for(db, organization_id, gstin)
    if template is None:
        return False
    db.delete(template)
    db.commit()
    return True
