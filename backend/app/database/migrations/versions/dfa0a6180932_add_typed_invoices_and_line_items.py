"""add typed invoices and line items

Revision ID: dfa0a6180932
Revises: ec4a74e0cc66
Create Date: 2026-12-01 17:47:12.162331

"""
import re
import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Sequence, Union

from alembic import op
import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'dfa0a6180932'
down_revision: Union[str, Sequence[str], None] = 'ec4a74e0cc66'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _number(value, places: int = 2):
    """Self-contained (no app imports, so this migration never changes): JSON numbers only, exact, in range."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    exact = Decimal(repr(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return exact if abs(exact) < Decimal(10) ** (18 - places) else None


def _percent(value):
    number = _number(value)
    return number if number is not None and 0 <= number <= 100 else None


def _date(value):
    """As the app does: an ISO date between 1990 and 2100, else NULL."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return None
    try:
        parsed = date.fromisoformat(value.strip())
    except ValueError:
        return None
    return parsed if 1990 <= parsed.year <= 2100 else None


def _text(value, limit=None):
    text = str(value).strip() if value is not None else ""
    return text if text and (limit is None or len(text) <= limit) else None


def _backfill() -> None:
    """A typed row for every existing invoice extraction."""
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT e.id, e.document_id, d.workspace_id, w.organization_id, e.status, e.values, e.line_items, "
            "e.reviewed_at FROM extractions e JOIN documents d ON d.id = e.document_id "
            "JOIN workspaces w ON w.id = d.workspace_id WHERE e.schema_key = 'invoice'"
        )
    ).mappings()
    for row in rows:
        values, invoice_id = row["values"] or {}, uuid.uuid4()
        gstin = lambda key: (_text(values.get(key), 15) or "").upper() or None  # noqa: E731
        conn.execute(
            sa.text(
                "INSERT INTO invoices (id, extraction_id, document_id, workspace_id, organization_id, status, "
                "vendor_name, vendor_gstin, buyer_name, buyer_gstin, invoice_number, invoice_date, place_of_supply, "
                "subtotal, cgst, sgst, igst, tax_total, round_off, total, irn, approved_at) VALUES (:id, :extraction, "
                ":document, :workspace, :organization, :status, :vendor_name, :vendor_gstin, :buyer_name, "
                ":buyer_gstin, :invoice_number, :invoice_date, :place_of_supply, :subtotal, :cgst, :sgst, :igst, "
                ":tax_total, :round_off, :total, :irn, :approved_at)"
            ),
            {
                "id": invoice_id,
                "extraction": row["id"],
                "document": row["document_id"],
                "workspace": row["workspace_id"],
                "organization": row["organization_id"],
                "status": row["status"],
                **{k: _text(values.get(k)) for k in ("vendor_name", "buyer_name", "invoice_number", "place_of_supply")},
                "vendor_gstin": gstin("vendor_gstin"),
                "buyer_gstin": gstin("buyer_gstin"),
                "invoice_date": _date(values.get("invoice_date")),
                **{k: _number(values.get(k)) for k in ("subtotal", "cgst", "sgst", "igst", "tax_total", "round_off", "total")},
                "irn": _text(values.get("irn"), 64),
                "approved_at": row["reviewed_at"] if row["status"] == "approved" else None,
            },
        )
        for number, line in enumerate(row["line_items"] or [], start=1):
            conn.execute(
                sa.text(
                    "INSERT INTO invoice_line_items (id, invoice_id, line_no, description, hsn, qty, rate, discount, "
                    "discount_pct, gst_rate, amount) VALUES (:id, :invoice, :no, :description, :hsn, :qty, :rate, "
                    ":discount, :discount_pct, :gst_rate, :amount)"
                ),
                {
                    "id": uuid.uuid4(),
                    "invoice": invoice_id,
                    "no": number,
                    "description": _text(line.get("description")),
                    "hsn": _text(line.get("hsn"), 8),
                    "qty": _number(line.get("qty"), 3),
                    "rate": _number(line.get("rate"), 4),
                    "discount": _number(line.get("discount")),
                    "discount_pct": _percent(line.get("discount_pct")),
                    "gst_rate": _percent(line.get("gst_rate")),
                    "amount": _number(line.get("amount")),
                },
            )


def upgrade() -> None:
    """Upgrade schema."""
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table('invoices',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('extraction_id', sa.UUID(), nullable=False),
    sa.Column('document_id', sa.UUID(), nullable=False),
    sa.Column('workspace_id', sa.UUID(), nullable=False),
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('vendor_name', sa.Text(), nullable=True),
    sa.Column('vendor_gstin', sa.String(length=15), nullable=True),
    sa.Column('buyer_name', sa.Text(), nullable=True),
    sa.Column('buyer_gstin', sa.String(length=15), nullable=True),
    sa.Column('invoice_number', sa.Text(), nullable=True),
    sa.Column('invoice_date', sa.Date(), nullable=True),
    sa.Column('place_of_supply', sa.Text(), nullable=True),
    sa.Column('subtotal', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('cgst', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('sgst', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('igst', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('tax_total', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('round_off', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('total', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('irn', sa.String(length=64), nullable=True),
    sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['document_id'], ['documents.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['extraction_id'], ['extractions.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('extraction_id')
    )
    op.create_index(op.f('ix_invoices_invoice_date'), 'invoices', ['invoice_date'], unique=False)
    op.create_index(op.f('ix_invoices_organization_id'), 'invoices', ['organization_id'], unique=False)
    op.create_index(op.f('ix_invoices_vendor_gstin'), 'invoices', ['vendor_gstin'], unique=False)
    op.create_index(op.f('ix_invoices_workspace_id'), 'invoices', ['workspace_id'], unique=False)
    op.create_table('invoice_line_items',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('invoice_id', sa.UUID(), nullable=False),
    sa.Column('line_no', sa.Integer(), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('hsn', sa.String(length=8), nullable=True),
    sa.Column('qty', sa.Numeric(precision=18, scale=3), nullable=True),
    sa.Column('rate', sa.Numeric(precision=18, scale=4), nullable=True),
    sa.Column('discount', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.Column('discount_pct', sa.Numeric(precision=5, scale=2), nullable=True),
    sa.Column('gst_rate', sa.Numeric(precision=5, scale=2), nullable=True),
    sa.Column('amount', sa.Numeric(precision=18, scale=2), nullable=True),
    sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('invoice_id', 'line_no')
    )
    op.create_index(op.f('ix_invoice_line_items_hsn'), 'invoice_line_items', ['hsn'], unique=False)
    op.create_index(op.f('ix_invoice_line_items_invoice_id'), 'invoice_line_items', ['invoice_id'], unique=False)
    # ### end Alembic commands ###
    _backfill()


def downgrade() -> None:
    """Downgrade schema."""
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index(op.f('ix_invoice_line_items_invoice_id'), table_name='invoice_line_items')
    op.drop_index(op.f('ix_invoice_line_items_hsn'), table_name='invoice_line_items')
    op.drop_table('invoice_line_items')
    op.drop_index(op.f('ix_invoices_workspace_id'), table_name='invoices')
    op.drop_index(op.f('ix_invoices_vendor_gstin'), table_name='invoices')
    op.drop_index(op.f('ix_invoices_organization_id'), table_name='invoices')
    op.drop_index(op.f('ix_invoices_invoice_date'), table_name='invoices')
    op.drop_table('invoices')
    # ### end Alembic commands ###
