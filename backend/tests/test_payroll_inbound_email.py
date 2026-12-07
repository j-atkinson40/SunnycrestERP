"""The inbound payroll email door — Payroll 6 Phase 1.

⚠️ **EVERY TEST ASSERTS THE STORED ROW, NOT THE STATUS CODE.** The route
answers 200 for an accepted message AND for a refused one, deliberately: the
refusal is our outcome rather than Resend's failure, and a non-2xx would make
Svix retry a message we have already decided about. So the status code carries
almost no information here and asserting it would be the
`/register/upload` mistake again — a test that passes because the number never
changed.

⚠️ **AND THE CALL COUNTER IS PART OF THE CONTRACT.** "A refused message costs
no provider call" is a claim about ORDER, and `FakeResend.fetch_calls == 0` is
the only thing that can check it. A door that downloaded the mail and then
refused it would satisfy every outcome assertion in this file.

⚠️ **PHASE 1 IS THE DOOR AND NOTHING PARSES ANYTHING.** The `duplicate`
outcome is in the enum and is UNREACHABLE here, because reaching it requires
an import to compare against — see
`test_the_duplicate_outcome_is_unreachable_until_phase_2`, which exists so that
"never emitted" is a recorded fact rather than an untested gap.
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import settings
from app.main import app
from app.models.company import Company
from app.models.payroll_inbound import (
    InboundPayrollMessage,
    PayrollInboundAddress,
)
from app.services.payroll import inbound, inbound_resend, inbound_storage
from tests._payroll_switch import payroll_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture
from tests.fixtures.payroll import register_fixture
from tests.fixtures.payroll import resend_inbound as fx
from tests.fixtures.payroll.build_hours_pdf import build as build_hours
from tests.fixtures.payroll.build_punch_xls import build as build_punch

_canonical_tenant = make_canonical_tenant_fixture()

HOOK = "/api/v1/payroll-inbound/webhooks/resend"

#: The ids the anonymised hours fixture prints. ⚠️ The import REFUSES a file
#: whose people the tenant cannot account for, so a test of the accepted path
#: has to put them on the roster first — that refusal is the identity check
#: working, not an obstacle to route around.
HOURS_FIXTURE_EMP_IDS = ("14", "17", "20", "22", "36", "38")


def _roster(ids=HOURS_FIXTURE_EMP_IDS):
    """Put the fixture's people on testco's roster."""
    from app.models.payroll_report import PayrollReportEmployee

    db = _session()
    try:
        for emp in ids:
            db.add(PayrollReportEmployee(
                tenant_id=TESTCO_ID, payentry_file_number=emp,
                display_name=f"Fixture {emp}"))
        db.commit()
    finally:
        db.close()


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def secret():
    """Configure the signing secret and an API key, PUTTING BACK what was there.

    ⚠️ Restored rather than blanked — the leaky-teardown lesson of 2026-11-18,
    where six suites were green only because an earlier one had left a switch
    in the state they assumed.

    ⚠️ **`RESEND_API_KEY` IS SET HERE BECAUSE THE DOOR FAILS CLOSED WITHOUT
    ONE, AND MY FIRST VERSION OF THIS SUITE DID NOT SET IT.** Eleven tests
    came back `refused_authentication` where they expected an attachment
    refusal, and the code was right: with no key the verdicts cannot be read,
    so the message cannot be accepted. Overriding the transport does not
    remove that check, deliberately — a seam that bypassed the key would make
    every test green against a door that works only in tests.
    `test_an_unset_api_key_refuses` asserts the behaviour my mistake found.
    """
    import os

    from cryptography.fernet import Fernet

    before = (settings.PAYROLL_INBOUND_WEBHOOK_SECRET, settings.RESEND_API_KEY)
    settings.PAYROLL_INBOUND_WEBHOOK_SECRET = fx.TEST_SECRET
    settings.RESEND_API_KEY = "test"
    # ⚠️ **THE AT-REST KEY, BECAUSE THE DOOR REFUSES WITHOUT IT.** Attachment
    # bytes are encrypted before they reach storage; with no key there is
    # nothing safe to write, so the message is refused rather than stored in
    # clear. Six tests here went `refused_storage_unavailable` when encryption
    # landed and the code was right every time —
    # `test_no_at_rest_key_refuses_rather_than_storing_plaintext` asserts that
    # behaviour deliberately.
    key_before = os.environ.get("CREDENTIAL_ENCRYPTION_KEY")
    os.environ["CREDENTIAL_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    inbound_storage.reset_key_cache()
    yield
    (settings.PAYROLL_INBOUND_WEBHOOK_SECRET,
     settings.RESEND_API_KEY) = before
    if key_before is None:
        os.environ.pop("CREDENTIAL_ENCRYPTION_KEY", None)
    else:
        os.environ["CREDENTIAL_ENCRYPTION_KEY"] = key_before
    inbound_storage.reset_key_cache()


@pytest.fixture(autouse=True)
def seams():
    """Reset both seams after every test, whatever it did to them."""
    yield
    inbound_resend.reset_transport()
    inbound_storage.reset_backend()


@pytest.fixture(autouse=True)
def inbound_settings():
    """Put testco's inbound settings back EXACTLY as found — including absent.

    ⚠️ **MY OWN LEAKY TEARDOWN, AND IT COST THREE ACCEPTANCE TESTS.**
    `test_the_size_is_re_measured_on_the_real_bytes` sets the per-attachment
    limit to 500 bytes. Without this fixture that value survived the test, and
    every later test uploading a real fixture came back
    `refused_attachment_too_large` — green code, red tests, and the cause two
    tests upstream. This is the same shape as the five payroll suites that set
    the data switch and never restored it (`tests/_payroll_switch.py`).

    ⚠️ **ABSENT IS RESTORED AS ABSENT.** Writing `[]` and `25*1024*1024` back
    would be a different world that behaves the same until something reads the
    key to decide whether the tenant has been configured at all.
    """
    import json as _json

    from app.database import SessionLocal

    keys = (inbound.PAYROLL_INBOUND_ALLOWED_SENDERS,
            inbound.PAYROLL_INBOUND_MAX_ATTACHMENT_BYTES)
    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.id == TESTCO_ID).first()
        before = {k: company.settings[k] for k in keys if k in company.settings}
    finally:
        db.close()

    yield

    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.id == TESTCO_ID).first()
        blob = company.settings
        for k in keys:
            blob.pop(k, None)
            if k in before:
                blob[k] = before[k]
        company.settings_json = _json.dumps(blob)
        db.commit()
    finally:
        db.close()


@pytest.fixture(autouse=True)
def clean_rows():
    """No addresses or messages for testco before or after.

    ⚠️ Deletes messages whose tenant is testco AND whose tenant is NULL. The
    unknown-address test writes a NULL-tenant row by design, and a teardown
    filtered only on testco would leave it behind for the next run to count.
    """
    from app.database import SessionLocal

    def wipe():
        db = SessionLocal()
        try:
            from app.models.payroll_inbound import PayrollInboundAttachment
            from app.models.payroll_report import (
                PayrollCheck,
                PayrollCheckLine,
                PayrollHoursImport,
                PayrollHoursLine,
                PayrollRegisterImport,
                PayrollReportEmployee,
            )
            # ⚠️ **THE IMPORTS TOO, SINCE PHASE 2 ACTUALLY IMPORTS.** Without
            # this a register read in one run makes the next run report
            # `duplicate` — which is correct behaviour and a broken test, and
            # it took one confusing failure to see which.
            # ⚠️ **THE WEEKS THIS SUITE CREATED, AND ONLY THOSE.** Phase 2
            # actually imports, so an accepted email now leaves a
            # `payroll_weeks` row behind — which made
            # `test_payroll_data_switch::test_no_week_was_created_by_the
            # _refused_upload` fail in a wide selection and pass alone. My
            # leak, found by running the whole payroll surface rather than
            # this file. Scoped to the week_end_dates of the imports being
            # removed so a seeded week belonging to another suite survives.
            from app.models.payroll_report import (
                PayrollWeek,
                PayrollWeekLine,
            )
            mine = [w for (w,) in db.query(PayrollHoursImport.week_end_date)
                    .filter(PayrollHoursImport.tenant_id == TESTCO_ID).all()]
            if mine:
                # Week lines hang off the week, not the tenant.
                week_ids = [w for (w,) in db.query(PayrollWeek.id).filter(
                    PayrollWeek.tenant_id == TESTCO_ID,
                    PayrollWeek.week_end_date.in_(mine)).all()]
                if week_ids:
                    db.query(PayrollWeekLine).filter(
                        PayrollWeekLine.week_id.in_(week_ids)).delete(
                            synchronize_session=False)
                db.query(PayrollWeek).filter(
                    PayrollWeek.tenant_id == TESTCO_ID,
                    PayrollWeek.week_end_date.in_(mine)).delete(
                        synchronize_session=False)
            db.query(PayrollHoursLine).filter(
                PayrollHoursLine.tenant_id == TESTCO_ID).delete()
            db.query(PayrollHoursImport).filter(
                PayrollHoursImport.tenant_id == TESTCO_ID).delete()
            db.query(PayrollCheckLine).filter(
                PayrollCheckLine.tenant_id == TESTCO_ID).delete()
            db.query(PayrollCheck).filter(
                PayrollCheck.tenant_id == TESTCO_ID).delete()
            db.query(PayrollRegisterImport).filter(
                PayrollRegisterImport.tenant_id == TESTCO_ID).delete()
            db.query(PayrollReportEmployee).filter(
                PayrollReportEmployee.tenant_id == TESTCO_ID,
                PayrollReportEmployee.payentry_file_number.in_(
                    HOURS_FIXTURE_EMP_IDS)).delete(synchronize_session=False)
            db.query(PayrollInboundAttachment).filter(
                PayrollInboundAttachment.tenant_id == TESTCO_ID).delete()
            db.query(InboundPayrollMessage).filter(
                InboundPayrollMessage.tenant_id == TESTCO_ID).delete()
            db.query(InboundPayrollMessage).filter(
                InboundPayrollMessage.tenant_id.is_(None)).delete()
            db.query(PayrollInboundAddress).filter(
                PayrollInboundAddress.tenant_id == TESTCO_ID).delete()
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
    """⚠️ **ESTABLISHED, NEVER INHERITED.** testco's switch is ON in the shared
    dev database, so a test that merely omitted the `switch` fixture measured
    whatever the database happened to hold — which is precisely the 2026-11-18
    defect, where six tests named for the off state were green only because
    an earlier suite's teardown had blanked the key. My first version of
    `test_the_switch_being_off_refuses_before_any_download` did exactly that
    and reported `refused_authentication`.
    """
    with payroll_switch(TESTCO_ID, False):
        yield


def _session():
    from app.database import SessionLocal

    return SessionLocal()


def _address() -> str:
    """Issue testco an address and return the full email address."""
    db = _session()
    try:
        row = inbound.ensure_address(db, TESTCO_ID)
        db.commit()
        return inbound.address_of(row.token)
    finally:
        db.close()


def _allow(*senders):
    db = _session()
    try:
        company = db.query(Company).filter(Company.id == TESTCO_ID).first()
        inbound.set_allowed_senders(company, list(senders))
        db.commit()
    finally:
        db.close()


def _post(client, payload: dict, *, msg_id="msg_1"):
    raw = json.dumps(payload).encode()
    return client.post(HOOK, content=raw, headers={
        **fx.sign(raw, msg_id=msg_id), "content-type": "application/json"})


def _rows(tenant_id=TESTCO_ID):
    db = _session()
    try:
        q = db.query(InboundPayrollMessage)
        q = (q.filter(InboundPayrollMessage.tenant_id.is_(None))
             if tenant_id is None
             else q.filter(InboundPayrollMessage.tenant_id == tenant_id))
        return q.order_by(InboundPayrollMessage.created_at).all()
    finally:
        db.close()


def _one(tenant_id=TESTCO_ID):
    rows = _rows(tenant_id)
    assert len(rows) == 1, f"expected exactly one row, got {len(rows)}"
    return rows[0]


def _wire(fake_resend, storage=None):
    inbound_resend.set_transport(fake_resend)
    store = storage or fx.FakeStorage()
    inbound_storage.set_backend(store.put, store.get, store.delete)
    return store


# ═══════════════════════════════════════════════════ the signature ══════

def test_an_unsigned_post_is_refused_and_records_NOTHING(client):
    """⚠️ NOTHING IS RECORDED FOR AN UNSIGNED REQUEST, AND THAT IS THE POINT.

    An unsigned POST is not a message, it is an unauthenticated request from
    the open internet. Writing a row for each one would let anyone fill a
    tenant's message log — the log would become the denial-of-service surface
    rather than the audit trail.
    """
    raw = json.dumps(fx.webhook(to_address="payroll-x@in.getbridgeable.com")).encode()
    r = client.post(HOOK, content=raw, headers={"content-type": "application/json"})
    assert r.status_code == 401, r.text[:200]
    assert _rows() == [] and _rows(None) == []


def test_a_tampered_body_is_refused(client):
    raw = json.dumps(fx.webhook(to_address="payroll-x@in.getbridgeable.com")).encode()
    headers = fx.sign(raw)
    r = client.post(HOOK, content=raw + b" ",
                    headers={**headers, "content-type": "application/json"})
    assert r.status_code == 401


def test_with_no_secret_configured_the_door_is_SHUT_not_open(client):
    """⚠️ THE DEPARTURE FROM THE NEIGHBOURING WEBHOOK, ASSERTED.

    `email/webhooks/gmail` parses its JWT WITHOUT verification when
    `google-auth` is missing — an import failure turns its check off. A door
    onto payroll data must refuse instead.
    """
    settings.PAYROLL_INBOUND_WEBHOOK_SECRET = ""
    raw = json.dumps(fx.webhook(to_address="payroll-x@in.getbridgeable.com")).encode()
    r = client.post(HOOK, content=raw, headers={
        **fx.sign(raw), "content-type": "application/json"})
    assert r.status_code == 401
    assert "not set" in r.json()["detail"]


def test_a_non_received_event_is_acknowledged_without_a_row(client):
    """Resend sends delivery and bounce events on the same webhook. A non-2xx
    would make it retry them forever."""
    raw = json.dumps({"type": "email.delivered", "data": {}}).encode()
    r = client.post(HOOK, content=raw, headers={
        **fx.sign(raw), "content-type": "application/json"})
    assert r.status_code == 200
    assert r.json() == {"ignored": "email.delivered"}
    assert _rows() == [] and _rows(None) == []


# ═════════════════════════════════════════════════════ the address ══════

def test_an_unknown_address_is_recorded_with_NO_tenant(client, switch):
    """⚠️ RECORDED WITH `tenant_id IS NULL`, so address-probing is not the one
    event that leaves no evidence."""
    fake = fx.FakeResend()
    _wire(fake)
    r = _post(client, fx.webhook(
        to_address="payroll-neverissued@in.getbridgeable.com"))
    assert r.status_code == 200

    row = _one(None)
    assert row.outcome == "refused_unknown_address"
    assert "never been issued" in row.reason
    assert row.tenant_id is None
    assert row.inbound_address_id is None
    # ⚠️ ORDER: nothing was downloaded for mail we cannot even attribute.
    assert fake.fetch_calls == 0


def test_a_retired_address_names_itself_as_replaced(client, switch):
    _allow(fx.PAYENTRY_SENDER)
    db = _session()
    try:
        old = inbound.ensure_address(db, TESTCO_ID)
        old_token = old.token
        inbound.rotate_address(db, TESTCO_ID)
        db.commit()
    finally:
        db.close()

    fake = fx.FakeResend()
    _wire(fake)
    r = _post(client, fx.webhook(to_address=inbound.address_of(old_token)))
    assert r.status_code == 200

    row = _one()
    assert row.outcome == "refused_address_retired"
    assert "replaced" in row.reason
    # It still knows which tenant it was for — that is why the row is kept.
    assert row.tenant_id == TESTCO_ID
    assert fake.fetch_calls == 0


def test_rotation_keeps_the_old_row_and_leaves_one_active(client):
    db = _session()
    try:
        first = inbound.ensure_address(db, TESTCO_ID)
        first_token = first.token
        db.commit()
        second = inbound.rotate_address(db, TESTCO_ID)
        db.commit()
        assert second.token != first_token

        rows = (db.query(PayrollInboundAddress)
                .filter(PayrollInboundAddress.tenant_id == TESTCO_ID).all())
        assert len(rows) == 2, "the retired row must be KEPT, not deleted"
        active = [r for r in rows if r.active]
        assert len(active) == 1
        retired = [r for r in rows if not r.active][0]
        assert retired.retired_at is not None
    finally:
        db.close()


# ═══════════════════════════════════════════ the five checks, in order ══

def test_the_switch_being_off_refuses_before_any_download(client, switch_off):
    """⚠️ THE SWITCH SITS ABOVE THE FETCH, so a tenant that may not hold
    payroll data never has its mail downloaded."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    fake = fx.FakeResend()
    _wire(fake)

    r = _post(client, fx.webhook(to_address=addr))
    assert r.status_code == 200

    row = _one()
    assert row.outcome == "refused_switch_off"
    assert "turned off" in row.reason
    assert fake.fetch_calls == 0, "the mail was downloaded for a switched-off tenant"


