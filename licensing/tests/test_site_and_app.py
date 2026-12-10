import re
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import money, services
from app.config import get_settings
from app.models import Computer, CustomerUser, Firm, PaymentClaim, Plan

PASSWORD = "customer-password-1"
MACHINE = "machine-guid-0001-aaaa"


@pytest.fixture
def plans(db, admin):
    def make(code, name, price, computers, **extra):
        data = (
            dict(
                name=name,
                code=code,
                description=f"{name} plan",
                price_paise=price,
                billing_months=1,
                computers_included=computers,
                extra_computer_paise=69900,
                max_users=None,
                invoice_limit=None,
                is_active=True,
                is_public=True,
                sort_order=0,
            )
            | extra
        )
        return services.save_plan(db, admin, None, data, None)

    return {
        "solo": make("solo", "Solo", 99900, 1),
        "team": make("team", "Team", 249900, 2, max_users=3),
        "secret": make("secret", "Secret deal", 100, 1, is_public=False),
        "old": make("old", "Old plan", 5000, 1, is_active=False),
    }


def register(client, email="shah@example.com", plan="team", **overrides):
    data = {
        "plan": plan,
        "firm_name": "Shah & Associates",
        "name": "Rakesh Shah",
        "email": email,
        "mobile": "98250 12345",
        "city": "Surat",
        "password": PASSWORD,
        "confirm_password": PASSWORD,
        "terms": "on",
    } | overrides
    return client.post("/register", data=data, follow_redirects=False)


def csrf(client):
    return re.search(r'name="csrf" value="([^"]+)"', client.get("/account").text).group(1)


def payment_key(db, admin, email="shah@example.com", plan_code="team", computers=None, periods=1) -> str:
    """Record a payment for the firm of `email` the way the admin does; returns the renewal key it makes."""
    user = db.scalar(select(CustomerUser).where(CustomerUser.email == email))
    firm = db.get(Firm, user.firm_id)
    plan = db.scalar(select(Plan).where(Plan.code == plan_code))
    _payment, key = services.record_payment(
        db,
        admin,
        firm,
        plan=plan,
        computers=computers or plan.computers_included,
        periods=periods,
        amount_paise=294882,
        method="upi",
        utr="UTR1",
        paid_on=money.today(),
        note="",
        ip=None,
    )
    return key


def activate(db, admin, email="shah@example.com", plan_code="team", computers=None, ends_on=None):
    """Pay and redeem the key straight away (as if entered in the app): the firm is active."""
    key = payment_key(db, admin, email, plan_code, computers)
    user = db.scalar(select(CustomerUser).where(CustomerUser.email == email))
    firm = db.get(Firm, user.firm_id)
    services.redeem_key(db, services.find_key(db, key), firm, None)
    db.commit()
    if ends_on:
        db.refresh(firm)
        firm.subscription.ends_on = ends_on
        db.commit()
    return firm


# ------------------------------------------------------------------ public website


def test_pricing_shows_only_public_plans_on_sale(client, plans):
    page = client.get("/").text
    assert "Solo" in page and "Team" in page
    assert "Secret deal" not in page and "Old plan" not in page
    assert "₹1,178.82 incl. GST" in page  # 999 + 18%


def test_register_creates_pending_firm_and_shows_how_to_pay(client, plans, db):
    response = register(client)
    assert response.status_code == 303 and response.headers["location"] == "/account"
    firm = db.scalar(select(Firm))
    owner = db.scalar(select(CustomerUser))
    assert (owner.role, owner.firm_id, firm.requested_plan_id) == ("owner", firm.id, plans["team"].id)
    page = client.get("/account").text
    assert "Pending payment" in page and firm.reference in page
    assert "₹2,948.82" in page  # team price incl. GST
    assert "Download for Windows" not in page


@pytest.mark.parametrize(
    "overrides",
    [
        {"confirm_password": "different-password"},
        {"password": "short", "confirm_password": "short"},
        {"terms": ""},
        {"mobile": ""},
        {"plan": "secret"},
        {"plan": "old"},
        {"email": "bad"},
        {"name": ""},
    ],
)
def test_register_validation(client, plans, overrides):
    assert register(client, **overrides).status_code == 400


