"""Dues only for people who owe them — the week-44 overcharge, fixed.

⚠️ **THIS FILE EXISTS BECAUSE BRIDGEABLE CHARGED UNION DUES TO PEOPLE WHO ARE
NOT IN THE UNION.** `calculate_week` computed dues for every week line with a
rate and never consulted `is_union_member`. Measured on week 44's real data on
2026-12-15, the first time the register comparison was run against it:

    the dues report                     17 rows   $264.13
    of which NOT union members           6 rows   $ 85.70
    members only                        11 rows   $178.43

About a third of the figure Susan types into Payentry, charged to six people
who owe nothing. ⚠️ **NOTHING FAILED AND NOTHING WOULD HAVE.** Every dues
figure was correctly calculated from correct inputs; the POPULATION was wrong,
and a total over the wrong set reads exactly like a total over the right one.
It surfaced only because the comparison against a real register reported seven
people it could not compare, and the reasons were measured rather than assumed.

⚠️ **THE GOLDENS BELOW ARE HAND-DERIVED AND SHOWN**, and the week-44 ones are
James's own figures, confirmed independently against the real data:

    members-only total                                        $178.43
    plus Stevenson's 40 REG + 2 OT once entered               +$ 16.05
                                                            = $194.48

$194.48 is the spec's correct-rates golden from before the engine existed, and
$16.05 is golden row E04 in `test_payroll_dues_golden` to the cent — so the
fix lands on a number derived from the specification by a route that does not
pass through this code.
"""
from __future__ import annotations

import io
import uuid
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.deps import get_current_user, get_db
from app.main import app
from app.models.company import Company
from app.models.payroll_report import (
    PayrollRate,
    PayrollReportEmployee,
    PayrollRuleSet,
)
from app.models.user import User
from app.services.payroll import service as payroll_service
from app.services.payroll.data_gate import PAYROLL_DATA_ENABLED
from app.services.payroll.dues_eligibility import (
    NOT_ELIGIBLE,
    WEEK_SPAN,
    dues_eligibility,
)
from tests._payroll_switch import read_switch, write_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

PAYROLL_CHILD_TABLES = (
    "payroll_week_results",
    "payroll_week_lines",
    "payroll_weeks",
    "payroll_rates",
    "payroll_rule_sets",
    "payroll_report_employees",
)

_canonical_tenant = make_canonical_tenant_fixture(child_tables=PAYROLL_CHILD_TABLES)

BASE = "/api/v1/payroll-reports"
ACTOR_ID = "payroll-dues-eligibility-actor"

WEEK_END = date(2026, 10, 31)       # a Saturday
WEEK_START = WEEK_END - WEEK_SPAN   # 2026-10-25, the Sunday


# ── the rule, as a pure function ─────────────────────────────────────────────

class _Emp:
    """A roster row, as much of one as the rule reads."""

    def __init__(self, **kw):
        self.is_union_member = kw.get("is_union_member", True)
        self.union_join_date = kw.get("union_join_date")
        self.probation_end_date = kw.get("probation_end_date")
        self.dues_card_signed_date = kw.get("dues_card_signed_date")


def test_a_member_with_nothing_else_recorded_owes_dues():
    """⚠️ **THE STATE EVERY REAL ROSTER ROW IS IN**, and it must not block.

    None of the three dates has ever been recorded for anybody at Sunnycrest.
    A rule that read NULL as "has not joined" or "still on probation" would
    strip dues from the whole union — which is the same §5 defect as the one
    this file fixes, running the other way.
    """
    v = dues_eligibility(_Emp(), WEEK_END)
    assert v.eligible and v.reason is None
    # ⚠️ And it SAYS only one condition was testable, so "eligible" never reads
    # as more assurance than it is.
    assert v.checked == ("is_union_member",)


def test_a_non_member_owes_nothing_and_that_is_the_whole_bug():
    v = dues_eligibility(_Emp(is_union_member=False), WEEK_END)
    assert not v.eligible
    assert v.reason == "not_a_union_member"
    assert v.why == NOT_ELIGIBLE["not_a_union_member"]


def test_nobody_on_the_roster_is_not_a_member():
    """A week line whose employee row is missing. Not a member, because
    membership is a fact about a person and there is no person."""
    v = dues_eligibility(None, WEEK_END)
    assert not v.eligible and v.reason == "not_a_union_member"
    assert v.checked == ()


def test_joining_later_in_the_week_still_owes():
    """Joining ON the week's last day is joining that week."""
    assert dues_eligibility(_Emp(union_join_date=WEEK_END), WEEK_END).eligible


def test_joining_after_the_week_owes_nothing():
    v = dues_eligibility(
        _Emp(union_join_date=WEEK_END + timedelta(days=1)), WEEK_END)
    assert not v.eligible and v.reason == "joins_the_union_later"