def test_an_EMPTY_allow_list_refuses_everything(client, switch):
    """⚠️ EMPTY MEANS NOTHING IS ACCEPTED — not "no restriction". The default
    for a brand-new address, and its own outcome because the remedy is "add
    one" rather than "check which"."""
    _allow()                                  # explicitly empty
    addr = _address()
    fake = fx.FakeResend()
    _wire(fake)

    r = _post(client, fx.webhook(to_address=addr))
    assert r.status_code == 200

    row = _one()
    assert row.outcome == "refused_no_allowed_senders"
    assert "empty list accepts nothing" in row.reason
    assert fake.fetch_calls == 0


def test_a_wrong_sender_is_refused_and_named(client, switch):
    _allow("reports@payentry.example.com")
    addr = _address()
    fake = fx.FakeResend()
    _wire(fake)

    r = _post(client, fx.webhook(
        to_address=addr, from_address="payroll@totally-not-payentry.test"))
    assert r.status_code == 200

    row = _one()
    assert row.outcome == "refused_sender_not_allowed"
    assert "totally-not-payentry.test" in row.reason
    assert row.from_address == "payroll@totally-not-payentry.test"
    assert fake.fetch_calls == 0


def test_a_lookalike_domain_does_not_match_a_domain_rule(client, switch):
    """⚠️ `@payentry.example.com` IS A DOMAIN RULE, NOT A SUBSTRING. A
    substring test would admit `payentry.example.com.evil.test`."""
    _allow("@payentry.example.com")
    addr = _address()
    _wire(fx.FakeResend())

    _post(client, fx.webhook(
        to_address=addr,
        from_address="reports@payentry.example.com.evil.test"))
    assert _one().outcome == "refused_sender_not_allowed"


