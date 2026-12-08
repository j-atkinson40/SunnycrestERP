"""An unknown employee id: a new hire, or a mis-read? — 2026-12-07.

⚠️ **THE RULE THAT CHANGED, AND WHY.** Payroll 3's identity check blocked a
week on ANY unknown id, to catch the collision that turned a real id into
12008. It was right about the danger and wrong about the population: a new
person's FIRST week of hours necessarily arrives before they have ever been
paid, so they are in no register, and the whole week was refused with payroll
due Wednesday. Measured on the real week-44 export — one person, Mariesa
Leopardi (#38), held all 25.

    mis-read      one id under two names · a name with a digit · id out of
                  range                              → still refuses the file
    new person    unknown id, plausible name, hours  → week imports, lines
                                                       HELD, the Focus asks
    name only     unknown id, no hours               → listed once, no question

⚠️ **THE MIS-READ CASES MUST STAY BLOCKING, AND THAT IS WHAT THESE TESTS ARE
REALLY FOR.** Relaxing a rule is the easy half; the hard half is proving the
thing it was built to catch still gets caught. `test_12008_still_refuses_the
_whole_file` is the one that would have to fail before any of this is wrong.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from app.services.payroll.hours_validation import (
    ABSOLUTE_ID_CEILING,
    NEW_ID_HEADROOM,
    id_is_plausible,
    name_is_plausible,
    validate_identity,
)


class _Line:
    def __init__(self, emp_id, name, hours, pay_type="REG"):
        self.emp_id, self.name, self.hours = emp_id, name, D(str(hours))
        self.pay_type = pay_type
        self.work_date = date(2026, 10, 26)


class _Parsed:
    """Stands in for a parse result, with only what `validate_identity` reads."""

    def __init__(self, lines, ambiguous=None):
        self.lines = lines
        self._ambiguous = ambiguous or {}

    @property
    def emp_ids(self):
        return {l.emp_id for l in self.lines}

    @property
    def names_by_emp(self):
        out = {}
        for l in self.lines:
            out.setdefault(l.emp_id, set()).add(l.name)
        return out

    @property
    def ambiguous_names(self):
        return self._ambiguous

    def hours_by_emp(self):
        out = {}
        for l in self.lines:
            out.setdefault(l.emp_id, {}).setdefault(l.pay_type, D("0"))
            out[l.emp_id][l.pay_type] += l.hours
        return out


KNOWN = {"1", "3", "12", "20", "35", "36"}


def _kinds(report):
    return {f.kind for f in report.findings}


def _blocking(report):
    return {f.kind for f in report.findings if f.blocking}


# ═══════════════════════════════ still a mis-read ════════════════════════

def test_12008_still_refuses_the_whole_file():
    """⚠️ **THE ONE THAT MATTERS.** The id this check was built for is far
    outside the range the company uses, so it reads as a collision rather than
    a new hire — and it must still stop the import."""
    parsed = _Parsed([_Line("12008", "Smith, Austin", 41.0)])
    report = validate_identity(parsed, known_emp_ids=KNOWN)
    assert "implausible_emp_id" in _blocking(report)
    assert not report.ok


def test_a_name_with_a_digit_in_it_refuses_the_file():
    """The collision put part of a number into the NAME column; a name is not
    a number."""
    parsed = _Parsed([_Line("37", "Davis, Patrick 008", 41.36)])
    report = validate_identity(parsed, known_emp_ids=KNOWN)
    assert "implausible_name" in _blocking(report)


def test_one_id_under_two_names_refuses_the_file():
    parsed = _Parsed([_Line("37", "Davis, Patrick", 20.0),
                      _Line("37", "Leopardi, Mariesa", 21.36)],
                     ambiguous={"37": {"Davis, Patrick", "Leopardi, Mariesa"}})
    report = validate_identity(parsed, known_emp_ids=KNOWN)
    assert "one_id_two_names" in _blocking(report)


@pytest.mark.parametrize("bad", ["0", "-4", "12008", "99999", "4A", ""])
def test_implausible_ids_are_refused(bad):
    assert not id_is_plausible(bad, KNOWN)


def test_a_tenant_with_no_roster_still_refuses_12008():
    """⚠️ A FIRST import has no top to measure from, so the range falls back to
    an absolute ceiling — which 12008 still fails. Refusing every id when
    nothing is known would make a tenant's first import impossible; accepting
    every id would make the check useless exactly when it is newest."""
    assert not id_is_plausible("12008", set())
    assert id_is_plausible("37", set())
    assert ABSOLUTE_ID_CEILING < 12008


# ═══════════════════════════════ a new person ════════════════════════════

def test_a_new_hire_with_hours_does_NOT_block_the_week():
    """⚠️ THE DEFECT BEING FIXED. Before today this was `blocking=True` and the
    whole file was refused."""
    parsed = _Parsed([_Line("37", "Davis, Patrick", 41.36)])
    report = validate_identity(parsed, known_emp_ids=KNOWN)
    assert report.ok, [f.kind for f in report.blocking]
    assert "new_person" in _kinds(report)


def test_the_new_person_finding_carries_what_the_Focus_needs_to_ask():
    """⚠️ Structured BESIDE the sentence, never instead of it — a surface that
    had to parse the name and hours back out of prose would make the wording
    load-bearing."""
    parsed = _Parsed([_Line("37", "Davis, Patrick", 41.36)])
    report = validate_identity(parsed, known_emp_ids=KNOWN)
    finding = next(f for f in report.findings if f.kind == "new_person")
    assert finding.data["people"] == [
        {"emp_id": "37", "name": "Davis, Patrick", "hours": "41.36"}]
    # And the sentence a person reads still names them.
    assert "Davis, Patrick" in finding.detail
    assert "41.36" in finding.detail
    assert "held" in finding.detail


def test_an_id_just_above_the_roster_is_a_plausible_new_hire():
    """Payentry numbers sequentially, so a real new employee lands just past
    the top. ⚠️ `NEW_ID_HEADROOM` is ASSUMED and says so where it is defined."""
    assert id_is_plausible(str(max(int(e) for e in KNOWN) + 1), KNOWN)
    assert id_is_plausible(str(max(int(e) for e in KNOWN) + NEW_ID_HEADROOM),
                           KNOWN)
    assert not id_is_plausible(
        str(max(int(e) for e in KNOWN) + NEW_ID_HEADROOM + 1), KNOWN)


# ═══════════════════════════════ in Payentry, no hours ═══════════════════

def test_a_name_only_row_is_listed_once_and_asks_nothing():
    """⚠️ Mariesa Leopardi (#38) on the real week-44 export: in Payentry, no
    hours, never paid. There is no decision to make about somebody with no
    hours, so the card says it once and asks nothing."""
    parsed = _Parsed([_Line("38", "Leopardi, Mariesa", 0)])
    report = validate_identity(parsed, known_emp_ids=KNOWN)
    assert report.ok
    assert "in_payentry_no_hours" in _kinds(report)
    assert "new_person" not in _kinds(report)
    finding = next(f for f in report.findings
                   if f.kind == "in_payentry_no_hours")
    assert finding.data["people"] == [
        {"emp_id": "38", "name": "Leopardi, Mariesa"}]
    assert "nothing is needed" in finding.detail


def test_the_two_unknown_cases_are_told_apart_by_HOURS_alone():
    """⚠️ A CONTROL. If the split were driven by anything else — a name
    pattern, an id range — both people below would land in the same bucket and
    the two tests above would still pass."""
    parsed = _Parsed([_Line("37", "Davis, Patrick", 41.36),
                      _Line("38", "Leopardi, Mariesa", 0)])
    report = validate_identity(parsed, known_emp_ids=KNOWN)
    assert report.ok
    new = next(f for f in report.findings if f.kind == "new_person")
    listed = next(f for f in report.findings
                  if f.kind == "in_payentry_no_hours")
    assert [p["emp_id"] for p in new.data["people"]] == ["37"]
    assert [p["emp_id"] for p in listed.data["people"]] == ["38"]


def test_a_known_employee_produces_no_finding_at_all():
    """The control on the whole check: somebody on the roster is not news."""
    parsed = _Parsed([_Line("12", "Smith, Austin", 38.68)])
    report = validate_identity(parsed, known_emp_ids=KNOWN)
    assert report.findings == []


@pytest.mark.parametrize("name,ok", [
    ("Davis, Patrick", True), ("O'Brien, Síle", True), ("de la Cruz, Ana", True),
    ("Davis 2, Patrick", False), ("12008", False), ("", False)])
def test_name_plausibility(name, ok):
    assert name_is_plausible(name) is ok


# ═══════════════════ admitting them releases the held hours ══════════════

from sqlalchemy import text                                   # noqa: E402

from app.models.payroll_report import (                       # noqa: E402
    PayrollHoursLine,
    PayrollReportEmployee,
    PayrollWeek,
    PayrollWeekLine,
)
from app.services.payroll import new_person                   # noqa: E402
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture  # noqa: E402

_canonical_tenant = make_canonical_tenant_fixture()

WEEK_END = date(2026, 10, 31)
NEW_ID = "41"


@pytest.fixture
def db():
    from app.database import SessionLocal

    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


@pytest.fixture(autouse=True)
def clean():
    from app.database import SessionLocal

    def wipe():
        s = SessionLocal()
        try:
            week = (s.query(PayrollWeek)
                    .filter(PayrollWeek.tenant_id == TESTCO_ID,
                            PayrollWeek.week_end_date == WEEK_END).first())
            if week:
                s.query(PayrollWeekLine).filter(
                    PayrollWeekLine.week_id == week.id).delete(
                        synchronize_session=False)
                s.delete(week)
            from app.models.payroll_report import PayrollHoursImport
            s.query(PayrollHoursLine).filter(
                PayrollHoursLine.tenant_id == TESTCO_ID,
                PayrollHoursLine.week_end_date == WEEK_END).delete(
                    synchronize_session=False)
            s.query(PayrollHoursImport).filter(
                PayrollHoursImport.tenant_id == TESTCO_ID,
                PayrollHoursImport.week_end_date == WEEK_END,
                PayrollHoursImport.filename == "held.pdf").delete(
                    synchronize_session=False)
            s.query(PayrollReportEmployee).filter(
                PayrollReportEmployee.tenant_id == TESTCO_ID,
                PayrollReportEmployee.payentry_file_number == NEW_ID).delete(
                    synchronize_session=False)
            s.commit()
        finally:
            s.close()

    wipe()
    yield
    wipe()


def _held_week(db):
    """A week whose figures exist, plus one person's hours HELD off it."""
    from app.models.payroll_report import PayrollHoursImport

    week = PayrollWeek(tenant_id=TESTCO_ID, week_number=44,
                       week_end_date=WEEK_END, check_date=date(2026, 11, 5),
                       status="imported")
    db.add(week)
    # ⚠️ `import_id` is NOT NULL — a stored line always belongs to the batch
    # that read it, which is what makes a week's figures traceable back to a
    # file. The fixture carries a real batch rather than working around it.
    batch = PayrollHoursImport(
        tenant_id=TESTCO_ID, source_kind="employee_hours",
        file_sha256="f" * 64, filename="held.pdf", week_end_date=WEEK_END)
    db.add(batch)
    db.flush()
    for pay_type, hours in (("REG", D("40.00")), ("OT1", D("1.36"))):
        db.add(PayrollHoursLine(
            tenant_id=TESTCO_ID, import_id=batch.id, week_end_date=WEEK_END,
            emp_id=NEW_ID, name="Davis, Patrick", work_date=date(2026, 10, 26),
            pay_type=pay_type, hours=hours))
    db.flush()
    return week


def test_a_held_person_is_a_pending_question(db):
    _held_week(db)
    pending = new_person.pending_for_week(db, tenant_id=TESTCO_ID,
                                          week_end_date=WEEK_END)
    assert pending == [{"emp_id": NEW_ID, "name": "Davis, Patrick",
                        "hours": "41.36"}]


def test_their_hours_are_NOT_in_the_week_until_they_are_admitted(db):
    """⚠️ THE HOLD, ASSERTED. Raw lines stored, no week line — so no figure
    counts somebody nobody has confirmed."""
    week = _held_week(db)
    assert db.query(PayrollWeekLine).filter(
        PayrollWeekLine.week_id == week.id).count() == 0


def test_admitting_them_writes_the_week_line_and_clears_the_question(db):
    week = _held_week(db)
    result = new_person.admit(db, tenant_id=TESTCO_ID, emp_id=NEW_ID,
                              week_end_date=WEEK_END,
                              hire_date=date(2026, 10, 20))
    assert result.week_lines_written == 1
    assert result.hours_released == "41.36"

    line = (db.query(PayrollWeekLine)
            .filter(PayrollWeekLine.week_id == week.id).one())
    assert line.reg_hrs == D("40.00")
    assert line.ot_hrs == D("1.36")

    # ⚠️ The question goes because the CONDITION went, not because anything
    # marked it answered.
    assert new_person.pending_for_week(
        db, tenant_id=TESTCO_ID, week_end_date=WEEK_END) == []


def test_a_union_job_records_the_join_date_the_probation_runs_from(db):
    _held_week(db)
    new_person.admit(db, tenant_id=TESTCO_ID, emp_id=NEW_ID,
                     week_end_date=WEEK_END, hire_date=date(2026, 10, 20),
                     is_union_member=True)
    emp = (db.query(PayrollReportEmployee)
           .filter(PayrollReportEmployee.tenant_id == TESTCO_ID,
                   PayrollReportEmployee.payentry_file_number == NEW_ID).one())
    assert emp.is_union_member is True
    # ⚠️ Defaults to the hire date rather than being left null — probation has
    # to run from something, and a null would make the end date unanswerable.
    assert emp.union_join_date == date(2026, 10, 20)
    assert emp.hire_date == date(2026, 10, 20)


def test_a_non_union_job_records_no_join_date(db):
    """The control: a union join date on everybody would satisfy the test
    above and be wrong."""
    _held_week(db)
    new_person.admit(db, tenant_id=TESTCO_ID, emp_id=NEW_ID,
                     week_end_date=WEEK_END, hire_date=date(2026, 10, 20))
    emp = (db.query(PayrollReportEmployee)
           .filter(PayrollReportEmployee.tenant_id == TESTCO_ID,
                   PayrollReportEmployee.payentry_file_number == NEW_ID).one())
    assert emp.is_union_member is False
    assert emp.union_join_date is None


def test_admitting_somebody_with_nothing_held_is_refused(db):
    _held_week(db)
    with pytest.raises(ValueError, match="no stored hours"):
        new_person.admit(db, tenant_id=TESTCO_ID, emp_id="999",
                         week_end_date=WEEK_END)


def test_admitting_twice_does_not_double_the_hours(db):
    week = _held_week(db)
    new_person.admit(db, tenant_id=TESTCO_ID, emp_id=NEW_ID,
                     week_end_date=WEEK_END)
    second = new_person.admit(db, tenant_id=TESTCO_ID, emp_id=NEW_ID,
                              week_end_date=WEEK_END)
    assert second.week_lines_written == 0
    assert db.query(PayrollWeekLine).filter(
        PayrollWeekLine.week_id == week.id).count() == 1


def test_a_person_with_no_hours_is_never_a_pending_question(db):
    """⚠️ Mariesa Leopardi's case. Listed by the import's finding, never a
    question — there is no decision to make about somebody who worked
    nothing."""
    _held_week(db)
    from app.models.payroll_report import PayrollHoursImport
    batch = (db.query(PayrollHoursImport)
             .filter(PayrollHoursImport.tenant_id == TESTCO_ID,
                     PayrollHoursImport.week_end_date == WEEK_END).first())
    db.add(PayrollHoursLine(
        tenant_id=TESTCO_ID, import_id=batch.id, week_end_date=WEEK_END,
        emp_id="42", name="Leopardi, Mariesa", work_date=date(2026, 10, 26),
        pay_type="REG", hours=D("0")))
    db.flush()
    ids = [p["emp_id"] for p in new_person.pending_for_week(
        db, tenant_id=TESTCO_ID, week_end_date=WEEK_END)]
    assert ids == [NEW_ID]
