"""The main computer's API: activation, signed check-ins, renewal keys, and every rule that refuses a licence."""

import base64
import json
from datetime import timedelta

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import select

from app import licence, money, services
from app.config import get_settings
from app.models import Computer, CustomerUser, Firm, RenewalKey
from tests.test_site_and_app import PASSWORD, activate, payment_key, plans, register  # noqa: F401  (fixture)

MACHINE = "machine-guid-0001-aaaa"
pytestmark = pytest.mark.usefixtures("plans")  # every test runs with the standard plans


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class Master:
    """What the app on the main computer does: owns a device key, signs requests with an increasing counter."""

    def __init__(self, client, machine=MACHINE):
        self.client, self.machine = client, machine
        self.key = Ed25519PrivateKey.generate()
        raw = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.device_key = b64(raw)
        self.computer_id, self.seq = None, 0

    def activate(self, email="shah@example.com", password=PASSWORD, renewal_key=None, version="1.0.0"):
        body = {
            "email": email,
            "password": password,
            "machine_id": self.machine,
            "machine_name": "PARTNER-CABIN",
            "app_version": version,
            "device_key": self.device_key,
        }
        if renewal_key:
            body["renewal_key"] = renewal_key
        response = self.client.post("/api/app/v1/activate", json=body)
        if response.status_code == 200:
            self.computer_id = response.json()["computer_id"]
        return response

    def signed(self, **fields) -> dict:
        self.seq += 1
        body = {"computer_id": self.computer_id, "seq": self.seq, "app_version": "1.0.0", **fields}
        message = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        return body | {"signature": b64(self.key.sign(message))}

    def checkin(self, **fields):
        return self.client.post("/api/app/v1/checkin", json=self.signed(**fields))

    def redeem(self, key):
        return self.client.post("/api/app/v1/redeem", json=self.signed(key=key))


def code(response) -> str:
    return response.json().get("code", "")


def claims_of(response, public_key, machine=MACHINE) -> dict:
    return licence.verify(response.json()["licence"], public_key, licence.machine_hash(machine))


def firm_of(db, email="shah@example.com") -> Firm:
    db.expire_all()
    return db.get(Firm, db.scalar(select(CustomerUser.firm_id).where(CustomerUser.email == email)))


@pytest.fixture
def master(client):
    return Master(client)


# ------------------------------------------------------------------ activation


def test_activation_needs_a_key_until_paid_and_the_owner(client, db, admin, public_key, master):
    register(client)
    refused = master.activate()
    assert (
        refused.status_code == 402 and code(refused) == "no_subscription" and "renewal key" in refused.json()["message"]
    )
    assert master.activate(password="wrong-password-1").status_code == 401

    key = payment_key(db, admin)
    response = master.activate(renewal_key=key.lower().replace("-", " "))  # typing is forgiving
    assert response.status_code == 200, response.text
    claims = claims_of(response, public_key)
    assert claims["firm"]["name"] == "Shah & Associates" and claims["plan"]["code"] == "team"
    assert claims["dev"] == master.device_key and claims["computers"] == 2
    sub = firm_of(db).subscription
    assert claims["access_until"] == int(licence.end_of_day(sub.ends_on + timedelta(days=2)).timestamp())  # grace 2
    assert claims["export_until"] - claims["access_until"] == 30 * 86400
    assert abs(claims["offline_until"] - claims["iat"] - 2 * 86400) <= 1
    assert response.json()["subscription"]["status"] == "active"
    assert response.json()["user"] == {"email": "shah@example.com", "name": "Rakesh Shah", "role": "owner"}
    assert master.checkin().json()["user"] is None  # only activation says who signed in
    computer = db.scalar(select(Computer))
    assert computer.machine_hash != MACHINE and computer.device_key == master.device_key


def test_only_the_owner_or_an_admin_sets_up_the_main_computer(client, db, admin, public_key, master):
    register(client)
    activate(db, admin)
    firm = firm_of(db)
    from app import customers

    customers.add_member(
        db, None, firm, name="Staff", email="staff@example.com", role="member", password="staff-password-12", ip=None
    )
    response = master.activate(email="staff@example.com", password="staff-password-12")
    assert response.status_code == 403 and code(response) == "not_allowed"