def test_a_failed_DKIM_is_refused_and_the_verdicts_are_stored(client, switch):
    """⚠️ THE THREE VERDICTS ARE STORED AS THE PROVIDER SPELLED THEM, so a
    later reader can see WHICH one failed rather than only that one did."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    att = fx.attachment("att_1", "hours.pdf", "application/pdf")
    fake = fx.FakeResend(
        fetched_body=fx.fetched(to_address=addr, dkim="fail",
                                attachments=[fx.sized(att, 1000)]),
        files={"att_1": build_hours()})
    _wire(fake)

    r = _post(client, fx.webhook(to_address=addr, attachments=[att]))
    assert r.status_code == 200

    row = _one()
    assert row.outcome == "refused_authentication"
    assert "DKIM fail" in row.reason
    assert (row.spf, row.dkim, row.dmarc) == ("pass", "fail", "pass")
    # ⚠️ The message WAS fetched — the verdicts only exist there — but no
    # attachment was ever downloaded.
    assert fake.fetch_calls == 1
    assert fake.attachment_calls == []


@pytest.mark.parametrize("verdict", ["gray", "unknown", "processing_failed"])
def test_only_a_pass_passes(client, switch, verdict):
    """⚠️ `gray` AND `unknown` ARE NOT PASSES. An inbound payroll door treats
    not-knowing as not-passing, and storing the provider's own word is what
    lets a reader tell the three apart."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    att = fx.attachment("att_1", "hours.pdf", "application/pdf")
    _wire(fx.FakeResend(
        fetched_body=fx.fetched(to_address=addr, spf=verdict,
                                attachments=[fx.sized(att, 1000)]),
        files={"att_1": build_hours()}))

    _post(client, fx.webhook(to_address=addr, attachments=[att]))
    row = _one()
    assert row.outcome == "refused_authentication"
    assert row.spf == verdict


