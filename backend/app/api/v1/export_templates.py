import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.deps import ClientIP, CurrentUser, DbSession, OrgDep, OrgManagerDep
from app.models import ExportTemplate
from app.schemas.export_template import ExportTemplateRead, ExportTemplateWrite
from app.services import audit_service
from app.services import export_template_service as service

router = APIRouter(prefix="/organizations/{organization_id}/export-templates", tags=["export templates"])


def _found(db, organization_id: uuid.UUID, template_id: uuid.UUID) -> ExportTemplate:
    template = service.get_template(db, organization_id, template_id)
    if template is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Export template not found")
    return template


def _audit(db, action: str, user, template: ExportTemplate | dict, ip: str | None) -> None:
    facts = template if isinstance(template, dict) else _facts(template)
    audit_service.record(db, action, user=user, target_type="export_template", ip=ip, **facts)


def _facts(template: ExportTemplate) -> dict:
    return {
        "organization_id": template.organization_id,
        "target_id": template.id,
        "name": template.name,
        "columns": len(template.columns),
    }


@router.get("", response_model=list[ExportTemplateRead])
def list_export_templates(access: OrgDep, db: DbSession, schema_key: str | None = None):
    """Every member can export with the organization's templates."""
    return service.list_templates(db, access.organization.id, schema_key)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ExportTemplateRead)
def create_export_template(
    data: ExportTemplateWrite, access: OrgManagerDep, user: CurrentUser, db: DbSession, ip: ClientIP
):
    """Owners and admins only, like the validation rules."""
    try:
        template = service.create(db, access.organization.id, user.id, data)
    except service.TemplateError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc
    _audit(db, "export_template.create", user, template, ip)
    return template


@router.put("/{template_id}", response_model=ExportTemplateRead)
def update_export_template(
    template_id: uuid.UUID,
    data: ExportTemplateWrite,
    access: OrgManagerDep,
    user: CurrentUser,
    db: DbSession,
    ip: ClientIP,
):
    template = _found(db, access.organization.id, template_id)
    try:
        template = service.update(db, template, data)
    except service.TemplateError as exc:
        raise HTTPException(exc.status_code, exc.message) from exc
    _audit(db, "export_template.update", user, template, ip)
    return template


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_export_template(
    template_id: uuid.UUID, access: OrgManagerDep, user: CurrentUser, db: DbSession, ip: ClientIP
):
    template = _found(db, access.organization.id, template_id)
    facts = _facts(template)  # read before the row is gone; audited only once it really is
    service.delete(db, template)
    _audit(db, "export_template.delete", user, facts, ip)
