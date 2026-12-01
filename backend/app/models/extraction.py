import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class ExtractionStatus:
    PROCESSING = "processing"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    REJECTED = "rejected"  # not a usable record (wrong document, illegible, not ours); never exported
    FAILED = "failed"


class Extraction(Base):
    """Structured values read from one document according to a DocumentSchema, awaiting or past human review."""

    __tablename__ = "extractions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    schema_key: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), default=ExtractionStatus.PROCESSING, nullable=False)
    values: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    issues: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    # Line items read from the invoice: [{description, hsn, qty, rate, gst_rate, amount}]
    line_items: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]", nullable=False)
    # Compact copy of the page layout (cells with positions), so approving can teach vendor memory without re-OCR.
    layout: Mapped[dict | None] = mapped_column(JSONB)
    # Per field: {confidence, source (rules/qr/memory/llm/manual), page, box, snippet}: why each value was extracted.
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    # Set when a learned vendor template was used: how many approved invoices it was learned from.
    vendor_memory: Mapped[int | None] = mapped_column(Integer)
    # Normalized identity of the document (e.g. vendor GSTIN + invoice number), for duplicate detection.
    duplicate_key: Mapped[str | None] = mapped_column(Text, index=True)
    model: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # One-way: deleting a document removes its extraction in the database (ON DELETE CASCADE).
    document = relationship("Document")

    @property
    def filename(self) -> str:
        return self.document.filename


class ExtractionRuleSet(Base):
    """A workspace's validation rules for one document type: predefined rules switched on/off and tuned, plus
    custom rules. Stored as validated JSON (app.extraction.rules.RuleConfig); no row means the defaults."""

    __tablename__ = "extraction_rule_sets"
    __table_args__ = (UniqueConstraint("workspace_id", "schema_key"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    schema_key: Mapped[str] = mapped_column(String(60), nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}", nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class VendorTemplate(Base):
    """Where a vendor prints each field, learned from this organization's approved invoices (vendor memory).
    One per organization, document type and vendor GSTIN; never shared between organizations."""

    __tablename__ = "vendor_templates"
    __table_args__ = (UniqueConstraint("organization_id", "schema_key", "vendor_gstin"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    schema_key: Mapped[str] = mapped_column(String(60), nullable=False)
    vendor_gstin: Mapped[str] = mapped_column(String(15), nullable=False)
    template: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ExportTemplate(Base):
    """A saved export layout (the customer's own sheet: which columns, in what order, under which headings),
    shared by every workspace of the organization. `columns` is [{"key": ..., "header": ...}, ...]."""

    __tablename__ = "export_templates"
    __table_args__ = (UniqueConstraint("organization_id", "schema_key", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    schema_key: Mapped[str] = mapped_column(String(60), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    columns: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ExtractionRun(Base):
    """One extraction attempt, kept as it was: re-running never overwrites an earlier result. Append-only."""

    __tablename__ = "extraction_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    extraction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("extractions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    engine: Mapped[str] = mapped_column(String(60), nullable=False)  # e.g. "rules", "rules+memory", "rules+llm"
    model: Mapped[str | None] = mapped_column(Text)
    schema_key: Mapped[str] = mapped_column(String(60), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)  # needs_review | failed
    values: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    line_items: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    issues: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExtractionEvent(Base):
    """A reviewer action on an extraction (corrected, approved, rejected, re-extracted), with the exact changes.
    Append-only, so the original reading, every correction and every decision stay visible."""

    __tablename__ = "extraction_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    extraction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("extractions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(30), nullable=False)  # extracted | corrected | approved | rejected
    changes: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)  # {field: {"from": .., "to": ..}}
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

    user = relationship("User")