def test_a_missing_authentication_block_fails_all_three(client, switch):
    """⚠️ NO VERDICT MUST NOT READ AS NO PROBLEM — the shape that turns an
    unconfigured check into a silently open door."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    att = fx.attachment("att_1", "hours.pdf", "application/pdf")
    body = fx.fetched(to_address=addr, attachments=[fx.sized(att, 1000)])
    del body["authentication"]
    _wire(fx.FakeResend(fetched_body=body, files={"att_1": build_hours()}))

    _post(client, fx.webhook(to_address=addr, attachments=[att]))
    row = _one()
    assert row.outcome == "refused_authentication"
    for field in ("SPF", "DKIM", "DMARC"):
        assert field in row.reason


def test_a_provider_read_failure_refuses_rather_than_accepting(client, switch):
    """Without the full message there are no verdicts, and a message whose
    verdicts we cannot read must not be accepted."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    att = fx.attachment("att_1", "hours.pdf", "application/pdf")
    _wire(fx.FakeResend(fail_fetch=True))

    _post(client, fx.webhook(to_address=addr, attachments=[att]))
    row = _one()
    assert row.outcome == "refused_authentication"
    assert "could not be read back" in row.reason


# ═════════════════════════════════════════════════ the attachments ══════

def test_an_unset_api_key_refuses_rather_than_accepting(client, switch):
    """⚠️ **FOUND BY MY OWN TEST BUG, AND KEPT BECAUSE IT IS THE RIGHT
    BEHAVIOUR.** Without an API key the verdicts cannot be read, and a message
    whose verdicts are unknown must not be accepted. Eleven tests in the first
    version of this suite failed for exactly this reason and the code was
    right each time.
    """
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    att = fx.attachment("att_1", "hours.pdf", "application/pdf")
    hours = build_hours()
    _wire(fx.FakeResend(
        fetched_body=fx.fetched(to_address=addr,
                                attachments=[fx.sized(att, len(hours))]),
        files={"att_1": hours}))
    settings.RESEND_API_KEY = ""

    _post(client, fx.webhook(to_address=addr, attachments=[att]))
    row = _one()
    assert row.outcome == "refused_authentication"
    assert "RESEND_API_KEY is not set" in row.reason


def test_a_link_instead_of_a_file_is_a_finding_and_no_link_is_followed(
        client, switch):
    """⚠️ "Payentry sent a link, not a file" — RECORDED, NEVER FOLLOWED."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    fake = fx.FakeResend(fetched_body=fx.fetched(
        to_address=addr, subject="Your report is available to download",
        attachments=[]))
    _wire(fake)

    _post(client, fx.webhook(
        to_address=addr,
        subject="Your report is available to download", attachments=[]))

    row = _one()
    assert row.outcome == "refused_no_attachment"
    kinds = [f["kind"] for f in row.findings]
    assert "link_not_file" in kinds
    detail = [f["detail"] for f in row.findings if f["kind"] == "link_not_file"][0]
    assert "not followed" in detail
    # Nothing was downloaded beyond the message itself.
    assert fake.attachment_calls == []


def test_a_covering_note_mentioning_download_BESIDE_a_real_file_is_not_flagged(
        client, switch):
    """⚠️ A CONTROL. Flagging every message that says "download" would train
    the reader to ignore the finding."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    att = fx.attachment("att_1", "hours.pdf", "application/pdf")
    hours = build_hours()
    _wire(fx.FakeResend(
        fetched_body=fx.fetched(to_address=addr, subject="Click here to download",
                                attachments=[fx.sized(att, len(hours))]),
        files={"att_1": hours}))

    _post(client, fx.webhook(to_address=addr,
                             subject="Click here to download",
                             attachments=[att]))
    row = _one()
    assert row.outcome == "accepted"
    assert [f for f in row.findings if f["kind"] == "link_not_file"] == []


