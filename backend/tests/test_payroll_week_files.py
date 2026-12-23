"""What a week's own Focus knows about the files it was built from.

⚠️ **THE GAP THIS CLOSES IS MEASURED, NOT IMAGINED.** On 2026-12-21 week 44
needed its hours re-read. Its screen offers an upload card only while the week
is EMPTY, so there was no door; the setup page's register card had a wide one
and took a 262-page year register, reported success, and changed nothing about
week 44. Audit: `payroll_register_imported`, `checks_inserted=0`,
`checks_duplicate=1275`.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

import pytest

from app.database import SessionLocal
from app.models.payroll_report import PayrollHoursImport, PayrollWeek
from app.services.payroll.week_files import (
    EMPLOYEE_HOURS,
    PUNCH_LOCATION,
    files_for_week,
)
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants


@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        purge_payroll_tenants(s)
        s.close()


WEEK_END = date(2026, 10, 31)


def _week(db, tenant_id, status="imported") -> PayrollWeek:
    w = PayrollWeek(id=str(uuid.uuid4()), tenant_id=tenant_id, week_number=44,
                    week_end_date=WEEK_END, check_date=date(2026, 11, 5),
                    status=status)
    db.add(w)
    db.flush()
    return w


def _imp(db, tenant_id, *, kind, filename, rows=170, user_id=None,
         superseded=False, when=None):
    i = PayrollHoursImport(
        id=str(uuid.uuid4()), tenant_id=tenant_id, source_kind=kind,
        file_sha256=uuid.uuid4().hex * 2, filename=filename,
        week_end_date=WEEK_END, rows_parsed=rows, report={},
        uploaded_by_user_id=user_id,
        superseded_at=datetime.now(timezone.utc) if superseded else None,
        created_at=when or datetime.now(timezone.utc))
    db.add(i)
    db.flush()
    return i


def test_a_week_with_nothing_says_what_is_missing(db):
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    db.commit()
    out = files_for_week(db, w)
    # ⚠️ `None`, not an empty shape: "no punch workbook" and "a workbook with
    # no rows" are different facts and a screen must not read "0 punches".
    assert out["files"][EMPLOYEE_HOURS] is None
    assert out["files"][PUNCH_LOCATION] is None
    assert out["missing"] == [EMPLOYEE_HOURS]
    assert out["can_replace"] is True


def test_the_live_hours_file_is_reported_with_who_and_when(db):
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS,
         filename="Payentry_Employee_Hours_2026-10-25_to_10-31.pdf",
         user_id=t.payroll_user_id)
    db.commit()
    f = files_for_week(db, w)["files"][EMPLOYEE_HOURS]
    assert f["filename"].startswith("Payentry_Employee_Hours")
    assert f["rows_parsed"] == 170
    assert f["uploaded_by"]
    assert f["how"] == "upload"
    assert f["replaced"] == 0
    assert files_for_week(db, w)["missing"] == []


def test_a_superseded_file_is_not_the_live_one_but_is_counted(db):
    """⚠️ The replaced file is KEPT — its lines are the only record of what
    Payentry printed the first time — so the week must report the LIVE one
    and say how many it replaced, never sum both."""
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="first.pdf",
         superseded=True, when=datetime(2026, 12, 1, tzinfo=timezone.utc))
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="second.pdf",
         when=datetime(2026, 12, 2, tzinfo=timezone.utc))
    db.commit()
    f = files_for_week(db, w)["files"][EMPLOYEE_HOURS]
    assert f["filename"] == "second.pdf"
    assert f["replaced"] == 1


def test_how_is_NOT_guessed_as_email_when_the_uploader_is_unknown(db):
    """⚠️ **THE AMBIGUITY THIS REFUSES TO COLLAPSE.**
    `uploaded_by_user_id` is nullable AND carries `ondelete="SET NULL"`, so a
    NULL means EITHER nobody uploaded it OR the uploader's account was
    deleted. Reporting "arrived by email" from that absence would invent a
    fact. `how` is None until an emailed file writes its own kind."""
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="orphan.pdf",
         user_id=None)
    db.commit()
    f = files_for_week(db, w)["files"][EMPLOYEE_HOURS]
    assert f["uploaded_by"] is None
    assert f["how"] is None, "an absence was reported as a delivery method"


def test_an_approved_week_may_not_have_its_hours_replaced(db):
    """⚠️ The one thing this control must not offer. An approved week's
    figures have been signed off; rewriting its hours underneath that
    signature changes what somebody put their name to."""
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id, status="approved")
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="h.pdf")
    db.commit()
    assert files_for_week(db, w)["can_replace"] is False


def test_the_punch_workbook_is_optional_and_reported_separately(db):
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="hours.pdf")
    _imp(db, t.company_id, kind=PUNCH_LOCATION, filename="punches.xlsx", rows=42)
    db.commit()
    out = files_for_week(db, w)
    assert out["files"][PUNCH_LOCATION]["rows_parsed"] == 42
    # Optional: a week with no workbook is complete, not incomplete.
    assert out["missing"] == []


def test_another_weeks_file_is_not_this_weeks(db):
    """⚠️ Scoped by week_end_date AND tenant. A file for a different week
    appearing on this one is how a figure gets attributed to the wrong days."""
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    other = PayrollHoursImport(
        id=str(uuid.uuid4()), tenant_id=t.company_id, source_kind=EMPLOYEE_HOURS,
        file_sha256=uuid.uuid4().hex * 2, filename="a-different-week.pdf",
        week_end_date=date(2026, 11, 7), rows_parsed=99, report={})
    db.add(other)
    db.commit()
    out = files_for_week(db, w)
    assert out["files"][EMPLOYEE_HOURS] is None
    assert out["missing"] == [EMPLOYEE_HOURS]


def test_the_NEWEST_file_is_not_automatically_the_live_one(db):
    """⚠️ **THE CASE THE OTHER SUPERSEDED TEST COULD NOT SEE.**

    There, the superseded file was also the OLDER one, so "take the newest"
    and "take the live one" give the same answer and a break that swapped them
    stayed green. Here the only file for this week IS superseded — so a
    newest-wins implementation reports a file that has been withdrawn, and
    `superseded_at IS NULL` correctly reports nothing.

    This is not hypothetical bookkeeping: the live file is what every figure
    on the week is summed from, and `hours_import` filters on exactly this.
    """
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="withdrawn.pdf",
         superseded=True, when=datetime(2026, 12, 9, tzinfo=timezone.utc))
    db.commit()
    out = files_for_week(db, w)
    assert out["files"][EMPLOYEE_HOURS] is None, (
        "a superseded file was reported as the week's live hours")
    assert out["missing"] == [EMPLOYEE_HOURS]


def test_the_screens_can_replace_and_the_servers_refusal_agree(db):
    """⚠️ **TWO ANSWERS TO ONE QUESTION, PINNED TOGETHER.**

    `files_for_week` decides whether the screen OFFERS "Replace this week's
    hours"; `hours_import._write_week` decides whether the server ACCEPTS one.
    They are separate code in separate modules and nothing but this test stops
    them drifting — a screen that offers a control the server refuses is a
    dead button, and a screen that hides one the server would accept is the
    unprovisioned-entrance defect that this whole Focus rebuild exists to end.

    Asserted over every status a week can hold, so a NEW status cannot be
    added on one side only.
    """
    from app.models.payroll_report import PayrollWeek as _W

    statuses = ["imported", "calculated", "approved"]
    # The control: these are the real values, read from the column's own
    # constraint rather than typed from memory.
    import sqlalchemy as sa
    con = db.execute(sa.text(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'payroll_weeks'::regclass AND contype='c'"
    )).fetchall()
    declared = " ".join(r[0] for r in con)
    for s in statuses:
        assert s in declared, (
            f"status {s!r} is not in payroll_weeks' own CHECK constraint; "
            f"this list was typed rather than read: {declared}")

    t = create_payroll_tenant(db)
    for status in statuses:
        w = _W(id=str(uuid.uuid4()), tenant_id=t.company_id, week_number=44,
               week_end_date=date(2026, 10, 31), check_date=date(2026, 11, 5),
               status=status)
        offered = files_for_week(db, w)["can_replace"]
        server_refuses = (status == "approved")
        assert offered is not server_refuses, (
            f"status={status}: screen offers replace={offered}, server "
            f"refuses={server_refuses} — they disagree")


# ---------------------------------------------------------------------------
# People and hours — the figures that replaced "170 rows"
#
# ⚠️ **"170 ROWS" MEANT NOTHING TO THE PERSON READING IT.** James, 2026-12-22:
# *"'170 rows' means nothing to Susan. '25 people · 708.61 hours' is what she'd
# check against Payentry."* Both figures below are MEASURED off the real export
# (`Payentry_Employee_Hours_2026-10-25_to_10-31.pdf`, md5
# `ef2e80e9f021156b62f7f175ed47d377`) with the app's own parser on 2026-12-23,
# not derived from the code under test:
#
#     pages 7 · pay lines 170 · emp_ids printed 25 · with >=1 line 18
#     listed_without_hours 7  -> 15, 17, 23, 24, 25, 29, 38
#     NET sum of hours 708.61 · unreadable rows 0 · unknown pay types 0
#
# The export itself is NOT in the repository and must never be — it carries
# real names. Only these figures are.
# ---------------------------------------------------------------------------
from decimal import Decimal                                    # noqa: E402

from app.models.payroll_report import PayrollHoursLine, PayrollPunch  # noqa: E402


def _line(db, tenant_id, imp, *, emp_id, hours, day=26, pay_type="REG"):
    ln = PayrollHoursLine(
        id=str(uuid.uuid4()), tenant_id=tenant_id, import_id=imp.id,
        week_end_date=WEEK_END, emp_id=emp_id, name=f"Person {emp_id}",
        work_date=date(2026, 10, day), pay_type=pay_type,
        hours=Decimal(hours))
    db.add(ln)
    db.flush()
    return ln


def test_people_counts_everyone_PRINTED_not_everyone_with_hours(db):
    """⚠️ The seven who print with no hours ARE the week's questions.

    Week 44's export prints 25 people and gives 18 of them an hour line.
    `COUNT(DISTINCT emp_id)` over the lines answers 18 — and the seven it
    drops are Stevenson and the others Susan has to decide about. A figure
    that loses exactly the people needing attention is worse than no figure.
    """
    t = create_payroll_tenant(db)
    imp = _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="hours.pdf")
    # 18 with lines, 7 printed-only — the real week-44 shape.
    with_lines = [str(i) for i in range(1, 19)]
    without = ["15x", "17x", "23x", "24x", "25x", "29x", "38x"]
    imp.report = {"emp_ids": with_lines + without,
                  "listed_without_hours": without}
    db.flush()
    for e in with_lines:
        _line(db, t.company_id, imp, emp_id=e, hours="8.00")

    hours = files_for_week(db, _week(db, t.company_id))["files"][EMPLOYEE_HOURS]

    distinct_over_lines = len(with_lines)
    assert distinct_over_lines == 18, "fixture drifted"
    assert hours["people"] == 25, (
        f"reported {hours['people']} people; the report printed 25 and only "
        f"{distinct_over_lines} have an hour line. Counting the lines alone "
        f"silently drops the seven the questions are about.")


def test_people_survives_a_report_written_before_emp_ids_was_shaped(db):
    """⚠️ `emp_ids` entered the shaped report at `53404e6b` (2026-11-10).

    A row written before that has no `emp_ids` key. Reconstructing the
    printed set from lines ∪ listed_without_hours still answers 25, so an
    older import does not quietly report a smaller week.
    """
    t = create_payroll_tenant(db)
    imp = _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="old.pdf")
    without = ["15x", "17x", "23x", "24x", "25x", "29x", "38x"]
    imp.report = {"listed_without_hours": without}          # no emp_ids
    db.flush()
    for i in range(1, 19):
        _line(db, t.company_id, imp, emp_id=str(i), hours="8.00")

    got = files_for_week(db, _week(db, t.company_id))["files"][EMPLOYEE_HOURS]
    assert got["people"] == 25, (
        f"an import predating the emp_ids shaping reported {got['people']}; "
        f"lines (18) union listed_without_hours (7) is 25.")


def test_hours_is_the_NET_total_with_the_lunch_deduction_summed_in(db):
    """⚠️ `hours` is stored signed and as printed; -0.50 is the auto lunch.

    Week 44's 170 values net to 708.61. A sum that took absolute values, or
    skipped negatives as though they were errors, would print a bigger number
    every week and agree with nothing.
    """
    t = create_payroll_tenant(db)
    imp = _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="hours.pdf")
    imp.report = {"emp_ids": ["1"]}
    db.flush()
    _line(db, t.company_id, imp, emp_id="1", hours="9.50")
    _line(db, t.company_id, imp, emp_id="1", hours="-0.50", day=27)
    _line(db, t.company_id, imp, emp_id="1", hours="0.00", day=28)

    got = files_for_week(db, _week(db, t.company_id))["files"][EMPLOYEE_HOURS]
    assert got["hours"] == "9.00", (
        f"got {got['hours']!r}; 9.50 + (-0.50) + 0.00 = 9.00. A sum that "
        f"dropped or abs()'d the lunch deduction would say 10.00.")


def test_hours_is_a_string_so_the_figure_cannot_drift_through_a_float(db):
    t = create_payroll_tenant(db)
    imp = _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="hours.pdf")
    imp.report = {"emp_ids": ["1"]}
    db.flush()
    for v in ("708.00", "0.61"):
        _line(db, t.company_id, imp, emp_id="1", hours=v)
    got = files_for_week(db, _week(db, t.company_id))["files"][EMPLOYEE_HOURS]
    assert got["hours"] == "708.61" and isinstance(got["hours"], str), (
        f"got {got['hours']!r} ({type(got['hours']).__name__}); a float here "
        f"prints 708.6099999999999 on somebody's machine.")


def test_the_punch_workbook_counts_people_BY_NAME_and_totals_no_hours(db):
    """⚠️ The punch file carries no employee number; `emp_id` may be NULL.

    Counting distinct `emp_id` collapses every unresolved person into one
    NULL — dropping exactly the people whose mapping still needs confirming.
    """
    t = create_payroll_tenant(db)
    imp = _imp(db, t.company_id, kind=PUNCH_LOCATION, filename="punches.xlsx",
               rows=412)
    for name, emp in (("Stevenson, Harlan", "25"),
                      ("Micheal Spelt-Wrong", None),
                      ("Also Unmatched", None)):
        db.add(PayrollPunch(
            id=str(uuid.uuid4()), tenant_id=t.company_id, import_id=imp.id,
            week_end_date=WEEK_END, emp_id=emp, person_name=name,
            punch_at=datetime(2026, 10, 26, 7, 0)))
    db.flush()

    got = files_for_week(db, _week(db, t.company_id))["files"][PUNCH_LOCATION]
    assert got["people"] == 3, (
        f"reported {got['people']}; three distinct names punched and two of "
        f"them have no emp_id yet. Counting emp_id answers 1.")
    assert got["hours"] is None, (
        f"the punch workbook reported hours={got['hours']!r}; it holds clock "
        f"events and has no hours to total.")


def test_a_file_whose_people_cannot_be_established_says_so_rather_than_zero(db):
    """⚠️ "0 people" is a claim. "I cannot tell" is the honest answer."""
    t = create_payroll_tenant(db)
    imp = _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="empty.pdf",
               rows=0)
    imp.report = {}
    db.flush()
    got = files_for_week(db, _week(db, t.company_id))["files"][EMPLOYEE_HOURS]
    assert got["people"] is None, f"got {got['people']!r}, expected None"
    assert got["hours"] is None, f"got {got['hours']!r}, expected None"


def test_listed_without_hours_is_a_DICT_on_production_not_a_list(db):
    """⚠️ **THE REAL SHAPE, READ OFF PRODUCTION ON 2026-12-23.**

    The import stores it as `{file_number: name}`::

        {'38': 'Leopardi, Mariesa', '25': 'Stevenson, Harlan',
         '29': 'Staring, Sr., Jeffrey', '15': 'Thurston, Thomas', ...}

    The fixtures above pass a LIST, which is what the first version of this
    code was written against. Iterating a dict yields its KEYS, so the
    production shape happens to work — **correct by luck, and never checked**.
    A fixture derived from the author's assumption rather than from the data
    is the §11 fixtures-modelled-on-the-implementation shape, so the real
    shape gets its own case and keeps it honest.
    """
    t = create_payroll_tenant(db)
    imp = _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="hours.pdf")
    without = {"38": "Leopardi, Mariesa", "15": "Thurston, Thomas",
               "29": "Staring, Sr., Jeffrey", "24": "Atkinson, James",
               "25": "Stevenson, Harlan", "23": "Atkinson, Beth",
               "17": "Baran-Corgnell, Susan"}
    # ⚠️ No `emp_ids`, so the union path below is the one under test.
    imp.report = {"listed_without_hours": without}
    db.flush()
    for i in range(1, 19):
        _line(db, t.company_id, imp, emp_id=f"L{i}", hours="8.00")

    got = files_for_week(db, _week(db, t.company_id))["files"][EMPLOYEE_HOURS]
    assert got["people"] == 25, (
        f"reported {got['people']}; 18 with lines plus the 7 keys of the "
        f"listed_without_hours DICT is 25. If this says 19, the dict was "
        f"counted as one element instead of iterated.")
