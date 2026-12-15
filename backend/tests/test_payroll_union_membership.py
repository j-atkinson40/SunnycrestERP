"""Recording union membership, probation and the dues card.

⚠️ **THIS FILE EXISTS BECAUSE `r249` SHIPPED TWO COLUMNS NOBODY COULD FILL.**
James, 2026-12-15, about Patrick Davis (#37): *"open his union member pane and
set his probation end date. Then dues and the $10 initiation start on their
own the week after it ends."* Enumerated an hour after the migration landed:
the only routes that wrote a `PayrollReportEmployee` were `new-people` (which
needs held hours in a specific week), the payroll-status route and the
vacation routes. Nothing could set a probation end date, a dues card, an
initiation fee, or change `is_union_member` on somebody already on the roster.

⚠️ **AND CARD 3 COULD NOT, FOR A CIRCULAR REASON.** `register_people` fills
`is_union_member` upward only, from the register's own `Union` deductions — so
it marks a member who has paid dues and can never mark one who has not. Davis
has not, because he is on probation. The fact that would start his dues was
the one fact the register could not supply until his dues had started.
"""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.deps import get_current_user, get_db
from app.main import app
from app.models.company import Company
from app.models.payroll_report import PayrollReportEmployee
from app.models.user import User
from app.services.payroll.data_gate import PAYROLL_DATA_ENABLED
from app.services.payroll.dues_eligibility import dues_eligibility
from app.services.payroll.union_membership import FIELDS
from tests._payroll_switch import read_switch, write_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

_canonical_tenant = make_canonical_tenant_fixture(
    child_tables=("payroll_report_employees",))

BASE = "/api/v1/payroll-reports"
ACTOR_ID = "payroll-union-membership-actor"
#: Davis's shape: a union hire whose dues have not started.
DAVIS = "D37"


@pytest.fixture(scope="module")
def seeded():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t "
                        "AND payentry_file_number=:f"),
                   {"t": TESTCO_ID, "f": DAVIS})
        role = db.execute(text(
            "SELECT id FROM roles WHERE company_id=:c AND slug='admin' LIMIT 1"
        ), {"c": TESTCO_ID}).first()
        if role is None:
            pytest.skip("no 'admin' role in this database — run the role seed")
        if db.get(User, ACTOR_ID) is None:
            db.add(User(id=ACTOR_ID, email="union@testco.example.com",
                        hashed_password="not-a-real-credential-never-used-for-login",
                        first_name="Union", last_name="Clerk",
                        role_id=role[0], company_id=TESTCO_ID))
        company = db.query(Company).filter(Company.id == TESTCO_ID).first()
        switch_as_found = read_switch(TESTCO_ID)
        company.set_setting(PAYROLL_DATA_ENABLED, True)

        # ⚠️ **AS THE REGISTER LEAVES HIM.** `is_union_member` False because no
        # dues deduction has ever been seen for him — which is correct today
        # and is the state nothing could change.
        emp = PayrollReportEmployee(
            id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
            payentry_file_number=DAVIS, display_name="Hire, New",
            dept="PRECAST", is_union_member=False, active=True,
            initiation_fee_due=False)
        db.add(emp)
        db.commit()
        yield {"role_id": role[0], "employee_id": emp.id}

        db.execute(text("DELETE FROM audit_logs WHERE user_id=:i"), {"i": ACTOR_ID})
        db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t "
                        "AND payentry_file_number=:f"),
                   {"t": TESTCO_ID, "f": DAVIS})
        db.execute(text("DELETE FROM users WHERE id=:i"), {"i": ACTOR_ID})
        write_switch(TESTCO_ID, switch_as_found)
        db.commit()
    finally:
        db.close()


@pytest.fixture(scope="module")
def client(seeded):
    from app.database import SessionLocal

    class _User:
        id = ACTOR_ID
        company_id = TESTCO_ID
        role_id = seeded["role_id"]
        email = "union@testco.example.com"
        first_name = "Union"
        last_name = "Clerk"
        is_active = True

    def _override_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: _User()
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def _get(client, employee_id) -> dict:
    r = client.get(f"{BASE}/employees/{employee_id}/union")
    assert r.status_code == 200, r.text
    return r.json()


