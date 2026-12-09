"""Saved export layouts per organization: validated against the document type's columns before saving."""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.extraction.export import columns_for
from app.extraction.schema import SCHEMAS
from app.models import ExportTemplate
from app.schemas.export_template import ExportTemplateWrite


class TemplateError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message, self.status_code = message, status_code


def _checked_columns(data: ExportTemplateWrite) -> list[dict]:
    schema = SCHEMAS.get(data.schema_key)
    if schema is None:
        raise TemplateError(f"Unknown document type '{data.schema_key}'")
    known = {c.key for c in columns_for(schema)}
    keys = [c.key for c in data.columns]
    if unknown := [k for k in keys if k not in known]:
        raise TemplateError(f"Unknown column(s): {', '.join(unknown)}")
    if len(set(keys)) != len(keys):
        raise TemplateError("Each column can be used once")
    headings = [c.header.casefold() for c in data.columns]
    if len(set(headings)) != len(headings):
        # JSON rows are keyed by heading, so two equal headings would silently lose a column.
        raise TemplateError("Each heading can be used once")
    return [c.model_dump() for c in data.columns]


def _check_name(db: Session, organization_id: uuid.UUID, data: ExportTemplateWrite, exclude: uuid.UUID | None) -> None:
    """Names are unique per organization and document type, ignoring case ("Tally" and "tally" are one)."""
    names = db.scalars(
        select(ExportTemplate.name).where(
            ExportTemplate.organization_id == organization_id,
            ExportTemplate.schema_key == data.schema_key,
            ExportTemplate.id != exclude if exclude else True,
        )
    )
    if data.name.casefold() in {name.casefold() for name in names}:
        raise TemplateError(f"A template named '{data.name}' already exists", 409)


def list_templates(db: Session, organization_id: uuid.UUID, schema_key: str | None = None) -> list[ExportTemplate]:
    query = select(ExportTemplate).where(ExportTemplate.organization_id == organization_id)
    if schema_key:
        query = query.where(ExportTemplate.schema_key == schema_key)
    return list(db.scalars(query.order_by(ExportTemplate.name)))


def get_template(db: Session, organization_id: uuid.UUID, template_id: uuid.UUID) -> ExportTemplate | None:
    """None unless the template belongs to this organization (another firm's ID is simply not found)."""
    template = db.get(ExportTemplate, template_id)
    return template if template is not None and template.organization_id == organization_id else None


def _save(db: Session, template: ExportTemplate) -> ExportTemplate:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise TemplateError(f"A template named '{template.name}' already exists", 409) from exc
    db.refresh(template)
    return template


def create(db: Session, organization_id: uuid.UUID, user_id: uuid.UUID, data: ExportTemplateWrite) -> ExportTemplate:
    columns = _checked_columns(data)
    _check_name(db, organization_id, data, None)
    template = ExportTemplate(
        organization_id=organization_id,
        schema_key=data.schema_key,
        name=data.name,
        columns=columns,
        created_by=user_id,
    )
    db.add(template)
    return _save(db, template)


def update(db: Session, template: ExportTemplate, data: ExportTemplateWrite) -> ExportTemplate:
    template.columns = _checked_columns(data)
    _check_name(db, template.organization_id, data, template.id)
    template.name, template.schema_key = data.name, data.schema_key
    return _save(db, template)


def delete(db: Session, template: ExportTemplate) -> None:
    db.delete(template)
    db.commit()
