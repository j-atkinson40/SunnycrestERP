"""The picker's list: every week this tenant can open, newest first.

⚠️ **THIS EXISTS BECAUSE THE WEEK FOCUS HAD ONE ENTRANCE AND IT MOVED EVERY
SATURDAY.** Measured in production 2026-12-18 as the payroll-only user: the
Focus opened on the week being processed and offered no control to reach any
other. Week 44 had imported hours and open questions and could be reached only
by typing a URL nobody had been given.

⚠️ **`today` IS STATED, NEVER READ.** `weeks_for_picker` takes it as a
parameter so these tests can assert which week is current. A test that passed
`date.today()` would be asserting the implementation against itself, and would
be wrong one day in seven about which Saturday is "current".
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.models.payroll_report import PayrollWeek
from app.services.payroll.week_index import AWAITING_HOURS, weeks_for_picker
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

_canonical_tenant = make_canonical_tenant_fixture(
    child_tables=("payroll_weeks",))

#: Real weeks, stated. Week 44 ends Saturday 2026-10-31.
W44 = date(2026, 10, 31)
W45 = date(2026, 11, 7)
W46 = date(2026, 11, 14)

#: A Friday inside the week AFTER 46, so the week being processed is 46.
TODAY = date(2026, 11, 20)


@pytest.fixture()
def weeks():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.commit()
        for when, status in ((W44, "approved"), (W45, "calculated")):
            db.add(PayrollWeek(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                week_number=when.isocalendar()[1],
                week_end_date=when, check_date=when + timedelta(days=5),
                status=status))
        db.commit()
        yield db
        db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.commit()
    finally:
        db.close()


def test_the_weeks_come_back_newest_first(weeks):
    out = weeks_for_picker(weeks, tenant_id=TESTCO_ID, today=TODAY)
    ends = [e.week_end_date for e in out]
    assert ends == sorted(ends, reverse=True), ends
    assert W44 in ends and W45 in ends


def test_the_week_being_worked_is_listed_even_with_no_row(weeks):
    """⚠️ **THE ROW IS CREATED BY THE UPLOAD**, so the week being worked on a
    Monday has none. Listing only rows would hide the week the user most
    likely wants — and would strand anybody who stepped back to week 44 with
    no way forward to today."""
    out = weeks_for_picker(weeks, tenant_id=TESTCO_ID, today=TODAY)
    current = [e for e in out if e.is_current]
    assert len(current) == 1, [e.week_end_date for e in out]
    assert current[0].week_end_date == W46
    assert current[0].week_id is None
    assert current[0].status == AWAITING_HOURS
    # It sorts into place rather than being pinned to the front.
    assert out[0].week_end_date == W46


def test_the_current_week_is_not_listed_twice_once_it_has_a_row(weeks):
    """⚠️ Appending unconditionally would double today on every week that HAS
    been uploaded, which is most of them."""
    weeks.add(PayrollWeek(
        id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
        week_number=W46.isocalendar()[1], week_end_date=W46,
        check_date=W46 + timedelta(days=5), status="imported"))
    weeks.commit()

    out = weeks_for_picker(weeks, tenant_id=TESTCO_ID, today=TODAY)
    assert [e.week_end_date for e in out].count(W46) == 1
    current = [e for e in out if e.is_current]
    assert len(current) == 1
    assert current[0].week_id is not None, "the real row must win, not a stub"
    assert current[0].status == "imported"


def test_each_week_carries_what_the_picker_shows(weeks):
    """Dates and status, per James's spec. Asserted by FIELD rather than by a
    rendered string, so the page can word it and this still holds."""
    out = weeks_for_picker(weeks, tenant_id=TESTCO_ID, today=TODAY)
    by_end = {e.week_end_date: e for e in out}

    w44 = by_end[W44]
    assert w44.week_number == 44
    assert w44.status == "approved"
    assert w44.week_start_date == date(2026, 10, 25)
    assert w44.week_end_date == W44
    assert w44.check_date == W44 + timedelta(days=5)
    assert w44.is_current is False

    assert by_end[W45].status == "calculated"


def test_a_week_with_no_questions_reports_zero_not_none(weeks):
    """⚠️ A count the page can render without a null check. Zero is a real
    answer and is what most weeks have."""
    out = weeks_for_picker(weeks, tenant_id=TESTCO_ID, today=TODAY)
    assert all(isinstance(e.open_questions, int) for e in out)
    assert all(e.open_questions == 0 for e in out)


def test_a_tenant_with_no_weeks_still_gets_the_current_one(weeks):
    """⚠️ **THE FIRST-RUN CASE, AND THE ONE THAT MATTERS MOST.** A tenant that
    has never uploaded must still be offered the week it is — otherwise the
    picker is empty on exactly the screen whose job is to get the first
    upload done."""
    weeks.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"),
                  {"t": TESTCO_ID})
    weeks.commit()

    out = weeks_for_picker(weeks, tenant_id=TESTCO_ID, today=TODAY)
    assert len(out) == 1
    assert out[0].week_end_date == W46
    assert out[0].week_id is None
    assert out[0].is_current is True


def test_it_serialises_dates_as_iso_strings(weeks):
    """The route returns `as_dict()`; a `date` would not survive JSON."""
    out = weeks_for_picker(weeks, tenant_id=TESTCO_ID, today=TODAY)
    d = out[0].as_dict()
    assert d["week_end_date"] == out[0].week_end_date.isoformat()
    assert isinstance(d["week_start_date"], str)
    assert isinstance(d["check_date"], str)
    assert set(d) == {
        "week_id", "week_number", "week_start_date", "week_end_date",
        "check_date", "status", "open_questions", "is_current",
    }
