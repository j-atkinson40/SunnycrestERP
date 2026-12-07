"""Card 5's endpoints — the address, the allow-list, the log.

⚠️ `require_admin` on all three, matching the data switch rather than the
upload cards: deciding which addresses may send a tenant its payroll is the
same act as turning the switch on.
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.models.company import Company
from app.models.payroll_inbound import (
    InboundPayrollMessage,
    PayrollInboundAddress,
)
from app.models.user import User
from app.services.payroll import inbound
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture
from tests._two_step import tenant_token

_canonical_tenant = make_canonical_tenant_fixture()

HEADERS = {"X-Company-Slug": "testco"}
ADMIN_UID = "inbound-card-admin"
PAYROLL_UID = "inbound-card-payroll"
GET = "/api/v1/payroll-reports/settings/inbound"
ADDRESS = "/api/v1/payroll-reports/settings/inbound/address"
SENDERS = "/api/v1/payroll-reports/settings/inbound/allowed-senders"


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def _user(db, uid, slug):
    rid = db.execute(text(
        "SELECT id FROM roles WHERE company_id=:c AND slug=:s LIMIT 1"
    ), {"c": TESTCO_ID, "s": slug}).scalar()
    if rid is None:
        pytest.skip(f"testco has no '{slug}' role")
    db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": uid})
    db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})
    db.add(User(id=uid, email=f"{uid}@testco.example.com",
                hashed_password="not-a-credential", first_name="Card",
                last_name="Five", role_id=rid, company_id=TESTCO_ID))
    db.commit()


@pytest.fixture(scope="module")
def tokens():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        _user(db, ADMIN_UID, "admin")
        _user(db, PAYROLL_UID, "payroll")
        yield {"admin": tenant_token(ADMIN_UID, TESTCO_ID),
               "payroll": tenant_token(PAYROLL_UID, TESTCO_ID)}
    finally:
        for uid in (ADMIN_UID, PAYROLL_UID):
            db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": uid})
            db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})
        db.commit()
        db.close()


@pytest.fixture(autouse=True)
def clean():
    from app.database import SessionLocal

    def wipe():
        db = SessionLocal()
        try:
            db.query(InboundPayrollMessage).filter(
                InboundPayrollMessage.tenant_id == TESTCO_ID).delete()
            db.query(PayrollInboundAddress).filter(
                PayrollInboundAddress.tenant_id == TESTCO_ID).delete()
            company = db.query(Company).filter(Company.id == TESTCO_ID).first()
            blob = company.settings
            blob.pop(inbound.PAYROLL_INBOUND_ALLOWED_SENDERS, None)
            company.settings_json = json.dumps(blob)
            db.commit()
        finally:
            db.close()

    wipe()
    yield
    wipe()


def H(token):
    return {"Authorization": f"Bearer {token}", **HEADERS}


# ── the address ─────────────────────────────────────────────────────────

def test_a_tenant_starts_with_NO_address(client, tokens):
    """⚠️ AN ADDRESS IS CREATED BY A DELIBERATE ACT, not conjured by opening a
    settings screen. A tenant that never set this up must not acquire a live
    inbound door because somebody looked at the page."""
    r = client.get(GET, headers=H(tokens["admin"]))
    assert r.status_code == 200, r.text[:200]
    assert r.json()["address"] is None
    assert r.json()["domain"] == "in.getbridgeable.com"


def test_issuing_an_address_is_idempotent(client, tokens):
    first = client.post(ADDRESS, headers=H(tokens["admin"]))
    assert first.status_code == 201, first.text[:200]
    addr = first.json()["address"]
    assert addr and addr.startswith("payroll-")
    assert addr.endswith("@in.getbridgeable.com")

    second = client.post(ADDRESS, headers=H(tokens["admin"]))
    assert second.json()["address"] == addr, (
        "a repeated create must not rotate the address")


def test_replacing_the_address_changes_it_and_keeps_the_old_row(client, tokens):
    """⚠️ `replace=true` IS THE DESTRUCTIVE ONE AND HAS TO BE ASKED FOR. A POST
    that always rotated would let a double-clicked button silently stop the
    Monday email."""
    old = client.post(ADDRESS, headers=H(tokens["admin"])).json()["address"]
    new = client.post(f"{ADDRESS}?replace=true",
                      headers=H(tokens["admin"])).json()["address"]
    assert new != old

    from app.database import SessionLocal
    db = SessionLocal()
    try:
        rows = (db.query(PayrollInboundAddress)
                .filter(PayrollInboundAddress.tenant_id == TESTCO_ID).all())
        assert len(rows) == 2
        assert sum(1 for r in rows if r.active) == 1
    finally:
        db.close()


def test_the_audit_row_does_NOT_carry_the_token(client, tokens):
    """⚠️ THE ADDRESS IS THE CREDENTIAL. It is the only thing between the open
    internet and this tenant's payroll door, and an audit row is read by more
    people and kept longer than the setting it describes."""
    r = client.post(ADDRESS, headers=H(tokens["admin"]))
    token_part = r.json()["address"].split("@")[0][len("payroll-"):]

    from app.database import SessionLocal
    db = SessionLocal()
    try:
        rows = db.execute(text(
            "SELECT changes::text FROM audit_logs WHERE user_id=:u "
            "AND action LIKE 'payroll_inbound_address%'"), {"u": ADMIN_UID}
        ).fetchall()
        assert rows, "the issue was not audited at all"
        for (blob,) in rows:
            assert token_part not in (blob or ""), (
                "the inbound token reached the audit log")
    finally:
        db.close()


# ── the allow-list ──────────────────────────────────────────────────────

def test_the_allow_list_starts_empty(client, tokens):
    assert client.get(GET, headers=H(tokens["admin"])).json()[
        "allowed_senders"] == []


def test_setting_and_clearing_the_allow_list(client, tokens):
    r = client.put(SENDERS, headers=H(tokens["admin"]), json={
        "allowed_senders": ["Reports@Payentry.com", "@payentry.com", " "]})
    assert r.status_code == 200, r.text[:200]
    # Lower-cased, de-duplicated, blanks dropped.
    assert r.json()["allowed_senders"] == ["@payentry.com",
                                           "reports@payentry.com"]

    # ⚠️ EMPTY IS A VALID VALUE — it means "accept nothing", the default, and
    # the right setting for a tenant that has not confirmed Payentry's address.
    cleared = client.put(SENDERS, headers=H(tokens["admin"]),
                         json={"allowed_senders": []})
    assert cleared.status_code == 200
    assert cleared.json()["allowed_senders"] == []


@pytest.mark.parametrize("bad", ["payentry.com", "@", "@x", "not an address"])
def test_a_bare_domain_or_nonsense_is_refused_with_the_right_shape(
        client, tokens, bad):
    """⚠️ A BARE DOMAIN IS REFUSED RATHER THAN GUESSED AT. `sender_matches`
    deliberately does not substring-match, so storing `payentry.com` would
    save a rule that silently never fires — worse than an error."""
    r = client.put(SENDERS, headers=H(tokens["admin"]),
                   json={"allowed_senders": [bad]})
    assert r.status_code == 422, f"{bad}: {r.status_code}"
    assert r.json()["detail"]["code"] == "allowed_sender_malformed"
    assert "@payentry.com" in r.json()["detail"]["message"]


def test_a_non_list_body_is_refused(client, tokens):
    r = client.put(SENDERS, headers=H(tokens["admin"]),
                   json={"allowed_senders": "reports@payentry.com"})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "allowed_senders_not_a_list"


# ── the gates ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("method,url", [
    ("get", GET), ("post", ADDRESS), ("put", SENDERS)])
def test_a_payroll_user_is_refused_all_three(client, tokens, method, url):
    """The card administers the tenant's payroll data. A reviewer does not."""
    kwargs = {"json": {"allowed_senders": []}} if method == "put" else {}
    r = getattr(client, method)(url, headers=H(tokens["payroll"]), **kwargs)
    assert r.status_code in (401, 403), f"{method} {url}: {r.status_code}"