def test_register_duplicate_email(client, plans):
    register(client)
    client.cookies.clear()
    assert register(client, email="SHAH@example.com").status_code == 400


def test_register_rate_limit(client, plans, monkeypatch):
    monkeypatch.setattr(get_settings(), "register_ip_per_hour", 2)
    assert register(client, email="a@example.com").status_code == 303
    client.cookies.clear()
    assert register(client, email="b@example.com").status_code == 303
    client.cookies.clear()
    assert register(client, email="c@example.com").status_code == 429


def test_login_logout_and_protected_pages(client, plans):
    register(client)
    client.cookies.clear()
    for url in ("/account", "/account/team", "/account/computers", "/account/password"):
        assert client.get(url, follow_redirects=False).headers["location"] == "/login"
    assert client.post("/login", data={"email": "shah@example.com", "password": "wrong"}).status_code == 401
    assert (
        client.post(
            "/login", data={"email": "shah@example.com", "password": PASSWORD}, follow_redirects=False
        ).status_code
        == 303
    )
    assert client.post("/logout", data={"csrf": csrf(client)}, follow_redirects=False).status_code == 303
    assert client.get("/account", follow_redirects=False).status_code == 303


def test_posts_need_csrf(client, plans):
    register(client)
    assert client.post("/account/paid", data={"amount": "1"}).status_code == 403


# ------------------------------------------------------------------ "I have paid" → admin confirms


