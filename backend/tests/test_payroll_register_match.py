"""The register match, through the endpoint — Payroll 5a close.

⚠️ **THIS FILE EXISTS BECAUSE `explain_dues_difference` HAD TEN CALLERS AND ALL
TEN WERE TESTS.** Enumerated 2026-12-15: the comparison, the cause attribution
and its "only when the recompute lands exactly" discipline were complete,
correct and reachable from nowhere a user could stand. CLAUDE.md §11 names the
shape — complete machinery behind an unprovisioned entrance — and its own test
is *"what produces this system's input in production, and has it ever run?"*
Every assertion here therefore goes **through the route**, never through
`register_match.build` directly: the route is the thing that did not exist.

⚠️ **THE EXPECTED DUES ARE HAND-DERIVED AND SHOWN.** The typed-rate figures
(18.68, 14.29, 16.05) are the literals from `test_payroll_dues_golden.GOLDEN`,
derived from the spec before the engine existed. The derived-rate figures
(18.84, 14.38, 14.54, 12.40, 9.92) are worked below by the same method, and the
fact that the method reproduces the golden table on the typed rates is the
control on it.

⚠️ **TWO MODES, AND THE WEEK DECIDES WHICH** (r248, James 2026-12-15). On a
WORKBOOK week Payentry deducted figures typed from Sue's workbook, so a
difference is expected, carries a declared cause and offers no answers. On a
BRIDGEABLE week Payentry deducted what Susan approved, so every difference is
real and the week gets ONE decision with a per-member override. Both are
exercised against the same fixture, because the fixture is the same week — only
the answer to "where did these deductions come from" moves.

    E02 at the DERIVED rate (24.54 * 1.5 = 36.81, which is what a NULL
        `ot_rate` means):
          dues_wage  = 40*24.54 + 12.8*36.81 = 981.60 + 471.168 = 1452.768
          dues_hours = 40 + 12.8                                =   52.8
          a = 1452.768 * 0.0145                                 = 21.065136 -> 21.07
          b = (1452.768/52.8) * 0.6461
            = 27.5145454545... * 0.6461                         = 17.777147... -> 17.78
          c = 52.8 * 0.02 = 1.056                               ->  1.06
          dues = min(21.07, 17.78) + 1.06                       = 18.84   (b binds)
        At the workbook's TYPED 35.835 the same arithmetic gives 18.68 — the
        golden row. So a member whose rate is stored NULL and whose check was
        cut from the workbook differs by exactly 0.16, and that difference is
        EXPLAINED.

    E07 at the DERIVED rate (22.34 * 1.5 = 33.51):
          dues_wage  = 32*22.34 + 6.68*33.51 = 714.88 + 223.8468 = 938.7268
          dues_hours = 32 + 6.68                                 =   38.68
          a = 938.7268 * 0.0145                                  = 13.611538... -> 13.61
          b = (938.7268/38.68) * 0.6461                          = 15.680232... -> 15.68
          c = 38.68 * 0.02 = 0.7736                              ->  0.77
          dues = min(13.61, 15.68) + 0.77                        = 14.38   (a binds)
        At the typed 32.535 it is 14.29. The register in this fixture deducts
        **9.99** from E07, which neither rate produces — so the difference is
        reported with NO CAUSE, which is the discipline this whole module turns
        on.

⚠️ **THE REGISTER ROWS ARE WRITTEN DIRECTLY, AND THAT IS A STATED LIMIT.** This
file is about the comparison, not the parse; `test_payroll_register_parser.py`
and `test_payroll_register_upload.py` own the import path, and the local walk
(`test_payroll_real_files_local.py`) drives a real register end to end. What
the direct write buys is exact control over the four states — matches, differs
with a cause, differs without one, and cannot be compared — which a fixture PDF
cannot give without becoming a second answer key.

Uses the canonical `testco` dev tenant. Payroll child rows are swept by the
module fixture.
"""
from __future__ import annotations

import io
import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.deps import get_current_user, get_db
from app.main import app
from app.models.company import Company
from app.models.payroll_report import (
    PayrollCheck,
    PayrollCheckLine,
    PayrollRate,
    PayrollReportEmployee,
    PayrollRuleSet,
)
from app.models.user import User
from app.services.payroll import service as payroll_service
from app.services.payroll.data_gate import PAYROLL_DATA_ENABLED
from app.services.payroll.register_match import (
    ANSWERS,
    FINDING_KIND,
    FROM_THE_WORKBOOK,
    GAP_REASONS,
    GROUP_FINDING_KIND,
    _spread,
)
from app.services.payroll.week_focus import DECISION_OUTCOMES, finding_key
from tests._payroll_switch import read_switch, write_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

