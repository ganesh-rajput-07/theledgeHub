"""The installed app's licence (LICENCE_MODE=desktop), on the firm's main computer.

- Set up once online by the owner or an admin (`activate`): the licence server returns a signed licence, stored on
  this computer, and the owner's local account is created so sign-in works offline from then on.
- Every request is allowed or not by `current()` (see state.py), from the stored licence and this computer's clock:
  no internet needed.
- In the background the app checks in (`checkin`) every few hours when it can reach the server, which renews the
  offline window and brings renewals, changes, blocks and expiry.
- A renewal key typed by the owner is sent with `redeem`.

Server replies are handled as:
    licence issued                                  stored; any earlier refusal cleared
    firm/computer blocked, expired, not paid,       kept as "refused": read and export only until a later check-in
      too many PCs, update required                 or key succeeds
    computer unknown / signature not accepted       licence removed: the owner sets this computer up again
    counter already used                            counter moved past it and sent once more
    no answer                                       nothing changes; the stored licence keeps counting down
"""

import logging
import secrets
import threading
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.licensing import client, keys, store
from app.licensing.machine import machine_id, machine_name
from app.licensing.state import LicenceState, evaluate
from app.models import Membership, Organization, Role, User
from app.services.organization_service import create_organization

log = logging.getLogger("knowledgehub.licence")

REFUSALS = {"firm_blocked", "computer_blocked", "expired", "no_subscription", "device_limit", "update_required"}
FORGET = {"unknown_computer", "bad_signature"}
ROLE_MAP = {"owner": Role.OWNER, "admin": Role.ADMIN, "member": Role.MEMBER}
CHECKIN_EVERY, RETRY_EVERY = timedelta(hours=6), timedelta(minutes=15)

_lock = threading.RLock()
_cache: dict = {"token": None, "claims": None}
_last_tick: list[datetime] = [datetime.min.replace(tzinfo=UTC)]


class LicenceError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def desktop_mode() -> bool:
    return get_settings().licence_mode == "desktop"


def now() -> datetime:
    return datetime.now(UTC)


# ------------------------------------------------------------------ the current state


def _claims(state: dict) -> dict | None:
    token = state.get("licence")
    if not token:
        return None
    with _lock:
        if _cache["token"] == token:
            return _cache["claims"]
        try:
            claims = keys.verify(token, machine_id=machine_id(), device_key=store.device_public_key())
        except keys.LicenceInvalid as error:
            log.warning("Stored licence rejected: %s", error)
            claims = None
        _cache.update(token=token, claims=claims)
        return claims


def current(moment: datetime | None = None) -> LicenceState:
    state = store.load_state()
    return evaluate(_claims(state), now=moment or now(), latest_seen=store.latest_seen(), refusal=state.get("refusal"))


def tick(moment: datetime | None = None) -> None:
    """Move the clock record forward; called on requests, at most once a minute."""
    moment = moment or now()
    if moment - _last_tick[0] < timedelta(minutes=1):
        return
    _last_tick[0] = moment
    if store.load_state().get("licence"):
        store.record_time(moment)


def _accept(reply: dict, state: dict) -> LicenceState:
    """Store a licence the server just issued, after checking it is genuine and for this computer."""
    try:
        keys.verify(reply["licence"], machine_id=machine_id(), device_key=store.device_public_key())
    except keys.LicenceInvalid as error:
        raise LicenceError(502, "licence_invalid", f"{error}. Please contact support.") from error
    state.update(
        licence=reply["licence"],
        computer_id=reply["computer_id"],
        refusal=None,
        last_checkin_at=now().isoformat(),
        last_error=None,
    )
    store.save_state(state)
    server_time = reply.get("server_time")
    if server_time:
        store.record_time(max(now(), datetime.fromisoformat(server_time)))
    else:
        store.record_time(now())
    return current()


# ------------------------------------------------------------------ setting up this computer


def activate(db: Session, email: str, password: str, renewal_key: str | None) -> tuple[LicenceState, User]:
    """First start (or a reinstall): the owner or an admin signs in online, optionally with a renewal key."""
    body = {
        "email": email,
        "password": password,
        "machine_id": machine_id(),
        "machine_name": machine_name(),
        "app_version": get_settings().app_version,
        "device_key": store.device_public_key(),
    }
    if renewal_key and renewal_key.strip():
        body["renewal_key"] = renewal_key.strip()
    try:
        reply = client.post("activate", body)
    except client.ServerUnreachable as error:
        raise LicenceError(503, "server_unreachable", str(error)) from None
    except client.ServerRefusal as refusal:
        raise LicenceError(refusal.status, refusal.code, refusal.message) from None
    state = {"seq": 0}
    licence = _accept(reply, state)
    user = _sync_owner(db, reply, password)
    log.info("This computer was set up for %s", reply["firm"]["name"])
    return licence, user


