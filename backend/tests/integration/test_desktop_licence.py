"""Installed app on the firm's main computer (LICENCE_MODE=desktop): a stored, signed licence checked offline.

A fake licence server (FakeServer) stands in for the real one: it verifies the app's signatures and counters exactly
as the server does, and issues licences signed with a test key that the app is told to trust.
"""

import base64
import hashlib
import json
import time
import uuid
from datetime import UTC, date, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from sqlalchemy import select

from app.core.config import get_settings
from app.licensing import client as licence_client
from app.licensing import keys, sealed, store
from app.licensing import service as licensing
from app.licensing.machine import machine_id
from app.models import Membership, Organization, User

SERVER_KEY = Ed25519PrivateKey.generate()
PASSWORD = "owner-password-123"
IST_MIDNIGHT = timedelta(hours=-5, minutes=-30)  # midnight India time, as UTC offset from the date


def b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def end_of_day(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(days=1) + IST_MIDNIGHT


class FakeServer:
    """Behaves like licensing/app/office.py for the parts the app relies on."""

    def __init__(self):
        self.firm_id, self.domain = str(uuid.uuid4()), f"{uuid.uuid4().hex[:8]}.example"
        self.ends_on = date.today() + timedelta(days=30)
        self.computer_id, self.device_key, self.seq = str(uuid.uuid4()), None, 0
        self.refuse: tuple[int, str, str] | None = None
        self.key = SERVER_KEY
        self.machine = machine_id()
        self.calls: list[str] = []

    @property
    def owner(self) -> str:
        return f"owner@{self.domain}"

    def licence(self, now: datetime | None = None) -> str:
        now = now or datetime.now(UTC)
        access = end_of_day(self.ends_on + timedelta(days=2))
        claims = {
            "sub": self.computer_id,
            "mid": keys.machine_hash(self.machine),
            "dev": self.device_key,
            "firm": {"id": self.firm_id, "name": "Shah & Associates", "reference": "KH-12345"},
            "plan": {"code": "team", "name": "Team", "max_users": None, "invoice_limit": None},
            "computers": 3,
            "ends_on": self.ends_on.isoformat(),
            "trial": False,
            "iss": keys.ISSUER,
            "aud": keys.AUDIENCE,
            "iat": int(now.timestamp()),
            "nbf": int(now.timestamp()) - 300,
            "exp": int((access + timedelta(days=30)).timestamp()),
            "access_until": int(access.timestamp()),
            "export_until": int((access + timedelta(days=30)).timestamp()),
            "offline_until": int((now + timedelta(days=2)).timestamp()),
            "jti": str(uuid.uuid4()),
        }
        public = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        return jwt.encode(claims, self.key, algorithm="EdDSA", headers={"kid": hashlib.sha256(public).hexdigest()[:16]})

    def reply(self, user: dict | None = None) -> dict:
        return {
            "licence": self.licence(),
            "computer_id": self.computer_id,
            "firm": {"name": "Shah & Associates", "reference": "KH-12345"},
            "subscription": {"plan": "Team", "ends_on": self.ends_on.isoformat(), "status": "active"},
            "server_time": datetime.now(UTC).isoformat(),
            "user": user,
        }

    def post(self, path: str, body: dict) -> dict:
        self.calls.append(path)
        if path == "activate":
            if body["password"] != PASSWORD or body["email"] not in (self.owner, f"staff@{self.domain}"):
                raise licence_client.ServerRefusal(401, "invalid_credentials", "Wrong email or password.")
            if body["email"].startswith("staff@"):
                raise licence_client.ServerRefusal(403, "not_allowed", "Only the firm's owner or an admin can set up.")
            self.device_key, self.seq = body["device_key"], 0
            if body.get("renewal_key") == "KH-GOOD":
                self.ends_on = date.today() + timedelta(days=30)
            return self.reply({"email": body["email"], "name": "Rakesh Shah", "role": "owner"})
        # Signed calls: verify like the server does.
        message = json.dumps(
            {k: v for k, v in body.items() if k != "signature"},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
        Ed25519PublicKey.from_public_bytes(b64decode(self.device_key)).verify(b64decode(body["signature"]), message)
        if body["computer_id"] != self.computer_id:
            raise licence_client.ServerRefusal(401, "unknown_computer", "This computer isn't set up.")
        if body["seq"] <= self.seq:
            raise licence_client.ServerRefusal(409, "replayed", "This request was already used.")
        self.seq = body["seq"]
        if self.refuse:
            raise licence_client.ServerRefusal(*self.refuse)
        if path == "redeem":
            if body["key"] != "KH-GOOD":
                raise licence_client.ServerRefusal(400, "key_used", "This renewal key has already been used.")
            self.ends_on = self.ends_on + timedelta(days=31)
        return self.reply()


@pytest.fixture
def server(monkeypatch, tmp_path):
    """Desktop mode with its own data folder, clock mirror and a fake licence server."""
    public = tmp_path / "server_public.pem"
    public.write_bytes(
        SERVER_KEY.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    settings = get_settings()
    monkeypatch.setattr(settings, "licence_mode", "desktop")
    monkeypatch.setattr(settings, "licence_public_key_file", str(public))
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path / "storage"))
    monkeypatch.setattr(settings, "licence_clock_mirror", str(tmp_path / "mirror" / "clock"))
    keys.trusted.cache_clear()
    licensing._cache.update(token=None, claims=None)
    licensing._last_tick[0] = datetime.min.replace(tzinfo=UTC)
    fake = FakeServer()
    monkeypatch.setattr(licence_client, "post", fake.post)
    yield fake
    keys.trusted.cache_clear()
    licensing._cache.update(token=None, claims=None)


@pytest.fixture
def db_session():
    from app.database.session import SessionLocal

    with SessionLocal() as session:
        yield session


def activate(client, server, renewal_key=None, email=None):
    body = {"email": email or server.owner, "password": PASSWORD}
    if renewal_key:
        body["renewal_key"] = renewal_key
    return client.post("/api/v1/licence/activate", json=body)


def sign_in(client, server, email=None, password=PASSWORD) -> dict:
    response = client.post("/api/v1/auth/login", json={"email": email or server.owner, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def at(monkeypatch, moment: datetime):
    """Pretend it is `moment` for the licence (the computer's clock as the app sees it)."""
    monkeypatch.setattr(licensing, "now", lambda: moment)


def status(client) -> dict:
    return client.get("/api/v1/licence/status").json()


# ------------------------------------------------------------------ setting up


def test_nothing_works_until_the_owner_sets_up_this_computer(client, server):
    assert status(client)["code"] == "setup"
    blocked = client.get("/api/v1/organizations")
    assert blocked.status_code == 402 and blocked.headers["X-Licence-Code"] == "setup"
    assert client.post("/api/v1/auth/register", json={}).status_code in (402, 403)  # never possible


def test_setup_creates_the_owners_local_account_and_then_works_offline(client, server, monkeypatch, db_session):
    response = activate(client, server)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["code"], body["firm"], body["plan"], body["can_work"]) == ("active", "Shah & Associates", "Team", True)

    def offline(*_args, **_kwargs):
        raise licence_client.ServerUnreachable(licence_client.UNREACHABLE)

    monkeypatch.setattr(licence_client, "post", offline)  # from now on, no internet at all
    headers = sign_in(client, server)  # checked against the local account, not the server
    orgs = client.get("/api/v1/organizations", headers=headers).json()
    assert [o["name"] for o in orgs] == ["Shah & Associates"]
    user = db_session.scalar(select(User).where(User.email == server.owner))
    organization = db_session.scalar(select(Organization).where(Organization.licence_firm_id == server.firm_id))
    membership = db_session.scalar(select(Membership).where(Membership.user_id == user.id))
    assert membership.organization_id == organization.id and membership.role == "owner"
    assert client.post("/api/v1/licence/checkin", headers=headers).status_code == 503  # unreachable, still working
    assert status(client)["code"] == "active"


def test_only_owners_and_admins_set_up_and_wrong_passwords_are_refused(client, server):
    wrong = client.post("/api/v1/licence/activate", json={"email": server.owner, "password": "nope-nope-nope"})
    assert wrong.status_code == 401 and wrong.headers["X-Licence-Code"] == "invalid_credentials"
    staff = activate(client, server, email=f"staff@{server.domain}")
    assert staff.status_code == 403 and staff.headers["X-Licence-Code"] == "not_allowed"
    assert status(client)["code"] == "setup"


# ------------------------------------------------------------------ the time windows, offline


def test_offline_limit_then_expiry_then_export_window_then_locked(client, server, monkeypatch):
    activate(client, server)
    headers = sign_in(client, server)
    start = datetime.now(UTC)

    at(monkeypatch, start + timedelta(days=3))  # past the 2-day offline limit
    assert status(client)["code"] == "offline"
    assert client.get("/api/v1/organizations", headers=headers).status_code == 200  # reading still works
    refused = client.post("/api/v1/organizations", headers=headers, json={"name": "New"})
    assert refused.status_code == 402 and "view and export" in refused.json()["detail"]

    access_end = end_of_day(server.ends_on + timedelta(days=2))
    at(monkeypatch, access_end + timedelta(minutes=1))
    assert status(client)["code"] == "expired" and status(client)["can_export"] is True

    at(monkeypatch, access_end + timedelta(days=30, minutes=1))
    assert status(client)["code"] == "locked"
    assert client.get("/api/v1/organizations", headers=headers).status_code == 402


def test_grace_days_keep_everything_working_with_a_warning(client, server, monkeypatch):
    server.ends_on = date.today() - timedelta(days=1)
    activate(client, server)
    state = status(client)
    assert state["code"] == "grace" and state["can_work"] and "enter a renewal key" in state["message"]


def test_turning_the_clock_back_locks_the_app(client, server, monkeypatch):
    activate(client, server)
    headers = sign_in(client, server)
    start = datetime.now(UTC)
    at(monkeypatch, start + timedelta(days=1))
    client.get("/api/v1/organizations", headers=headers)  # the app sees this time and records it
    at(monkeypatch, start + timedelta(hours=2))  # clock set back by 22 hours
    assert status(client)["code"] == "clock_wrong"
    assert client.get("/api/v1/organizations", headers=headers).status_code == 402
    at(monkeypatch, start + timedelta(days=1, minutes=30))  # clock corrected
    assert status(client)["code"] == "active"


def test_an_edited_clock_copy_is_ignored_and_the_other_copy_still_counts(client, server, monkeypatch):
    activate(client, server)
    later = datetime.now(UTC) + timedelta(days=1)
    store.record_time(later)
    main = store.folder() / "clock"
    sealed.write(main, b"100:forged", "kh-clock")  # someone writes an old time
    assert store.latest_seen() == datetime.fromtimestamp(int(later.timestamp()), UTC)  # the mirror copy wins


# ------------------------------------------------------------------ licences that must not be accepted


@pytest.mark.parametrize("problem", ["other_key", "other_computer", "other_installation"])
def test_forged_or_foreign_licences_are_not_accepted(client, server, problem):
    activate(client, server)
    if problem == "other_key":
        server.key = Ed25519PrivateKey.generate()
    elif problem == "other_computer":
        server.machine = "another-machine-0001"
    else:
        server.device_key = base64.urlsafe_b64encode(b"\x01" * 32).decode().rstrip("=")
    state = store.load_state()
    state["licence"] = server.licence()
    store.save_state(state)
    assert status(client)["code"] == "setup"


def test_in_production_a_key_file_cannot_add_a_trusted_key(client, server, monkeypatch):
    activate(client, server)
    monkeypatch.setattr(get_settings(), "app_env", "production")
    keys.trusted.cache_clear()
    licensing._cache.update(token=None, claims=None)
    assert status(client)["code"] == "setup"  # only keys built into the program count


# ------------------------------------------------------------------ check-ins and renewal keys


def test_checkins_are_signed_and_a_block_stops_work_until_lifted(client, server):
    activate(client, server)
    headers = sign_in(client, server)
    assert client.post("/api/v1/licence/checkin", headers=headers).status_code == 200
    first_seq = server.seq

    server.refuse = (403, "firm_blocked", "This account is blocked. Please contact support.")
    refused = client.post("/api/v1/licence/checkin", headers=headers)
    assert refused.status_code == 403 and refused.headers["X-Licence-Code"] == "firm_blocked"
    state = status(client)
    assert state["code"] == "refused" and "blocked" in state["message"] and state["can_export"]
    assert client.post("/api/v1/organizations", headers=headers, json={"name": "X"}).status_code == 402

    server.refuse = None
    assert client.post("/api/v1/licence/checkin", headers=headers).status_code == 200
    assert status(client)["code"] == "active" and server.seq > first_seq


def test_a_removed_computer_forgets_its_licence(client, server):
    activate(client, server)
    headers = sign_in(client, server)
    server.computer_id = str(uuid.uuid4())  # you removed it in the admin panel
    assert client.post("/api/v1/licence/checkin", headers=headers).status_code == 401
    assert status(client)["code"] == "setup"


def test_a_reused_counter_is_moved_past_and_sent_again(client, server):
    activate(client, server)
    headers = sign_in(client, server)
    server.seq = int(time.time() * 1000) + 10  # the server has seen a higher counter (e.g. a restored state file)
    assert client.post("/api/v1/licence/checkin", headers=headers).status_code == 200


def test_renewal_key_restarts_an_expired_licence(client, server, db_session):
    server.ends_on = date.today() - timedelta(days=10)  # past grace: export only
    activate(client, server)
    headers = sign_in(client, server)
    assert status(client)["code"] == "expired"
    bad = client.post("/api/v1/licence/redeem", headers=headers, json={"renewal_key": "KH-USED"})
    assert bad.status_code == 400 and "already been used" in bad.json()["detail"]
    good = client.post("/api/v1/licence/redeem", headers=headers, json={"renewal_key": "KH-GOOD"})
    assert good.status_code == 200, good.text
    assert good.json()["code"] == "active"


def test_only_the_owner_or_an_admin_enters_renewal_keys(client, server, db_session):
    from app.core.security import hash_password

    activate(client, server)
    owner = db_session.scalar(select(User).where(User.email == server.owner))
    org_id = db_session.scalar(select(Membership.organization_id).where(Membership.user_id == owner.id))
    staff = User(email=f"member@{server.domain}", password_hash=hash_password(PASSWORD), full_name="Staff")
    db_session.add(staff)
    db_session.flush()
    db_session.add(Membership(user_id=staff.id, organization_id=org_id, role="member"))
    db_session.commit()
    headers = sign_in(client, server, email=staff.email)
    assert client.post("/api/v1/licence/redeem", headers=headers, json={"renewal_key": "KH-GOOD"}).status_code == 403


# ------------------------------------------------------------------ pieces


def test_sealed_files_round_trip_and_refuse_foreign_files(tmp_path):
    path = tmp_path / "secret"
    sealed.write(path, b"data", "purpose")
    assert sealed.read(path, "purpose") == b"data" and sealed.read(tmp_path / "missing", "purpose") is None
    path.write_bytes(b"KHS1" + b"x" * 20)  # sealed by Windows elsewhere
    with pytest.raises(sealed.SealError):
        sealed.read(path, "purpose")


def test_off_mode_needs_no_licence(client):
    assert client.get("/api/v1/licence/status").json()["mode"] == "off"
