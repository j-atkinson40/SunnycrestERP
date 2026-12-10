"""The payroll data switch: off by default, and it refuses rather than warns.

⚠️ **WHAT THIS REPLACES.** Payroll 1 loaded no payroll data because we AGREED not
to. All seven payroll endpoints gate on `payroll.view` and three of them WRITE, so
anyone holding that permission could import a Payentry export before tenant
invites and two-step sign-in existed. An agreement only a person can keep is the
shape CLAUDE.md names over and over: a rule that holds until the day it matters.

So the empty state is now structural. Absent/NULL and `false` both mean DISABLED
— the one place in this arc where absent means something rather than nothing,
because the safe reading of "nobody has said" is "not allowed".
"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests._two_step import tenant_token
from app.main import app
from app.models.company import Company
from app.models.user import User
from app.services.payroll.data_gate import (
    PAYROLL_DATA_ENABLED,
    is_payroll_data_enabled,
)
from tests._payroll_switch import ABSENT, payroll_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

_canonical_tenant = make_canonical_tenant_fixture()

HEADERS = {"X-Company-Slug": "testco"}
ADMIN_UID = "switch-admin"
ACCT_UID = "switch-accountant"
UPLOAD = "/api/v1/payroll-reports/weeks/upload"
SETTING = "/api/v1/payroll-reports/settings/data-enabled"


def _csv() -> bytes:
    buf = io.StringIO()
    buf.write("file_number,display_name,dept,reg_hrs,personal_hrs,ot_hrs\n")
    buf.write("E01,Member E01,PRECAST,40,0,7\n")
    return buf.getvalue().encode()


@pytest.fixture(scope="module")
def tokens():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        ids = {}
        for slug, uid in (("admin", ADMIN_UID), ("accountant", ACCT_UID)):
            rid = db.execute(text(
                "SELECT id FROM roles WHERE company_id=:c AND slug=:s LIMIT 1"
            ), {"c": TESTCO_ID, "s": slug}).scalar()
            if rid is None:
                pytest.skip(f"testco has no '{slug}' role")
            db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": uid})
            db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})
            db.add(User(id=uid, email=f"{uid}@testco.example.com",
                        hashed_password="not-a-credential", first_name="Switch",
                        last_name=slug.title(), role_id=rid, company_id=TESTCO_ID))
            ids[slug] = tenant_token(uid, TESTCO_ID)
        db.commit()
        yield ids
    finally:
        for uid in (ADMIN_UID, ACCT_UID):
            db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": uid})
            db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})
        db.commit()
        db.close()


@pytest.fixture(autouse=True)
def _switch_off():
    """Every test starts from the ABSENT state and the tenant gets its own back.

    ⚠️ **THIS FIXTURE USED TO REMOVE THE KEY ON THE WAY OUT, WHICHEVER WAY IT
    FOUND IT, AND THAT BLANKED A LIVE NOTE.** The walk-through of 2026-11-17 was
    run against a tenant whose switch had been deliberately turned on; this
    suite ran against the same database and left the key gone, so the payroll
    note went empty mid-walk and was photographed that way. Two other
    explanations were tested and falsified before the suite was identified
    (4/4 runs).

    ⚠️ The setup state is ABSENT rather than `False`, because
    `test_absent_setting_means_disabled` asserts the key is not present — and
    absent, `False` and `True` are three states here, two of them falsey.

    Restoring the PRIOR state keeps the property the old teardown was reaching
    for (this suite cannot leave a switch armed that was off) without its
    converse (it can no longer disarm one that was on). See
    `tests/_payroll_switch.py`.
    """
    with payroll_switch(TESTCO_ID, ABSENT) as put:
        yield put


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


#: ⚠️ **UPLOADS GO AS AN ADMIN SO THE PERMISSION GATE IS SATISFIED AND THE
#: SWITCH IS THE ONLY THING LEFT TO REFUSE.** This comment read "`POST
#: /weeks/upload` is admin-only now, since the 2026-11-03 split" — which was
#: superseded on 2026-11-13: the route requires `payroll.upload`, which the
#: payroll role holds. The reason for using an admin is unchanged and still
#: right (an actor lacking the permission would be refused by the PERMISSION
#: gate, leaving this file green for a reason unrelated to the switch), but the
#: rule it cited stopped being true five days later. The accountant's own
#: refusal is asserted once, below, precisely so the two are told apart.
def _upload(client, token):
    return client.post(UPLOAD, headers={"Authorization": f"Bearer {token}", **HEADERS},
                       files={"file": ("w.csv", _csv(), "text/csv")},
                       data={"week_number": 44, "week_end_date": "2026-10-31",
                             "format_key": "bridgeable_csv"})


# ------------------------------------------------------------- default off


def test_absent_setting_means_disabled(tokens):
    """NULL is not "unknown" here — it is "no"."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        co = db.query(Company).filter(Company.id == TESTCO_ID).first()
        assert PAYROLL_DATA_ENABLED not in co.settings
        assert is_payroll_data_enabled(co) is False
    finally:
        db.close()


