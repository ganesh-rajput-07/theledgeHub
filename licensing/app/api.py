"""JSON API used by the firm's master computer. Contract: docs/licensing-guide.md (section "App API")."""

from fastapi import APIRouter, Depends, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app import customers, licence, office, services
from app.config import get_settings
from app.db import get_db

router = APIRouter(prefix="/api/app/v1")


class ActivateRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=256)
    machine_id: str = Field(min_length=16, max_length=200)  # stable per installation; hashed before storage
    machine_name: str = Field(default="", max_length=120)
    app_version: str = Field(max_length=40)
    device_key: str = Field(min_length=40, max_length=64)  # base64url Ed25519 public key made on this computer
    renewal_key: str | None = Field(default=None, max_length=60)


class SignedRequest(BaseModel):
    """Check-in and redeem bodies: every field below `signature` is signed by the master's device key."""

    computer_id: str = Field(max_length=40)
    seq: int = Field(ge=1, le=2**62)
    app_version: str = Field(default="", max_length=40)
    sent_at: str = Field(default="", max_length=40)
    devices: list[dict] = Field(default_factory=list, max_length=500)
    last_backup_at: str | None = Field(default=None, max_length=40)
    key: str | None = Field(default=None, max_length=60)
    signature: str = Field(max_length=200)


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


def _reply(db: Session, issued: office.Issued) -> dict:
    sub = issued.firm.subscription
    return {
        "licence": issued.licence,
        "computer_id": str(issued.computer.id),
        "firm": {"name": issued.firm.name, "reference": issued.firm.reference},
        "subscription": {
            "plan": sub.plan.name,
            "ends_on": sub.ends_on.isoformat(),
            "status": issued.status.code,
            "days_left": issued.status.days_left,
            "trial": sub.is_trial,
            "computers": sub.computers_allowed,
        },
        "access_until": issued.span.access_until.isoformat(),
        "export_until": issued.span.export_until.isoformat(),
        "offline_until": issued.span.offline_until.isoformat(),
        "server_time": services.now().isoformat(),
        "latest_version": services.settings(db)["latest_version"] or None,
        "user": {"email": issued.user.email, "name": issued.user.name, "role": issued.user.role}
        if issued.user
        else None,
    }


def _run(db: Session, request: Request, action) -> JSONResponse | dict:
    ip = request.client.host if request.client else None
    if not customers.limiter.allow(f"app:{ip}", get_settings().app_login_ip_per_15min, 900):
        return _error(429, "rate_limited", "Too many requests from this network. Try again in 15 minutes.")
    try:
        return _reply(db, action(ip))
    except office.OfficeError as error:
        db.rollback()
        return _error(error.status, error.code, error.message)
    except licence.LicenceKeyMissing:
        db.rollback()
        return _error(503, "server_not_ready", "The licence server isn't set up yet. Please try again later.")


@router.post("/activate")
def activate(body: ActivateRequest, request: Request, db: Session = Depends(get_db)):
    """First start on the main computer: the owner or an admin signs in; a renewal key may come with it."""
    return _run(db, request, lambda ip: office.activate(db, **body.model_dump(), ip=ip))


async def signed_body(request: Request) -> dict:
    """The body exactly as sent: the signature covers these bytes' fields, not a version with defaults filled in."""
    try:
        raw = await request.json()
    except ValueError:
        raise RequestValidationError([{"loc": ("body",), "msg": "Invalid JSON", "type": "json_invalid"}]) from None
    if not isinstance(raw, dict):
        raise RequestValidationError([{"loc": ("body",), "msg": "Expected an object", "type": "type_error"}])
    try:
        SignedRequest.model_validate(raw)
    except ValidationError as error:
        raise RequestValidationError(error.errors()) from None
    return raw


@router.post("/checkin")
def checkin(request: Request, body: dict = Depends(signed_body), db: Session = Depends(get_db)):
    """Regular signed call from the main computer: fresh licence, or the reason there is none."""
    return _run(db, request, lambda ip: office.checkin(db, body, ip))


@router.post("/redeem")
def redeem(request: Request, body: dict = Depends(signed_body), db: Session = Depends(get_db)):
    """A renewal key entered on the main computer."""
    return _run(db, request, lambda ip: office.redeem(db, body, ip))


@router.get("/public-keys")
def public_keys():
    """The key(s) that sign licences, by key id. The app ships these built in; this is for setting it up."""
    try:
        public = licence.private_key().public_key()
    except licence.LicenceKeyMissing:
        return _error(503, "server_not_ready", "The licence server isn't set up yet.")
    return {"keys": [{"kid": licence.key_id(public), "pem": licence.public_pem(public)}]}
