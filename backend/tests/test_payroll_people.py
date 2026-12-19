"""The person assembler — the roster list and one person's facts.

⚠️ **WRITTEN BECAUSE THE WALK COULD NOT CATCH THESE.** `person-walkthrough`
drives the pane through the UI, which is the right test for "the control is
reachable". It cannot catch the three things below, because the walk's fixture
has 25 people named `Walk 1`…`Walk 25` with one check each:

  * the file-number sort (every fixture number is two digits, so a string sort
    and a numeric sort agree — the production roster runs #1 to #40, where they
    do not)
  * the four-week window (one check each, so any limit from 1 up looks right)
  * the earnings-only filter (the fixture's deduction lines carry no hours, so
    summing every line would give the same hours)

That is the same mistake as the print measurement of 2026-12-17, which
"proved" landscape was necessary and was measuring a tenant whose names are
"Walk 1". A fixture that cannot distinguish right from wrong is not evidence.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest

from app.database import SessionLocal
from app.models.payroll_report import (
    PayrollCheck,
    PayrollCheckLine,
    PayrollReportEmployee,
)
from app.services.payroll.people import RECENT_WEEKS, describe, listing
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants


@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        purge_payroll_tenants(s)
        s.close()


def _check(db, *, tenant_id, emp_id, when, number, lines):
    """One check with its lines. `lines` is (kind, code, hours, amount)."""
    c = PayrollCheck(id=str(uuid.uuid4()), tenant_id=tenant_id, emp_id=emp_id,
                     person="x", check_number=number, check_date=when,
                     source_page=1)
    db.add(c)
    db.flush()
    for kind, code, hours, amount in lines:
        db.add(PayrollCheckLine(id=str(uuid.uuid4()), tenant_id=tenant_id,
                                check_id=c.id, kind=kind, code=code,
                                hours=hours, amount=amount))
    db.flush()
    return c


@pytest.fixture(scope="module")
def roster(db):
    """A tenant whose file numbers cross the 9/10 boundary, with six checks
    for one person so the four-week window has something to cut."""
    t = create_payroll_tenant(db, members={
        "9": "Ninth, Person", "10": "Tenth, Person", "2": "Second, Person",
    })
    # ⚠️ A person with no file number at all. Production has none today, but
    # the column is nullable and `int("")` raises — the sort must not.
    nameless = PayrollReportEmployee(
        id=str(uuid.uuid4()), tenant_id=t.company_id,
        payentry_file_number="", display_name="Nofile, Person",
        dept=None, is_union_member=False, active=True,
        initiation_fee_due=False)
    db.add(nameless)

    # Six weekly checks for #9, newest 2026-12-11. Each carries an earning
    # line WITH hours and a deduction line WITHOUT — so a query that forgot
    # `kind == "earning"` would still sum the same hours, but NOT the same
    # gross. The gross is what makes this test able to fail.
    for i, day in enumerate([5, 12, 19, 26]):           # November
        _check(db, tenant_id=t.company_id, emp_id="9",
               when=date(2026, 11, day), number=f"n{i}",
               lines=[("earning", "Reg", D("40.00"), D("1200.00")),
                      ("deduction", "Union", None, D("17.40"))])
    for i, day in enumerate([4, 11]):                    # December, newest
        _check(db, tenant_id=t.company_id, emp_id="9",
               when=date(2026, 12, day), number=f"d{i}",
               lines=[("earning", "Reg", D("32.00"), D("960.00")),
                      ("deduction", "Union", None, D("13.92"))])
    # #10 has never been paid.
    db.commit()
    return t


# ── the list ────────────────────────────────────────────────────────────────

def test_the_list_holds_everyone_including_the_never_paid(db, roster):
    rows = listing(db, tenant_id=roster.company_id)
    assert [r["file_number"] for r in rows] == ["2", "9", "10", ""]
    by_fn = {r["file_number"]: r for r in rows}
    # ⚠️ Present with `last_paid` None, not absent. Someone who has never been
    # paid is exactly who the list exists to reach.
    assert by_fn["10"]["last_paid"] is None
    assert by_fn["9"]["last_paid"] == "2026-12-11"


def test_file_numbers_sort_as_numbers_not_as_text(db, roster):
    """⚠️ #10 AFTER #9. A string sort puts "10" before "2", and a roster that
    reads 1, 10, 11, 12, 2 is one a person stops scanning."""
    rows = listing(db, tenant_id=roster.company_id)
    numbered = [r["file_number"] for r in rows if r["file_number"].isdigit()]
    assert numbered == sorted(numbered, key=int)
    assert numbered == ["2", "9", "10"]
    # And the one with no number sorts last rather than raising.
    assert rows[-1]["file_number"] == ""


def test_no_status_reads_as_no_status(db, roster):
    """⚠️ `None`, NOT "active". All 30 production rows carry NULL here, which
    is why six people who had left read as at work."""
    rows = listing(db, tenant_id=roster.company_id)
    assert {r["payroll_status"] for r in rows} == {None}
    assert {r["payroll_status_since"] for r in rows} == {None}
    # `active` is a different column with a different meaning, and it is True —
    # so a screen reading `active` would show all four as working.
    assert {r["active"] for r in rows} == {True}


# ── one person ──────────────────────────────────────────────────────────────

def test_recent_weeks_is_the_last_four_newest_first(db, roster):
    e = db.query(PayrollReportEmployee).filter_by(
        tenant_id=roster.company_id, payentry_file_number="9").one()
    d = describe(db, tenant_id=roster.company_id, employee=e)
    assert len(d["recent_weeks"]) == RECENT_WEEKS == 4
    assert [w["check_date"] for w in d["recent_weeks"]] == [
        "2026-12-11", "2026-12-04", "2026-11-26", "2026-11-19"]
    # ⚠️ Six checks exist; the two oldest are cut. Without this the window is
    # satisfied by any fixture with four or fewer.
    assert db.query(PayrollCheck).filter_by(
        tenant_id=roster.company_id, emp_id="9").count() == 6


def test_hours_and_gross_come_from_earning_lines_only(db, roster):
    """⚠️ **THE FILTER THAT PUTS THIS FILE IN THE SENSITIVE-TABLE ALLOWLIST.**
    `_recent_paid_weeks` reads `payroll_check_lines`, where `ChSup1` and `Garn`
    live. It must read earnings and nothing else — and a deduction summed into
    gross is both wrong and a disclosure."""
    e = db.query(PayrollReportEmployee).filter_by(
        tenant_id=roster.company_id, payentry_file_number="9").one()
    d = describe(db, tenant_id=roster.company_id, employee=e)
    newest = d["recent_weeks"][0]
    assert D(newest["hours"]) == D("32.00")
    # The earning line alone. With the deduction line summed in it would be
    # 973.92, which is the number this assertion exists to refuse.
    assert D(newest["gross"]) == D("960.00")
    assert D(d["recent_weeks"][2]["gross"]) == D("1200.00")


def test_a_person_never_paid_has_no_weeks_and_no_last_paid(db, roster):
    e = db.query(PayrollReportEmployee).filter_by(
        tenant_id=roster.company_id, payentry_file_number="10").one()
    d = describe(db, tenant_id=roster.company_id, employee=e)
    assert d["recent_weeks"] == []
    assert d["last_paid"] is None
    # Still a full person, not an error — the pane must open for them. This is
    # the whole point: #19 Klock had not been paid for months and was exactly
    # who needed a status recorded.
    assert d["display_name"] == "Tenth, Person"
    assert d["file_number"] == "10"


def test_another_tenants_checks_are_not_this_persons(db, roster):
    """⚠️ `emp_id` IS NOT UNIQUE ACROSS TENANTS — it is a Payentry file number,
    and every tenant starts at 1. Without the tenant filter, #9 here would
    carry #9 from every other company in the database."""
    other = create_payroll_tenant(db, members={"9": "Other, Person"})
    _check(db, tenant_id=other.company_id, emp_id="9",
           when=date(2026, 12, 18), number="other-1",
           lines=[("earning", "Reg", D("99.00"), D("9999.00"))])
    db.commit()

    e = db.query(PayrollReportEmployee).filter_by(
        tenant_id=roster.company_id, payentry_file_number="9").one()
    d = describe(db, tenant_id=roster.company_id, employee=e)
    assert d["last_paid"] == "2026-12-11"          # not 2026-12-18
    assert all(D(w["hours"]) != D("99.00") for w in d["recent_weeks"])
    # And the control: the other tenant's check really is there to be found.
    assert db.query(PayrollCheck).filter_by(
        tenant_id=other.company_id, emp_id="9").count() == 1