@pytest.mark.parametrize("method,url", [
    ("get", GET), ("post", ADDRESS), ("put", SENDERS)])
def test_an_unauthenticated_caller_is_refused(client, method, url):
    kwargs = {"json": {"allowed_senders": []}} if method == "put" else {}
    r = getattr(client, method)(url, headers=HEADERS, **kwargs)
    assert r.status_code in (401, 403)


# ── the log and the provenance ──────────────────────────────────────────

def test_the_size_limit_is_served_WITH_its_provenance(client, tokens):
    """⚠️ The number and how much it is worth travel together — James's ruling
    3: a declared setting until measured on the real account."""
    body = client.get(GET, headers=H(tokens["admin"])).json()
    assert body["max_attachment_bytes"] == inbound.DEFAULT_MAX_ATTACHMENT_BYTES
    assert body["max_attachment_bytes_provenance"]["status"] == "assumed"


def test_the_log_shows_refusals_with_their_reason(client, tokens):
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        address = inbound.ensure_address(db, TESTCO_ID)
        inbound.record_message(
            db, tenant_id=TESTCO_ID, address=address,
            decision=inbound.Decision(
                outcome="refused_sender_not_allowed",
                reason="nope@elsewhere.test is not an allowed sender",
                findings=[{"kind": "link_not_file", "detail": "a link"}]),
            provider_message_id="em_log_1",
            from_address="nope@elsewhere.test", subject="Hours")
        db.commit()
    finally:
        db.close()

    body = client.get(GET, headers=H(tokens["admin"])).json()
    assert len(body["messages"]) == 1
    msg = body["messages"][0]
    assert msg["outcome"] == "refused_sender_not_allowed"
    assert "not an allowed sender" in msg["reason"]
    assert msg["findings"][0]["kind"] == "link_not_file"
    assert msg["source"] == "email"


def test_the_log_never_shows_another_tenant_s_messages(client, tokens):
    """⚠️ `tenant_id` IS NULLABLE, so an unfiltered read would show unresolved
    mail to every tenant."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        inbound.record_message(
            db, tenant_id=None, address=None,
            decision=inbound.Decision(outcome="refused_unknown_address",
                                      reason="never issued"),
            provider_message_id="em_other_1",
            from_address="stranger@probe.test")
        db.commit()
    finally:
        db.close()

    body = client.get(GET, headers=H(tokens["admin"])).json()
    assert body["messages"] == []

    db = SessionLocal()
    try:
        db.query(InboundPayrollMessage).filter(
            InboundPayrollMessage.tenant_id.is_(None)).delete()
        db.commit()
    finally:
        db.close()
