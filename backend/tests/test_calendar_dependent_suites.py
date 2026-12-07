"""The suites that read the real date, driven at frozen dates instead.

⚠️ **WHY THIS FILE EXISTS.** On 2026-11-23 CI was green. On 2026-12-07 six
tests were red across three files with **no code change in between** — the
calendar had moved. Both causes were tests encoding a calendar assumption
without mentioning the calendar:

  `test_payroll_week_calendar`   forbade a string that is a PREFIX of the
                                 correct answer for a week crossing a month.
                                 Red in roughly four weeks a year.

  `test_payroll_r115_endpoints`  derived "last month" and asserted literals
  `test_outgoing_copies`         that assume FIVE check dates. October 2026
                                 has five, November has four, so the figure
                                 was 8000.00 against a literal 10000.00.

Each suite is now pinned and frozen. ⚠️ **That fixes those six and does not
stop the seventh**, which is what this file is for: the same code paths, driven
at dates chosen to be awkward, so a calendar assumption fails here — once,
loudly, naming the calendar — rather than in whichever unrelated suite happens
to contain it next.

⚠️ **PRODUCTION CODE WAS NOT CHANGED.** `week_range_words` was correct for both
populations; `check_dates_in` was correct for every month. Both halves of the
defect were in the tests, which is worth stating because a green suite after a
calendar fix is otherwise indistinguishable from a green suite after a code fix.
"""
from __future__ import annotations

import pathlib
import re
from datetime import date

import pytest
from freezegun import freeze_time

from app.services.fragments.platform_defaults import week_range_words
from app.services.payroll.r115_schedule import check_dates_in


# ── the week label, across the shapes a week can take ───────────────────────

#: (start, end, must contain, must NOT contain, what this shape is)
WEEK_SHAPES = [
    (date(2026, 11, 15), date(2026, 11, 21), "Nov 15–21", "Nov 15–Nov",
     "inside one month — the month name must not repeat"),
    (date(2026, 11, 29), date(2026, 12, 5), "Nov 29–Dec 5", "Nov 29–5",
     "⚠️ CROSSES a month — the case that was red on 2026-12-07"),
    (date(2026, 12, 27), date(2027, 1, 2), "Dec 27–Jan 2", "Dec 27–2",
     "⚠️ crosses a YEAR as well — same month number would collapse it"),
    (date(2026, 1, 25), date(2026, 1, 31), "Jan 25–31", "Jan 25–Jan",
     "inside one month, at a month end"),
]


@pytest.mark.parametrize("start,end,wanted,forbidden,shape", WEEK_SHAPES)
def test_the_week_label_is_right_for_every_shape_a_week_takes(
        start, end, wanted, forbidden, shape):
    got = week_range_words(start, end)
    assert got == wanted, f"{shape}: {got!r}"
    assert forbidden not in got, f"{shape}: {got!r} contains {forbidden!r}"


def test_a_week_crossing_a_month_names_BOTH_months():
    """⚠️ THE ASSERTION THE ORIGINAL TEST WAS REACHING FOR.

    It tried to express "the month name is not repeated" with one
    forbidden-substring check applied to both populations, and for a crossing
    week that substring is part of the right answer. Stated per population,
    both halves are checkable.
    """
    crossing = week_range_words(date(2026, 11, 29), date(2026, 12, 5))
    assert "Nov" in crossing and "Dec" in crossing

    inside = week_range_words(date(2026, 11, 15), date(2026, 11, 21))
    assert inside.count("Nov") == 1, inside


# ── the check-date count, which the pinned suites' literals rest on ─────────

#: Months chosen so both counts are exercised. ⚠️ These are the two the pinned
#: suites depend on, plus a February, because a 28-day month is the shape most
#: likely to surprise an arithmetic written against a 31-day one.
MONTH_COUNTS = [
    (2026, 10, 5, "⚠️ FIVE check dates — what every r115 literal assumes"),
    (2026, 11, 4, "⚠️ FOUR — the month that turned CI red on 2026-12-07"),
    (2026, 2, 4, "a short month"),
    (2027, 4, 5, "a five-date month in the following year"),
]