def _sync_owner(db: Session, reply: dict, password: str) -> User:
    """Create or update the local account of whoever set up this computer, with the password they just used, so
    they can sign in here offline. The organization is linked to the firm at the licence server."""
    claims = _claims(store.load_state()) or {}
    info, firm = reply["user"], claims.get("firm") or {}
    email = str(info["email"]).strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None:
        user = User(email=email, password_hash=hash_password(secrets.token_urlsafe(32)))
        db.add(user)
        db.flush()
    user.full_name, user.is_active, user.password_hash = (
        info.get("name") or user.full_name,
        True,
        hash_password(password),
    )
    organization = db.scalar(select(Organization).where(Organization.licence_firm_id == str(firm["id"])))
    if organization is None:
        organization = create_organization(db, user, firm["name"], commit=False)
        organization.licence_firm_id = str(firm["id"])
    organization.name = firm["name"]
    membership = db.scalar(
        select(Membership).where(Membership.user_id == user.id, Membership.organization_id == organization.id)
    )
    role = ROLE_MAP.get(str(info.get("role")), Role.MEMBER)
    if membership is None:
        db.add(Membership(user_id=user.id, organization_id=organization.id, role=role))
    else:
        membership.role = role
    db.commit()
    return user


# ------------------------------------------------------------------ signed calls


def _signed_call(path: str, extra: dict) -> LicenceState:
    state = store.load_state()
    if not state.get("computer_id"):
        raise LicenceError(409, "not_set_up", "This computer isn't set up yet. The owner signs in once to set it up.")
    for attempt in range(2):
        state["seq"] = client.next_seq(state)
        store.save_state(state)
        body = client.sign(
            {"computer_id": state["computer_id"], "seq": state["seq"], "app_version": get_settings().app_version}
            | extra
        )
        try:
            return _accept(client.post(path, body), state)
        except client.ServerRefusal as refusal:
            if refusal.code == "replayed" and attempt == 0:
                state["seq"] = int(state["seq"]) + 1_000_000
                continue
            if refusal.code in FORGET:
                store.forget()
            elif refusal.code in REFUSALS:
                state["refusal"] = {"code": refusal.code, "message": refusal.message, "at": now().isoformat()}
                store.save_state(state)
            raise LicenceError(refusal.status, refusal.code, refusal.message) from None
    raise LicenceError(409, "replayed", "Please try again.")


def checkin(devices: list[dict] | None = None, last_backup_at: datetime | None = None) -> LicenceState:
    """Report to the licence server and take the fresh licence (or the reason there is none)."""
    try:
        return _signed_call(
            "checkin",
            {
                "sent_at": now().isoformat(),
                "devices": devices or [],
                "last_backup_at": last_backup_at.isoformat() if last_backup_at else None,
            },
        )
    except client.ServerUnreachable as error:
        state = store.load_state()
        state["last_error"] = str(error)
        store.save_state(state)
        raise LicenceError(503, "server_unreachable", str(error)) from None


def redeem(renewal_key: str) -> LicenceState:
    if not renewal_key.strip():
        raise LicenceError(400, "key_invalid", "Enter the renewal key.")
    try:
        return _signed_call("redeem", {"key": renewal_key.strip()})
    except client.ServerUnreachable as error:
        raise LicenceError(503, "server_unreachable", str(error)) from None


# ------------------------------------------------------------------ background check-in


def _next_wait(state: LicenceState, ok: bool) -> float:
    if not ok or state.offline_until is None or state.offline_until - now() < timedelta(hours=24):
        return RETRY_EVERY.total_seconds()
    return CHECKIN_EVERY.total_seconds()


def _loop(stop: threading.Event) -> None:
    stop.wait(10)  # let the app finish starting
    while not stop.is_set():
        ok = False
        if store.load_state().get("computer_id"):
            try:
                checkin()
                ok = True
            except LicenceError as error:
                log.info("Licence check-in: %s", error.message)
            except Exception:
                log.exception("Licence check-in failed")
        stop.wait(_next_wait(current(), ok))


_stop = threading.Event()


def start_background() -> None:
    if desktop_mode():
        _stop.clear()
        threading.Thread(target=_loop, args=(_stop,), name="licence-checkin", daemon=True).start()


def stop_background() -> None:
    _stop.set()