def test_upload_is_refused_while_the_switch_is_off(client, tokens):
    """⚠️ THE BREAK TEST. Before the switch this returned 201 and created a week.
    Measured: adding the gate turned 24 of the 26 payroll e2e tests red until
    that suite enabled the switch deliberately."""
    r = _upload(client, tokens["admin"])
    assert r.status_code == 403, f"{r.status_code}: {r.text[:200]}"
    detail = r.json()["detail"]
    assert detail["code"] == "payroll_data_disabled", (
        f"refused, but not by the SWITCH: {detail}"
    )
    assert detail["setting"] == PAYROLL_DATA_ENABLED
    assert "two-step" in detail["message"], "the message must say what unblocks it"


def test_no_week_was_created_by_the_refused_upload(client, tokens):
    """A refusal that still wrote a row would be worse than no refusal."""
    from app.database import SessionLocal
    _upload(client, tokens["admin"])
    db = SessionLocal()
    try:
        n = db.execute(text(
            "SELECT count(*) FROM payroll_weeks WHERE tenant_id=:c"
        ), {"c": TESTCO_ID}).scalar()
    finally:
        db.close()
    assert n == 0, f"{n} payroll week(s) exist after a refused upload"


def test_only_true_enables_it(_switch_off, tokens):
    """`is True`, not truthiness. A stray "false" string or a 1 must not arm it."""
    from app.database import SessionLocal

    for value, expected in ((True, True), (False, False), ("true", False), (1, False)):
        _switch_off(value)
        db = SessionLocal()
        try:
            co = db.query(Company).filter(Company.id == TESTCO_ID).first()
            assert is_payroll_data_enabled(co) is expected, f"value={value!r}"
        finally:
            db.close()