PAYROLL_CHILD_TABLES = (
    "payroll_week_results",
    "payroll_week_lines",
    "payroll_week_decisions",
    "payroll_weeks",
    "payroll_check_lines",
    "payroll_checks",
    "payroll_rates",
    "payroll_rule_sets",
    "payroll_report_employees",
)

_canonical_tenant = make_canonical_tenant_fixture(child_tables=PAYROLL_CHILD_TABLES)

BASE = "/api/v1/payroll-reports"
ACTOR_ID = "payroll-register-match-actor"

WEEK_END = date(2026, 10, 31)
WEEK_NUMBER = 44
CHECK_DATE = date(2026, 11, 5)

#: file number, reg hours, ot hours, reg rate, stored ot_rate, union member?
PEOPLE = [
    # Three that differ, all by cents — the shape week 44 actually has.
    ("E02", "40", "12.8", "24.54", None,     True),
    ("E07", "32", "6.68", "22.34", None,     True),
    ("E20", "40", "5",    "20.00", None,     True),
    # Agrees: the stored rate is the one the check was cut from.
    ("E04", "40", "2",    "24.39", "36.585", True),
    # Zero hours, so zero dues and no Union line — absent and zero agree.
    ("E09", "0",  "0",    "22.34", None,     True),
    # ⚠️ **NOT A UNION MEMBER, AND SINCE 2026-12-15 THEY GET NO DUES ROW AT
    # ALL.** This row is kept because its ABSENCE is now the assertion: before
    # the dues-eligibility fix they appeared in the comparison as a member the
    # register had failed to deduct from, which is how the overcharge was
    # found. `test_a_non_member_is_not_in_the_comparison_at_all` holds it.
    ("E30", "40", "0",    "20.00", None,     False),
    # A union member we calculated dues for with no deduction taken — which IS
    # the thing the sentence above was wrongly claiming about E30's kind.
    ("E31", "32", "0",    "20.00", None,     True),
]

#: What the register deducted, per person. E09, E30 and E31 get no Union line.
DEDUCTED = {"E02": "18.68", "E04": "16.05", "E07": "14.29", "E20": "14.00"}

#: What the register PRINTS as the overtime rate. ⚠️ No longer load-bearing:
#: the stale-OT attribution was removed on 2026-12-15 because the real register
#: prints 1.5x on every check. Kept on the fixture because a check that prints
#: a rate is what a check looks like.
PRINTED_OT = {"E02": "35.835", "E04": "36.585", "E07": "32.535",
              "E20": "30.00", "E30": "30.00", "E31": "30.00"}

#: Somebody the register deducted dues from and we have no week line for.
STRANGER = "E99"
STRANGER_DUES = "12.34"

OURS = {"E02": "18.84", "E04": "16.05", "E07": "14.38", "E09": "0.00",
        # 40*20.00 + 5*30.00 = 950.00 over 45 hours.
        #   a = 950.00 * 0.0145            = 13.775      -> 13.78
        #   b = (950.00/45) * 0.6461
        #     = 21.1111... * 0.6461        = 13.63990... -> 13.64
        #   c = 45 * 0.02                  = 0.90
        #   dues = min(13.78, 13.64) + 0.90               = 14.54   (b binds)
        "E20": "14.54",
        # 40*20.00 = 800.00 over 40 hours.
        #   a = 800.00 * 0.0145            = 11.60
        #   b = 20.00 * 0.6461             = 12.922      -> 12.92
        #   c = 0.80;  dues = 11.60 + 0.80                = 12.40   (a binds)
        "E30": "12.40",
        # 32*20.00 = 640.00 over 32 hours.
        #   a = 640.00 * 0.0145            = 9.28
        #   b = 20.00 * 0.6461             = 12.922      -> 12.92
        #   c = 0.64;  dues = 9.28 + 0.64                 = 9.92    (a binds)
        "E31": "9.92"}


def _csv() -> bytes:
    buf = io.StringIO()
    buf.write("file_number,display_name,dept,reg_hrs,personal_hrs,ot_hrs\n")
    for emp, reg, ot, *_ in PEOPLE:
        buf.write(f"{emp},Member {emp},PRECAST,{reg},0,{ot}\n")
    return buf.getvalue().encode("utf-8")