def test_one_main_computer_per_firm_and_reinstall_replaces_the_device_key(client, db, admin, public_key):
    register(client)
    activate(db, admin)
    first = Master(client)
    assert first.activate().status_code == 200
    other = Master(client, machine="machine-guid-0002-bbbb")
    response = other.activate()
    assert (
        response.status_code == 403
        and code(response) == "master_exists"
        and "PARTNER-CABIN" in response.json()["message"]
    )

    reinstall = Master(client)  # same computer, new installation: new device key
    assert reinstall.activate().status_code == 200
    assert first.checkin().status_code == 401  # the old installation's key no longer counts
    assert reinstall.checkin().status_code == 200


# ------------------------------------------------------------------ signed check-ins


def test_checkin_is_signed_and_cannot_be_replayed_or_forged(client, db, admin, public_key, master):
    register(client)
    activate(db, admin)
    master.activate()
    body = master.signed(devices=[{"id": "pc-1", "name": "Reception"}], last_backup_at="2026-12-09T22:00:00+05:30")
    first = client.post("/api/app/v1/checkin", json=body)
    assert first.status_code == 200, first.text
    assert claims_of(first, public_key)["sub"] == master.computer_id
    assert client.post("/api/app/v1/checkin", json=body).status_code == 409  # same counter again

    tampered = master.signed()
    tampered["app_version"] = "9.9.9"
    assert client.post("/api/app/v1/checkin", json=tampered).status_code == 401
    stranger = Master(client)
    stranger.computer_id, stranger.seq = master.computer_id, 1000
    assert stranger.checkin().status_code == 401  # someone else's key
    computer = db.scalar(select(Computer))
    db.refresh(computer)
    assert computer.devices[0]["name"] == "Reception" and computer.last_backup_at is not None


def test_checkin_refuses_more_office_pcs_than_the_plan_allows(client, db, admin, public_key, master):
    register(client)
    activate(db, admin)  # Team: 2 computers, the main one included
    master.activate()
    assert master.checkin(devices=[{"id": "pc-1", "name": "Reception"}]).status_code == 200
    too_many = master.checkin(devices=[{"id": "pc-1"}, {"id": "pc-2"}])
    assert too_many.status_code == 403 and code(too_many) == "device_limit"


def test_block_stops_the_licence_at_next_checkin(client, db, admin, public_key, master):
    register(client)
    activate(db, admin)
    master.activate()
    computer = db.scalar(select(Computer))
    services.set_computer_blocked(db, admin, computer, computer.firm, True, None, reason="shared")
    assert code(master.checkin()) == "computer_blocked"
    services.set_computer_blocked(db, admin, computer, computer.firm, False, None)
    firm = firm_of(db)
    services.set_blocked(db, admin, firm, True, "misuse", None)
    assert code(master.checkin()) == "firm_blocked"
    assert code(master.redeem(payment_key(db, admin))) == "firm_blocked"


def test_minimum_version_and_offline_limit(client, db, admin, public_key, master):
    register(client)
    activate(db, admin)
    master.activate()
    services.set_offline_days(db, admin, firm_of(db), 7, None)
    claims = claims_of(master.checkin(), public_key)
    assert abs(claims["offline_until"] - claims["iat"] - 7 * 86400) <= 1
    services.save_settings(db, admin, {"min_app_version": "1.2"}, None)
    assert code(master.checkin()) == "update_required"


# ------------------------------------------------------------------ expiry and renewal keys


def test_expired_firm_is_refused_then_renewed_with_a_key(client, db, admin, public_key, master):
    register(client)
    firm = activate(db, admin)
    master.activate()
    firm = firm_of(db)
    firm.subscription.ends_on = money.today() - timedelta(days=3)  # past the 2 grace days
    db.commit()
    expired = master.checkin()
    assert expired.status_code == 402 and code(expired) == "expired"

    renewed = master.redeem(payment_key(db, admin))
    assert renewed.status_code == 200, renewed.text
    sub = firm_of(db).subscription
    assert sub.ends_on == money.period_end(money.today(), 1)  # after expiry the period starts today
    assert claims_of(renewed, public_key)["ends_on"] == sub.ends_on.isoformat()


