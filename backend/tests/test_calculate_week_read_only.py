"""Displaying a week must not change what is stored about it.

James, 2026-12-10, after the defect was measured: *"anything that only displays
must not change stored data."* And the ruling this file enforces:

  - *"persist=False must have no side effects at all: no delete, no insert, no
    update. Compute in memory only."*
  - *"Whatever reads 'prior history' selects weeks strictly before this week
    (week_end < this week's week_end), so the week's own stored rows can never
    be read as its history, whether or not they exist."*

⚠️ **THE DEFECT.** `calculate_week` ran
`DELETE FROM payroll_week_results WHERE week_id = …` OUTSIDE the `if persist:`
guard that controls the re-insert. `week_focus` calls
`calculate_week(..., persist=False)` on EVERY open of the weekly-payroll Focus,
deliberately, to recompute findings read-only. So reading the Focus destroyed
the week's stored results and wrote nothing back — measured as 3 rows before and
0 after, surviving a commit and a fresh session.

⚠️ **AND REPORTS READ STORED RESULTS BY DESIGN**, which is what turned a silent
delete into a user-visible one: `_rows_from_stored` says *"Reports read STORED
results, never recompute"*, so `weekly_dues_detail` returned no rows and the dues
line disappeared from Susan's note the first time she opened her week. It is also
why the week-44 walk's dues assertion had been intermittent for days.

⚠️ **THE DELETE WAS NEVER WHAT PROTECTED THE AGGREGATE IT CLAIMED TO.** Its
comment said it stopped a recalculation seeing its own previous output as prior
history. `_resolve_initiation_fees` has always filtered
`PayrollWeek.week_end_date < week.week_end_date`. `test_history_is_defined_by_the_date`
below pins that filter directly, so the property survives whether or not anyone
remembers why the delete went.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.models.payroll_report import (
    PayrollHoursImport, PayrollHoursLine, PayrollWeek, PayrollWeekLine,
)
from app.services.payroll import service as payroll_service
from app.services.payroll import week_focus as wf
from tests._payroll_switch import payroll_switch
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants

WEEK_END = date(2026, 11, 21)
PRIOR_END = date(2026, 11, 14)
CHECK_DATE = date(2026, 11, 26)
MEMBERS = {"8101": "Staring", "8102": "Leopardi"}


@pytest.fixture(scope="module")
def tenant():
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        purge_payroll_tenants(db)
        yield create_payroll_tenant(db, members=MEMBERS)
    finally:
        purge_payroll_tenants(db)
        db.close()


def _make_week(db, tenant, *, end: date, number: int) -> PayrollWeek:
    imp = PayrollHoursImport(
        id=str(uuid.uuid4()), tenant_id=tenant.company_id,
        source_kind="employee_hours", file_sha256=uuid.uuid4().hex * 2,
        filename=f"ro-{number}.pdf", week_end_date=end,
        rows_parsed=len(MEMBERS), report={})
    db.add(imp); db.flush()
    wk = PayrollWeek(id=str(uuid.uuid4()), tenant_id=tenant.company_id,
                     week_number=number, week_end_date=end,
                     check_date=CHECK_DATE, status="imported")
    db.add(wk); db.flush()
    for fn in MEMBERS:
        db.add(PayrollWeekLine(id=str(uuid.uuid4()), week_id=wk.id,
                               employee_id=tenant.employee_ids[fn],
                               reg_hrs=D("40.00"), ot_hrs=D("0.00")))
        db.add(PayrollHoursLine(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id, import_id=imp.id,
            week_end_date=end, emp_id=fn, name=MEMBERS[fn], work_date=end,
            pay_type="REG", hours=D("8.00")))
    db.commit()
    return wk


@pytest.fixture
def week(tenant):
    """One calculated week, rebuilt per test so no test inherits another's rows."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text(
            "DELETE FROM payroll_week_results WHERE week_id IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"),
            {"t": tenant.company_id})
        db.execute(text(
            "DELETE FROM payroll_week_lines WHERE week_id IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"),
            {"t": tenant.company_id})
        db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"),
                   {"t": tenant.company_id})
        db.execute(text("DELETE FROM payroll_hours_lines WHERE tenant_id=:t"),
                   {"t": tenant.company_id})
        db.execute(text("DELETE FROM payroll_hours_imports WHERE tenant_id=:t"),
                   {"t": tenant.company_id})
        db.commit()
        wk = _make_week(db, tenant, end=WEEK_END, number=47)
        payroll_service.calculate_week(db, wk)
        db.commit()
        wid = wk.id
    finally:
        db.close()
    yield wid


