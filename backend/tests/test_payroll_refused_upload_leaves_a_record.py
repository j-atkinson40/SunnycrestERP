"""A refused upload leaves a record — Payroll 6, James's ruling 5.

⚠️ **THE GAP, MEASURED 2026-12-07 RATHER THAN ASSUMED.** `app/middleware/`
contains exactly one module, `integrity_monitor.py`, and it records no request
outcomes. Every refusal in `upload_export` and `upload_register` raises an
`HTTPException` before `audit_service.log_action` is reached. So a rejected
upload left NO TRACE: not an audit row, not a log line with the file's
identity, nothing. "Susan says the upload was rejected and I can't see why" had
no answer anywhere in the system.

⚠️ **AND THE RECORD HAS TO SURVIVE THE REQUEST THAT FAILED.** The refusal is
raised mid-request and the request's transaction is discarded; a row written on
that session would be rolled back with it. `record_upload_refusal` opens its
own session for exactly this reason, which is the thing
`test_the_record_survives_the_rolled_back_request` is really asserting.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.models.payroll_inbound import InboundPayrollMessage
from app.models.user import User
from app.services.payroll import inbound_storage
from tests._payroll_switch import payroll_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture
from tests._two_step import tenant_token
from tests.fixtures.payroll import register_fixture
from tests.fixtures.payroll.build_hours_pdf import build as build_hours

_canonical_tenant = make_canonical_tenant_fixture()

HEADERS = {"X-Company-Slug": "testco"}
ADMIN_UID = "refused-upload-admin"
HOURS_UPLOAD = "/api/v1/payroll-reports/weeks/upload"
REGISTER_UPLOAD = "/api/v1/payroll-reports/register/upload"


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture(scope="module")
def token():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        rid = db.execute(text(
            "SELECT id FROM roles WHERE company_id=:c AND slug='admin' LIMIT 1"
        ), {"c": TESTCO_ID}).scalar()
        if rid is None:
            pytest.skip("testco has no 'admin' role")
        db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": ADMIN_UID})
        db.execute(text("DELETE FROM users WHERE id=:u"), {"u": ADMIN_UID})
        db.add(User(id=ADMIN_UID, email=f"{ADMIN_UID}@testco.example.com",
                    hashed_password="not-a-credential", first_name="Refused",
                    last_name="Admin", role_id=rid, company_id=TESTCO_ID))
        db.commit()
        yield tenant_token(ADMIN_UID, TESTCO_ID)
    finally:
        db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": ADMIN_UID})
        db.execute(text("DELETE FROM users WHERE id=:u"), {"u": ADMIN_UID})
        db.commit()
        db.close()


@pytest.fixture(autouse=True)
def clean():
    from app.database import SessionLocal

    def wipe():
        db = SessionLocal()
        try:
            db.query(InboundPayrollMessage).filter(
                InboundPayrollMessage.source == "upload").delete()
            db.commit()
        finally:
            db.close()

    wipe()
    yield
    wipe()


@pytest.fixture
def switch():
    with payroll_switch(TESTCO_ID, True):
        yield


@pytest.fixture
def switch_off():
    """⚠️ ESTABLISHED, NOT INHERITED — testco's switch is ON in the shared dev
    database, so omitting this fixture would measure whatever it holds."""
    with payroll_switch(TESTCO_ID, False):
        yield


def _records():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        return (db.query(InboundPayrollMessage)
                .filter(InboundPayrollMessage.source == "upload")
                .order_by(InboundPayrollMessage.created_at).all())
    finally:
        db.close()


def _one():
    rows = _records()
    assert len(rows) == 1, f"expected one record, got {len(rows)}"
    return rows[0]


def _hours(client, token, content, filename="x.pdf"):
    return client.post(
        HOURS_UPLOAD,
        headers={"Authorization": f"Bearer {token}", **HEADERS},
        files={"file": (filename, content, "application/pdf")},
        data={"week_number": 44, "week_end_date": "2026-10-31"})


def _register(client, token, content, filename="r.pdf"):
    return client.post(
        REGISTER_UPLOAD,
        headers={"Authorization": f"Bearer {token}", **HEADERS},
        files={"file": (filename, content, "application/pdf")})


# ── the refusals that used to vanish ────────────────────────────────────

def test_the_switch_being_off_now_leaves_a_record(client, token, switch_off):
    r = _hours(client, token, build_hours())
    assert r.status_code == 403

    row = _one()
    assert row.source == "upload"
    assert row.outcome == "refused_upload"
    assert "403" in row.reason
    assert "payroll_data_disabled" in row.reason
    assert row.tenant_id == TESTCO_ID
    # ⚠️ No provider was involved, and the column does not pretend one was.
    assert row.provider == "upload"
    assert row.provider_message_id is None


def test_an_unrecognised_file_leaves_a_record_carrying_its_HASH(
        client, token, switch):
    """⚠️ THE HASH IS THE POINT. "She uploaded something odd on Monday" is only
    answerable if the refused bytes can be identified afterwards — the filename
    cannot do it, and the file is not kept."""
    junk = b"%PDF-1.4\nthis is not a payentry report at all\n"
    r = _hours(client, token, junk, filename="mystery.pdf")
    assert r.status_code == 422

    row = _one()
    assert row.outcome == "refused_upload"
    assert len(row.attachments) == 1
    rec = row.attachments[0]
    assert rec["name"] == "mystery.pdf"
    assert rec["size"] == len(junk)
    assert rec["sha256"] == inbound_storage.sha256(junk)


def test_a_register_sent_to_the_hours_card_leaves_a_record(
        client, token, switch):
    """The refusal added in this same PR, now also recorded."""
    r = _hours(client, token, register_fixture.build(), filename="reg.pdf")
    assert r.status_code == 422

    row = _one()
    assert "register_not_hours" in row.reason


def test_the_hours_report_sent_to_the_register_card_leaves_a_record(
        client, token, switch):
    r = _register(client, token, build_hours(), filename="hours.pdf")
    assert r.status_code == 422

    row = _one()
    assert "register_not_recognised" in row.reason
    assert row.attachments[0]["name"] == "hours.pdf"


def test_an_empty_file_leaves_a_record(client, token, switch):
    r = _hours(client, token, b"", filename="empty.pdf")
    assert r.status_code == 422

    row = _one()
    assert row.outcome == "refused_upload"
    # ⚠️ No hash for no bytes, and `size` is 0 rather than null — "we measured
    # nothing" and "we did not measure" must stay distinguishable.
    assert row.attachments[0]["size"] == 0
    assert row.attachments[0]["sha256"] is None


def test_the_record_survives_the_rolled_back_request(client, token, switch_off):
    """⚠️ WHAT THE SEPARATE SESSION IS FOR.

    The switch refusal is raised from inside `assert_payroll_data_enabled`,
    two frames below the route, and the request's transaction never commits.
    A record written on that session would be rolled back with it, so this
    asserts the row is readable from a DIFFERENT session afterwards.
    """
    _hours(client, token, build_hours())
    # `_records` opens its own session — so a row visible here committed.
    assert len(_records()) == 1


# ── the controls ────────────────────────────────────────────────────────

def test_an_ACCEPTED_upload_does_not_leave_a_refusal_record(
        client, token, switch):
    """⚠️ A RECORDER THAT FIRED ON EVERY REQUEST WOULD PASS EVERY TEST ABOVE."""
    r = _register(client, token, register_fixture.build())
    assert r.status_code == 200, r.text[:200]
    assert _records() == []


def test_the_refusal_the_caller_RECEIVES_is_unchanged(client, token, switch):
    """⚠️ RECORDING MUST NOT ALTER THE ANSWER. The decorator re-raises the
    original exception; a wrapper that returned its own error would make every
    refusal sentence in the product wrong at once."""
    r = _hours(client, token, b"%PDF-1.4\nnope\n", filename="mystery.pdf")
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert isinstance(detail, dict)
    assert detail["code"] == "hours_file_not_recognised"
    assert "mystery.pdf" in detail["message"]


def test_a_failure_to_record_does_not_turn_a_422_into_a_500(
        client, token, switch, monkeypatch):
    """⚠️ THE ONE PLACE SWALLOWING AN ERROR IS RIGHT.

    This runs on a path already returning a refusal. If the audit write fails,
    the caller must still get the refusal it was given — replacing a useful 422
    with a 500 because the logging broke would be strictly worse for the person
    holding the file.
    """
    from app.services.payroll import inbound

    def boom(**kwargs):
        raise RuntimeError("the audit table is on fire")

    monkeypatch.setattr(inbound, "record_upload_refusal", boom)
    r = _hours(client, token, b"%PDF-1.4\nnope\n", filename="mystery.pdf")
    assert r.status_code == 422, r.text[:200]
    assert _records() == []


def test_the_upload_rows_are_not_in_the_email_log_by_accident(
        client, token, switch_off):
    """`source` separates the two doors. Card 5 lists email; an upload refusal
    is the same table and a different question."""
    _hours(client, token, build_hours())
    row = _one()
    assert row.source == "upload"
    assert row.inbound_address_id is None