def test_grace_days_keep_the_app_working(client, db, admin, public_key, master):
    register(client)
    activate(db, admin)
    master.activate()
    firm = firm_of(db)
    firm.subscription.ends_on = money.today() - timedelta(days=1)
    db.commit()
    response = master.checkin()
    assert response.status_code == 200 and response.json()["subscription"]["status"] == "grace"


def test_early_renewal_continues_from_the_end_date(client, db, admin, public_key, master):
    register(client)
    activate(db, admin)
    master.activate()
    before = firm_of(db).subscription.ends_on
    assert master.redeem(payment_key(db, admin)).status_code == 200
    assert firm_of(db).subscription.ends_on == money.period_end(before + timedelta(days=1), 1)


def test_a_key_works_once_only_for_its_firm_and_only_while_valid(client, db, admin, public_key, master):
    register(client)
    register(client, email="other@example.com", firm_name="Other & Co")
    activate(db, admin)
    master.activate()

    key = payment_key(db, admin)
    assert master.redeem(key).status_code == 200
    assert code(master.redeem(key)) == "key_used"
    assert code(master.redeem(payment_key(db, admin, email="other@example.com"))) == "key_invalid"
    assert code(master.redeem("not-a-key")) == "key_invalid"

    late = payment_key(db, admin)
    row = services.find_key(db, late)
    row.expires_at = services.now() - timedelta(seconds=1)
    db.commit()
    assert code(master.redeem(late)) == "key_expired"

    revoked = payment_key(db, admin)
    services.revoke_key(db, admin, services.find_key(db, revoked), "paid by mistake", None)
    assert code(master.redeem(revoked)) == "key_revoked"


def test_wrong_keys_are_rate_limited(client, db, admin, public_key, master):
    register(client)
    activate(db, admin)
    master.activate()
    for _ in range(get_settings().redeem_failures_per_15min):
        assert code(master.redeem("KH-00000-00000-00000-00000")) == "key_invalid"
    good = payment_key(db, admin)
    limited = master.redeem(good)
    assert limited.status_code == 429 and code(limited) == "rate_limited"
    assert services.find_key(db, good).used_at is None  # refused before the key was even looked at


def test_keys_are_stored_only_as_fingerprints(client, db, admin):
    register(client)
    key = payment_key(db, admin)
    row = db.scalar(select(RenewalKey))
    raw = key.replace("KH-", "").replace("-", "")
    assert raw not in row.key_hash and row.hint == raw[-4:] and len(row.key_hash) == 64
    assert abs((row.expires_at - row.created_at) - timedelta(days=29)) < timedelta(seconds=1)


# ------------------------------------------------------------------ server state and input


def test_public_keys_and_missing_signing_key(client, db, admin, public_key, master, monkeypatch):
    keys = client.get("/api/app/v1/public-keys").json()["keys"]
    assert keys[0]["pem"] == public_key
    register(client)
    activate(db, admin)
    token = master.activate().json()["licence"]
    assert jwt.get_unverified_header(token)["kid"] == keys[0]["kid"]

    def missing():
        raise licence.LicenceKeyMissing("no key")

    monkeypatch.setattr(licence, "private_key", missing)
    response = master.checkin()
    assert response.status_code == 503 and code(response) == "server_not_ready"


def test_input_is_validated(client):
    assert client.post("/api/app/v1/activate", json={"email": "a@b.c", "password": "x"}).status_code == 422
    assert client.post("/api/app/v1/checkin", json={"computer_id": "x"}).status_code == 422
    assert (
        client.post(
            "/api/app/v1/checkin", content=b"not json", headers={"content-type": "application/json"}
        ).status_code
        == 422
    )