def test_upload_is_allowed_once_the_switch_is_on(client, tokens, _switch_off):
    """⚠️ THE ALLOW PATH. Without it the gate could be a blanket refusal and every
    test above would still pass — which is an outage, not a feature."""
    _switch_off(True)
    r = _upload(client, tokens["admin"])
    assert r.status_code != 403, f"still refused with the switch on: {r.text[:200]}"
    assert r.status_code == 201, f"{r.status_code}: {r.text[:300]}"

    # clean the week this created
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text(
            "DELETE FROM payroll_week_results WHERE week_id IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:c)"), {"c": TESTCO_ID})
        db.execute(text(
            "DELETE FROM payroll_week_lines WHERE week_id IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:c)"), {"c": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:c"), {"c": TESTCO_ID})
        db.commit()
    finally:
        db.close()


# ------------------------------------------------------- who may change it


def test_reading_the_switch_requires_admin_not_payroll_view(client, tokens):
    """⚠️ NARROWER THAN THE REST OF THE MODULE, ON PURPOSE. Whether payroll data
    may exist at all is a tenant decision, not the payroll reviewer's."""
    r = client.get(SETTING, headers={"Authorization": f"Bearer {tokens['accountant']}",
                                     **HEADERS})
    assert r.status_code == 403, f"accountant could read the switch: {r.status_code}"

    r2 = client.get(SETTING, headers={"Authorization": f"Bearer {tokens['admin']}",
                                      **HEADERS})
    assert r2.status_code == 200, r2.text[:200]
    assert r2.json() == {"setting": PAYROLL_DATA_ENABLED, "enabled": False}


def test_an_accountant_cannot_turn_it_on(client, tokens):
    r = client.put(SETTING, headers={"Authorization": f"Bearer {tokens['accountant']}",
                                     **HEADERS}, data={"enabled": "true"})
    assert r.status_code == 403


def test_an_admin_turning_it_on_is_audited_with_before_and_after(client, tokens):
    from app.database import SessionLocal
    import json as _json

    r = client.put(SETTING, headers={"Authorization": f"Bearer {tokens['admin']}",
                                     **HEADERS}, data={"enabled": "true"})
    assert r.status_code == 200, r.text[:200]
    assert r.json() == {"setting": PAYROLL_DATA_ENABLED, "enabled": True, "changed": True}

    db = SessionLocal()
    try:
        rows = db.execute(text(
            "SELECT changes, user_id FROM audit_logs "
            "WHERE action='payroll_data_enabled_changed' AND company_id=:c "
            "ORDER BY created_at DESC LIMIT 1"
        ), {"c": TESTCO_ID}).fetchall()
    finally:
        db.close()
    assert rows, "turning the switch on left no audit row"
    changes = rows[0][0]
    if isinstance(changes, str):
        changes = _json.loads(changes)
    assert changes[PAYROLL_DATA_ENABLED] == {"before": False, "after": True}
    assert rows[0][1] == ADMIN_UID, "the actor must be named"


def test_a_no_op_write_changes_nothing_and_records_nothing(client, tokens, _switch_off):
    """An audit trail where every save writes a row is one a reader skims."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        before = db.execute(text(
            "SELECT count(*) FROM audit_logs WHERE action='payroll_data_enabled_changed' "
            "AND company_id=:c"), {"c": TESTCO_ID}).scalar()
    finally:
        db.close()

    r = client.put(SETTING, headers={"Authorization": f"Bearer {tokens['admin']}",
                                     **HEADERS}, data={"enabled": "false"})
    assert r.status_code == 200
    assert r.json()["changed"] is False

    db = SessionLocal()
    try:
        after = db.execute(text(
            "SELECT count(*) FROM audit_logs WHERE action='payroll_data_enabled_changed' "
            "AND company_id=:c"), {"c": TESTCO_ID}).scalar()
    finally:
        db.close()
    assert after == before


def _enabled_slugs() -> set[str]:
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        return {
            r[0] for r in db.execute(text(
                "SELECT slug FROM companies WHERE settings_json IS NOT NULL "
                "AND settings_json::jsonb->>'payroll_data_enabled' = 'true'"
            )).all()
        }
    finally:
        db.close()


def test_the_switch_is_per_company():
    """Turning it on for one tenant must not arm another.

    ⚠️ **THIS ASSERTED A GLOBAL ZERO UNTIL 2026-12-10, AND THAT WAS A CLAIM
    ABOUT THE DATABASE RATHER THAN ABOUT THE SWITCH.** It read: no company
    other than `testco` has payroll enabled. True while testco was the only
    payroll fixture; false the moment `seed_week44_walkthrough` got its own
    tenant — which it did precisely so a walk fixture would stop writing into
    the company the tests use. A second payroll tenant is now CORRECT, and the
    old assertion called it a failure.

    The real claim is about a TRANSITION: enabling one tenant must change the
    enabled set by exactly that tenant. That is what the switch does, it is
    independent of how many other tenants legitimately have it on, and it
    cannot be satisfied by a database that happens to be empty.
    """
    before = _enabled_slugs()

    with payroll_switch(TESTCO_ID, True):
        during = _enabled_slugs()
    after = _enabled_slugs()

    testco_slug = "testco"
    assert testco_slug in during, (
        "enabling the switch for testco did not enable it for testco — the "
        "control, without which everything below passes on a dead switch")
    assert during - {testco_slug} == before - {testco_slug}, (
        f"enabling testco armed another tenant: "
        f"{sorted((during - {testco_slug}) - (before - {testco_slug}))}")
    assert after == before, (
        f"the switch was not put back as it was found: "
        f"{sorted(after ^ before)}")


def test_the_accountant_is_refused_upload_by_the_PERMISSION_gate_not_the_switch(
    client, tokens, _switch_off
):
    """⚠️ TWO REFUSALS ON ONE ENDPOINT, AND WHICH ONE FIRED MATTERS.

    ⚠️ **REPLACED 2026-11-13 — the claim held, the REASON changed.** Formerly
    `..._by_the_ADMIN_gate_not_the_switch`, asserting the refusal said "Admin
    access required". Uploading is no longer admin-only: the 2026-11-03 ruling
    assumed Opas would pull the hours, the Monday pull is designed and not
    built, and Susan runs her own week from uploads. The accountant is still
    refused — now for lacking `payroll.upload`, which r222 deliberately did not
    grant, because the old slug gate never reached the uploads either.

    What this test is FOR is unchanged: asserting the DISTINCTION is what keeps
    this file honest. Without it the switch tests could pass while the switch
    did nothing, simply because every caller happened to be refused for some
    other reason.

    ⚠️ On a database carrying the parked Phase B branch's hand-run area-limit
    seed, the accountant role is area-limited and the AREA guard answers before
    the permission check, so this fails locally with `area_restricted`. That
    seed is a script and not a migration, so CI's fresh database is unaffected.
    Measured directly on an unlimited role holding exactly payroll.view and
    payroll.approve, switch ON: 403 "Permission required: payroll.upload".
    """
    _switch_off(True)
    r = _upload(client, tokens["accountant"])
    assert r.status_code == 403
    detail = r.json()["detail"]
    # ⚠️ Not the switch's refusal — that distinction is the whole test.
    assert not (isinstance(detail, dict)
                and detail.get("code") == "payroll_data_disabled"), detail
    assert "payroll.upload" in str(detail), (
        f"expected the permission refusal naming payroll.upload, got {detail!r}"
    )