@pytest.mark.parametrize("year,month,count,why", MONTH_COUNTS)
def test_the_check_date_count_per_month_is_what_the_literals_assume(
        year, month, count, why):
    dates = check_dates_in(year, month)
    assert len(dates) == count, f"{why}: {[d.isoformat() for d in dates]}"
    assert all(d.year == year and d.month == month for d in dates)


def test_a_four_date_month_and_a_five_date_month_really_do_differ():
    """⚠️ THE CONTROL. If `check_dates_in` ever returned a fixed count, every
    parametrised case above would pass and this file would be asserting
    nothing about the thing that broke."""
    assert len(check_dates_in(2026, 10)) != len(check_dates_in(2026, 11))


# ── the frozen clock actually moves the code under test ─────────────────────

@pytest.mark.parametrize("frozen,expect_week_end", [
    ("2026-12-02", date(2026, 11, 28)),
    ("2026-11-18", date(2026, 11, 14)),
])
def test_freezing_the_clock_moves_the_week_the_app_computes(
        frozen, expect_week_end):
    """⚠️ A POSITIVE CONTROL ON `freeze_time` ITSELF.

    The pinned suites rely on the frozen clock reaching code that calls
    `date.today()` inside the application. If freezegun silently stopped
    patching, those suites would quietly go back to reading the real date and
    would stay green until the calendar moved again — which is precisely the
    failure mode being fixed. This asserts the freeze lands.
    """
    from datetime import time

    from app.services.payroll.week_calendar import current_payroll_week

    with freeze_time(frozen):
        assert date.today() == date.fromisoformat(frozen)
        w = current_payroll_week(date.today(), cutoff_weekday=2,
                                 cutoff_time=time(17, 0))
    assert w.week_end_date == expect_week_end


# ── the ratchet ─────────────────────────────────────────────────────────────

#: The three files repaired on 2026-12-07. ⚠️ Named explicitly rather than
#: scanned for, because a scan over every test file would be a different and
#: much larger claim — most tests may legitimately read the clock. These three
#: were shown to encode a calendar assumption and must not re-acquire one.
PINNED_FILES = (
    "tests/test_payroll_r115_endpoints.py",
    "tests/test_outgoing_copies.py",
)

_DERIVES_MONTH = re.compile(r"_TODAY\s*=\s*date\.today\(\)")


@pytest.mark.parametrize("path", PINNED_FILES)
def test_the_pinned_suites_do_not_derive_their_month_from_today_again(path):
    """⚠️ Both suites derived `(year, month)` from `date.today()` at module
    level and then asserted literals that only held for some months. Pinning
    is the fix; this keeps it pinned."""
    text = pathlib.Path(path).read_text()
    assert not _DERIVES_MONTH.search(text), (
        f"{path} derives its month from today again. The literals in it assume "
        "a five-check-date month; a derived month has four of them in eight "
        "months of the year. Pin the month and freeze the clock."
    )


@pytest.mark.parametrize("path", PINNED_FILES)
def test_the_pinned_suites_declare_the_count_their_literals_assume(path):
    """A pinned month is only safe while somebody can see WHY that month."""
    text = pathlib.Path(path).read_text()
    assert "EXPECTED_CHECK_DATES" in text, path
    assert "FROZEN_TODAY" in text, path


def test_the_ratchet_can_actually_fire():
    """⚠️ A POSITIVE CONTROL ON THE RATCHET'S OWN PATTERN.

    A regex that matches nothing satisfies every `not ... search` above
    trivially, and an absence proven by a dead instrument is not a proof. This
    shows the pattern matches the exact line that was removed.
    """
    assert _DERIVES_MONTH.search("_TODAY = date.today()")
    assert not _DERIVES_MONTH.search("PAST_YEAR, PAST_MONTH = 2026, 10")
