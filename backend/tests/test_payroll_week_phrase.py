"""Reading "week 44", "Nov 3" and "last week" as a payroll week.

⚠️ **EVERY TEST STATES ITS OWN TODAY.** `resolve_week_phrase` takes `today`
as a parameter precisely so these never read the clock: a relative phrase has
no meaning without a stated day, and a test that supplied one from
`date.today()` would assert the implementation against itself and pass on
every day of the year including the ones where it is wrong.

⚠️ **THE WEEKS HERE ARE THE REAL ONES, AND THE ARITHMETIC IS SHOWN.** Week 44
ends Saturday 2026-10-31 and therefore runs 2026-10-25 (Sunday) through
2026-10-31. Week 45 runs 2026-11-01 through 2026-11-07. That boundary is the
subject of more than one test below, because a date one day either side of it
resolves to a different week and the asker cannot see which.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.services.payroll.week_phrase import resolve_week_phrase

#: A Friday, chosen and stated rather than taken from the clock.
TODAY = date(2026, 12, 18)

WEEK_44_END = date(2026, 10, 31)
WEEK_45_END = date(2026, 11, 7)

#: The weeks that have rows on the walk tenant. Passed in, because the
#: resolver is a pure function of its arguments and does not query.
KNOWN = (WEEK_44_END,)


@pytest.mark.parametrize("phrase", [
    "week 44", "Week 44", "wk 44", "WK 44", "payroll week 44", "week #44",
    "  week   44  ",
])
def test_a_week_number_resolves_however_it_is_written(phrase):
    """James named these forms. Case and spacing are not a different request."""
    got = resolve_week_phrase(phrase, today=TODAY, known_week_ends=KNOWN)
    assert got is not None, phrase
    assert got.week_end == WEEK_44_END


def test_a_week_number_prefers_a_week_that_has_data():
    """⚠️ **A WEEK NUMBER IS NOT UNIQUE ACROSS YEARS.** Asked for 44 with a
    2026 row present, the 2026 one wins — not a 2025 week nobody has hours
    for. Without the known list the resolver may still answer, but it answers
    by counting back from today, which is a weaker claim."""
    got = resolve_week_phrase("week 44", today=TODAY, known_week_ends=KNOWN)
    assert got is not None and got.week_end == WEEK_44_END

    # Two years carrying week 44: the later one is the answer.
    both = (date(2025, 11, 1), WEEK_44_END)
    got = resolve_week_phrase("week 44", today=TODAY, known_week_ends=both)
    assert got is not None and got.week_end == WEEK_44_END


def test_a_week_number_with_no_data_is_still_found_backward_from_today():
    """⚠️ **ANSWERING AN EMPTY WEEK IS THE USEFUL ANSWER**, because the Focus
    already opens a week with no row and offers the upload card. Refusing
    would make "week 50" resolve to nothing on the very tenant that has not
    uploaded week 50 yet — which is the state it is asked in."""
    got = resolve_week_phrase("week 50", today=TODAY, known_week_ends=())
    assert got is not None
    assert got.week_end == date(2026, 12, 12)


def test_a_week_number_that_cannot_occur_resolves_to_nothing():
    """⚠️ **AND THE SEARCH TERMINATES**, which is why it is bounded. 54 is not
    a week number; an unbounded walk backward looking for one would not
    return."""
    assert resolve_week_phrase("week 54", today=TODAY, known_week_ends=()) is None


@pytest.mark.parametrize("phrase,expected", [
    # Inside week 44 — Sunday through Saturday.
    ("oct 25", WEEK_44_END),
    ("Oct 28", WEEK_44_END),
    ("october 28", WEEK_44_END),
    ("28 oct", WEEK_44_END),
    ("28th october", WEEK_44_END),
    ("oct 31", WEEK_44_END),
    ("2026-10-28", WEEK_44_END),
    ("week of oct 25", WEEK_44_END),
    ("week ending oct 31", WEEK_44_END),
    # The very next day is a different week, and that is the whole point.
    ("nov 1", WEEK_45_END),
    ("nov 3", WEEK_45_END),
    ("nov 7", WEEK_45_END),
])
def test_a_date_resolves_to_the_week_containing_it(phrase, expected):
    """⚠️ **"NOV 3" IS WEEK 45, NOT WEEK 44, AND THE BRIEF SAID OTHERWISE.**
    The build prompt of 2026-12-18 asked for a walk step where Opas "Nov 3"
    lands on week 44's Focus. Week 44 runs Oct 25–31; Nov 3 is the Tuesday of
    week 45. The rule the same brief states — "any date inside the week" —
    gives week 45, and that is what ships. Pinned here in both directions so
    the discrepancy is a decision somebody can read rather than a surprise in
    production."""
    got = resolve_week_phrase(phrase, today=TODAY, known_week_ends=KNOWN)
    assert got is not None, phrase
    assert got.week_end == expected, phrase


def test_a_bare_date_reads_backward_not_forward():
    """⚠️ **PAYROLL IS WORKED IN ARREARS.** Asked in March, "Nov 7" means the
    November that has happened — a week with hours in it — not one eight
    months away that cannot have any."""
    got = resolve_week_phrase("nov 7", today=date(2027, 3, 1), known_week_ends=())
    assert got is not None
    assert got.week_end.year == 2026


def test_an_explicit_year_is_obeyed():
    got = resolve_week_phrase("nov 7 2026", today=date(2028, 1, 1),
                              known_week_ends=())
    assert got is not None and got.week_end == WEEK_45_END


def test_last_week_and_this_week_are_relative_to_the_stated_today():
    """⚠️ The week being PROCESSED, which is the last Saturday on or before
    today — not the calendar week. On Friday 2026-12-18 that is 2026-12-12."""
    this = resolve_week_phrase("this week", today=TODAY, known_week_ends=())
    last = resolve_week_phrase("last week", today=TODAY, known_week_ends=())
    assert this is not None and this.week_end == date(2026, 12, 12)
    assert last is not None and last.week_end == date(2026, 12, 5)

    # On a Saturday, "this week" is the day itself.
    sat = resolve_week_phrase("this week", today=date(2026, 12, 12),
                              known_week_ends=())
    assert sat is not None and sat.week_end == date(2026, 12, 12)


@pytest.mark.parametrize("phrase", [
    "", "   ", "orders", "invoice 44", "week 44 dues", "the dues report",
    "upload hours", "nov", "32 nov", "week",
])
def test_phrases_that_are_not_a_week_resolve_to_nothing(phrase):
    """⚠️ **"WEEK 44 DUES" IS NOT A WEEK**, and the anchored pattern is why.
    It is a different request that the catalogue already answers, and a
    resolver that swallowed it would open the week and drop the dues."""
    assert resolve_week_phrase(phrase, today=TODAY, known_week_ends=KNOWN) is None


def test_it_says_how_it_understood_the_phrase():
    """⚠️ **THE ASKER HAS TO BE ABLE TO SEE THE JUMP.** "Nov 3" opening week 45
    is correct and surprising; a resolver that opened it silently would be
    indistinguishable from one that opened the wrong week."""
    got = resolve_week_phrase("nov 3", today=TODAY, known_week_ends=KNOWN)
    assert got is not None
    assert "45" in got.understood_as
    assert "2026-11-03" in got.understood_as

    plain = resolve_week_phrase("week 44", today=TODAY, known_week_ends=KNOWN)
    assert plain is not None and plain.understood_as == "week 44"
