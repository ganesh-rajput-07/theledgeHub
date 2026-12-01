from dataclasses import asdict

from fastapi import APIRouter, HTTPException, status

from app.api.deps import ClientIP, CurrentUser, DbSession, WorkspaceDep, require_manager
from app.extraction.values import gstin_is_valid
from app.schemas.vendor import VendorInvoiceRead, VendorRead, VendorRename
from app.services import audit_service, vendor_service

router = APIRouter(tags=["vendors"])


def _gstin(gstin: str) -> str:
    value = gstin.strip().upper()
    if not gstin_is_valid(value):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Not a valid GSTIN")
    return value


@router.get("/workspaces/{workspace_id}/vendors", response_model=list[VendorRead])
def list_vendors(access: WorkspaceDep, db: DbSession):
    """Every supplier on this workspace's invoices, by GSTIN, with this organization's vendor memory."""
    return [asdict(v) for v in vendor_service.directory(db, access.workspace.id, access.workspace.organization_id)]


@router.get("/workspaces/{workspace_id}/vendors/{gstin}/invoices", response_model=list[VendorInvoiceRead])
def vendor_invoices(gstin: str, access: WorkspaceDep, db: DbSession):
    return vendor_service.invoices(db, access.workspace.id, _gstin(gstin))


@router.put("/workspaces/{workspace_id}/vendors/{gstin}/name", status_code=status.HTTP_204_NO_CONTENT)
def rename_vendor(gstin: str, body: VendorRename, access: WorkspaceDep, user: CurrentUser, db: DbSession, ip: ClientIP):
    """The vendor name filled in on this vendor's future invoices. Owners and admins only."""
    require_manager(access.membership)
    value = _gstin(gstin)
    vendor_service.rename(db, access.workspace.organization_id, value, body.name.strip())
    audit_service.record(
        db,
        "vendor.rename",
        user=user,
        organization_id=access.workspace.organization_id,
        target_type="vendor",
        target_id=value,
        ip=ip,
        name=body.name.strip(),
    )


@router.delete("/workspaces/{workspace_id}/vendors/{gstin}/memory", status_code=status.HTTP_204_NO_CONTENT)
def forget_vendor_memory(gstin: str, access: WorkspaceDep, user: CurrentUser, db: DbSession, ip: ClientIP):
    """Forget what was learned about this vendor's layout (e.g. after the supplier changed its invoice format)."""
    require_manager(access.membership)
    value = _gstin(gstin)
    if not vendor_service.forget(db, access.workspace.organization_id, value):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No vendor memory for this GSTIN")
    audit_service.record(
        db,
        "vendor.forget_memory",
        user=user,
        organization_id=access.workspace.organization_id,
        target_type="vendor",
        target_id=value,
        ip=ip,
    )