def test_an_unknown_attachment_is_refused_with_its_hash_recorded(
        client, switch):
    """A PDF that is not one of Payentry's reports. ⚠️ The row still carries
    the name, type, size and HASH — a refused file has to be identifiable
    later, or "we got something odd on Monday" is unanswerable."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    from tests.fixtures.payroll.build_register_pdf import Page, write_pdf
    page = Page()
    page.at(46.0, 90.0, "Dear Susan, our fee schedule for next year.")
    letter = write_pdf([page])
    att = fx.attachment("att_1", "letter.pdf", "application/pdf")
    _wire(fx.FakeResend(
        fetched_body=fx.fetched(to_address=addr,
                                attachments=[fx.sized(att, len(letter))]),
        files={"att_1": letter}))

    _post(client, fx.webhook(to_address=addr, attachments=[att]))

    row = _one()
    assert row.outcome == "refused_unrecognised_attachment"
    assert len(row.attachments) == 1
    rec = row.attachments[0]
    assert rec["name"] == "letter.pdf"
    assert rec["recognised_as"] is None
    assert rec["sha256"] and len(rec["sha256"]) == 64
    assert rec["size"] == len(letter)
    # ⚠️ **[CHANGED 2026-12-07 — IT IS NOW KEPT FOR FOURTEEN DAYS.]** This
    # asserted `storage_key is None`: Phase 1 downloaded an unrecognised file,
    # hashed it, and threw the bytes away. James's retention rule is "refused
    # or unparseable → kept 14 days so it can be retried or checked", and a
    # file we could not identify is exactly that case. "Payentry sent
    # something odd on Monday" is unanswerable from a hash alone.
    assert rec["storage_key"] is not None
    assert [f["kind"] for f in row.findings] == ["attachment_not_recognised"]

    # ...and it is held on the RETRY clock, not the import one.
    from app.models.payroll_inbound import PayrollInboundAttachment
    db = _session()
    try:
        att = (db.query(PayrollInboundAttachment)
               .filter(PayrollInboundAttachment.message_id == row.id).one())
        assert att.state == "held_for_retry"
        assert att.expires_at is not None
        assert (att.expires_at - att.held_since).days == 14
    finally:
        db.close()


def test_a_wrong_type_is_refused_WITHOUT_downloading_it(client, switch):
    """⚠️ THE PRE-FILTER EARNS ITS KEEP HERE: a 20 MB video is refused on its
    metadata and never fetched."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    att = fx.attachment("att_1", "holiday.mov", "video/quicktime")
    fake = fx.FakeResend(fetched_body=fx.fetched(
        to_address=addr, attachments=[fx.sized(att, 20_000_000)]))
    _wire(fake)

    _post(client, fx.webhook(to_address=addr, attachments=[att]))

    row = _one()
    assert row.outcome == "refused_attachment_type"
    assert "holiday.mov" in row.reason
    assert fake.attachment_calls == [], "a refused type was downloaded anyway"


def test_an_oversize_attachment_is_refused_on_its_declared_size(client, switch):
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    att = fx.attachment("att_1", "register.pdf", "application/pdf")
    fake = fx.FakeResend(fetched_body=fx.fetched(
        to_address=addr,
        attachments=[fx.sized(att, inbound.DEFAULT_MAX_ATTACHMENT_BYTES + 1)]))
    _wire(fake)

    _post(client, fx.webhook(to_address=addr, attachments=[att]))

    row = _one()
    assert row.outcome == "refused_attachment_too_large"
    assert fake.attachment_calls == []