def _rows(wid):
    """Count AND values, from a FRESH session every time.

    ⚠️ Reading through the session under test would show its pending state;
    the claim is about what is STORED, so each read opens its own session.
    """
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        return sorted(
            (r[0], r[1])
            for r in db.execute(text(
                # ⚠️ The COLUMN is `values` — the model attribute is
                # `values_json` and maps to it — and `values` is a reserved
                # word, so it is quoted. Reading the model's name here found
                # nothing and said the column did not exist.
                'SELECT employee_id, "values"::text FROM payroll_week_results '
                "WHERE week_id=:w"), {"w": wid}).all()
        )
    finally:
        db.close()


@pytest.fixture
def switch(tenant):
    with payroll_switch(tenant.company_id, True):
        yield


# ── persist=False changes nothing ──────────────────────────────────────────


def test_opening_the_focus_twice_changes_no_stored_row(week, switch):
    """⚠️ **THE REGRESSION, AND IT IS ABOUT VALUES, NOT ONLY COUNT.** A delete
    followed by an identical re-insert would keep the count and still be a
    write; comparing the `values_json` of every row catches that."""
    from app.database import SessionLocal

    before = _rows(week)
    assert len(before) == len(MEMBERS), f"the fixture stored nothing: {before}"

    db = SessionLocal()
    try:
        wk = db.query(PayrollWeek).filter(PayrollWeek.id == week).one()
        wf.week_focus(db, wk)
        after_one = _rows(week)
        wf.week_focus(db, wk)
        after_two = _rows(week)
        db.commit()
    finally:
        db.close()

    assert after_one == before, "the first open changed stored rows"
    assert after_two == before, "the second open changed stored rows"
    # ⚠️ And in a session that never saw the opens at all.
    assert _rows(week) == before, "the change surfaced only after commit"


def test_a_read_only_calculate_writes_nothing(week, switch):
    """`persist=False` directly, not through the Focus — the narrower claim."""
    from app.database import SessionLocal

    before = _rows(week)
    db = SessionLocal()
    try:
        wk = db.query(PayrollWeek).filter(PayrollWeek.id == week).one()
        status_before, calc_before = wk.status, wk.calculated_at
        payroll_service.calculate_week(db, wk, persist=False)
        # No insert, no delete, and no UPDATE either: the ruling says all three.
        assert wk.status == status_before
        assert wk.calculated_at == calc_before
        db.commit()
    finally:
        db.close()
    assert _rows(week) == before


