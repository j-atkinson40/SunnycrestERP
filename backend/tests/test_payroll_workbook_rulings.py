"""The five rulings of 2026-12-16 — Sanchez, the lunches, and the departments.

Each is a thing the real week-44 data forced, and each is asserted against the
figure it has to reproduce. The workbook itself is never read here: it is a
real payroll file and stays outside the repository. What is here is the SHAPE
and the NUMBERS it proved.

    Sanchez         34 worked + 8 sick = 42; 2 hours short of what the rule
                    implies, and Payentry shows none
    Levine          Payentry OT 5.50; with Friday's lunch taken, 5.00
    McAuliffe       Payentry OT 2.47; with Friday's lunch taken, 1.97
    departments     seven, from the register's own running section header
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.models.payroll_report import (
    PayrollCheck,
    PayrollReportEmployee,
)
from app.services.payroll import department as dept_service
from app.services.payroll.overtime_rules import (
    AUTO_LUNCH_HOURS,
    PAID_NOT_WORKED_PAY_TYPES,
    WEEKLY_OT_THRESHOLD,
    check_auto_lunch,
    check_overtime_split,
)
from app.services.payroll.weekly_overtime import (
    PAID_WORDS,
    WeeklyOvertimeFinding,
    proposal,
    sentence,
)
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

_canonical_tenant = make_canonical_tenant_fixture(
    child_tables=("payroll_check_lines", "payroll_checks",
                  "payroll_report_employees"))


@dataclass
class _HLine:
    emp_id: str
    work_date: date
    pay_type: str
    hours: D
    home_dept: str | None = None


@dataclass
class _Hours:
    lines: list


def _line(emp, day, pay_type, hours, home=None):
    return _HLine(emp, day, pay_type, D(hours), home)


# ── ruling 2: Sanchez ────────────────────────────────────────────────────────

MON = date(2026, 10, 26)


def _sanchez() -> list:
    """His real week 44, from the export: 34 REG over four days and 8 Sick.

    ⚠️ The export carries `-0.50` REG lines — Payentry's own lunch deduction,
    already netted out — and they are reproduced here because summing them is
    how 34.00 is reached. A fixture that used clean 8.50s would agree with the
    total and not with the file.
    """
    return [
        _line("14", MON, "REG", "8.00", "106"),
        _line("14", MON, "REG", "-0.50", "106"),
        _line("14", date(2026, 10, 27), "Sick", "8.00", "106"),
        _line("14", date(2026, 10, 28), "REG", "9.50", "106"),
        _line("14", date(2026, 10, 28), "REG", "-0.50", "106"),
        _line("14", date(2026, 10, 29), "REG", "8.00", "106"),
        _line("14", date(2026, 10, 29), "REG", "1.00", "106"),
        _line("14", date(2026, 10, 29), "REG", "-0.50", "106"),
        _line("14", date(2026, 10, 30), "REG", "9.50", "106"),
        _line("14", date(2026, 10, 30), "REG", "-0.50", "106"),
    ]


def _finding() -> WeeklyOvertimeFinding:
    found = check_overtime_split(_Hours(_sanchez()))
    assert len(found) == 1, found
    return WeeklyOvertimeFinding(found[0], {"Sick": D("8.00")},
                                 date(2026, 10, 30))


def test_sanchez_is_two_hours_short_and_payentry_shows_none():
    """⚠️ **THE WHOLE RULING, ON HIS REAL WEEK.** 34 worked, 8 sick, 42
    counted. Two hours over forty, and Payentry's time system does not apply
    the rule, so its export shows no overtime at all."""
    d = _finding().disagreement
    assert d.worked == D("34.00")
    assert d.paid_not_worked == D("8.00")
    assert d.counted == D("42.00")
    assert d.rule_ot == D("2.00")
    assert d.payentry_ot == D("0")
    assert d.move_to_overtime == D("2.00")


def test_the_sentence_is_the_one_james_wrote():
    """⚠️ **"8 SICK", NOT "8 PAID".** Naming the kind of leave is what makes
    the finding checkable against the timecard without opening it — and the
    first version said "paid", which is true and says less."""
    said = sentence(_finding(), who="Sanchez")
    assert said == (
        "Sanchez: 34 worked + 8 sick = 42 paid in all. With paid time "
        "counting toward 40, 2 hours should be overtime; Payentry shows none.")


def test_the_threshold_reads_as_forty_and_not_as_scientific_notation():
    """⚠️ **`Decimal("40").normalize()` IS `Decimal("4E+1")`.** The first run
    of this put *"paid time counting toward 4E+1"* in front of Susan. Only
    reading the sentence would have caught it, so it is pinned."""
    assert "4E+1" not in sentence(_finding(), who="Sanchez")
    assert "toward 40," in sentence(_finding(), who="Sanchez")


def test_the_proposed_fix_lands_on_the_workbooks_figures():
    """32 REG + 2 OT + 8 sick — what Sue entered by hand."""
    p = proposal(_finding())
    assert p["move_hours"] == "2.00"
    assert p["from_pay_type"] == "REG"
    assert p["to_pay_type"] == "OT1"
    assert p["after"] == {"reg_hrs": "32", "ot_hrs": "2"}
    assert p["working"] == (
        "34 worked + 8 sick = 42; 42 − 40 = 2 overtime, less the 0 Payentry "
        "already gave = 2 to move")


def test_the_fix_moves_only_the_shortfall_when_some_overtime_was_given():
    """⚠️ **FOUND BY BREAK TEST.** Sanchez has NO overtime from Payentry, so
    `rule_ot` and the shortfall are the same number and his case cannot tell
    them apart — proposing the whole rule figure instead of the difference
    left every assertion green.

    Here Payentry gave 4 and 8 are due, so the move is 4. Proposing 8 would
    DOUBLE the overtime already paid.
    """
    lines = [_line("78", MON, "REG", "40.00", "108"),
             _line("78", MON, "OT1", "4.00", "108"),
             _line("78", date(2026, 10, 27), "Sick", "4.00", "108")]
    found = check_overtime_split(_Hours(lines))
    assert len(found) == 1
    f = WeeklyOvertimeFinding(found[0], {"Sick": D("4.00")}, MON)
    assert f.disagreement.counted == D("48.00")
    assert f.disagreement.rule_ot == D("8.00")
    assert f.disagreement.payentry_ot == D("4.00")
    p = proposal(f)
    assert p["move_hours"] == "4.00", "the shortfall, not the rule figure"
    assert "less the 4 Payentry already gave = 4 to move" in p["working"]


def test_the_correction_is_dated_to_the_last_worked_day_and_says_so():
    """⚠️ **THE DATE IS A CARRIER, NOT A CLAIM.** The rule is weekly and
    `payroll_hour_corrections.work_date` is NOT NULL, so the move has to land
    on a date. Picking "the day the forty was crossed" would be worse: with
    paid time counting there is no such day."""
    p = proposal(_finding())
    assert p["on_date"] == "2026-10-30"
    assert "the rule is weekly" in p["reason"]
    assert "not that day's work" in p["reason"]


def test_only_a_shortfall_is_proposed_for():
    """⚠️ Payentry giving MORE overtime than the rule implies is a real
    disagreement and a different question — it is money already paid, and
    proposing to take it back is not a one-press correction.

    ⚠️ **BUILDING THIS FIXTURE TOOK TWO GOES, AND THE FIRST ONE COULD NOT
    OVER-PAY.** Adding OT1 hours to Sanchez's week raises WORKED as well,
    because `WORKED_PAY_TYPES` is `("REG", "OT1")` — so the threshold moves
    with the overtime and the shortfall stays exactly 2. Over-payment needs
    REG alone to be UNDER forty with overtime given anyway: 30 + 10 is forty
    counted, no overtime due, ten paid.
    """
    lines = [_line("77", MON, "REG", "30.00", "108"),
             _line("77", MON, "OT1", "10.00", "108")]
    found = check_overtime_split(_Hours(lines))
    assert len(found) == 1
    d = found[0]
    assert d.counted == D("40.00") and d.rule_ot == D("0")
    assert d.payentry_ot == D("10.00")
    assert d.move_to_overtime == D("-10.00")


def test_every_paid_pay_type_has_a_word_for_the_sentence():
    """A ratchet: an unworded type renders as its code in front of Susan."""
    assert set(PAID_NOT_WORKED_PAY_TYPES) <= set(PAID_WORDS)


# ── ruling 3: the two lunches ────────────────────────────────────────────────

def test_the_friday_lunch_closes_levines_and_mcauliffes_half_hours():
    """⚠️ **CONFIRMED, WHICH IS WHAT JAMES ASKED FOR.** Both are 0.50 of
    overtime above the workbook, both are dept 108, and both have a 9.50-hour
    Friday with no `-0.50` line. Taking the half hour off lands on the
    workbook's figures to the cent: 5.00 and 1.97.

    The numbers below are the real export's, summed from its own lines.
    """
    FRI = date(2026, 10, 30)
    for emp, before_worked, payentry_ot, expected in (
        ("21", D("45.50"), D("5.50"), D("5.00")),
        ("31", D("42.47"), D("2.47"), D("1.97")),
    ):
        lunch = check_auto_lunch(_Hours([
            _line(emp, FRI, "OT1", str(payentry_ot), "108"),
            _line(emp, FRI, "REG", str(D("9.50") - payentry_ot), "108"),
        ]))
        assert len(lunch) == 1, (emp, lunch)
        assert lunch[0].day_hours == D("9.50")

        after = before_worked + AUTO_LUNCH_HOURS
        assert max(D(0), after - WEEKLY_OT_THRESHOLD) == expected, emp


# ── ruling 4: the department ─────────────────────────────────────────────────

def _check(db, emp_id, when, dept):
    db.add(PayrollCheck(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                        emp_id=emp_id, person=f"P{emp_id}",
                        check_number=f"D-{emp_id}-{when}", check_date=when,
                        department=dept))


@pytest.fixture
def roster():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        db.execute(text("DELETE FROM payroll_checks WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.commit()
        yield db
        db.execute(text("DELETE FROM payroll_checks WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.commit()
    finally:
        db.close()


def _emp(db, fn, **kw):
    e = PayrollReportEmployee(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                              payentry_file_number=fn, display_name=f"P{fn}",
                              is_union_member=False, active=True, **kw)
    db.add(e)
    return e


def test_the_latest_check_decides_the_department(roster):
    """⚠️ **NOT THE FIRST AND NOT THE COMMONEST.** People move between
    departments, and the register records the move by printing their next
    check under the new heading. A mode over the year would keep somebody in
    the department they left."""
    e = _emp(roster, "1")
    _check(roster, "1", date(2026, 1, 5), "103")
    _check(roster, "1", date(2026, 6, 5), "103")
    _check(roster, "1", date(2026, 11, 5), "108")   # the move
    roster.commit()

    out = dept_service.fill_from_register(roster, tenant_id=TESTCO_ID)
    roster.commit()
    roster.refresh(e)
    assert e.dept == "108"
    assert e.dept_source == "register"
    assert e.dept_set_at is not None
    assert out.summary()["set"] == 1


def test_a_check_with_no_department_never_wins(roster):
    """⚠️ Checks parsed before r251 carry NULL, and letting the latest one win
    because it is the latest would erase a real answer from an older one."""
    e = _emp(roster, "2")
    _check(roster, "2", date(2026, 1, 5), "101")
    _check(roster, "2", date(2026, 11, 5), None)
    roster.commit()
    dept_service.fill_from_register(roster, tenant_id=TESTCO_ID)
    roster.commit()
    roster.refresh(e)
    assert e.dept == "101"


def test_it_never_clears_a_department_it_cannot_replace(roster):
    """Absent evidence is not evidence of absence."""
    e = _emp(roster, "3", dept="107", dept_source="register")
    roster.commit()
    out = dept_service.fill_from_register(roster, tenant_id=TESTCO_ID)
    roster.commit()
    roster.refresh(e)
    assert e.dept == "107"
    assert out.summary()["set"] == 0


def test_a_manual_department_is_not_overwritten(roster):
    """⚠️ A correction undone by a routine job is the shape that makes people
    stop correcting things."""
    e = _emp(roster, "4", dept="111", dept_source="manual")
    _check(roster, "4", date(2026, 11, 5), "103")
    roster.commit()
    out = dept_service.fill_from_register(roster, tenant_id=TESTCO_ID)
    roster.commit()
    roster.refresh(e)
    assert e.dept == "111"
    assert out.summary()["kept_manual"] == 1


def test_somebody_with_no_check_is_counted_rather_than_guessed(roster):
    """James: *"'Department not recorded' only for someone with no check
    yet."* On week 44's real roster that is exactly one person — the new hire
    the register has not paid."""
    _emp(roster, "5")
    roster.commit()
    out = dept_service.fill_from_register(roster, tenant_id=TESTCO_ID)
    roster.commit()
    assert out.summary() == {"set": 0, "changed": 0, "no_evidence": 1,
                             "kept_manual": 0}


def test_running_it_twice_changes_nothing_the_second_time(roster):
    """Idempotent: it runs on every register import, and most imports move
    nobody."""
    e = _emp(roster, "6")
    _check(roster, "6", date(2026, 11, 5), "106")
    roster.commit()
    first = dept_service.fill_from_register(roster, tenant_id=TESTCO_ID)
    roster.commit()
    second = dept_service.fill_from_register(roster, tenant_id=TESTCO_ID)
    roster.commit()
    roster.refresh(e)
    assert first.written == 1 and second.written == 0
    assert e.dept == "106"