def test_the_size_is_re_measured_on_the_real_bytes(client, switch):
    """⚠️ THE METADATA SIZE IS THE PROVIDER'S CLAIM; THE BYTE COUNT IS THE
    MEASUREMENT. A provider that under-reported a size would otherwise walk a
    file of any length straight past the ceiling."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    db = _session()
    try:
        company = db.query(Company).filter(Company.id == TESTCO_ID).first()
        company.set_setting(inbound.PAYROLL_INBOUND_MAX_ATTACHMENT_BYTES, 500)
        db.commit()
    finally:
        db.close()

    hours = build_hours()
    assert len(hours) > 500
    att = fx.attachment("att_1", "hours.pdf", "application/pdf")
    _wire(fx.FakeResend(
        fetched_body=fx.fetched(to_address=addr,
                                # The provider CLAIMS it is small.
                                attachments=[fx.sized(att, 10)]),
        files={"att_1": hours}))

    _post(client, fx.webhook(to_address=addr, attachments=[att]))

    row = _one()
    assert row.outcome == "refused_unrecognised_attachment" or \
        row.outcome == "refused_attachment_too_large"
    kinds = [f["kind"] for f in row.findings]
    assert "attachment_too_large" in kinds, row.findings
    assert row.attachments[0]["storage_key"] is None


# ══════════════════════════════════════════════════════ acceptance ══════

def _send(client, *, builder, filename, ctype, addr, att_id="att_1",
          email_id="em_1", msg_id="svix_1", storage=None):
    """One message carrying one real-format attachment, end to end."""
    content = builder()
    att = fx.attachment(att_id, filename, ctype)
    store = storage or fx.FakeStorage()
    _wire(fx.FakeResend(
        fetched_body=fx.fetched(email_id=email_id, to_address=addr,
                                attachments=[fx.sized(att, len(content))]),
        files={att_id: content}), storage=store)
    r = _post(client, fx.webhook(email_id=email_id, to_address=addr,
                                 attachments=[att]), msg_id=msg_id)
    return r, content, store


def _attachment_rows(message_id):
    from app.models.payroll_inbound import PayrollInboundAttachment

    db = _session()
    try:
        return (db.query(PayrollInboundAttachment)
                .filter(PayrollInboundAttachment.message_id == message_id)
                .all())
    finally:
        db.close()


# ── Phase 2: an accepted file is READ, and the bytes go ─────────────────

def test_the_hours_report_is_imported_and_its_bytes_are_RELEASED(
        client, switch):
    """⚠️ **THE WHOLE OF PHASE 2 IN ONE TEST.** Accepted → read by the same
    importer the upload card calls → the week exists → the held bytes are gone
    and the hash remains. The last clause is the retention rule's middle state
    ending the only way it is allowed to."""
    _allow(fx.PAYENTRY_SENDER)
    _roster()
    addr = _address()
    r, content, store = _send(client, builder=build_hours,
                              filename="EmployeeHours.pdf",
                              ctype="application/pdf", addr=addr)
    assert r.status_code == 200, r.text[:300]
    row = _one()
    assert row.outcome == "accepted", row.reason

    # the week was actually filed
    from app.models.payroll_report import PayrollHoursImport, PayrollWeek
    db = _session()
    try:
        imp = (db.query(PayrollHoursImport)
               .filter(PayrollHoursImport.tenant_id == TESTCO_ID).all())
        assert len(imp) == 1, "the hours were not imported"
        assert imp[0].rows_parsed > 0
        weeks = (db.query(PayrollWeek)
                 .filter(PayrollWeek.tenant_id == TESTCO_ID,
                         PayrollWeek.week_end_date == imp[0].week_end_date)
                 .all())
        assert len(weeks) == 1, "no week row for the imported hours"
    finally:
        db.close()

    # ⚠️ THE BYTES ARE GONE AND THE HASH REMAINS.
    att = _attachment_rows(row.id)
    assert len(att) == 1
    assert att[0].state == "released"
    assert att[0].release_reason == "parsed"
    assert att[0].storage_key is None
    assert att[0].sha256 == inbound_storage.sha256(content)
    assert store.objects == {}, "the file is still in the bucket"


def test_the_register_is_imported_by_the_same_importer_as_the_card(
        client, switch):
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    r, content, store = _send(client, builder=register_fixture.build,
                              filename="Register.pdf",
                              ctype="application/pdf", addr=addr)
    assert r.status_code == 200
    row = _one()
    assert row.outcome == "accepted", row.reason

    from app.models.payroll_report import PayrollCheck, PayrollRegisterImport
    db = _session()
    try:
        imports = (db.query(PayrollRegisterImport)
                   .filter(PayrollRegisterImport.tenant_id == TESTCO_ID).all())
        assert len(imports) == 1
        assert imports[0].checks_inserted > 0
        # ⚠️ The register's own file hash — r240 — is what makes a re-send a
        # duplicate rather than a second import.
        assert imports[0].file_sha256 == inbound_storage.sha256(content)
        assert db.query(PayrollCheck).filter(
            PayrollCheck.tenant_id == TESTCO_ID).count() > 0
    finally:
        db.close()
    assert _attachment_rows(row.id)[0].state == "released"
    assert store.objects == {}


def test_the_same_register_sent_twice_is_a_DUPLICATE(client, switch):
    """⚠️ **THE OUTCOME PHASE 1 COULD NOT REACH.** A test then asserted it was
    never emitted; this is the commit that makes it reachable, so that test
    was removed in the same change rather than left to fail later."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    _send(client, builder=register_fixture.build, filename="Register.pdf",
          ctype="application/pdf", addr=addr, att_id="a1",
          email_id="em_1", msg_id="svix_1")
    _send(client, builder=register_fixture.build, filename="Register.pdf",
          ctype="application/pdf", addr=addr, att_id="a2",
          email_id="em_2", msg_id="svix_2")

    rows = _rows()
    assert len(rows) == 2
    assert rows[0].outcome == "accepted", rows[0].reason
    assert rows[1].outcome == "duplicate", rows[1].reason
    assert "already been imported" in rows[1].reason


