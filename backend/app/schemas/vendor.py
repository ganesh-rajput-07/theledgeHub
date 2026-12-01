import uuid

from pydantic import BaseModel, Field


class VendorRead(BaseModel):
    gstin: str
    name: str | None
    aliases: list[str]
    invoices: int
    approved: int
    approved_total: float
    last_invoice_date: str | None
    memory_samples: int
    memory_fields: list[str]


class VendorInvoiceRead(BaseModel):
    document_id: uuid.UUID
    filename: str
    status: str
    invoice_number: str | None
    invoice_date: str | None
    total: float | str | None


class VendorRename(BaseModel):
    name: str = Field(min_length=1, max_length=200)