def test_the_dues_report_still_has_rows_after_the_focus_is_opened(week, switch):
    """⚠️ **THE USER-VISIBLE HALF.** Reports read STORED results, so an emptied
    table is a dues line that disappears from Susan's note. This asserts the
    thing she would have noticed, not the table."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        wk = db.query(PayrollWeek).filter(PayrollWeek.id == week).one()
        before = len(payroll_service.build_report(db, wk, "weekly_dues_detail").rows or ())
        assert before == len(MEMBERS), f"the fixture's report is empty: {before}"
        wf.week_focus(db, wk)
        after = len(payroll_service.build_report(db, wk, "weekly_dues_detail").rows or ())
    finally:
        db.close()
    assert after == before, (
        "opening the Focus emptied the dues report — this is the defect, and "
        "it is what took the dues line off the note")


# ── persist=True still replaces ────────────────────────────────────────────


def test_a_persisting_calculate_still_replaces_the_rows(week, switch):
    """⚠️ The control that the fix did not simply stop writing. The hours are
    changed, so a replacement is distinguishable from a no-op."""
    from app.database import SessionLocal

    before = _rows(week)
    db = SessionLocal()
    try:
        wk = db.query(PayrollWeek).filter(PayrollWeek.id == week).one()
        line = db.execute(text(
            "SELECT id FROM payroll_week_lines WHERE week_id=:w LIMIT 1"),
            {"w": week}).scalar()
        db.execute(text("UPDATE payroll_week_lines SET reg_hrs=80 WHERE id=:i"),
                   {"i": line})
        db.commit()
        payroll_service.calculate_week(db, wk)
        db.commit()
    finally:
        db.close()

    after = _rows(week)
    assert len(after) == len(before) == len(MEMBERS), (
        f"replacement duplicated or dropped rows: {len(before)} -> {len(after)}")
    assert after != before, (
        "the hours doubled and the stored figures did not move — the "
        "persisting path has stopped writing")


# ── history is defined by the date, not by a delete ────────────────────────


def test_history_is_defined_by_the_date(tenant, week, switch):
    """⚠️ **THE PROPERTY THE DELETE WAS CLAIMED TO PROVIDE, PINNED DIRECTLY.**

    James: *"history should be defined explicitly as earlier weeks only, rather
    than relying on this week's rows having been deleted."* So what this week
    reports must be the same whether or not its OWN stored rows are present.

    ⚠️ **AND THE FIRST VERSION OF THIS TEST COULD NOT TELL.** It compared only
    FLAGS, on a fixture whose members have `initiation_fee_due = False` — so
    the history query never engaged and removing the
    `week_end_date < week_end_date` filter left it green. Caught by
    break-testing the filter, which is the one thing that would have been
    missed by reading. It now turns the fee on and compares the fee itself,
    which is what the query actually decides.
    """
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        db.execute(text(
            "UPDATE payroll_report_employees SET initiation_fee_due = true "
            "WHERE tenant_id=:t"), {"t": tenant.company_id})
        db.commit()
        wk = db.query(PayrollWeek).filter(PayrollWeek.id == week).one()

        assert _rows(week), "the fixture has no stored rows, so this proves nothing"
        with_rows = payroll_service.calculate_week(db, wk, persist=False)
        fees_with = sorted(str(r.result.initiation_fee) for r in with_rows.rows)
        flags_with = sorted(f.code for f in (with_rows.flags or ()))

        # ⚠️ NON-ZERO CONTROL. If no fee is charged either way, the comparison
        # below is between two empty hands.
        assert any(D(f) > 0 for f in fees_with), (
            f"no initiation fee is owed at all, so this cannot detect the "
            f"week's own rows being read as its history: {fees_with}")

        db.execute(text("DELETE FROM payroll_week_results WHERE week_id=:w"),
                   {"w": week})
        db.commit()
        assert not _rows(week), "the control delete did not take"

        without = payroll_service.calculate_week(db, wk, persist=False)
        fees_without = sorted(str(r.result.initiation_fee) for r in without.rows)
        flags_without = sorted(f.code for f in (without.flags or ()))
    finally:
        db.close()

    assert fees_with == fees_without, (
        f"the week's own stored rows changed the initiation fee it charges: "
        f"{fees_with} with rows, {fees_without} without — something is reading "
        f"this week as its own history")
    assert flags_with == flags_without, (
        f"the week's own stored rows changed its flags: {flags_with} vs "
        f"{flags_without}")


def test_an_earlier_week_IS_history_and_a_later_one_is_not(tenant, switch):
    """The other half: the filter must still SEE genuinely earlier weeks.

    ⚠️ Without this, `week_end_date < week_end_date` could be narrowed to
    something that matches nothing and every test above would still pass —
    the initiation fee would then be charged twice and nothing would say so.
    """
    from app.database import SessionLocal
    from app.models.payroll_report import PayrollReportEmployee

    db = SessionLocal()
    try:
        db.execute(text(
            "DELETE FROM payroll_week_results WHERE week_id IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"),
            {"t": tenant.company_id})
        db.execute(text(
            "DELETE FROM payroll_week_lines WHERE week_id IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"),
            {"t": tenant.company_id})
        db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"),
                   {"t": tenant.company_id})
        db.execute(text("DELETE FROM payroll_hours_lines WHERE tenant_id=:t"),
                   {"t": tenant.company_id})
        db.execute(text("DELETE FROM payroll_hours_imports WHERE tenant_id=:t"),
                   {"t": tenant.company_id})
        db.execute(text(
            "UPDATE payroll_report_employees SET initiation_fee_due = true "
            "WHERE tenant_id=:t"), {"t": tenant.company_id})
        db.commit()

        earlier = _make_week(db, tenant, end=PRIOR_END, number=46)
        later = _make_week(db, tenant, end=WEEK_END, number=47)

        # The LATER week alone: no earlier results exist, so the fee is owed.
        first = payroll_service.calculate_week(db, later, persist=False)
        owed_before = sum(1 for r in first.rows if r.result.initiation_fee > 0)
        assert owed_before == len(MEMBERS), (
            f"the fee should be owed with no prior week: {owed_before}")

        # Now give the EARLIER week stored results. It is history, so the fee
        # is no longer owed on the later one.
        payroll_service.calculate_week(db, earlier)
        db.commit()
        second = payroll_service.calculate_week(db, later, persist=False)
        owed_after = sum(1 for r in second.rows if r.result.initiation_fee > 0)
    finally:
        db.close()

    assert owed_after == 0, (
        f"an earlier week's results were not treated as history: "
        f"{owed_after} member(s) still charged the fee")


# ── the open-week line, across every status the schema permits ────────────


#: ⚠️ **READ OFF THE CHECK CONSTRAINT, NOT TYPED.** The branch removed from
#: `_payroll_week_open_condition` named two statuses that are not writable;
#: writing a third list by hand is how that happens again. These are the only
#: values `ck_payroll_week_status` admits.
REAL_STATUSES = ("imported", "calculated", "approved")


def test_the_check_constraint_still_admits_exactly_these(tenant):
    """The control for the parametrize below: if a fourth status is added, this
    fails and the author has to decide what the open-week line does with it."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        ddl = db.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname='ck_payroll_week_status'")).scalar()
    finally:
        db.close()
    assert ddl, "the constraint is gone — the statuses are no longer bounded"
    for st in REAL_STATUSES:
        assert f"'{st}'" in ddl, f"{st} is no longer permitted: {ddl}"
    import re
    found = set(re.findall(r"'([a-z_]+)'::character varying", ddl))
    assert found == set(REAL_STATUSES), (
        f"the permitted statuses have changed: {sorted(found)}")