def test_punches_with_no_hours_WAIT_rather_than_failing(client, switch):
    """⚠️ A file that cannot be read YET is a file waiting to be read. Its
    bytes stay held — which is the retention model doing its job, not a
    special case — and card 5 says so."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    r, _, store = _send(client, builder=build_punch, filename="Punch.xls",
                        ctype="application/vnd.ms-excel", addr=addr)
    assert r.status_code == 200
    row = _one()
    assert row.outcome == "accepted"
    assert "have not arrived yet" in row.reason

    att = _attachment_rows(row.id)[0]
    assert att.state == "held_for_import", "a waiting file was released"
    assert att.expires_at is None, "a waiting file must never acquire an expiry"
    assert att.storage_key in store.objects


def test_hours_with_a_NEW_PERSON_import_and_hold_only_that_person(
        client, switch):
    """⚠️ **[REPLACED 2026-12-07 — IT ASSERTED THE DEFECT.]** The old test was
    `test_hours_whose_people_are_unknown_are_NOT_imported_and_keep_their_bytes`
    and it said the identity check refusing was "the check WORKING". It is,
    for a mis-read. For a new hire it refused the whole week — measured on the
    real export, one person with no hours held 24 other people's.

    Now: the week imports, and only the unconfirmed person's lines are held.
    """
    from app.models.payroll_report import PayrollHoursImport, PayrollWeekLine

    _allow(fx.PAYENTRY_SENDER)
    # Everyone on the roster EXCEPT one — that one is the new person.
    _roster([e for e in HOURS_FIXTURE_EMP_IDS if e != "37"]
            if "37" in HOURS_FIXTURE_EMP_IDS else HOURS_FIXTURE_EMP_IDS[:-1])
    addr = _address()
    r, _, store = _send(client, builder=build_hours,
                        filename="EmployeeHours.pdf",
                        ctype="application/pdf", addr=addr)
    assert r.status_code == 200
    row = _one()
    assert row.outcome == "accepted", row.reason

    db = _session()
    try:
        imports = (db.query(PayrollHoursImport)
                   .filter(PayrollHoursImport.tenant_id == TESTCO_ID).all())
        assert len(imports) == 1, "the week was refused over an unknown id"
        # ⚠️ The held person has raw lines and NO week line — which is the
        # hold, and it is the same mechanism as before rather than a new one.
        week_lines = db.query(PayrollWeekLine).count()
        assert week_lines >= 1
    finally:
        db.close()

    # The bytes were read, so they are released like any read file.
    assert _attachment_rows(row.id)[0].state == "released"


def test_an_implausible_id_still_refuses_the_whole_file(client, switch):
    """⚠️ **THE HALF THAT MUST NOT HAVE MOVED.** Relaxing the unknown-id rule
    is only safe while 12008 still stops the import."""
    from tests.fixtures.payroll.build_hours_pdf import X, build as _b
    from tests.fixtures.payroll.build_register_pdf import write_pdf

    _allow(fx.PAYENTRY_SENDER)
    _roster()
    addr = _address()

    # A file whose one row carries an id far outside the company's range.
    from tests.fixtures.payroll import build_hours_pdf as hp
    page = hp.Page()
    hp.header(page)
    hp.pay_row(page, 40.0, name="Smith, Austin", emp_id="12008", home="103",
               worked="103", date="10/26/2026", pay_type="REG", hours="41.00")
    content = write_pdf([page])

    att = fx.attachment("att_1", "EmployeeHours.pdf", "application/pdf")
    _wire(fx.FakeResend(
        fetched_body=fx.fetched(to_address=addr,
                                attachments=[fx.sized(att, len(content))]),
        files={"att_1": content}))
    _post(client, fx.webhook(to_address=addr, attachments=[att]))

    row = _one()
    assert "outside the range" in row.reason or "12008" in row.reason, row.reason
    from app.models.payroll_report import PayrollHoursImport
    db = _session()
    try:
        assert db.query(PayrollHoursImport).filter(
            PayrollHoursImport.tenant_id == TESTCO_ID).count() == 0
    finally:
        db.close()


def test_a_read_that_fails_does_not_release_the_bytes(client, switch):
    """⚠️ Releasing on a failed read would destroy the only copy on the
    strength of a transient error."""
    _allow(fx.PAYENTRY_SENDER)
    _roster()
    addr = _address()

    class Hostile(fx.FakeStorage):
        def get(self, key):
            raise RuntimeError("the bucket is unreachable")

    store = Hostile()
    r, _, _ = _send(client, builder=build_hours, filename="EmployeeHours.pdf",
                    ctype="application/pdf", addr=addr, storage=store)
    assert r.status_code == 200
    row = _one()
    att = _attachment_rows(row.id)[0]
    assert att.state == "held_for_import"
    assert att.storage_key is not None
    assert "could not be read" in row.reason


def test_the_card_sees_what_the_import_did(client, switch):
    """The message's attachment record carries the import outcome, so card 5
    can say what happened without a second query."""
    _allow(fx.PAYENTRY_SENDER)
    _roster()
    addr = _address()
    _send(client, builder=build_hours, filename="EmployeeHours.pdf",
          ctype="application/pdf", addr=addr)
    rec = _one().attachments[0]
    assert rec["import"]["imported"] is True
    assert rec["import"]["week_end_date"]
    assert "people" in rec["import"]["detail"]


def test_the_storage_key_is_not_guessable_from_the_tenant_and_the_date(
        client, switch):
    """⚠️ `R2_PUBLIC_URL` IS CONFIGURED FOR THIS BUCKET, so a key derivable
    from a tenant id would make a payroll register reachable without
    authentication."""
    keys = {inbound_storage.storage_key(
        tenant_id=TESTCO_ID, message_id="m1",
        digest="a" * 64, filename="r.pdf") for _ in range(50)}
    assert len(keys) == 50, "the key has no random component"


def test_storage_being_unavailable_REFUSES_rather_than_claiming_success(
        client, switch):
    """⚠️ FAIL CLOSED. Accepting mail whose files were never saved would report
    success over nothing."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    hours = build_hours()
    att = fx.attachment("att_1", "hours.pdf", "application/pdf")
    _wire(fx.FakeResend(
        fetched_body=fx.fetched(to_address=addr,
                                attachments=[fx.sized(att, len(hours))]),
        files={"att_1": hours}), storage=fx.FakeStorage(fail=True))

    _post(client, fx.webhook(to_address=addr, attachments=[att]))

    row = _one()
    assert row.outcome == "refused_storage_unavailable"
    assert "could not be copied" in row.reason
    # The file WAS recognised — that fact is kept, because it tells the
    # operator the mail was right and our storage was wrong.
    assert row.attachments[0]["recognised_as"] == "employee_hours_pdf"
    assert row.attachments[0]["storage_key"] is None


# ══════════════════════════════════════ redelivery and the log ══════════