def test_probation_ending_inside_the_week_owes_nothing():
    """⚠️ **"NO DUES UNTIL THE WEEK AFTER PROBATION ENDS"** — so a probation
    ending anywhere inside a week leaves that whole week unowed."""
    v = dues_eligibility(
        _Emp(probation_end_date=date(2026, 10, 27)), WEEK_END)
    assert not v.eligible and v.reason == "still_on_probation"


def test_probation_ending_on_the_first_day_of_the_week_owes_nothing():
    """The boundary. ⚠️ Tested against the week's START (2026-10-25), not its
    end — `<=` on the end date would start dues mid-probation-week for anyone
    whose probation ended on a Monday."""
    assert WEEK_START == date(2026, 10, 25)
    v = dues_eligibility(_Emp(probation_end_date=WEEK_START), WEEK_END)
    assert not v.eligible and v.reason == "still_on_probation"


def test_probation_ending_the_day_before_the_week_owes_dues():
    """The other half of the boundary — one day apart, opposite answers."""
    v = dues_eligibility(
        _Emp(probation_end_date=WEEK_START - timedelta(days=1)), WEEK_END)
    assert v.eligible
    assert "probation_end_date" in v.checked


def test_an_unsigned_dues_card_owes_nothing_once_a_date_is_recorded():
    v = dues_eligibility(
        _Emp(dues_card_signed_date=WEEK_END + timedelta(days=1)), WEEK_END)
    assert not v.eligible and v.reason == "dues_card_not_signed_yet"


def test_a_card_signed_during_the_week_owes_dues():
    assert dues_eligibility(_Emp(dues_card_signed_date=WEEK_END), WEEK_END).eligible


def test_membership_is_reported_before_the_dates():
    """⚠️ A non-member with a future join date is reported as a NON-MEMBER.

    The order decides what the screen says, and "not on the roster as a union
    member" is the fact that matters; "joins later" would read as a timing
    detail about somebody who is not joining.
    """
    v = dues_eligibility(
        _Emp(is_union_member=False,
             union_join_date=WEEK_END + timedelta(days=30)), WEEK_END)
    assert v.reason == "not_a_union_member"


def test_every_reason_the_function_can_return_is_worded():
    """⚠️ A ratchet. An unworded reason renders as a KeyError on `why`, in a
    pane, on the week Susan is trying to approve."""
    seen = set()
    for emp in (_Emp(is_union_member=False),
                _Emp(union_join_date=WEEK_END + timedelta(days=1)),
                _Emp(probation_end_date=WEEK_END),
                _Emp(dues_card_signed_date=WEEK_END + timedelta(days=1))):
        v = dues_eligibility(emp, WEEK_END)
        assert v.why, v
        seen.add(v.reason)
    assert seen == set(NOT_ELIGIBLE), sorted(set(NOT_ELIGIBLE) - seen)


# ── through the endpoint: no row at all, never a $0.00 row ───────────────────

#: file number, union member?, probation end, hand-derived dues
#:
#:   40 regular hours at 20.00 = 800.00 over 40 hours
#:     a = 800.00 * 0.0145          = 11.60
#:     b = (800.00/40) * 0.6461
#:       = 20.00 * 0.6461           = 12.922   -> 12.92
#:     c = 40 * 0.02                =  0.80
#:     dues = min(11.60, 12.92) + 0.80 = 12.40            (a binds)
#:   with the initiation fee, `dues = capped + c + fee`   = 22.40
PEOPLE = [
    ("M1", True,  None,               "12.40"),   # owes
    ("M2", False, None,               None),      # not a member
    ("M3", True,  date(2026, 10, 27), None),      # probation ends mid-week
]
ORDINARY_DUES = "12.40"
WITH_FEE = "22.40"


def _csv(people=None) -> bytes:
    buf = io.StringIO()
    buf.write("file_number,display_name,dept,reg_hrs,personal_hrs,ot_hrs\n")
    for emp, *_ in (people or PEOPLE):
        buf.write(f"{emp},Member {emp},PRECAST,40,0,0\n")
    return buf.getvalue().encode("utf-8")


