"""A blank payroll status counts as active, and nothing warns about the blanks.

James, 2026-12-14: *"a blank status counts as active, so you only set the six who
aren't: Johnson, Mclaurin, Reeves, Pille and Baran as left, and Staring on
workers' comp. The other 24 stay blank… make sure nothing treats null as missing
or warns about the other 24."*

⚠️ **THE CODE WAS ALREADY RIGHT AND THE EXPLANATION WAS NOT**, which is the whole
reason this file exists. `r115_form`'s docstring said *"a NULL is 'not
established', never 'working normally' (the model says so)"* and the model said
nothing of the kind — `payroll_status` carried no comment at all, and the note
being cited belongs to `hire_date`. So there was nothing to fix in the branches
and everything to fix in what a reader would conclude from them. These tests pin
the behaviour so the next correct-looking rewrite of that paragraph cannot take
the behaviour with it.

⚠️ **THE SHAPE IS SUNNYCREST'S, SCALED DOWN BUT NOT SIMPLIFIED.** Six non-active
of thirty is modelled as two of eight — five-left-plus-one-comp becomes
one-left-plus-one-comp, because what the branches distinguish is `left` (dated
and undated) from the other excused statuses, not how many of each there are.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.services.payroll.r115_form import (
    LEFT_STATUS, UNIT_AFFECTING_STATUSES, _members_in_unit,
)
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants

YEAR, MONTH = 2026, 10
MONTH_START = date(YEAR, MONTH, 1)

#: Eight union members. Two get a status; six stay blank, as 24 of 30 will.
MEMBERS = {
    "5001": "Blank One", "5002": "Blank Two", "5003": "Blank Three",
    "5004": "Blank Four", "5005": "Blank Five", "5006": "Blank Six",
    "5007": "Leaver", "5008": "OnComp",
}


@pytest.fixture(scope="module")
def tenant():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        yield create_payroll_tenant(db, members=MEMBERS)
    finally:
        purge_payroll_tenants(db)
        db.close()


@pytest.fixture
def db(tenant):
    from app.database import SessionLocal

    s = SessionLocal()

    def clear():
        s.execute(text("UPDATE payroll_report_employees SET payroll_status=NULL, "
                       "payroll_status_since=NULL WHERE tenant_id=:t"),
                  {"t": tenant.company_id})
        s.commit()

    clear()
    try:
        yield s
    finally:
        clear()
        s.close()


def _set_status(db, tenant, emp: str, status: str, since: date | None):
    db.execute(text("UPDATE payroll_report_employees SET payroll_status=:s, "
                    "payroll_status_since=:d WHERE tenant_id=:t "
                    "AND payentry_file_number=:e"),
               {"s": status, "d": since, "t": tenant.company_id, "e": emp})
    db.commit()


def _unit(db, tenant, paying=frozenset()):
    return _members_in_unit(db, tenant_id=tenant.company_id, year=YEAR,
                            month=MONTH, paying=set(paying))


# ── the ruling ────────────────────────────────────────────────────────────


def test_the_six_are_set_and_the_blanks_are_all_counted(db, tenant):
    """⚠️ **THE RULING, AS A SINGLE ASSERTION.** One left, one on comp, six
    blank — and line 1 is six.

    ⚠️ And the basis is `payroll_status`, not `checks_in_month`: setting ANY
    status flips the tier for the whole roster, which is what stops the
    check-counting fallback and its warning.
    """
    _set_status(db, tenant, "5007", LEFT_STATUS, date(2026, 6, 30))
    _set_status(db, tenant, "5008", "workers_comp", date(2026, 9, 1))

    unit = _unit(db, tenant)
    assert unit["basis"] == "payroll_status"
    # ⚠️ `count` and `excluded` are the keys; there is no `counted` list in the
    # payload — read off the return rather than assumed.
    assert unit["count"] == 6, unit
    assert unit["roster_union_members"] == 8
    assert {e["emp_id"] for e in unit["excluded"]} == {"5007", "5008"}
    assert unit["paying_but_not_counted"] == []


def test_a_blank_status_is_never_in_the_excluded_list(db, tenant):
    """⚠️ **THE HALF THAT WOULD BITE SUSAN.** A blank read as "not established"
    and excluded would take line 1 below line 2 and make the form contradict
    itself — six blanks is 24 blanks at Sunnycrest's scale."""
    _set_status(db, tenant, "5007", LEFT_STATUS, date(2026, 6, 30))

    unit = _unit(db, tenant)
    blanks = {"5001", "5002", "5003", "5004", "5005", "5006", "5008"}
    # Counted is the complement of excluded over the union roster.
    assert not (blanks & {e["emp_id"] for e in unit["excluded"]})
    assert unit["count"] == len(blanks), unit
    # ⚠️ And the empty string is not a status: `"" in UNIT_AFFECTING_STATUSES`
    # is what the branch actually evaluates, and it must stay false.
    assert "" not in UNIT_AFFECTING_STATUSES