def _reset(db, tenant_id: str) -> None:
    """This tenant's payroll rows, and only this tenant's.

    Child rows are reached through their parents: `payroll_week_lines` and
    `payroll_week_results` carry no tenant_id of their own.
    """
    db.execute(text(
        "DELETE FROM payroll_week_results WHERE week_id IN "
        "(SELECT id FROM payroll_weeks WHERE tenant_id = :t)"
    ), {"t": tenant_id})
    db.execute(text(
        "DELETE FROM payroll_week_lines WHERE week_id IN "
        "(SELECT id FROM payroll_weeks WHERE tenant_id = :t)"
    ), {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_week_decisions WHERE tenant_id = :t"),
               {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id = :t"), {"t": tenant_id})
    db.execute(text(
        "DELETE FROM payroll_check_lines WHERE check_id IN "
        "(SELECT id FROM payroll_checks WHERE tenant_id = :t)"
    ), {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_checks WHERE tenant_id = :t"), {"t": tenant_id})
    db.execute(text(
        "DELETE FROM payroll_rates WHERE employee_id IN "
        "(SELECT id FROM payroll_report_employees WHERE tenant_id = :t)"
    ), {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_rule_sets WHERE tenant_id = :t"), {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id = :t"),
               {"t": tenant_id})


def _add_check(db, *, emp_id: str, reg_hours: str, ot_hours: str,
               reg_rate: str, ot_rate: str | None, union: str | None,
               number: str) -> None:
    """One check as the register printed it: Reg, OT, and a Union deduction.

    ⚠️ The OT line carries the rate because that is what the real register
    does — all 774 `earning`/`OT` lines in the year's register carry one,
    measured on production 2026-12-14. That rate is the input the cause
    attribution needs, and a fixture without it would make the explainer
    untestable through the route.
    """
    check = PayrollCheck(
        id=str(uuid.uuid4()), tenant_id=TESTCO_ID, emp_id=emp_id,
        person=f"Member {emp_id}", check_number=number,
        check_date=CHECK_DATE,
    )
    db.add(check)
    db.flush()
    lines = [("earning", "Reg", D(reg_hours), D(reg_rate),
              D(reg_hours) * D(reg_rate))]
    if ot_rate is not None and D(ot_hours) > 0:
        lines.append(("earning", "OT", D(ot_hours), D(ot_rate),
                      D(ot_hours) * D(ot_rate)))
    if union is not None:
        lines.append(("deduction", "Union", None, None, D(union)))
    for kind, code, hours, rate, amount in lines:
        db.add(PayrollCheckLine(
            id=str(uuid.uuid4()), tenant_id=TESTCO_ID, check_id=check.id,
            kind=kind, code=code, description=code, hours=hours, rate=rate,
            amount=amount,
        ))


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
                id=ACTOR_ID, email="register-match@testco.example.com",
                hashed_password="not-a-real-credential-never-used-for-login",
                first_name="Register", last_name="Match",
                role_id=role[0], company_id=TESTCO_ID,
            ))
            db.flush()

        company = db.query(Company).filter(Company.id == TESTCO_ID).first()
        switch_as_found = read_switch(TESTCO_ID)
        company.set_setting(PAYROLL_DATA_ENABLED, True)
        db.commit()

        db.add(PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                              effective_date=date(2026, 1, 1)))
        for emp, _reg, _ot, reg_rate, ot_rate, member in PEOPLE:
            e = PayrollReportEmployee(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                payentry_file_number=emp, display_name=f"Member {emp}",
                dept="PRECAST", is_union_member=member, active=True,
                initiation_fee_due=False,
            )
            db.add(e)
            db.flush()
            db.add(PayrollRate(
                id=str(uuid.uuid4()), employee_id=e.id, reg_rate=D(reg_rate),
                ot_rate=D(ot_rate) if ot_rate is not None else None,
                effective_date=date(2026, 1, 1),
            ))
        db.commit()
        yield {"role_id": role[0]}

        _reset(db, TESTCO_ID)
        # ⚠️ The audit rows go first. `audit_logs.user_id` is FK-constrained to
        # `users.id` and the decision this suite records writes one — so the
        # user delete raised a ForeignKeyViolation and left the row behind for
        # the litter tripwire to find.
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
        email = "register-match@testco.example.com"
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
    """Hours uploaded and calculated, so `ours` is a STORED figure."""
    r = client.post(
        f"{BASE}/weeks/upload",
        files={"file": ("week44.csv", _csv(), "text/csv")},
        data={"week_number": WEEK_NUMBER, "week_end_date": WEEK_END.isoformat(),
              "format_key": "bridgeable_csv"},
    )
    assert r.status_code in (200, 201), r.text
    wid = r.json()["week"]["id"]
    assert client.post(f"{BASE}/weeks/{wid}/calculate").status_code == 200
    return wid


# ── before the register arrives ──────────────────────────────────────────────

def test_a_week_with_no_register_says_so_rather_than_matching_nothing(
    client, week_id
):
    """⚠️ **AN EMPTY COMPARISON MUST NOT READ AS AGREEMENT.**

    This is the state every week is in until the register is loaded, and it is
    the one a zero-length list would misreport. `imported` is False and the
    sentence says what is missing.
    """
    r = client.get(f"{BASE}/weeks/{week_id}/register-match")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["imported"] is False
    assert body["compared"] == 0
    assert body["differing"] == []
    assert body["incomparable"] == []
    assert "has been imported" in body["sentence"]
    assert CHECK_DATE.isoformat() in body["sentence"]


# ── the register ─────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def with_register(seeded, week_id):
    """The four checks, written after the no-register assertion has run."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        for i, (emp, reg, ot, reg_rate, _stored, _m) in enumerate(PEOPLE, start=1):
            _add_check(db, emp_id=emp, reg_hours=reg, ot_hours=ot,
                       reg_rate=reg_rate, ot_rate=PRINTED_OT.get(emp),
                       union=DEDUCTED.get(emp), number=f"100{i}")
        # ⚠️ **TWO UNION LINES ON ONE CHECK**, which a correcting run really
        # does produce. Split 6.17 + 6.17 so the fixture only agrees with
        # STRANGER_DUES if the reader SUMS them; taking whichever row came
        # back would report half.
        _add_check(db, emp_id=STRANGER, reg_hours="40", ot_hours="0",
                   reg_rate="20.00", ot_rate=None, union="6.17",
                   number="1099")
        stranger = db.execute(text(
            "SELECT id FROM payroll_checks WHERE tenant_id = :t AND emp_id = :e"
        ), {"t": TESTCO_ID, "e": STRANGER}).first()
        db.add(PayrollCheckLine(
            id=str(uuid.uuid4()), tenant_id=TESTCO_ID, check_id=stranger[0],
            kind="deduction", code="Union", description="Union",
            hours=None, rate=None, amount=D("6.17"),
        ))
        db.commit()
        yield
    finally:
        db.close()


@pytest.fixture(scope="module")
def match(client, week_id, with_register) -> dict:
    r = client.get(f"{BASE}/weeks/{week_id}/register-match")
    assert r.status_code == 200, r.text
    return r.json()


def test_the_counts_name_the_population_they_came_from(match):
    """`matched` + `differing` == `compared`, and the sentence says both.

    ⚠️ A count with no denominator reads the same whether it covered everybody
    or a third of them (CLAUDE.md §11, "a gate reports its denominator").
    Five people are comparable here — E02, E07 and E20 differ, E04 agrees, and
    E09 is counted as agreeing because nothing was owed and nothing was taken.
    """
    assert match["imported"] is True
    assert match["matched"] == 2          # E04 and E09
    assert len(match["differing"]) == 3   # E02, E07 and E20
    assert match["compared"] == match["matched"] + len(match["differing"])


def test_matching_members_are_counted_and_not_listed(match):
    """James's wording, and the reason for it.

    Eleven agreeing rows above two disagreeing ones buries the two. There is no
    array of matching members to render — the count is the whole report of them.
    """
    assert "matching" not in match
    listed = {d["emp_id"] for d in match["differing"]}
    assert "E04" not in listed
    assert "E09" not in listed
    assert match["matched"] == 2


# ── a workbook week: information, not decisions ──────────────────────────────

def test_an_unanswered_week_reads_as_the_workbook_and_says_which(match):
    """⚠️ **NULL IS NOT "WORKBOOK", AND BOTH FACTS ARE SERVED.**

    Every week approved before r248 has `dues_source` NULL — nobody was asked.
    It READS as the workbook, because that is what was happening, and
    `dues_source_answered` is what lets the screen tell an answer from a
    default instead of re-asking a question Susan already settled.
    """
    assert match["dues_source"] == "workbook"
    assert match["dues_source_answered"] is False
    assert match["mode"] == "information"


def test_a_workbook_week_offers_no_answers_at_all(match):
    """⚠️ **THE WHOLE POINT OF THE RULING.** Payentry deducted figures typed
    from Sue's workbook, so a difference is expected. Three buttons per member
    would be asking Susan to rule on arithmetic nobody disputes — James: eight
    decisions a week about pennies is the wrong shape."""
    assert match["answers"] == []
    assert match["group"] is None


def test_a_workbook_week_names_the_cause_and_the_size(match):
    """The sentence James asked for, with the figures it is about.

    ⚠️ The cause is DECLARED, not inferred: it comes from the week's own
    `dues_source`, which Susan answers. Nothing recomputes anything to reach
    it, which is what makes it safe to state flatly.
    """
    assert match["sentence"].startswith(
        "Payentry deducted the workbook's figures.")
    assert "3 members differ by 9\u201354\u00a2 ($0.79 total)" in match["sentence"]
    for row in match["differing"]:
        assert row["cause"] == FROM_THE_WORKBOOK


def test_the_differences_are_still_listed_underneath(match):
    """Information, not silence. Each row carries both figures.

    ⚠️ E02's 0.16 is the one worked in `test_payroll_dues_golden`: ours 18.84
    at the derived 36.81, the workbook's 18.68 at its typed 35.835.
    """
    rows = {d["emp_id"]: d for d in match["differing"]}
    assert rows["E02"]["ours"] == OURS["E02"] == "18.84"
    assert rows["E02"]["payentry"] == "18.68"
    assert rows["E02"]["difference"] == "0.16"
    assert rows["E07"]["difference"] == "0.09"
    assert rows["E20"]["difference"] == "0.54"


def test_the_workbook_findings_state_the_cause_without_hedging(match):
    """⚠️ "Most likely Payentry deducted the figures typed from the workbook"
    would hedge a fact into a guess. The cause renders verbatim."""
    lines = {f["emp_ids"][0]: f for f in match["findings"]}
    assert set(lines) == {"E02", "E07", "E20"}
    assert lines["E02"]["line"].endswith(FROM_THE_WORKBOOK + ".")
    assert "Most likely" not in lines["E02"]["line"]
    assert all(f["cause"] == FROM_THE_WORKBOOK for f in match["findings"])


# ── the gaps, and why each one is one ────────────────────────────────────────

def test_each_member_who_cannot_be_compared_says_which_reason(match):
    """⚠️ **DIFFERENT FACTS, AND THE FIRST VERSION HAD ONE SENTENCE FOR ALL OF
    THEM.** Six of week 44's seven real gaps were people not in the union at
    all; reporting that as "we calculate dues and the register shows no Union
    deduction" was true and hid the finding underneath it — that Bridgeable
    was calculating dues for people who owe none. That is now fixed upstream,
    so only two kinds remain live here."""
    gaps = {g["emp_id"]: g for g in match["incomparable"]}
    assert set(gaps) == {"E31", STRANGER}

    assert gaps["E31"]["reason"] == "member_without_deduction"
    assert gaps["E31"]["ours"] == OURS["E31"] == "9.92"

    assert gaps[STRANGER]["reason"] == "deducted_without_a_week_line"
    assert gaps[STRANGER]["payentry"] == STRANGER_DUES
    assert gaps[STRANGER]["ours"] is None


def test_a_non_member_is_not_in_the_comparison_at_all(match):
    """⚠️ **THE OVERCHARGE, ASSERTED AS AN ABSENCE.**

    E30 has 40 hours, a rate and no union membership. Before 2026-12-15 they
    had a $12.40 dues row and appeared here as a member the register had
    failed to deduct from — six people of exactly this shape, $85.70, about a
    third of week 44's real dues figure. They now have no dues row, so they
    are not in this comparison's population: not matched, not differing, not a
    gap.
    """
    assert "E30" not in {d["emp_id"] for d in match["differing"]}
    assert "E30" not in {g["emp_id"] for g in match["incomparable"]}


def test_a_week_calculated_before_the_fix_still_names_its_non_members(
    client, week_id, with_register
):
    """⚠️ **THE BRANCH IS NOT DEAD, AND THIS IS WHAT KEEPS IT.**

    An APPROVED week is locked against recalculation, so a week approved
    before 2026-12-15 keeps stored results that include non-members. The
    comparison must still say what they are rather than reporting them as
    members the register short-changed — and must say that the figures predate
    the fix, which is the actionable part.
    """
    from app.database import SessionLocal
    from app.models.payroll_report import PayrollWeekResult

    db = SessionLocal()
    try:
        emp_id = db.execute(text(
            "SELECT id FROM payroll_report_employees WHERE tenant_id=:t "
            "AND payentry_file_number='E30'"), {"t": TESTCO_ID}).scalar()
        rule_set_id = db.execute(text(
            "SELECT id FROM payroll_rule_sets WHERE tenant_id=:t LIMIT 1"),
            {"t": TESTCO_ID}).scalar()
        stale = PayrollWeekResult(
            week_id=week_id, employee_id=emp_id,
            report_key="weekly_dues_detail",
            values_json={"dues_wage": "800.00", "dues_hours": "40",
                         "component_a": "11.60", "component_b": "12.92",
                         "component_c": "0.80", "capped": "11.60",
                         "initiation_fee": "0.00", "dues": "12.40",
                         "binds": "a", "ot_rate_used": "30.0000",
                         "ot_rate_derived": True},
            rule_set_id=rule_set_id, rate_ids=[])
        db.add(stale)
        db.commit()

        body = client.get(f"{BASE}/weeks/{week_id}/register-match").json()
        gaps = {g["emp_id"]: g for g in body["incomparable"]}
        assert gaps["E30"]["reason"] == "not_a_union_member"
        assert "calculated before dues were limited to members" in gaps["E30"]["why"]
        assert gaps["E30"]["ours"] == "12.40"
    finally:
        db.execute(text("DELETE FROM payroll_week_results WHERE week_id=:w "
                        "AND employee_id=:e"), {"w": week_id, "e": emp_id})
        db.commit()
        db.close()


def test_the_sentence_says_which_reason_and_how_many(match):
    """⚠️ "7 cannot be compared" is a count with no finding in it. James asked
    for the breakdown, and on week 44 the breakdown IS the finding."""
    assert ("2 cannot be compared: 1 is a union member with no deduction "
            "taken, 1 paid dues and is not in the hours file.") in match["sentence"]


def test_every_gap_reason_is_worded_in_exactly_one_place():
    """⚠️ A ratchet on the wording: the service serves `why` from `GAP_REASONS`
    rather than composing a sentence per branch, so a reason cannot be worded
    twice and drift."""
    assert set(GAP_REASONS) == {"not_a_union_member", "member_without_deduction",
                                "deducted_without_a_week_line"}


def test_two_union_lines_on_one_check_are_summed(match):
    """⚠️ A correcting run puts two Union lines on one check. Reading the first
    would quietly halve the comparison — and 6.17 against 12.34 is exactly the
    shape of a difference somebody would spend an afternoon on."""
    gaps = {g["emp_id"]: g for g in match["incomparable"]}
    assert gaps[STRANGER]["payentry"] == STRANGER_DUES == "12.34"


# ── the size of a difference, in the unit it deserves ────────────────────────

def test_cents_are_reported_as_cents_and_dollars_as_dollars():
    """⚠️ **A PURE FORMATTER, TESTED DIRECTLY, AND THE DOLLAR BRANCH HAS NO
    FIXTURE.** "$0.01-$0.16" reads as money worth looking at; "1-16¢" reads as
    rounding, which is what week 44's eight differences are. The unit flips at
    a dollar so a real difference is never dressed down — and that branch is
    unreachable from this suite's data, so it is exercised here rather than
    left to a reader to assume."""
    assert _spread([{"difference": "0.16"}]) == "16\u00a2"
    assert _spread([{"difference": "0.01"}, {"difference": "0.16"}]) == "1\u201316\u00a2"
    assert _spread([{"difference": "2.18"}]) == "$2.18"
    assert _spread([{"difference": "0.09"}, {"difference": "2.18"}]) == "$0.09\u2013$2.18"
    # ⚠️ Negative differences — ours LOWER than Payentry's — are the same size.
    assert _spread([{"difference": "-0.16"}]) == "16\u00a2"


# ── a Bridgeable week: one decision for the week ─────────────────────────────

@pytest.fixture(scope="module")
def bridgeable(client, week_id, with_register) -> dict:
    """The same week, answered the other way.

    ⚠️ Written straight to the row rather than through `approve`, because this
    suite's week is deliberately left unapproved so the earlier assertions can
    re-read it. What `approve` does with the answer is held by
    `test_the_answer_is_recorded_when_the_week_is_approved`.
    """
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        db.execute(text("UPDATE payroll_weeks SET dues_source='bridgeable_list' "
                        "WHERE id=:w"), {"w": week_id})
        db.commit()
        r = client.get(f"{BASE}/weeks/{week_id}/register-match")
        assert r.status_code == 200, r.text
        yield r.json()
        db.execute(text("UPDATE payroll_weeks SET dues_source=NULL WHERE id=:w"),
                   {"w": week_id})
        db.commit()
    finally:
        db.close()


def test_a_bridgeable_week_makes_every_difference_a_real_one(bridgeable):
    """⚠️ **THE SWITCH-OVER.** Payentry deducted what Susan approved, so the
    register should match to the cent and a difference is a real disagreement.
    No cause is offered, because none is known — and the line says why that
    matters rather than reciting which hypotheses were ruled out."""
    assert bridgeable["mode"] == "decisions"
    assert bridgeable["dues_source"] == "bridgeable_list"
    assert all(d["cause"] is None for d in bridgeable["differing"])
    line = bridgeable["findings"][0]["line"]
    assert line.endswith(
        "Payentry deducted what you approved, so this is a real difference.")


def test_a_bridgeable_week_is_one_decision_for_the_week(bridgeable):
    """James: eight decisions a week about pennies is the wrong shape.

    ⚠️ The group has its OWN finding kind. A decision recorded against the week
    and a decision recorded against a member are different answers, and keying
    them alike would let one silently supersede the other.
    """
    group = bridgeable["group"]
    assert group is not None
    assert group["label"] == "3 deductions don't match what you approved"
    assert group["finding_key"] == finding_key(GROUP_FINDING_KIND)
    assert group["finding_key"] != finding_key(FINDING_KIND, emp_id="E02")
    assert [a["id"] for a in bridgeable["answers"]] == [
        "catch_up", "payentry_is_right", "ask_hr_one"]


def test_every_difference_still_carries_its_own_override_key(bridgeable):
    """"plus per-member override if she wants" — James."""
    keys = {d["emp_id"]: d["finding_key"] for d in bridgeable["differing"]}
    assert keys["E02"] == finding_key(FINDING_KIND, emp_id="E02")
    assert len(set(keys.values())) == len(keys)


def test_the_bridgeable_sentence_counts_the_ones_that_do_match(bridgeable):
    assert bridgeable["sentence"].startswith(
        "3 deductions don't match what you approved. 2 of 5 do.")


# ── the answers ──────────────────────────────────────────────────────────────

def test_the_three_answers_are_the_5a_briefs(bridgeable):
    assert [a["label"] for a in bridgeable["answers"]] == [
        "Catch up next week", "Payentry is right", "Ask HR One",
    ]


def test_every_answer_id_is_a_declared_outcome():
    """⚠️ **A DRIFT GUARD ON TWO PLACES THAT KNOW THE SAME NAMES.**

    `POST /weeks/{id}/decisions` validates the outcome against
    `DECISION_OUTCOMES`. An answer served here whose id is not in that set is a
    button that 422s when pressed — which looks exactly like a working button
    until somebody presses it.
    """
    ids = {a["id"] for a in ANSWERS}
    missing = sorted(ids - set(DECISION_OUTCOMES))
    assert not missing, (
        f"these answers are served but are not declared outcomes: {missing}. "
        "Add them to week_focus.DECISION_OUTCOMES or the answer cannot be "
        "recorded."
    )


def test_the_group_answer_is_recorded_against_the_week(client, week_id,
                                                       bridgeable):
    """The end transition. A bounded decision with no way to end it is not one.

    The key is the one the endpoint served, so the answer lands on the group
    the card is about rather than on a key the page assembled.
    """
    key = bridgeable["group"]["finding_key"]
    r = client.post(
        f"{BASE}/weeks/{week_id}/decisions",
        data={"finding_key": key, "outcome": "catch_up",
              "note": "Catch up next week"},
    )
    assert r.status_code == 201, r.text

    focus = client.get(f"{BASE}/weeks/{week_id}/focus")
    assert focus.status_code == 200
    stored = {d["finding_key"]: d for d in focus.json()["decisions"]}
    assert stored[key]["outcome"] == "catch_up"
    assert focus.json()["decision_outcomes"]["catch_up"]


def test_an_undeclared_answer_is_refused(client, week_id):
    """⚠️ The positive control on the guard above: the edge really does
    validate, so the drift test is checking something that can fail."""
    r = client.post(
        f"{BASE}/weeks/{week_id}/decisions",
        data={"finding_key": finding_key(FINDING_KIND, emp_id="E07"),
              "outcome": "catch_up_next_week", "note": "wrong id"},
    )
    assert r.status_code == 422, r.text


# ── the answer reaches the week through approval ─────────────────────────────

def test_the_answer_is_recorded_when_the_week_is_approved(client, seeded):
    """⚠️ **A SEPARATE WEEK, BECAUSE APPROVAL IS A ONE-WAY LOCK** and the
    suite's own week has to stay re-readable."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        r = client.post(
            f"{BASE}/weeks/upload",
            files={"file": ("w45.csv", _csv(), "text/csv")},
            data={"week_number": 45, "week_end_date": "2026-11-07",
                  "format_key": "bridgeable_csv"},
        )
        assert r.status_code in (200, 201), r.text
        wid = r.json()["week"]["id"]
        assert client.post(f"{BASE}/weeks/{wid}/calculate").status_code == 200

        before = client.get(f"{BASE}/weeks/{wid}/register-match").json()
        assert before["dues_source_answered"] is False
        assert before["dues_source"] == "workbook"

        ok = client.post(f"{BASE}/weeks/{wid}/approve",
                         data={"dues_source": "bridgeable_list"})
        assert ok.status_code == 200, ok.text
        assert ok.json()["week"]["dues_source"] == "bridgeable_list"
        assert ok.json()["week"]["dues_source_answered"] is True

        after = client.get(f"{BASE}/weeks/{wid}/register-match").json()
        assert after["mode"] == "decisions"
    finally:
        db.execute(text("DELETE FROM payroll_week_results WHERE week_id IN "
                        "(SELECT id FROM payroll_weeks WHERE tenant_id=:t "
                        "AND week_end_date='2026-11-07')"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_week_lines WHERE week_id IN "
                        "(SELECT id FROM payroll_weeks WHERE tenant_id=:t "
                        "AND week_end_date='2026-11-07')"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t "
                        "AND week_end_date='2026-11-07'"), {"t": TESTCO_ID})
        db.commit()
        db.close()


def test_approving_without_an_answer_leaves_the_column_null(client, seeded):
    """⚠️ **NULL IS A FACT AND `approve_week` MUST NOT INVENT ONE.**

    Found by break test, 2026-12-15: defaulting `dues_source="workbook"` in
    `approve_week` broke NOTHING in this suite, because every other test here
    passes an answer. That default would write "Susan said the workbook" onto
    every week approved by a caller that never showed her the question — a
    seed, a script, an API client predating it — which is exactly the §5
    defect of a plausible value asserting something nobody measured.

    The screen's default is a different thing and lives in the screen.
    """
    from app.database import SessionLocal

    r = client.post(
        f"{BASE}/weeks/upload",
        files={"file": ("w47.csv", _csv(), "text/csv")},
        data={"week_number": 47, "week_end_date": "2026-11-21",
              "format_key": "bridgeable_csv"},
    )
    wid = r.json()["week"]["id"]
    assert client.post(f"{BASE}/weeks/{wid}/calculate").status_code == 200

    ok = client.post(f"{BASE}/weeks/{wid}/approve")   # no dues_source at all
    assert ok.status_code == 200, ok.text
    assert ok.json()["week"]["dues_source"] is None
    assert ok.json()["week"]["dues_source_answered"] is False

    db = SessionLocal()
    try:
        # ⚠️ Read from the COLUMN, not the payload: the payload is what the
        # route chose to say, and the claim here is about what was stored.
        stored = db.execute(text(
            "SELECT dues_source, dues_source_set_at FROM payroll_weeks "
            "WHERE id=:w"), {"w": wid}).first()
        assert stored[0] is None
        assert stored[1] is None

        # And it still READS as the workbook, which is the whole arrangement.
        assert client.get(
            f"{BASE}/weeks/{wid}/register-match").json()["dues_source"] == "workbook"

        db.execute(text("DELETE FROM payroll_week_results WHERE week_id=:w"), {"w": wid})
        db.execute(text("DELETE FROM payroll_week_lines WHERE week_id=:w"), {"w": wid})
        db.execute(text("DELETE FROM payroll_weeks WHERE id=:w"), {"w": wid})
        db.commit()
    finally:
        db.close()


def test_the_service_itself_defaults_to_no_answer(client, seeded):
    """⚠️ **THE ROUTE IS NOT THE ONLY CALLER, AND A BREAK TEST SAID SO.**

    Defaulting `approve_week(dues_source=...)` to `"workbook"` left this whole
    suite green, because the route always passes the parameter explicitly — so
    the service's own default is unreachable from here. It is NOT unreachable
    from a seed or a script, which call the service directly and would then
    stamp an answer Susan was never shown.

    Asserted against the signature rather than through a call, because the
    claim is about the default itself.
    """
    import inspect

    sig = inspect.signature(payroll_service.approve_week)
    assert sig.parameters["dues_source"].default is None, (
        "approve_week must default to None. A default of 'workbook' writes "
        "'Susan said the workbook' onto every week approved by a caller that "
        "never asked her."
    )


def test_an_unrecognised_dues_source_is_refused(client, seeded):
    """⚠️ It decides whether a difference is information or a decision, so an
    unrecognised value must not fall through to the default side in silence.

    The week is left UNAPPROVED by the refusal, which is the control: a 422
    that had already locked the week would be worse than the typo.
    """
    r = client.post(
        f"{BASE}/weeks/upload",
        files={"file": ("w46.csv", _csv(), "text/csv")},
        data={"week_number": 46, "week_end_date": "2026-11-14",
              "format_key": "bridgeable_csv"},
    )
    wid = r.json()["week"]["id"]
    assert client.post(f"{BASE}/weeks/{wid}/calculate").status_code == 200

    bad = client.post(f"{BASE}/weeks/{wid}/approve",
                      data={"dues_source": "the_workbook"})
    assert bad.status_code == 422, bad.text
    assert "the_workbook" in bad.text

    still = client.get(f"{BASE}/weeks/{wid}/register-match").json()
    assert still["dues_source_answered"] is False

    from app.database import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text("DELETE FROM payroll_week_results WHERE week_id=:w"), {"w": wid})
        db.execute(text("DELETE FROM payroll_week_lines WHERE week_id=:w"), {"w": wid})
        db.execute(text("DELETE FROM payroll_weeks WHERE id=:w"), {"w": wid})
        db.commit()
    finally:
        db.close()
