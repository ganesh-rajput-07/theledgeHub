"""The installed app's licence: status for the screens, one-time set-up, "check now", and renewal keys."""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import ClientIP, CurrentUser, DbSession
from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.licensing import service as licensing
from app.licensing import store
from app.licensing.state import LicenceState
from app.models import MANAGER_ROLES, Membership
from app.services import audit_service

router = APIRouter(prefix="/licence", tags=["licence"])


class ActivateRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=256)
    renewal_key: str | None = Field(default=None, max_length=60)


class RedeemRequest(BaseModel):
    renewal_key: str = Field(min_length=1, max_length=60)


def _read(state: LicenceState) -> dict:
    saved = store.load_state()
    return {
        "mode": "desktop",
        "code": state.code,
        "message": state.message,
        "can_work": state.can_work,
        "can_export": state.can_export,
        "firm": state.firm,
        "plan": state.plan,
        "ends_on": state.ends_on.isoformat() if state.ends_on else None,
        "days_left": state.days_left,
        "trial": state.trial,
        "access_until": state.access_until.isoformat() if state.access_until else None,
        "export_until": state.export_until.isoformat() if state.export_until else None,
        "offline_until": state.offline_until.isoformat() if state.offline_until else None,
        "warnings": state.warnings,
        "last_checkin_at": saved.get("last_checkin_at"),
        "last_error": saved.get("last_error"),
        "app_version": get_settings().app_version,
    }


def _http(error: licensing.LicenceError) -> HTTPException:
    return HTTPException(error.status, error.message, headers={"X-Licence-Code": error.code})


def _require_manager(db, user) -> None:
    role = db.scalar(select(Membership.role).where(Membership.user_id == user.id).limit(1))
    if role not in MANAGER_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner or an admin can do this.")


@router.get("/status")
def licence_status():
    """Open without signing in, so the app can show its set-up and licence screens. Reveals only the firm and
    plan names and dates."""
    if not licensing.desktop_mode():
        return {"mode": "off", "code": "active", "can_work": True, "can_export": True}
    return _read(licensing.current())


@router.post("/activate")
def activate(body: ActivateRequest, db: DbSession, ip: ClientIP):
    """Set up this computer: the firm's owner or an admin signs in online (with a renewal key if not yet active)."""
    if not licensing.desktop_mode():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not available in this version")
    window, key = get_settings().rate_limit_window_seconds, f"licence-activate:{ip}"
    if limiter.retry_after(db, key, get_settings().login_max_failures, window):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in a few minutes.")
    try:
        state, user = licensing.activate(db, body.email, body.password, body.renewal_key)
    except licensing.LicenceError as error:
        if error.code in ("invalid_credentials", "key_invalid", "key_used", "key_expired", "key_revoked"):
            limiter.hit(db, key, window)
        audit_service.record(db, "licence.activate_failed", ip=ip, code=error.code)
        raise _http(error) from None
    audit_service.record(db, "licence.activate", user=user, ip=ip, firm=state.firm)
    return _read(state)


@router.post("/checkin")
def checkin(user: CurrentUser, db: DbSession, ip: ClientIP):
    """ "Check now": contact the licence server straight away (e.g. after renewing on the phone with support)."""
    if not licensing.desktop_mode():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not available in this version")
    try:
        state = licensing.checkin()
    except licensing.LicenceError as error:
        raise _http(error) from None
    audit_service.record(db, "licence.checkin", user=user, ip=ip)
    return _read(state)


@router.post("/redeem")
def redeem(body: RedeemRequest, user: CurrentUser, db: DbSession, ip: ClientIP):
    """Enter a renewal key (owner or admin): starts the paid period and refreshes the licence at once."""
    if not licensing.desktop_mode():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not available in this version")
    _require_manager(db, user)
    try:
        state = licensing.redeem(body.renewal_key)
    except licensing.LicenceError as error:
        audit_service.record(db, "licence.redeem_failed", user=user, ip=ip, code=error.code)
        raise _http(error) from None
    audit_service.record(db, "licence.redeem", user=user, ip=ip, ends_on=str(state.ends_on))
    return _read(state)