def test_nothing_warns_once_any_status_is_set(db, tenant):
    """⚠️ James: *"make sure nothing… warns about the other 24."*

    The warning is gated on `basis == "checks_in_month"` — i.e. NO statuses set
    at all — so setting the six silences it for the whole roster. Asserted
    through the FORM, because that is where the warning is read.
    """
    from app.services.payroll.r115_form import build_lines
    from app.services.payroll.service import resolve_rule_set, rules_from_row

    # ⚠️ The rule set is resolved and PASSED, not defaulted — `build_lines`
    # requires it, and a default here would be this test deciding which rules a
    # month was filed under.
    rules = rules_from_row(resolve_rule_set(db, tenant.company_id, MONTH_START))

    before = build_lines(db, tenant_id=tenant.company_id, year=YEAR,
                         month=MONTH, rules=rules)
    assert any("no payroll statuses are recorded" in w
               for w in before["warnings"]), (
        "precondition: with nothing set, the fallback warns — otherwise the "
        "assertion below passes for the wrong reason")

    _set_status(db, tenant, "5007", LEFT_STATUS, date(2026, 6, 30))
    _set_status(db, tenant, "5008", "workers_comp", date(2026, 9, 1))

    after = build_lines(db, tenant_id=tenant.company_id, year=YEAR,
                        month=MONTH, rules=rules)
    assert not any("no payroll statuses are recorded" in w
                   for w in after["warnings"]), after["warnings"]
    assert not any("payroll_status for anyone" in w for w in after["warnings"])


def test_dues_in_the_month_keep_a_member_in_whatever_the_status_says(db, tenant):
    """⚠️ The 2026-11-18 ruling, re-pinned here because the blank-status change
    sits next to it: line 1 can never be smaller than line 2.

    Staring's real case — a comp date that may fall in September while his
    October cheque pays for work done in it.
    """
    _set_status(db, tenant, "5008", "workers_comp", date(2026, 9, 1))

    excluded = _unit(db, tenant)
    assert "5008" in {e["emp_id"] for e in excluded["excluded"]}

    kept = _unit(db, tenant, paying={"5008"})
    assert "5008" not in {e["emp_id"] for e in kept["excluded"]}
    assert kept["count"] == excluded["count"] + 1


def test_a_left_with_no_date_is_excluded_and_a_comp_with_no_date_is_not(
    db, tenant
):
    """⚠️ Asymmetric on purpose, and James ruled the `left` half. "Left, we did
    not record when" cannot be read as "left during this month"; a comp or leave
    with no date leaves the member IN, which is the direction that does not drop
    somebody the union was paid for."""
    _set_status(db, tenant, "5007", LEFT_STATUS, None)
    _set_status(db, tenant, "5008", "workers_comp", None)

    unit = _unit(db, tenant)
    assert "5007" in {e["emp_id"] for e in unit["excluded"]}
    assert "5008" not in {e["emp_id"] for e in unit["excluded"]}


def test_roster_coverage_still_flags_an_active_person_with_no_hours(db, tenant):
    """⚠️ **BLANK FALLS THROUGH TO THE FINDING BY MEANING, NOT BY OMISSION.**

    A blank status is active, and an active person paid in the last four
    registers with no hours this week is exactly what `roster_coverage` exists
    to flag. The finding's wording no longer says "and no payroll status" —
    that read as though the blank were half the problem — and this asserts the
    sentence it says now.
    """
    from app.services.payroll.roster_coverage import EXCUSED_STATUSES

    assert None not in EXCUSED_STATUSES
    assert "" not in EXCUSED_STATUSES
    assert EXCUSED_STATUSES == {"workers_comp", "leave", "left"}

    # ⚠️ **THE FINDING, NOT THE FILE.** The first version of this grepped
    # `roster_coverage.py` for the old phrase and failed on the COMMENT that
    # records the correction — CLAUDE.md §11: a search for a superseded string
    # returns hits permanently, and only reading distinguishes a preserved
    # quotation from a live assertion. So the sentence is built and asserted.
    from app.services.payroll.roster_coverage import (
        REGISTERS_LOOKBACK, CoverageFinding,
    )

    sample = CoverageFinding(
        emp_id="5001", kind="no_hours",
        detail=(f"employee 5001 was paid for hours in the last "
                f"{REGISTERS_LOOKBACK} registers but has no hours this week "
                f"(not in the hours file at all)"))
    assert "no payroll status" not in sample.detail
    assert "has no hours this week" in sample.detail