def test_an_absence_is_served_as_null_and_not_as_a_blank(client, seeded):
    """⚠️ A value that arrives pre-worded cannot be told from a recorded one.
    The screen says what an absence means; the server says there is one."""
    got = _get(client, seeded["employee_id"])
    assert got["is_union_member"] is False
    assert got["union_join_date"] is None
    assert got["probation_end_date"] is None
    assert got["dues_card_signed_date"] is None
    assert got["initiation_fee_due"] is False


def test_davis_can_be_recorded_as_a_union_hire_on_probation(client, seeded):
    """⚠️ **THE WHOLE POINT, AND IT WAS UNRECORDABLE UNTIL THIS ROUTE.**

    A union hire whose dues have not started: membership true, probation
    ending on a date, and the $10 owed on the first week that produces dues.
    Card 3 could never do this — it marks a member from a dues deduction, and
    his dues have not started.
    """
    r = client.put(
        f"{BASE}/employees/{seeded['employee_id']}/union",
        data={"is_union_member": "true", "probation_end_date": "2026-12-18",
              "initiation_fee_due": "true"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert set(body["changed"]) == {"is_union_member", "probation_end_date",
                                    "initiation_fee_due"}
    assert body["probation_end_date"] == "2026-12-18"


def test_and_the_dues_rule_then_starts_them_on_its_own(client, seeded):
    """⚠️ **"INSTEAD OF SOMEONE HAVING TO REMEMBER"** — James's own test.

    Probation ends Friday 2026-12-18. The week ending Saturday 2026-12-19 runs
    Dec 13-19, so the probation ends INSIDE it and that week owes nothing. The
    next week — Dec 20-26 — owes dues, and the $10 lands on it because it is
    the first week that produces any.
    """
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        emp = db.get(PayrollReportEmployee, seeded["employee_id"])
        db.refresh(emp)
        assert emp.probation_end_date == date(2026, 12, 18)

        during = dues_eligibility(emp, date(2026, 12, 19))
        assert not during.eligible
        assert during.reason == "still_on_probation"

        after = dues_eligibility(emp, date(2026, 12, 26))
        assert after.eligible, after
        # ⚠️ And it says all four conditions were testable, which is what a
        # fully recorded person looks like — nobody on the roster is one today.
        assert "probation_end_date" in after.checked
    finally:
        db.close()


def test_a_field_left_out_is_left_alone(client, seeded):
    """⚠️ Setting the dues card must not silently clear the probation date."""
    before = _get(client, seeded["employee_id"])
    r = client.put(f"{BASE}/employees/{seeded['employee_id']}/union",
                   data={"dues_card_signed_date": "2026-12-01"})
    assert r.status_code == 201, r.text
    assert r.json()["changed"] == ["dues_card_signed_date"]
    after = _get(client, seeded["employee_id"])
    assert after["probation_end_date"] == before["probation_end_date"]
    assert after["is_union_member"] == before["is_union_member"]


def test_an_empty_value_clears_a_date_and_that_is_a_different_request(
    client, seeded
):
    """⚠️ **"I DID NOT TOUCH IT" AND "THERE IS NONE" ARE DIFFERENT THINGS.**
    A form that could not tell them apart would make one unsayable."""
    r = client.put(f"{BASE}/employees/{seeded['employee_id']}/union",
                   data={"dues_card_signed_date": ""})
    assert r.status_code == 201, r.text
    assert r.json()["changed"] == ["dues_card_signed_date"]
    assert _get(client, seeded["employee_id"])["dues_card_signed_date"] is None


def test_a_no_op_reports_nothing_changed_and_writes_no_audit_row(client, seeded):
    """An unchanged save is not an event. ⚠️ Asserted against the audit table,
    because "changed: []" is the route's own account of itself."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        before = db.execute(text(
            "SELECT count(*) FROM audit_logs WHERE user_id=:i AND "
            "action='payroll_union_membership_changed'"), {"i": ACTOR_ID}).scalar()
        r = client.put(f"{BASE}/employees/{seeded['employee_id']}/union",
                       data={"is_union_member": "true"})
        assert r.status_code == 201
        assert r.json()["changed"] == []
        after = db.execute(text(
            "SELECT count(*) FROM audit_logs WHERE user_id=:i AND "
            "action='payroll_union_membership_changed'"), {"i": ACTOR_ID}).scalar()
        assert after == before
    finally:
        db.close()


def test_a_real_change_is_audited_with_both_halves(client, seeded):
    """⚠️ This record decides whether a person is charged union dues, so the
    trail carries what it was as well as what it became."""
    from app.database import SessionLocal

    client.put(f"{BASE}/employees/{seeded['employee_id']}/union",
               data={"union_join_date": "2026-12-19"})
    db = SessionLocal()
    try:
        # ⚠️ `changes` is a TEXT column holding JSON, not JSONB — read back
        # as a string. Asserting against the raw column rather than a shape
        # this test decoded for itself is the point of reading it at all.
        import json
        raw = db.execute(text(
            "SELECT changes FROM audit_logs WHERE user_id=:i AND "
            "action='payroll_union_membership_changed' ORDER BY created_at DESC "
            "LIMIT 1"), {"i": ACTOR_ID}).scalar()
        row = json.loads(raw) if isinstance(raw, str) else raw
        assert row["union_join_date"] == {"before": None, "after": "2026-12-19"}
    finally:
        db.close()


def test_a_bad_date_is_refused_and_says_which_field(client, seeded):
    r = client.put(f"{BASE}/employees/{seeded['employee_id']}/union",
                   data={"probation_end_date": "18/12/2026"})
    assert r.status_code == 422
    assert "probation_end_date" in r.text


def test_a_boolean_cannot_be_cleared(client, seeded):
    """⚠️ `is_union_member` is NOT NULL and its False is a recorded False.
    "Unknown" is not one of its values, and a route that accepted the clear
    would be offering a state the column cannot hold."""
    from app.services.payroll.union_membership import (
        UnionMembershipError,
        set_membership,
    )
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        emp = db.get(PayrollReportEmployee, seeded["employee_id"])
        with pytest.raises(UnionMembershipError, match="cannot be cleared"):
            set_membership(db, employee=emp,
                           updates={"is_union_member": None})
    finally:
        db.rollback()
        db.close()


def test_this_route_refuses_fields_that_belong_to_another_one(client, seeded):
    """⚠️ `payroll_status` has its own route and its own HISTORY. Two ways to
    write one column is how the two come to disagree."""
    from app.services.payroll.union_membership import (
        UnionMembershipError,
        set_membership,
    )
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        emp = db.get(PayrollReportEmployee, seeded["employee_id"])
        with pytest.raises(UnionMembershipError, match="payroll_status"):
            set_membership(db, employee=emp,
                           updates={"payroll_status": "left"})
    finally:
        db.rollback()
        db.close()


def test_the_writable_fields_are_declared_in_one_place():
    """A ratchet: a field writable here and absent from `FIELDS` would be a
    column this route can set and nothing documents."""
    assert FIELDS == ("is_union_member", "union_join_date",
                      "probation_end_date", "dues_card_signed_date",
                      "initiation_fee_due")


def test_reading_needs_view_and_writing_needs_approve(client, seeded):
    """⚠️ `payroll.approve`, not admin — Susan is the person who knows.

    The positive control is that the route exists and answers for a user who
    holds both; the refusal half is held by `test_payroll_role_slice.py`,
    which models a payroll user who may read and not approve.
    """
    assert client.get(
        f"{BASE}/employees/{seeded['employee_id']}/union").status_code == 200