def _reset(db, tenant_id: str) -> None:
    db.execute(text(
        "DELETE FROM payroll_week_results WHERE week_id IN "
        "(SELECT id FROM payroll_weeks WHERE tenant_id = :t)"), {"t": tenant_id})
    db.execute(text(
        "DELETE FROM payroll_week_lines WHERE week_id IN "
        "(SELECT id FROM payroll_weeks WHERE tenant_id = :t)"), {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id = :t"), {"t": tenant_id})
    db.execute(text(
        "DELETE FROM payroll_rates WHERE employee_id IN "
        "(SELECT id FROM payroll_report_employees WHERE tenant_id = :t)"),
        {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_rule_sets WHERE tenant_id = :t"),
               {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id = :t"),
               {"t": tenant_id})


@pytest.fixture(scope="module")
def seeded():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        _reset(db, TESTCO_ID)
        db.commit()
        role = db.execute(text(
            "SELECT id FROM roles WHERE company_id = :c AND slug = 'admin' LIMIT 1"
        ), {"c": TESTCO_ID}).first()
        if role is None:
            pytest.skip("no 'admin' role in this database — run the role seed")
        if db.get(User, ACTOR_ID) is None:
            db.add(User(
                id=ACTOR_ID, email="dues-eligibility@testco.example.com",
                hashed_password="not-a-real-credential-never-used-for-login",
                first_name="Dues", last_name="Eligibility",
                role_id=role[0], company_id=TESTCO_ID))
            db.flush()

        company = db.query(Company).filter(Company.id == TESTCO_ID).first()
        switch_as_found = read_switch(TESTCO_ID)
        company.set_setting(PAYROLL_DATA_ENABLED, True)
        db.commit()

        db.add(PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                              effective_date=date(2026, 1, 1)))
        for emp, member, probation, _dues in PEOPLE:
            e = PayrollReportEmployee(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                payentry_file_number=emp, display_name=f"Member {emp}",
                dept="PRECAST", is_union_member=member, active=True,
                probation_end_date=probation, initiation_fee_due=False)
            db.add(e)
            db.flush()
            db.add(PayrollRate(
                id=str(uuid.uuid4()), employee_id=e.id, reg_rate=D("20.00"),
                ot_rate=None, effective_date=date(2026, 1, 1)))
        db.commit()
        yield {"role_id": role[0]}

        _reset(db, TESTCO_ID)
        db.execute(text("DELETE FROM audit_logs WHERE user_id = :i"), {"i": ACTOR_ID})
        db.execute(text("DELETE FROM users WHERE id = :i"), {"i": ACTOR_ID})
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
        email = "dues-eligibility@testco.example.com"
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


@pytest.fixture(scope="module")
def week_id(client) -> str:
    r = client.post(
        f"{BASE}/weeks/upload",
        files={"file": ("w44.csv", _csv(), "text/csv")},
        data={"week_number": 44, "week_end_date": WEEK_END.isoformat(),
              "format_key": "bridgeable_csv"})
    assert r.status_code in (200, 201), r.text
    wid = r.json()["week"]["id"]
    assert client.post(f"{BASE}/weeks/{wid}/calculate").status_code == 200
    return wid


@pytest.fixture(scope="module")
def detail(client, week_id) -> dict:
    r = client.get(f"{BASE}/weeks/{week_id}/reports/weekly_dues_detail")
    assert r.status_code == 200, r.text
    return r.json()


def test_only_the_member_has_a_row_and_the_others_have_none(detail):
    """⚠️ **NO ROW AT ALL, NOT A $0.00 ROW** (James). A zero line on the sheet
    Susan retypes is a line she reads and skips every week, and a zero in a
    total the person had no business being counted in."""
    rows = {r["file_number"]: r for r in detail["rows"]}
    assert set(rows) == {"M1"}
    assert rows["M1"]["dues"] == ORDINARY_DUES == "12.40"
    assert detail["totals"]["dues"] == "12.40"
    assert detail["totals"]["row_count"] == 1


def test_the_total_is_over_the_members_only(detail):
    """Three people on the week, one owes dues. ⚠️ The pre-fix total would
    have been three times this — every line with a rate, union or not."""
    assert detail["totals"]["dues"] == "12.40"
    assert detail["totals"]["dues_hours"] == "40"


def test_the_deduction_list_carries_only_the_member(client, week_id):
    """The list Susan types into Payentry."""
    r = client.get(f"{BASE}/weeks/{week_id}/reports/employee_dues_deduction")
    assert r.status_code == 200
    assert {row["file_number"] for row in r.json()["rows"]} == {"M1"}


def test_the_focus_says_how_many_owe_nothing_and_why(client, week_id):
    """⚠️ **THE DENOMINATOR, AND ITS ABSENCE IS WHAT LET THE DEFECT LIVE.**

    A dues total that silently covered six extra people and one that silently
    covers six fewer are the same failure: a population nobody can see. The
    week now reports both numbers and the reason for each exclusion.
    """
    r = client.get(f"{BASE}/weeks/{week_id}/focus")
    assert r.status_code == 200, r.text
    dues = r.json()["dues"]
    assert dues["members_total"] == 1
    assert dues["on_the_week"] == 3
    reasons = {n["emp_id"]: n["reason"] for n in dues["no_dues"]}
    assert reasons == {"M2": "not_a_union_member", "M3": "still_on_probation"}
    assert all(n["why"] for n in dues["no_dues"])


def test_the_union_dues_pane_shows_the_member_only(client, week_id):
    r = client.get(f"{BASE}/weeks/{week_id}/panes/union-dues")
    assert r.status_code == 200
    body = r.json()
    assert body["members_total"] == 1
    assert body["total_dues"] == "12.40"


def test_the_register_comparison_does_not_report_them_as_gaps(client, week_id):
    """⚠️ Before the fix these two were "cannot be compared" rows — which is
    where the defect was found. With no dues row they are not in the
    comparison's population at all, and the card stops listing them."""
    r = client.get(f"{BASE}/weeks/{week_id}/register-match")
    assert r.status_code == 200
    body = r.json()
    assert [g["emp_id"] for g in body["incomparable"]] == []


# ── probation, then the fee, composed rather than coded twice ────────────────

def test_probation_ends_and_the_next_week_owes_dues_and_the_fee(client, seeded):
    """⚠️ **THE RULE FALLS OUT OF TWO PARTS RATHER THAN BEING WRITTEN AGAIN.**

    The fee is charged on the first week that produces dues
    (`_resolve_initiation_fees`: `initiation_fee_due` and no earlier result).
    Somebody on probation produces no result at all, so their first eligible
    week IS their first result — and they are charged then. "No dues until the
    week after probation ends, then the $10 initiation on the first check" is
    two existing rules meeting, not a third rule.

    `12.40 + 10.00 = 22.40`, from `dues = capped + c + fee`.
    """
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        emp = PayrollReportEmployee(
            id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
            payentry_file_number="P9", display_name="Member P9",
            dept="PRECAST", is_union_member=True, active=True,
            # Probation ends inside the week ending 2026-11-14 (Nov 8-14), so
            # that week owes nothing and the week AFTER owes dues and the fee.
            probation_end_date=date(2026, 11, 10),
            initiation_fee_due=True)
        db.add(emp)
        db.flush()
        db.add(PayrollRate(id=str(uuid.uuid4()), employee_id=emp.id,
                           reg_rate=D("20.00"), ot_rate=None,
                           effective_date=date(2026, 1, 1)))
        db.commit()

        # ⚠️ **ITS OWN WEEKS, NOT WEEK 44.** `import_week` is idempotent on
        # (tenant, week_end_date) and REPLACES the lines, so uploading another
        # week 44 here would delete the week every other test in this file
        # reads — a test that mutates state its neighbours start from
        # (CLAUDE.md §11), and it would have passed purely on declaration
        # order.
        probation_week = date(2026, 11, 14)
        one = [("P9", True, None, None)]
        r = client.post(
            f"{BASE}/weeks/upload",
            files={"file": ("wp1.csv", _csv(one), "text/csv")},
            data={"week_number": 46, "week_end_date": probation_week.isoformat(),
                  "format_key": "bridgeable_csv"})
        assert r.status_code in (200, 201), r.text
        w44 = r.json()["week"]["id"]
        assert client.post(f"{BASE}/weeks/{w44}/calculate").status_code == 200
        got = client.get(f"{BASE}/weeks/{w44}/reports/weekly_dues_detail").json()
        assert [row["file_number"] for row in got["rows"]] == []

        nxt = probation_week + timedelta(days=7)
        r = client.post(
            f"{BASE}/weeks/upload",
            files={"file": ("w45.csv", _csv(one), "text/csv")},
            data={"week_number": 47, "week_end_date": nxt.isoformat(),
                  "format_key": "bridgeable_csv"})
        assert r.status_code in (200, 201), r.text
        w45 = r.json()["week"]["id"]
        assert client.post(f"{BASE}/weeks/{w45}/calculate").status_code == 200
        after = client.get(f"{BASE}/weeks/{w45}/reports/weekly_dues_detail").json()
        rows = {row["file_number"]: row for row in after["rows"]}
        assert set(rows) == {"P9"}
        assert rows["P9"]["initiation_fee"] == "10.00"
        assert rows["P9"]["dues"] == WITH_FEE == "22.40"
    finally:
        db.execute(text(
            "DELETE FROM payroll_week_results WHERE week_id IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:t AND "
            "week_end_date IN ('2026-11-14','2026-11-21'))"), {"t": TESTCO_ID})
        db.execute(text(
            "DELETE FROM payroll_week_lines WHERE week_id IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:t AND "
            "week_end_date IN ('2026-11-14','2026-11-21'))"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t AND "
                        "week_end_date IN ('2026-11-14','2026-11-21')"),
                   {"t": TESTCO_ID})
        db.execute(text(
            "DELETE FROM payroll_rates WHERE employee_id IN (SELECT id FROM "
            "payroll_report_employees WHERE tenant_id=:t AND "
            "payentry_file_number='P9')"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t "
                        "AND payentry_file_number='P9'"), {"t": TESTCO_ID})
        db.commit()
        db.close()
