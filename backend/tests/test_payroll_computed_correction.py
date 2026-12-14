"""The computed correction: the clock-out to change, and what to expect after.

James, 2026-12-14, overruling the first build's output shape: *"when you let
people go early, Susan changes their clock-out times in Payentry to the shift
end, and Payentry works out regular and overtime itself. So the useful result is
the punch change, not an hours figure on a pay type Bridgeable picks."*

Seven claims:

  (a) the set of answers that imply the arithmetic is DERIVED from the options'
      own `effect`, and holds in both directions;
  (b) `finding_key` round-trips through the parser that reads it back, and a
      key the parser cannot read proposes nothing rather than raising;
  (c) the instruction is right — hand-proven from the punch times below, for a
      cluster of two and for a missed punch, which ADDS a clock-out rather than
      moving one;
  (d) the expectation is right, labelled expected, and taken under the one
      overtime rule a department with a shift end can be subject to;
  (e) one press puts a change on the list PER PERSON with one `corrected`
      decision, and a second press is refused because it is already there;
  (f) the later check compares against the NEWEST import only, raises a finding
      on `differs` and on nothing else, and tells `outstanding` from
      `cannot_tell`;
  (g) every refusal says which refusal it was — and a day carrying two pay types
      is NO LONGER one of them.

⚠️ **THE FIGURES ARE HAND-PROVEN, NOT COMPUTED BY THE CODE UNDER TEST.** Every
expected figure below is a literal with its arithmetic written beside it, from
the punch times this file seeds. The shift is 06:30-15:30 for departments 101
and 103 (`punch_findings.DEFAULT_SHIFT_RULES`, status `default_unconfirmed`) and
those departments go to overtime after 8 hours in a day (`overtime_rules`,
status `from_registers`).

    Staring  Tue  in 06:30  out 13:42   worked 7h12m = 7.20 h
                                        13:42 -> 15:30 = 1h48m = 1.80 h
                                        target 7.20 + 1.80 = 9.00 h
                                        expect min(9.00, 8) = 8.00 REG + 1.00 OT
    Leopardi Tue  in 06:30  out 13:50   worked 7h20m = 7.3333 -> 7.33 h
                                        13:50 -> 15:30 = 1h40m = 1.6667 -> 1.67 h
                                        target 7.33 + 1.67 = 9.00 h
                                        expect 8.00 REG + 1.00 OT
    Hunt     Wed  in 06:30  out 11:00   worked 4h30m = 4.50 h
                  in 11:30  (unpaired)  11:30 -> 15:30 = 4h00m = 4.00 h
                                        target 4.50 + 4.00 = 8.50 h
                                        expect 8.00 REG + 0.50 OT

⚠️ **EVERY DATE IS A LITERAL.** Nothing here reads `date.today()`: 2026-12-05 is
a Saturday, so 12-01 is the Tuesday, 12-02 the Wednesday, 12-03 the Thursday and
12-04 the Friday. A detector that runs Monday-to-Friday only would otherwise
pass or fail on which day somebody ran the suite.

⚠️ **THE TENANT IS THIS FILE'S OWN.** Hours are money's input and
`_payroll_tenant` exists for exactly that reason — see its module docstring.
Nothing here reads `testco`.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.models.payroll_punch_change import OT_RULE_DAILY, PayrollPunchChange
from app.models.payroll_report import (
    PayrollHoursImport, PayrollHoursLine, PayrollPunch, PayrollWeek,
)
from app.services.payroll import (
    computed_correction, hours_questions, punch_findings, punch_import,
    week_focus,
)
from tests._payroll_switch import payroll_switch
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants
from tests._two_step import tenant_token

BASE = "/api/v1/payroll-reports"

WEEK_END = date(2026, 12, 5)        # a Saturday
CHECK_DATE = date(2026, 12, 10)
TUE = date(2026, 12, 1)
WED = date(2026, 12, 2)
THU = date(2026, 12, 3)
FRI = date(2026, 12, 4)

PRODUCTION = "[103] Production"     # has a shift rule
OFFICE = "[107] Office"             # deliberately has none

MEMBERS = {
    "7001": "Staring",
    "7002": "Leopardi",
    "7003": "Hunt",
    "7004": "Bell",
    "7005": "Twin",
    "7006": "Twin",                 # ⚠️ the same punch-file name, on purpose
}

#: Every punch this file seeds: (emp_id, name, dept, day, "HH:MM").
PUNCHES = (
    # Tuesday — a cluster of two, both more than an hour early, 8 min apart.
    ("7001", "Staring", PRODUCTION, TUE, "06:30"),
    ("7001", "Staring", PRODUCTION, TUE, "13:42"),
    ("7002", "Leopardi", PRODUCTION, TUE, "06:30"),
    ("7002", "Leopardi", PRODUCTION, TUE, "13:50"),
    # Wednesday — one missed punch, in a department that HAS a shift rule.
    ("7003", "Hunt", PRODUCTION, WED, "06:30"),
    ("7003", "Hunt", PRODUCTION, WED, "11:00"),
    ("7003", "Hunt", PRODUCTION, WED, "11:30"),
    # Thursday — one missed punch, in a department that has NO shift rule.
    ("7004", "Bell", OFFICE, THU, "08:00"),
    ("7004", "Bell", OFFICE, THU, "12:00"),
    ("7004", "Bell", OFFICE, THU, "12:30"),
    # Friday — a cluster of two where one name carries two employee numbers.
    ("7001", "Staring", PRODUCTION, FRI, "06:30"),
    ("7001", "Staring", PRODUCTION, FRI, "13:42"),
    ("7005", "Twin", PRODUCTION, FRI, "06:30"),
    ("7006", "Twin", PRODUCTION, FRI, "13:50"),
)


@pytest.fixture(scope="module")
def seeded():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        tenant = create_payroll_tenant(db, members=MEMBERS)

        hours_import = PayrollHoursImport(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id,
            source_kind="employee_hours", file_sha256="e" * 64,
            filename="hours.pdf", week_end_date=WEEK_END, rows_parsed=0,
            report={})
        punch_import_row = PayrollHoursImport(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id,
            source_kind="punch_location", file_sha256="p" * 64,
            filename="punches.xlsx", week_end_date=WEEK_END,
            rows_parsed=len(PUNCHES), report={})
        db.add_all([hours_import, punch_import_row])
        db.flush()

        week = PayrollWeek(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id, week_number=49,
            week_end_date=WEEK_END, check_date=CHECK_DATE, status="imported")
        db.add(week)
        db.flush()

        for emp_id, name, dept, day, hhmm in PUNCHES:
            hour, minute = (int(x) for x in hhmm.split(":"))
            db.add(PayrollPunch(
                id=str(uuid.uuid4()), tenant_id=tenant.company_id,
                import_id=punch_import_row.id, week_end_date=WEEK_END,
                emp_id=emp_id, person_name=name, dept=dept,
                punch_at=datetime(day.year, day.month, day.day, hour, minute),
                has_location=False, origin="kiosk"))
        db.commit()

        # ── Controls. Each is a precondition every assertion below assumes,
        # and an absent one would make a refusal pass for the wrong reason.
        days = {d.name: d for d in punch_import.stored_days(
            db, tenant_id=tenant.company_id, week_end_date=WEEK_END)
            if d.on_date == TUE}
        assert set(days) == {"Staring", "Leopardi"}, days
        assert punch_findings.shift_for(PRODUCTION) is not None
        assert punch_findings.shift_for(OFFICE) is None, (
            "the no-shift-rule refusal needs a department with no rule")

        yield {
            "tenant": tenant,
            "week": week,
            "week_id": week.id,
            "hours_import_id": hours_import.id,
            "punch_import_id": punch_import_row.id,
            "token": tenant_token(tenant.payroll_user_id, tenant.company_id),
            "headers": {"X-Company-Slug": tenant.slug,
                        "Authorization": f"Bearer "
                                         f"{tenant_token(tenant.payroll_user_id, tenant.company_id)}"},
        }
    finally:
        purge_payroll_tenants(db)
        db.close()


@pytest.fixture(autouse=True)
def clean(seeded):
    """Hours lines, questions, corrections and decisions are PER TEST.

    ⚠️ The punches are the stable world and stay; everything a test writes
    about them goes. A punch change left behind would make the next test's
    proposal say "already on the Payentry list", which is a real refusal and
    would read as one.

    ⚠️ **AND THE EXTRA IMPORTS A CHECKLIST TEST ADDS GO TOO**, because the
    later check is "is there an Employee Hours import newer than the one this
    was derived from" — a leftover newer import would move every following
    test from `outstanding` to `differs`.
    """
    from app.database import SessionLocal

    tenant_id = seeded["tenant"].company_id
    db = SessionLocal()
    tables = ("payroll_punch_changes", "payroll_hour_corrections",
              "payroll_week_decisions", "payroll_question_grants",
              "payroll_hours_questions", "payroll_hours_lines")

    def wipe():
        for table in tables:
            db.execute(text(f"DELETE FROM {table} WHERE tenant_id=:t"),
                       {"t": tenant_id})
        db.execute(text(
            "DELETE FROM payroll_hours_imports WHERE tenant_id=:t "
            "AND id NOT IN (:keep_hours, :keep_punch)"),
            {"t": tenant_id, "keep_hours": seeded["hours_import_id"],
             "keep_punch": seeded["punch_import_id"]})
        db.commit()

    wipe()
    try:
        yield db
    finally:
        wipe()
        db.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def switch_on(seeded):
    with payroll_switch(seeded["tenant"].company_id, True):
        yield


# ── helpers ────────────────────────────────────────────────────────────────


def _line(db, seeded, *, emp_id: str, name: str, work_date: date,
          pay_type: str, hours: str) -> None:
    """One parsed hours line — what Payentry printed for that day."""
    db.add(PayrollHoursLine(
        id=str(uuid.uuid4()), tenant_id=seeded["tenant"].company_id,
        import_id=seeded["hours_import_id"], week_end_date=WEEK_END,
        emp_id=emp_id, name=name, work_date=work_date, pay_type=pay_type,
        hours=D(hours)))
    db.commit()


def _asked_and_answered(db, seeded, *, kind: str, on_date: date,
                        option_id: str) -> dict:
    """Ask one finding and answer it, through the real services."""
    tenant = seeded["tenant"]
    key = week_focus.finding_key(kind, on_date=on_date)
    row = hours_questions.ask(
        db, tenant_id=tenant.company_id, week_end_date=WEEK_END,
        finding_key=key, finding_code=kind,
        question_text="Were they let go early?",
        why_lines=["Two left within eight minutes of each other."],
        emp_id=None, asked_by_user_id=tenant.payroll_user_id,
        asked_of_user_id=tenant.answerer_user_id)
    db.commit()
    hours_questions.answer(
        db, tenant_id=tenant.company_id, question_id=row.id,
        user_id=tenant.answerer_user_id, option_id=option_id, text=None)
    db.commit()
    return hours_questions.one(db, tenant_id=tenant.company_id,
                               question_id=row.id)


def _answered_free_text(db, seeded, *, kind: str, on_date: date) -> dict:
    tenant = seeded["tenant"]
    row = hours_questions.ask(
        db, tenant_id=tenant.company_id, week_end_date=WEEK_END,
        finding_key=week_focus.finding_key(kind, on_date=on_date),
        finding_code=kind, question_text="Were they let go early?",
        why_lines=[], emp_id=None,
        asked_by_user_id=tenant.payroll_user_id,
        asked_of_user_id=tenant.answerer_user_id)
    db.commit()
    hours_questions.answer(
        db, tenant_id=tenant.company_id, question_id=row.id,
        user_id=tenant.answerer_user_id, option_id=None,
        text="The loader broke and I sent them home, ask Dave.")
    db.commit()
    return hours_questions.one(db, tenant_id=tenant.company_id,
                               question_id=row.id)


def _by_person(proposal) -> dict:
    return {c.person_name: c for c in proposal.changes}


def _newer_import(db, seeded, *, lines) -> str:
    """A LATER Employee Hours import for the week, with the lines it printed.

    ⚠️ `created_at` is set explicitly and later than the seeded import's,
    because "newer" is what the split check turns on and two rows written in
    the same test can land on the same clock tick.
    """
    from datetime import timedelta
    tenant = seeded["tenant"]
    base = db.execute(text(
        "SELECT created_at FROM payroll_hours_imports WHERE id=:i"),
        {"i": seeded["hours_import_id"]}).scalar_one()
    later = PayrollHoursImport(
        id=str(uuid.uuid4()), tenant_id=tenant.company_id,
        source_kind="employee_hours", file_sha256="f" * 64,
        filename="hours-after-the-change.pdf", week_end_date=WEEK_END,
        rows_parsed=len(lines), report={},
        created_at=base + timedelta(hours=1))
    db.add(later)
    db.flush()
    for emp_id, name, work_date, pay_type, hours in lines:
        db.add(PayrollHoursLine(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id,
            import_id=later.id, week_end_date=WEEK_END, emp_id=emp_id,
            name=name, work_date=work_date, pay_type=pay_type,
            hours=D(hours)))
    db.commit()
    return later.id


def _press(client, seeded, question_id: str):
    return client.post(
        f"{BASE}/weeks/{seeded['week_id']}/questions/{question_id}"
        f"/punch-change", headers=seeded["headers"])


# ── (a) the set is derived, and holds both ways ────────────────────────────


def test_the_shift_end_option_set_is_derived_from_the_answers_both_ways():
    """Every pair in the set has that effect, and every such option is in it.

    ⚠️ **BOTH ARMS ASSERTED NON-ZERO.** A set derived from a reworded effect
    string would be EMPTY, and an empty set satisfies "every member has the
    effect" trivially — so the forward arm alone is evidence only if the set
    has members, and the reverse arm alone is evidence only if some option
    carries the effect.
    """
    derived = computed_correction.pay_to_shift_end_options()
    assert len(derived) == 3, sorted(derived)

    for code, option_id in derived:
        option = next(o for o in hours_questions.ANSWER_OPTIONS[code]
                      if o.option_id == option_id)
        assert option.effect == computed_correction.PAY_TO_SHIFT_END_EFFECT
        # ⚠️ An option that settles must never also imply arithmetic: the Focus
        # would offer Accept and Enter-these-hours at once.
        assert option.settles is False, (code, option_id)

    carrying = {
        (code, o.option_id)
        for code, options in hours_questions.ANSWER_OPTIONS.items()
        for o in options
        if o.effect == computed_correction.PAY_TO_SHIFT_END_EFFECT
    }
    assert carrying, "no option carries the effect — the reverse arm is vacuous"
    assert carrying == derived


# ── (b) the key round-trips, and an unreadable one proposes nothing ────────


@pytest.mark.parametrize("kind,emp_id,on_date", [
    ("clustered_early_departure", None, TUE),
    ("unpaired_punch", "7001", WED),
    ("missing_rate", "7001", None),
    ("findings_unavailable", None, None),
])
def test_a_finding_key_round_trips_through_its_own_parser(kind, emp_id, on_date):
    key = week_focus.finding_key(kind, emp_id=emp_id, on_date=on_date)
    assert week_focus.parse_finding_key(key) == (kind, emp_id, on_date)


@pytest.mark.parametrize("key", ["nonsense", "", "a:b", "a:b:c:d",
                                 "clustered_early_departure::not-a-date"])
def test_a_key_the_parser_cannot_read_yields_no_day(key):
    """⚠️ No raise. A malformed key is a reason to propose nothing, not a 500
    on a Focus read."""
    _kind, _emp_id, on_date = week_focus.parse_finding_key(key)
    assert on_date is None


# ── (c) the instruction ───────────────────────────────────────────────────


def test_a_cluster_of_two_proposes_one_clock_out_change_each(clean, seeded):
    """One question, two people, two clock-outs to change — hand-proven.

        Staring  13:42 -> 15:30   7.20 + 1.80 = 9.00   expect 8.00 REG + 1.00 OT
        Leopardi 13:50 -> 15:30   7.33 + 1.67 = 9.00   expect 8.00 REG + 1.00 OT
    """
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert proposal.why_not is None, proposal.why_not
    assert proposal.skipped == ()
    people = _by_person(proposal)
    assert set(people) == {"Staring", "Leopardi"}, sorted(people)

    staring = people["Staring"]
    assert staring.emp_id == "7001"
    assert staring.work_date == TUE
    assert staring.from_punch_at == datetime(2026, 12, 1, 13, 42)
    assert staring.to_punch_at == datetime(2026, 12, 1, 15, 30)
    assert staring.is_new_punch is False
    # ⚠️ **THE OUTPUT IS AN INSTRUCTION, NOT AN HOURS FIGURE.** Nothing here
    # names a pay type to enter against.
    assert staring.instruction == (
        "Staring: change Tue 01 Dec clock-out 13:42 → 15:30")
    assert staring.shift_status == "default_unconfirmed"
    assert "default unconfirmed" in " ".join(staring.arithmetic)
    assert "clocked out at 13:42" in staring.arithmetic[0]
    assert "1.80 h (108 min) later" in staring.arithmetic[1]
    assert "7.20 h in completed pairs + 1.80 h" in staring.arithmetic[2]
    assert "9.00 h for the day" in staring.arithmetic[2]

    assert people["Leopardi"].from_punch_at == datetime(2026, 12, 1, 13, 50)
    assert people["Leopardi"].to_punch_at == datetime(2026, 12, 1, 15, 30)


def test_a_missed_punch_ADDS_a_clock_out_rather_than_moving_one(clean, seeded):
    """⚠️ There is no clock-out to change — Susan enters one at the shift end.

    "change 13:42 to 15:30" and "add a 15:30 clock-out" are different things to
    do in Payentry, and a list that said the first would send her looking for a
    punch that is not there.

        Hunt  4.50 worked + 4.00 from the open 11:30 punch = 8.50
              expect 8.00 REG + 0.50 OT
    """
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="worked_full_shift")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert len(proposal.changes) == 1
    hunt = proposal.changes[0]
    assert hunt.person_name == "Hunt"
    assert hunt.emp_id == "7003"
    assert hunt.is_new_punch is True
    assert hunt.from_punch_at == datetime(2026, 12, 2, 11, 30)
    assert hunt.to_punch_at == datetime(2026, 12, 2, 15, 30)
    assert hunt.instruction == (
        "Hunt: add a 15:30 clock-out on Wed 02 Dec (the 11:30 punch was never "
        "closed)")
    assert "never clocked out" in hunt.arithmetic[0]
    assert "4.50 h in completed pairs + 4.00 h" in hunt.arithmetic[2]
    assert "8.50 h for the day" in hunt.arithmetic[2]


# ── (d) the expectation ───────────────────────────────────────────────────


@pytest.mark.parametrize("target,reg,ot", [
    ("7.50", "7.50", "0.00"),   # under the threshold — no overtime at all
    ("8.00", "8.00", "0.00"),   # exactly on it
    ("8.50", "8.00", "0.50"),   # Hunt
    ("9.00", "8.00", "1.00"),   # Staring and Leopardi — James's own example
    ("12.25", "8.00", "4.25"),
])
def test_the_expected_split_is_the_daily_rule_and_nothing_else(target, reg, ot):
    """`min(target, 8)` REG and the rest OT, for departments 101 and 103."""
    assert computed_correction.expected_split(D(target), "103") == (D(reg), D(ot))


def test_the_expectation_is_labelled_expected_in_the_words(clean, seeded):
    """⚠️ Not only in the field name. The sentence Susan reads says "Expect",
    and says who works the split out."""
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    staring = _by_person(
        computed_correction.propose(db, seeded["week"], question))["Staring"]

    assert staring.expected_reg == D("8.00")
    assert staring.expected_ot == D("1.00")
    assert staring.expected_total == D("9.00")
    assert staring.ot_rule == OT_RULE_DAILY
    assert staring.ot_rule_status == "from_registers"
    assert staring.dept_code == "103"
    assert staring.arithmetic[3].startswith("Expect 8.00 REG + 1.00 OT")
    assert "Payentry works the split out" in staring.arithmetic[3]


def test_the_shift_rule_departments_are_all_daily_overtime_departments():
    """⚠️ **THE TWO SETS ARE PINNED TOGETHER, AND THE EXPECTATION DEPENDS ON IT.**

    A shift rule exists only for 101 and 103, which are exactly
    `DAILY_OT_DEPTS`, and that is why the weekly-over-40 branch is unreachable
    rather than unimplemented. Add a shift rule for an office department and
    this fails — rather than the expectation quietly taking the daily split for
    somebody on the weekly rule.
    """
    from app.services.payroll.overtime_rules import (
        DAILY_OT_DEPTS, WEEKLY_OT_DEPTS,
    )
    from app.services.payroll.punch_findings import DEFAULT_SHIFT_RULES

    with_a_shift = {d for rule in DEFAULT_SHIFT_RULES for d in rule.departments}
    assert with_a_shift, "no department has a shift rule — this asserts nothing"
    assert with_a_shift <= DAILY_OT_DEPTS, sorted(with_a_shift - DAILY_OT_DEPTS)
    assert not (with_a_shift & WEEKLY_OT_DEPTS)


def test_a_department_on_the_weekly_rule_is_refused_rather_than_assumed():
    """⚠️ Unreachable today, and it RAISES rather than guessing — so the day a
    shift rule is added for 107 the failure is loud."""
    with pytest.raises(ValueError, match="not a daily-overtime department"):
        computed_correction.expected_split(D("9.00"), "107")


# ── (e) one press, and the second press ───────────────────────────────────


def test_one_press_lists_a_change_per_person_and_one_corrected_decision(
    client, clean, seeded, switch_on
):
    """The endpoint Susan's button posts to, end to end.

    ⚠️ **THE REQUEST CARRIES NO FIGURES.** The body is empty; the times below
    are what the server re-derived from the punches.
    """
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")

    r = _press(client, seeded, question["id"])
    assert r.status_code == 201, r.text[:400]
    body = r.json()

    assert body["decision"]["outcome"] == "corrected"
    assert "on the Payentry list" in body["decision"]["note"]
    assert "change Tue 01 Dec clock-out 13:42 → 15:30" in body["decision"]["note"]

    listed = {c["emp_id"]: c for c in body["punch_changes"]}
    assert set(listed) == {"7001", "7002"}
    assert listed["7001"]["from_punch_at"] == "2026-12-01T13:42:00"
    assert listed["7001"]["to_punch_at"] == "2026-12-01T15:30:00"
    assert listed["7001"]["expected_reg"] == "8.0000"
    assert listed["7001"]["expected_ot"] == "1.0000"

    # ⚠️ **AND NOT ONE HOURS CORRECTION.** The whole point of the ruling: the
    # output is the punch change, so nothing is written against a pay type.
    corrections = db.execute(text(
        "SELECT count(*) FROM payroll_hour_corrections WHERE tenant_id=:t"),
        {"t": seeded["tenant"].company_id}).scalar_one()
    assert corrections == 0

    rows = db.execute(text(
        "SELECT emp_id, work_date, expected_reg, expected_ot, ot_rule, "
        "shift_status, derived_from_import_id FROM payroll_punch_changes "
        "WHERE tenant_id=:t AND superseded_at IS NULL ORDER BY emp_id"),
        {"t": seeded["tenant"].company_id}).all()
    assert [r[0] for r in rows] == ["7001", "7002"]
    assert all(r[1] == TUE for r in rows)
    assert all(D(str(r[2])) == D("8.0000") for r in rows)
    assert all(r[4] == OT_RULE_DAILY for r in rows)
    assert all(r[5] == "default_unconfirmed" for r in rows)
    # ⚠️ The load-bearing column: which import was current when she was told.
    assert all(r[6] == seeded["hours_import_id"] for r in rows), (
        "derived_from_import_id must name the import the expectation was "
        "formed against, or the later split check has no baseline")


def test_a_second_press_is_refused_because_it_is_already_on_the_list(
    client, clean, seeded, switch_on
):
    """⚠️ What makes one press safe to offer twice.

    The partial unique index would refuse the second row with an
    IntegrityError; this refuses it with a sentence instead, and the card stops
    offering the button.
    """
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    assert _press(client, seeded, question["id"]).status_code == 201

    db.expire_all()
    again = computed_correction.propose(
        db, seeded["week"],
        hours_questions.one(db, tenant_id=seeded["tenant"].company_id,
                            question_id=question["id"]))
    assert again.changes == ()
    assert "already on the Payentry list" in (again.why_not or "")
    assert "13:42 → 15:30" in (again.why_not or "")

    second = _press(client, seeded, question["id"])
    assert second.status_code == 422, second.text[:300]
    assert "already on the Payentry list" in second.json()["detail"]

    count = db.execute(text(
        "SELECT count(*) FROM payroll_punch_changes WHERE tenant_id=:t"),
        {"t": seeded["tenant"].company_id}).scalar_one()
    assert count == 2, "the refused press must write nothing"


def test_the_press_is_refused_on_an_approved_week_and_writes_nothing(
    client, clean, seeded, switch_on
):
    """⚠️ **THE CHECK MOVED, AND THAT IS WHY THIS TEST MATTERS MORE NOW.** The
    first build inherited it from `record_correction`; this path no longer goes
    through that function, so `apply` carries the check itself. Without this
    test the guard would have been dropped silently in the rewrite."""
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="worked_full_shift")

    db.execute(text("UPDATE payroll_weeks SET status='approved' WHERE id=:i"),
               {"i": seeded["week_id"]})
    db.commit()
    try:
        r = _press(client, seeded, question["id"])
        assert r.status_code == 422, r.text[:300]
        assert "approved" in r.json()["detail"]
        for table in ("payroll_punch_changes", "payroll_week_decisions"):
            n = db.execute(text(
                f"SELECT count(*) FROM {table} WHERE tenant_id=:t"),
                {"t": seeded["tenant"].company_id}).scalar_one()
            assert n == 0, f"a refused press wrote into {table}"
    finally:
        db.execute(text("UPDATE payroll_weeks SET status='imported' "
                        "WHERE id=:i"), {"i": seeded["week_id"]})
        db.commit()


# ── (f) the later check ───────────────────────────────────────────────────


def test_a_listed_change_is_outstanding_until_a_newer_import_arrives(
    client, clean, seeded, switch_on
):
    """⚠️ **NOT `differs`, WHICH IS THE WHOLE REASON THE BASELINE IS STORED.**

    Before Susan makes the change the week still holds the pre-change hours, so
    comparing against them would report a difference on every row the moment it
    was created.
    """
    db = clean
    _line(db, seeded, emp_id="7001", name="Staring", work_date=TUE,
          pay_type="REG", hours="7.20")
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    assert _press(client, seeded, question["id"]).status_code == 201

    db.expire_all()
    items = {i["emp_id"]: i for i in
             computed_correction.checklist(db, seeded["week"])}
    assert items["7001"]["state"] == "outstanding"
    assert items["7001"]["actual_reg"] is None
    assert "Waiting on Payentry" in items["7001"]["sentence"]
    assert "Expect 8.0000 REG + 1.0000 OT" in items["7001"]["sentence"]
    assert items["7001"]["instruction"] == (
        "change Tue 01 Dec clock-out 13:42 → 15:30")

    # ⚠️ And NO finding: an outstanding instruction is not a problem.
    assert computed_correction.split_findings(db, seeded["week"]) == []


def test_a_split_that_came_out_as_expected_matches_and_raises_nothing(
    client, clean, seeded, switch_on
):
    """Payentry printed 8.00 REG + 1.00 OT, which is what the rule expected."""
    db = clean
    _line(db, seeded, emp_id="7001", name="Staring", work_date=TUE,
          pay_type="REG", hours="7.20")
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    assert _press(client, seeded, question["id"]).status_code == 201

    _newer_import(db, seeded, lines=[
        ("7001", "Staring", TUE, "REG", "8.00"),
        ("7001", "Staring", TUE, "OT1", "1.00"),
        ("7002", "Leopardi", TUE, "REG", "8.00"),
        ("7002", "Leopardi", TUE, "OT1", "1.00"),
    ])

    db.expire_all()
    items = {i["emp_id"]: i for i in
             computed_correction.checklist(db, seeded["week"])}
    assert items["7001"]["state"] == "matches"
    assert items["7001"]["actual_reg"] == "8.00"
    assert items["7001"]["actual_ot"] == "1.00"
    assert "is what the rule expected" in items["7001"]["sentence"]
    assert computed_correction.split_findings(db, seeded["week"]) == []


def test_a_split_that_came_out_differently_raises_one_finding(
    client, clean, seeded, switch_on
):
    """⚠️ **A FINDING ONLY HERE.** James, 2026-12-14: *"raise a finding only if
    they differ."*

    Payentry printed the whole 9.00 as REG — no overtime — which is exactly the
    disagreement worth knowing about.
    """
    db = clean
    _line(db, seeded, emp_id="7001", name="Staring", work_date=TUE,
          pay_type="REG", hours="7.20")
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    assert _press(client, seeded, question["id"]).status_code == 201

    _newer_import(db, seeded, lines=[
        ("7001", "Staring", TUE, "REG", "9.00"),
        ("7002", "Leopardi", TUE, "REG", "8.00"),
        ("7002", "Leopardi", TUE, "OT1", "1.00"),
    ])

    db.expire_all()
    items = {i["emp_id"]: i for i in
             computed_correction.checklist(db, seeded["week"])}
    assert items["7001"]["state"] == "differs"
    assert items["7001"]["actual_reg"] == "9.00"
    assert items["7001"]["actual_ot"] == "0.00"
    assert items["7002"]["state"] == "matches"

    findings = computed_correction.split_findings(db, seeded["week"])
    assert len(findings) == 1, [f["key"] for f in findings]
    finding = findings[0]
    assert finding["code"] == computed_correction.SPLIT_DIFFERS
    assert finding["key"] == week_focus.finding_key(
        computed_correction.SPLIT_DIFFERS, emp_id="7001", on_date=TUE)
    assert finding["file_number"] == "7001"
    assert "9.00 REG + 0.00 OT" in finding["message"]
    assert "8.0000 REG + 1.0000 OT" in finding["message"]
    # ⚠️ Both provenances travel with it, so a reader can tell which half of
    # the comparison is a guess.
    assert finding["detail"]["shift_status"] == "default_unconfirmed"
    assert finding["detail"]["ot_rule_status"] == "from_registers"


def test_the_actual_split_is_read_from_the_newest_import_alone(
    client, clean, seeded, switch_on
):
    """⚠️ **`hours_import` ADDS ROWS RATHER THAN REPLACING THEM** — measured
    2026-12-14, there is no delete on the `payroll_hours_lines` path.

    So a sum over the WEEK's lines would read 7.20 + 8.00 = 15.20 REG against a
    single 8.00 expectation and report a difference that is an artefact of the
    query. The first import's 7.20 is seeded here precisely so that the wrong
    query produces the wrong answer.
    """
    db = clean
    _line(db, seeded, emp_id="7001", name="Staring", work_date=TUE,
          pay_type="REG", hours="7.20")
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    assert _press(client, seeded, question["id"]).status_code == 201

    _newer_import(db, seeded, lines=[
        ("7001", "Staring", TUE, "REG", "8.00"),
        ("7001", "Staring", TUE, "OT1", "1.00"),
    ])

    db.expire_all()
    item = next(i for i in computed_correction.checklist(db, seeded["week"])
                if i["emp_id"] == "7001")
    assert item["actual_reg"] == "8.00", (
        "the week's lines summed to 15.20 — the check read more than one import")
    assert item["state"] == "matches"


def test_a_change_whose_baseline_import_is_gone_says_it_cannot_tell(
    client, clean, seeded, switch_on
):
    """⚠️ **NULL MEANS CANNOT TELL, NEVER "A NEWER IMPORT ARRIVED".**

    Treating the absence as newer would fire the split finding on every
    orphaned row, against an actual split of 0.00 that nobody printed.
    """
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="worked_full_shift")
    assert _press(client, seeded, question["id"]).status_code == 201

    db.execute(text("UPDATE payroll_punch_changes SET derived_from_import_id "
                    "= NULL WHERE tenant_id=:t"),
               {"t": seeded["tenant"].company_id})
    db.commit()
    db.expire_all()

    item = computed_correction.checklist(db, seeded["week"])[0]
    assert item["state"] == "cannot_tell"
    assert "no longer here" in item["sentence"]
    assert computed_correction.split_findings(db, seeded["week"]) == [], (
        "cannot_tell must not raise a finding — it is said on the list instead")


def test_the_focus_carries_the_payentry_checklist(
    client, clean, seeded, switch_on
):
    """⚠️ What Susan actually opens. Asserting `checklist` alone would leave the
    surface unexercised."""
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="worked_full_shift")
    assert _press(client, seeded, question["id"]).status_code == 201

    r = client.get(f"{BASE}/weeks/{seeded['week_id']}/focus",
                   headers=seeded["headers"])
    assert r.status_code == 200, r.text[:300]
    checklist = r.json()["payentry_checklist"]
    assert len(checklist) == 1, checklist
    assert checklist[0]["state"] == "outstanding"
    assert checklist[0]["instruction"] == (
        "change Wed 02 Dec clock-out 11:30 → 15:30")


# ── (g) the refusals, each saying which ───────────────────────────────────


def test_an_answer_that_implies_no_arithmetic_proposes_nothing_and_says_why(
    clean, seeded
):
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="never_worked")
    proposal = computed_correction.propose(db, seeded["week"], question)
    assert proposal.changes == ()
    assert proposal.why_not == (
        "that answer does not imply any arithmetic, so there is nothing to "
        "compute")


def test_a_free_text_answer_proposes_nothing_and_says_why(clean, seeded):
    db = clean
    question = _answered_free_text(
        db, seeded, kind="clustered_early_departure", on_date=TUE)
    proposal = computed_correction.propose(db, seeded["week"], question)
    assert proposal.changes == ()
    assert "his own words" in (proposal.why_not or "")


def test_an_unanswered_question_proposes_nothing_and_says_why(clean, seeded):
    db = clean
    tenant = seeded["tenant"]
    row = hours_questions.ask(
        db, tenant_id=tenant.company_id, week_end_date=WEEK_END,
        finding_key=week_focus.finding_key("clustered_early_departure",
                                           on_date=TUE),
        finding_code="clustered_early_departure", question_text="Well?",
        why_lines=[], emp_id=None,
        asked_by_user_id=tenant.payroll_user_id,
        asked_of_user_id=tenant.answerer_user_id)
    db.commit()
    question = hours_questions.one(db, tenant_id=tenant.company_id,
                                   question_id=row.id)
    proposal = computed_correction.propose(db, seeded["week"], question)
    assert proposal.changes == ()
    assert proposal.why_not == "that question has not been answered"


def test_a_department_with_no_shift_rule_proposes_nothing_and_names_it(
    clean, seeded
):
    """Bell is in [107] Office, which has no shift rule and gets no findings.

    ⚠️ The missed-punch detector fires for EVERY department — hours worked are
    a fact and need no rule — so the finding exists and the arithmetic is what
    has to refuse. Measured on the real week 44: 10 of 17 people in the punch
    file are outside every shift rule.
    """
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=THU,
        option_id="worked_full_shift")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert proposal.changes == ()
    assert len(proposal.skipped) == 1
    who, why = proposal.skipped[0]
    assert who == "Bell"
    assert "[107] Office has no shift rule" in why
    assert "Bell — " in (proposal.why_not or "")


def test_a_day_with_two_pay_types_is_NO_LONGER_refused(clean, seeded):
    """⚠️ **THE RULING THAT CHANGED, AND THE REASON IT CHANGED.**

    The first build refused a day carrying both REG and OT1, because it had to
    choose one to put an hours figure on. The output is now the punch change,
    so there is nothing to choose: Payentry re-splits the whole day from the
    corrected punches, and the expectation covers it.

        Hunt Wed: Payentry has 4.00 REG + 0.50 OT1
                  4.50 worked + 4.00 to the shift end = 8.50
                  expect 8.00 REG + 0.50 OT
    """
    db = clean
    _line(db, seeded, emp_id="7003", name="Hunt", work_date=WED,
          pay_type="REG", hours="4.00")
    _line(db, seeded, emp_id="7003", name="Hunt", work_date=WED,
          pay_type="OT1", hours="0.50")

    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="worked_full_shift")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert proposal.skipped == (), proposal.skipped
    assert len(proposal.changes) == 1
    hunt = proposal.changes[0]
    assert hunt.expected_reg == D("8.00")
    assert hunt.expected_ot == D("0.50")
    assert hunt.to_punch_at == datetime(2026, 12, 2, 15, 30)


def test_a_name_carrying_two_employee_numbers_is_skipped_and_others_compute(
    clean, seeded
):
    """⚠️ Refused rather than resolved, and the rest of the cluster still runs.

    "Twin" has punches under 7005 and 7006. Attributing a man's hours to one of
    two numbers is the silent fuzzy match the punch ruling forbids — so Twin is
    skipped WITH A REASON, and Staring's clock-out is still listed. A cluster of
    two where one is skipped must not render as a cluster of one.
    """
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=FRI,
        option_id="let_go_early")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert [c.person_name for c in proposal.changes] == ["Staring"]
    assert proposal.changes[0].to_punch_at == datetime(2026, 12, 4, 15, 30)

    assert len(proposal.skipped) == 1
    who, why = proposal.skipped[0]
    assert who == "Twin"
    assert "carries 2 employee numbers" in why
    assert "7005, 7006" in why


def test_the_questions_endpoint_carries_the_proposal_and_its_absence_reason(
    client, clean, seeded, switch_on
):
    """⚠️ **THE CARD READS THIS ENDPOINT, NOT THE FOCUS PAYLOAD.** Asserting
    `propose` alone would leave the button's actual source unexercised — the
    shape this codebase calls complete machinery behind an unprovisioned
    entrance."""
    db = clean
    answered = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    no_arithmetic = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="never_worked")

    r = client.get(f"{BASE}/weeks/{seeded['week_id']}/questions",
                   headers=seeded["headers"])
    assert r.status_code == 200, r.text[:300]
    by_id = {q["id"]: q for q in r.json()["questions"]}

    offered = by_id[answered["id"]]
    assert offered["computed_correction_absent"] is None
    changes = offered["computed_correction"]["changes"]
    assert len(changes) == 2
    people = {c["person"]: c for c in changes}
    assert people["Staring"]["instruction"] == (
        "Staring: change Tue 01 Dec clock-out 13:42 → 15:30")
    assert people["Staring"]["expected_reg"] == "8.00"
    assert people["Staring"]["expected_ot"] == "1.00"
    assert people["Staring"]["is_new_punch"] is False
    assert people["Staring"]["shift_status"] == "default_unconfirmed"
    assert people["Staring"]["arithmetic"], "the working is what Susan reads"

    # ⚠️ Said, not left absent. "No proposal" and "the key never arrived" are
    # the same screen otherwise.
    declined = by_id[no_arithmetic["id"]]
    assert declined["computed_correction"] is None
    assert "does not imply any arithmetic" in declined[
        "computed_correction_absent"]
