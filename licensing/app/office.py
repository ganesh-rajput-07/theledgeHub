"""What the firm's master computer asks of this server: activate, check in, redeem a renewal key.

Every refusal carries a code and a message ready to show in the app. The rules, in order:

1. App version at least the "minimum version allowed" setting.
2. Activation: the firm's owner or an admin signs in; the firm may have only one master computer.
3. Check-in and redeem: signed with the master's device key, with a counter higher than the last one accepted
   (a recorded request can't be replayed), from a computer that isn't blocked and whose firm isn't blocked.
4. A licence is issued only while the firm has access (active, trial or grace); otherwise the reply says why, and
   the app keeps only the export window it already knows.
5. The office may not report more PCs than the subscription's computers (the master counts as one).
"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import customers, licence, money, services
from app.config import get_settings
from app.models import Computer, CustomerUser, Firm
from app.services import audit, now

MANAGER_ROLES = ("owner", "admin")


class OfficeError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class Issued:
    licence: str
    firm: Firm
    computer: Computer
    status: services.Status
    span: licence.Windows
    user: CustomerUser | None = None  # who set up the main computer (activation only)


def _version(text: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", text or "")
    return tuple(int(p) for p in parts[:3]) or (0,)


def _check_version(config: dict[str, str], app_version: str) -> None:
    minimum = config.get("min_app_version", "")
    if minimum and _version(app_version) < _version(minimum):
        raise OfficeError(
            426, "update_required", f"Please install the latest version of KnowledgeHub (you have {app_version})."
        )


def _refuse(db: Session, firm: Firm, computer_name: str, code: str, message: str, http: int, ip: str | None):
    audit(
        db,
        None,
        "app.refused",
        f"Licence refused for {firm.name}: {code}",
        firm=firm,
        ip=ip,
        details={"code": code, "computer": computer_name[:120]},
    )
    db.commit()
    return OfficeError(http, code, message)


def _access_refusal(firm: Firm, status: services.Status) -> tuple[str, str, int] | None:
    renew = "Enter the renewal key you receive after payment."
    if status.code == "blocked":
        return "firm_blocked", "This account is blocked. Please contact support.", 403
    if status.code == "pending":
        return "no_subscription", f"Your subscription isn't active yet. {renew}", 402
    if status.code == "expired":
        return "expired", f"Your subscription ended on {firm.subscription.ends_on:%d %b %Y}. {renew}", 402
    return None


def _issue(db: Session, firm: Firm, computer: Computer, config: dict[str, str], status: services.Status) -> Issued:
    sub = firm.subscription
    moment = now()
    span = licence.windows(
        ends_on=sub.ends_on,
        grace_days=0 if sub.is_trial else int(config["grace_days"]),
        export_days=int(config["export_days"]),
        offline_days=services.offline_days(firm, config),
        now=moment,
    )
    token = licence.issue(
        claims={
            "sub": str(computer.id),
            "mid": computer.machine_hash,
            "dev": computer.device_key,
            "firm": {"id": str(firm.id), "name": firm.name, "reference": firm.reference},
            "plan": {
                "code": sub.plan.code,
                "name": sub.plan.name,
                "max_users": sub.plan.max_users,
                "invoice_limit": sub.plan.invoice_limit,
            },
            "computers": sub.computers_allowed,
            "ends_on": sub.ends_on.isoformat(),
            "trial": sub.is_trial,
        },
        span=span,
        now=moment,
    )
    computer.offline_until = span.offline_until
    return Issued(token, firm, computer, status, span)


def _access(db: Session, firm: Firm, computer: Computer, config: dict[str, str], ip: str | None) -> Issued:
    """Issue a licence if the firm has access now; otherwise refuse with the reason."""
    db.refresh(firm)
    status = services.firm_status(firm, int(config["grace_days"]))
    refusal = _access_refusal(firm, status)
    if refusal:
        raise _refuse(db, firm, computer.name, *refusal, ip=ip)
    if computer.blocked:
        raise _refuse(
            db, firm, computer.name, "computer_blocked", "This computer has been blocked. Contact support.", 403, ip
        )
    return _issue(db, firm, computer, config, status)


def _check_key_attempts(computer_id: str, ip: str | None) -> None:
    limit = get_settings().redeem_failures_per_15min
    for bucket in (f"redeem:{computer_id}", f"redeem-ip:{ip}"):
        if customers.limiter.count(bucket, 900) >= limit:
            raise OfficeError(429, "rate_limited", "Too many wrong renewal keys. Try again in 15 minutes.")


def _wrong_key(computer_id: str, ip: str | None, code: str, message: str) -> OfficeError:
    for bucket in (f"redeem:{computer_id}", f"redeem-ip:{ip}"):
        customers.limiter.record(bucket)
    return OfficeError(400, code, message)


def _apply_key(db: Session, firm: Firm, computer: Computer | None, text: str, ip: str | None) -> None:
    """Redeem `text` for `firm`. Every kind of wrong key gets its own clear message, and counts as a failed try."""
    who = str(computer.id) if computer else f"firm:{firm.id}"
    _check_key_attempts(who, ip)
    key = services.find_key(db, text)
    if key is None:
        raise _wrong_key(who, ip, "key_invalid", "This renewal key isn't valid. Check it and try again.")
    if key.firm_id != firm.id:
        raise _wrong_key(who, ip, "key_invalid", "This renewal key isn't valid. Check it and try again.")
    state = key.status(now())
    if state == "used":
        raise _wrong_key(who, ip, "key_used", "This renewal key has already been used. Each key works once.")
    if state == "revoked":
        raise _wrong_key(who, ip, "key_revoked", "This renewal key was cancelled. Please contact support.")
    if state == "expired":
        raise _wrong_key(
            who,
            ip,
            "key_expired",
            f"This renewal key expired on {key.expires_at.astimezone(money.IST):%d %b %Y}. "
            "Please contact support for a new one.",
        )
    services.redeem_key(db, key, firm, computer)


# ------------------------------------------------------------------ activation (first time, with a password)


def activate(
    db: Session,
    *,
    email: str,
    password: str,
    machine_id: str,
    machine_name: str,
    app_version: str,
    device_key: str,
    renewal_key: str | None,
    ip: str | None,
) -> Issued:
    config = services.settings(db)
    _check_version(config, app_version)
    try:
        licence.device_public_key(device_key)
    except ValueError as error:
        raise OfficeError(400, "bad_request", f"Invalid device key: {error}") from None

    user = customers.authenticate(db, email, password, ip, channel="desktop app")
    if user is None:
        if customers.is_locked(db, email):
            raise OfficeError(423, "locked", "Too many wrong passwords. Try again in 15 minutes.")
        raise OfficeError(401, "invalid_credentials", "Wrong email or password.")
    firm = user.firm
    name = machine_name.strip()[:120]
    if user.role not in MANAGER_ROLES:
        raise _refuse(
            db, firm, name, "not_allowed", "Only the firm's owner or an admin can set up the main computer.", 403, ip
        )
    if firm.blocked:
        raise _refuse(db, firm, name, "firm_blocked", "This account is blocked. Please contact support.", 403, ip)

    mhash = licence.machine_hash(machine_id)
    computer = db.scalar(select(Computer).where(Computer.firm_id == firm.id, Computer.machine_hash == mhash))
    other = db.scalar(
        select(Computer).where(
            Computer.firm_id == firm.id,
            Computer.machine_hash != mhash,
            Computer.blocked.is_(False),
            Computer.device_key.is_not(None),  # computers from the old per-start login don't count
        )
    )
    if other is not None:
        raise _refuse(
            db,
            firm,
            name,
            "master_exists",
            f"Your licence is already set up on '{other.name or 'another computer'}'. Only one main computer is "
            "allowed; contact support to move it.",
            403,
            ip,
        )
    if computer is not None and computer.blocked:
        raise _refuse(db, firm, name, "computer_blocked", "This computer has been blocked. Contact support.", 403, ip)
    if computer is None:
        computer = Computer(firm_id=firm.id, machine_hash=mhash, name=name)
        db.add(computer)
        audit(db, None, "computer.add", f"Main computer '{name}' set up by {user.email}", firm=firm, ip=ip)
    else:
        audit(db, None, "computer.reactivate", f"Main computer '{name}' set up again by {user.email}", firm=firm, ip=ip)
    # A new installation (or a reinstall on the same PC) brings a new device key; its counter starts again.
    computer.device_key, computer.checkin_seq = device_key, 0
    computer.app_version, computer.last_seen, computer.last_checkin_at = app_version[:40], now(), now()
    if name:
        computer.name = name
    db.flush()

    if renewal_key and renewal_key.strip():
        _apply_key(db, firm, computer, renewal_key, ip)
    issued = _access(db, firm, computer, config, ip)
    issued.user = user
    audit(db, None, "app.activate", f"Licence issued to '{computer.name}' ({app_version})", firm=firm, ip=ip)
    db.commit()
    return issued


# ------------------------------------------------------------------ signed requests from the master


def _signed_computer(db: Session, body: dict, ip: str | None) -> Computer:
    try:
        computer = db.get(Computer, uuid.UUID(str(body.get("computer_id"))))
    except ValueError:
        computer = None
    if computer is None or not computer.device_key:
        raise OfficeError(401, "unknown_computer", "This computer isn't set up. Sign in again as the owner.")
    if not licence.signature_valid(computer.device_key, body):
        audit(db, None, "app.bad_signature", f"Bad signature from '{computer.name}'", firm=computer.firm, ip=ip)
        db.commit()
        raise OfficeError(401, "bad_signature", "This computer couldn't prove who it is. Sign in again as the owner.")
    seq = int(body.get("seq", 0))
    if seq <= computer.checkin_seq:
        raise OfficeError(409, "replayed", "This request was already used. Check the computer's date and time.")
    computer.checkin_seq = seq
    return computer


def _devices(raw: object) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > 500:
        raise OfficeError(400, "bad_request", "Invalid device list.")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise OfficeError(400, "bad_request", "Invalid device list.")
        out.append(
            {
                "id": str(item.get("id", ""))[:64],
                "name": str(item.get("name", ""))[:120],
                "last_seen": str(item.get("last_seen", ""))[:40],
            }
        )
    return out


def _parse_time(raw: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(raw)) if raw else None
    except ValueError:
        return None


def checkin(db: Session, body: dict, ip: str | None) -> Issued:
    """The master's regular call: report its state, receive a fresh licence (or the reason it can't have one)."""
    config = services.settings(db)
    computer = _signed_computer(db, body, ip)
    firm = computer.firm
    app_version = str(body.get("app_version", ""))[:40]
    devices = _devices(body.get("devices", []))
    computer.app_version, computer.last_seen, computer.last_checkin_at = app_version, now(), now()
    computer.devices = devices
    computer.last_backup_at = _parse_time(body.get("last_backup_at")) or computer.last_backup_at
    db.flush()
    _check_version(config, app_version)
    sub = firm.subscription
    if sub is not None and len(devices) + 1 > sub.computers_allowed:
        raise _refuse(
            db,
            firm,
            computer.name,
            "device_limit",
            f"Your plan allows {sub.computers_allowed} computer(s) including the main one, but "
            f"{len(devices) + 1} are connected. Remove a PC in Settings → Devices.",
            403,
            ip,
        )
    issued = _access(db, firm, computer, config, ip)
    db.commit()
    return issued


def redeem(db: Session, body: dict, ip: str | None) -> Issued:
    """A renewal key entered on the master (usually after expiry): start the paid period, return a new licence."""
    config = services.settings(db)
    computer = _signed_computer(db, body, ip)
    db.commit()  # the counter is spent even if the key is wrong
    firm = computer.firm
    if firm.blocked:
        raise _refuse(
            db, firm, computer.name, "firm_blocked", "This account is blocked. Please contact support.", 403, ip
        )
    if computer.blocked:
        raise _refuse(
            db, firm, computer.name, "computer_blocked", "This computer has been blocked. Contact support.", 403, ip
        )
    _apply_key(db, firm, computer, str(body.get("key", "")), ip)
    issued = _access(db, firm, computer, config, ip)
    db.commit()
    return issued