@pytest.mark.parametrize("status", REAL_STATUSES)
def test_the_open_week_line_is_silent_once_the_week_row_exists(
    tenant, switch, status, monkeypatch
):
    """⚠️ The branch removed on 2026-12-10 tested `status not in
    ("awaiting_hours", "created")`. Since neither is writable, the line's real
    behaviour is "a row exists, so the hours arrived" — asserted here for every
    status that CAN exist, so the removal cannot have changed anything."""
    from app.database import SessionLocal
    from app.models.user import User
    from app.services.fragments import platform_defaults as pd
    from app.services.payroll import week_calendar

    db = SessionLocal()
    try:
        db.execute(text(
            "DELETE FROM payroll_week_results WHERE week_id IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"),
            {"t": tenant.company_id})
        db.execute(text(
            "DELETE FROM payroll_week_lines WHERE week_id IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"),
            {"t": tenant.company_id})
        db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"),
                   {"t": tenant.company_id})
        db.commit()
        u = db.query(User).filter(User.id == tenant.payroll_user_id).one()

        # The CURRENT payroll week, resolved the way the fragment resolves it —
        # never a typed date, or the row and the fragment would disagree about
        # which week is current.
        from app.services.payroll.rules import DEFAULT_RULES
        cur = week_calendar.current_payroll_week(
            date.today(),
            cutoff_weekday=DEFAULT_RULES.payentry_cutoff_weekday,
            cutoff_time=DEFAULT_RULES.payentry_cutoff_time,
            expected_weekday=DEFAULT_RULES.hours_expected_weekday,
            expected_time=DEFAULT_RULES.hours_expected_time,
        )

        # ⚠️ THE CONTROL FIRST: with NO row the line must render, or the
        # assertion below passes on a fragment that never speaks.
        assert pd._payroll_week_open_condition(db, user=u) != [], (
            "the open-week line is silent with no week row at all, so this "
            "test cannot tell a working filter from a dead fragment")

        db.add(PayrollWeek(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id,
            week_number=cur.week_end_date.isocalendar().week,
            week_end_date=cur.week_end_date, check_date=cur.check_date,
            status=status))
        db.commit()

        assert pd._payroll_week_open_condition(db, user=u) == [], (
            f"the week row exists with status {status!r} and the note still "
            "says the hours have not arrived")
    finally:
        db.close()