def test_payment_claim_flow(client, plans, db, admin):
    register(client)
    response = client.post(
        "/account/paid",
        data={
            "csrf": csrf(client),
            "amount": "2948.82",
            "method": "upi",
            "utr": "4309 1234".replace(" ", ""),
            "paid_on": money.today().isoformat(),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    claim = db.scalar(select(PaymentClaim))
    assert (claim.status, claim.amount_paise, claim.utr) == ("open", 294882, "43091234")
    assert "We're checking 1 payment" in client.get("/account").text

    from tests.conftest import Browser

    admin_client = type(client)(client.app)
    browser = Browser(admin_client)
    assert "Customers say they've paid" in browser.get("/admin/").text
    firm = db.scalar(select(Firm))
    prefilled = browser.get(f"/admin/firms/{firm.id}?claim={claim.id}").text
    assert 'value="2948.82"' in prefilled and 'name="claim_id"' in prefilled
    response = browser.post(
        f"/admin/firms/{firm.id}/payment",
        {
            "plan_id": str(plans["team"].id),
            "computers": "2",
            "periods": "1",
            "amount": "2948.82",
            "method": "upi",
            "utr": claim.utr,
            "paid_on": money.today().isoformat(),
            "claim_id": str(claim.id),
        },
    )
    assert response.status_code == 200 and "shown only this once" in response.text
    key = re.search(r"KH-[0-9A-Z]{5}(?:-[0-9A-Z]{5}){3}", response.text).group(0)
    db.refresh(claim)
    assert claim.status == "confirmed"
    # Paid, but nothing starts until the key is entered in the app.
    assert "Pending payment" in client.get("/account").text
    db.refresh(firm)
    services.redeem_key(db, services.find_key(db, key), firm, None)
    db.commit()

    page = client.get("/account").text
    assert "Active" in page and "installer will be available here soon" in page
    services.save_settings(
        db, admin, {"download_url": "https://downloads.example/KnowledgeHub-Setup.exe", "latest_version": "1.0.0"}, None
    )
    assert "https://downloads.example/KnowledgeHub-Setup.exe" in client.get("/account").text


def test_payment_claim_validation(client, plans):
    register(client)
    token = csrf(client)
    base = {"csrf": token, "amount": "100", "method": "upi", "utr": "ABC12345", "paid_on": money.today().isoformat()}
    assert client.post("/account/paid", data=base | {"utr": "x"}).status_code == 400
    assert client.post("/account/paid", data=base | {"method": "cash"}).status_code == 400
    future = (money.today() + timedelta(days=1)).isoformat()
    assert client.post("/account/paid", data=base | {"paid_on": future}).status_code == 400
    assert client.post("/account/paid", data=base | {"amount": "0"}).status_code == 400


def test_download_shown_before_payment_but_hidden_when_blocked(client, plans, db, admin):
    services.save_settings(db, admin, {"download_url": "https://downloads.example/setup.exe"}, None)
    register(client)
    page = client.get("/account").text
    assert "downloads.example" in page and "renewal key" in page  # install, then enter the key from the payment
    firm = db.scalar(select(Firm))
    services.set_blocked(db, admin, firm, True, "shared licence", None)
    assert "downloads.example" not in client.get("/account").text


# ------------------------------------------------------------------ team and computers


def test_team_management(client, plans, db, admin):
    register(client)
    activate(db, admin)
    token = csrf(client)
    add = {"csrf": token, "name": "Asha", "email": "asha@example.com", "role": "member", "password": "member-pass-123"}
    assert client.post("/account/team", data=add, follow_redirects=False).status_code == 303
    assert client.post("/account/team", data=add | {"email": "x@example.com", "role": "owner"}).status_code == 400
    assert (
        client.post("/account/team", data=add | {"email": "b@example.com"}, follow_redirects=False).status_code == 303
    )
    # Team plan allows 3 people: owner + 2.
    assert client.post("/account/team", data=add | {"email": "c@example.com"}).status_code == 400
    owner = db.scalar(select(CustomerUser).where(CustomerUser.role == "owner"))
    client.post(f"/account/team/{owner.id}", data={"csrf": token, "active": "0"})
    db.refresh(owner)
    assert owner.is_active

    # A member can't manage the team.
    member_client = type(client)(client.app)
    member_client.post("/login", data={"email": "asha@example.com", "password": "member-pass-123"})
    assert (
        member_client.post(
            "/account/team", data=add | {"csrf": csrf(member_client), "email": "d@example.com"}
        ).status_code
        == 400
    )


def test_cannot_touch_another_firms_people_or_computers(client, plans, db, admin):
    register(client, email="other@example.com")
    other = db.scalar(select(CustomerUser).where(CustomerUser.email == "other@example.com"))
    computer = Computer(firm_id=other.firm_id, machine_hash="b" * 64, name="Their PC")
    db.add(computer)
    db.commit()
    client.cookies.clear()
    register(client)
    token = csrf(client)
    assert client.post(f"/account/team/{other.id}", data={"csrf": token, "active": "0"}).status_code == 404
    assert client.post(f"/account/computers/{computer.id}/remove", data={"csrf": token}).status_code == 404
    assert client.post(f"/account/team/{uuid.uuid4()}", data={"csrf": token, "active": "0"}).status_code == 404


def test_self_service_computer_removal_is_limited(client, plans, db, admin):
    services.save_settings(db, admin, {"computer_changes_per_month": "1"}, None)
    register(client)
    firm = activate(db, admin)
    pcs = [Computer(firm_id=firm.id, machine_hash=c * 64, name=f"PC {c}") for c in "cd"]
    db.add_all(pcs)
    db.commit()
    ids = [pc.id for pc in pcs]
    token = csrf(client)
    client.post(f"/account/computers/{ids[0]}/remove", data={"csrf": token})
    client.post(f"/account/computers/{ids[1]}/remove", data={"csrf": token})
    db.expire_all()
    assert db.get(Computer, ids[0]) is None and db.get(Computer, ids[1]) is not None


def test_admin_payment_form_defaults_to_the_chosen_plans_computers(client, plans, db, admin):
    from tests.conftest import Browser

    register(client)  # chose Team (2 computers)
    firm = db.scalar(select(Firm))
    page = Browser(type(client)(client.app)).get(f"/admin/firms/{firm.id}").text
    assert re.search(r'name="computers" inputmode="numeric" value="2"', page)


def test_admin_resets_customer_password(client, plans, db, admin):
    from tests.conftest import Browser

    register(client)
    owner = db.scalar(select(CustomerUser))
    browser = Browser(type(client)(client.app))
    url = f"/admin/firms/{owner.firm_id}/users/{owner.id}/password"
    assert browser.post(url, {"password": "short"}).status_code == 400
    assert browser.post(url, {"password": "brand-new-password"}).status_code == 303
    client.cookies.clear()
    assert (
        client.post(
            "/login", data={"email": owner.email, "password": "brand-new-password"}, follow_redirects=False
        ).status_code
        == 303
    )