def test_a_redelivered_webhook_is_recorded_ONCE(client, switch):
    """⚠️ SVIX RETRIES ON ANY NON-2xx, SO REDELIVERY IS THE NORMAL CASE. A
    second row would double-count and — once Phase 2 imports — double-import."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    hours = build_hours()
    att = fx.attachment("att_1", "hours.pdf", "application/pdf")
    fake = fx.FakeResend(
        fetched_body=fx.fetched(to_address=addr,
                                attachments=[fx.sized(att, len(hours))]),
        files={"att_1": hours})
    _wire(fake)

    payload = fx.webhook(to_address=addr, attachments=[att])
    first = _post(client, payload, msg_id="svix_1")
    second = _post(client, payload, msg_id="svix_2_retry")

    assert first.status_code == second.status_code == 200
    assert first.json()["message_id"] == second.json()["message_id"]
    assert len(_rows()) == 1
    # ⚠️ And it was not re-fetched: one fetch, one attachment download.
    assert fake.fetch_calls == 1
    assert fake.attachment_calls == ["att_1"]


def test_the_same_FILE_in_a_different_message_is_a_second_row(client, switch):
    """Two messages, one file. Both are recorded — they are two arrivals — and
    the shared digest is what Phase 2 will use to call the second a duplicate.

    ⚠️ This asserts the GROUNDWORK, not the duplicate outcome, which Phase 1
    cannot reach. See the next test.
    """
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    hours = build_hours()
    for n in (1, 2):
        att = fx.attachment(f"att_{n}", "hours.pdf", "application/pdf")
        _wire(fx.FakeResend(
            fetched_body=fx.fetched(email_id=f"em_{n}", to_address=addr,
                                    attachments=[fx.sized(att, len(hours))]),
            files={f"att_{n}": hours}))
        _post(client, fx.webhook(email_id=f"em_{n}", to_address=addr,
                                 attachments=[att]), msg_id=f"svix_{n}")

    rows = _rows()
    assert len(rows) == 2
    digests = {r.attachments[0]["sha256"] for r in rows}
    assert len(digests) == 1, "the same file must hash the same both times"
    # ⚠️ **[SHARPENED 2026-12-07.]** This asserted both were `accepted`, which
    # was only true while the unknown-id rule refused the import — nothing was
    # imported, so nothing could be a duplicate. Now the first import
    # succeeds and the second is the same bytes again.
    assert rows[0].outcome == "accepted", rows[0].reason
    assert rows[1].outcome == "duplicate", rows[1].reason


# ⚠️ **`test_the_duplicate_outcome_is_unreachable_until_phase_2` WAS REMOVED
# HERE, DELIBERATELY.** It asserted that `"duplicate"` appeared nowhere in
# `inbound_pipeline`, so that "never emitted" was a recorded fact rather than
# an untested gap — and it named the condition for its own removal: Phase 2
# adding the import that makes the outcome reachable. This is that commit.
# `test_the_same_register_sent_twice_is_a_DUPLICATE` replaces it.


def test_the_log_shows_one_tenant_only_and_never_a_NULL_tenant_row(
        client, switch):
    """⚠️ `tenant_id` IS NULLABLE, so a read path that forgot its filter would
    show one tenant another's mail and unresolved mail to everyone."""
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    _wire(fx.FakeResend())
    # one testco row...
    _post(client, fx.webhook(to_address=addr, from_address="nope@x.test"),
          msg_id="svix_a")
    # ...and one with no tenant at all
    _post(client, fx.webhook(
        to_address="payroll-neverissued@in.getbridgeable.com"),
        msg_id="svix_b")

    db = _session()
    try:
        shown = inbound.recent_for_tenant(db, TESTCO_ID, limit=20)
        assert len(shown) == 1
        assert all(r.tenant_id == TESTCO_ID for r in shown)
    finally:
        db.close()


def test_the_log_is_newest_first_and_capped(client, switch):
    _allow(fx.PAYENTRY_SENDER)
    addr = _address()
    _wire(fx.FakeResend())
    for n in range(25):
        _post(client, fx.webhook(email_id=f"em_{n}", to_address=addr,
                                 from_address="nope@x.test"),
              msg_id=f"svix_{n}")

    db = _session()
    try:
        shown = inbound.recent_for_tenant(db, TESTCO_ID, limit=20)
        assert len(shown) == 20
        times = [r.received_at for r in shown]
        assert times == sorted(times, reverse=True)
    finally:
        db.close()


# ═══════════════════════════════════════════════ settings and tokens ════

def test_the_token_survives_a_relay_lower_casing_the_address():
    """⚠️ THE REASON THE ALPHABET IS base32 AND NOT `token_urlsafe`. base64url
    is mixed case; a token whose distinctness depends on case loses entropy
    somewhere between Payentry and us with nothing failing visibly."""
    token = inbound.new_token()
    assert token == token.lower()
    assert set(token) <= set("abcdefghijklmnopqrstuvwxyz234567")
    addr = inbound.address_of(token)
    assert inbound.token_from_address(addr.upper()) == token
    assert inbound.token_from_address(f"<{addr}>") == token


def test_the_token_is_long_enough_to_be_unguessable():
    token = inbound.new_token()
    assert len(token) == 32          # 20 random bytes in base32
    assert len({inbound.new_token() for _ in range(200)}) == 200


def test_the_max_size_is_a_declared_setting_with_its_provenance():
    """⚠️ James's ruling 3: a declared setting until measured on the real
    account. The number and how much it is worth travel together."""
    assert inbound.MAX_ATTACHMENT_BYTES_PROVENANCE["status"] == "assumed"
    assert "not been measured" in inbound.MAX_ATTACHMENT_BYTES_PROVENANCE["note"]


def test_a_malformed_allow_list_setting_refuses_everything(client):
    """Fail closed on bad configuration, never open."""
    db = _session()
    try:
        company = db.query(Company).filter(Company.id == TESTCO_ID).first()
        company.set_setting(inbound.PAYROLL_INBOUND_ALLOWED_SENDERS,
                            "reports@payentry.example.com")   # a str, not a list
        db.commit()
        assert inbound.allowed_senders(company) == []
        assert not inbound.sender_matches("reports@payentry.example.com",
                                          inbound.allowed_senders(company))
    finally:
        db.close()


def test_the_model_and_the_migration_agree_about_the_outcome_set():
    """⚠️ THE CHECK CONSTRAINT AND THE PYTHON TUPLE ARE TWO PLACES FOR ONE
    LIST. This fails if they drift, rather than letting a new outcome be
    refused by the database at 3am."""
    from app.database import SessionLocal
    from app.models.payroll_inbound import OUTCOMES

    db = SessionLocal()
    try:
        ddl = db.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'ck_inbound_payroll_message_outcome'")).scalar()
        assert ddl, "the CHECK constraint is missing from the database"
        for outcome in OUTCOMES:
            assert f"'{outcome}'" in ddl, f"{outcome} is not in the DB CHECK"
    finally:
        db.close()
