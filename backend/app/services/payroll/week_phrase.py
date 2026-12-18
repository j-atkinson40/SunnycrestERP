"""Understanding "week 44", "Nov 3" and "last week" as a payroll week.

⚠️ **THIS EXISTS BECAUSE THERE WAS NO WAY BACK TO A PAST WEEK.** Measured in
production 2026-12-18 as the payroll-only user: typing `payroll` opened the
week being processed and nothing else. Week 44 had imported hours and open
questions and was unreachable — no control, no phrase, no URL anybody had.
Opas's catalogue can only hold STATIC phrases, and "week 44" is not static:
which weeks exist is data.

⚠️ **NOTHING HERE READS THE CLOCK.** `today` is a parameter on every function
that needs it, so a test states the day it is asking about rather than passing
if run on a Tuesday. The same discipline `week_calendar` keeps, for the same
reason — a relative phrase ("last week") is meaningless without a stated today,
and a test that supplies one from `date.today()` is asserting against itself.

⚠️ **AMBIGUITY RESOLVES TOWARD DATA, THEN BACKWARD IN TIME.** Payroll is worked
in arrears: somebody asking for "week 44" or "Nov 7" means one that has
happened. A bare month and day takes the most recent occurrence on or before
today, and a week number prefers a week that actually has a row. Guessing
forward would open an empty future week and tell the user their data is gone.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from app.services.payroll.week_calendar import (
    current_week_end,
    week_end_for,
    week_number_for,
)

#: Month names Opas accepts, long and short. ⚠️ Built from a single list so
#: "sept" cannot be accepted while "september" is refused.
_MONTH_NAMES: dict[str, int] = {}
for _i, _full in enumerate(
    ("january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"), start=1,
):
    _MONTH_NAMES[_full] = _i
    _MONTH_NAMES[_full[:3]] = _i
_MONTH_NAMES["sept"] = 9

#: "week 44", "wk 44", "payroll week 44", "week #44". ⚠️ Anchored at both ends
#: against the NORMALISED text, so "week 44 dues" does not resolve to a week —
#: that is a different request and the catalogue already answers it.
_WEEK_NUMBER = re.compile(
    r"^(?:payroll\s+)?(?:week|wk)\s*#?\s*(\d{1,2})$"
)

#: An ISO date anywhere in the phrase: "2026-11-07", "week of 2026-11-01".
_ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")

#: "nov 7", "november 7th", "nov 7 2026".
_MONTH_DAY = re.compile(
    r"^([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?$"
)

#: "7 nov", "7th november 2026".
_DAY_MONTH = re.compile(
    r"^(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+)(?:,?\s+(\d{4}))?$"
)

#: Dropped before date parsing so "week of Nov 1" and "Nov 1" are one case.
_LEADING = ("payroll ", "the ", "week ending ", "week of ", "week starting ",
            "w/e ", "we ")


@dataclass(frozen=True)
class WeekPhrase:
    """A phrase understood as one payroll week."""

    #: The Saturday the week ends on — the key every payroll surface uses.
    week_end: date
    #: How it was read, in words, so the caller can say what it understood
    #: rather than silently opening something else. ⚠️ Shown to the user: a
    #: resolver that guesses and does not say so is a resolver that opens the
    #: wrong week and looks right doing it.
    understood_as: str


def _normalise(text: str) -> str:
    return " ".join((text or "").strip().lower().replace("’", "'").split())


def _strip_leading(norm: str) -> str:
    changed = True
    while changed:
        changed = False
        for prefix in _LEADING:
            if norm.startswith(prefix):
                norm = norm[len(prefix):]
                changed = True
    return norm


def _year_for(month: int, day: int, *, today: date) -> int | None:
    """The most recent year in which that month and day fall on or before today.

    ⚠️ **BACKWARD, NOT NEAREST.** "Nov 7" asked on 2026-12-18 means this
    November, not next. Asked on 2026-03-01 it means LAST November — a payroll
    week that has happened — rather than a November nine months away with no
    hours in it.
    """
    for year in (today.year, today.year - 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate <= today:
            return year
    return None


def _as_date(norm: str, *, today: date) -> date | None:
    """A date written any of the ways Opas accepts, or None."""
    iso = _ISO_DATE.search(norm)
    if iso:
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            return None

    for pattern, order in ((_MONTH_DAY, "md"), (_DAY_MONTH, "dm")):
        m = pattern.match(norm)
        if not m:
            continue
        name = m.group(1) if order == "md" else m.group(2)
        day_text = m.group(2) if order == "md" else m.group(1)
        month = _MONTH_NAMES.get(name)
        if month is None:
            continue
        day = int(day_text)
        year = int(m.group(3)) if m.group(3) else _year_for(
            month, day, today=today)
        if year is None:
            return None
        try:
            return date(year, month, day)
        except ValueError:
            return None
    return None


def _week_end_for_number(number: int, *, today: date,
                         known: tuple[date, ...]) -> date | None:
    """The week END carrying that payroll week number.

    ⚠️ **A WEEK NUMBER IS NOT UNIQUE ACROSS YEARS**, so the weeks that have
    DATA are consulted first and the most recent wins. Only when none matches
    is one computed, and then only backward from today — a week number nobody
    has data for is far more likely to be last year's than next year's.
    """
    matching = sorted(
        (w for w in known if week_number_for(w) == number), reverse=True)
    if matching:
        return matching[0]

    # Walk back a year of Saturdays from the week being worked. Bounded, and
    # the bound is why: an unbounded search for a number that cannot occur
    # (54, say) would not terminate.
    cursor = current_week_end(today)
    for _ in range(53):
        if week_number_for(cursor) == number:
            return cursor
        cursor -= timedelta(days=7)
    return None


def resolve_week_phrase(text: str, *, today: date,
                        known_week_ends: tuple[date, ...] = ()
                        ) -> WeekPhrase | None:
    """Read `text` as one payroll week, or return None.

    `known_week_ends` are the weeks this caller may actually see — passed in
    rather than queried here, so the gating stays in one place and this stays
    a pure function of its arguments.

    ⚠️ **RETURNS A WEEK EVEN WHEN NO ROW EXISTS**, deliberately. The Focus
    already opens a week with no data on its `week_end` and offers the upload
    card; refusing here would make "week 51" answer nothing at all, when the
    useful answer is the empty week and a way to fill it.
    """
    norm = _normalise(text)
    if not norm:
        return None

    if norm in ("last week", "the last week", "previous week",
                "the previous week", "week before"):
        return WeekPhrase(current_week_end(today) - timedelta(days=7),
                          understood_as="last week")
    if norm in ("this week", "the current week", "current week"):
        return WeekPhrase(current_week_end(today), understood_as="this week")

    number = _WEEK_NUMBER.match(norm)
    if number:
        found = _week_end_for_number(int(number.group(1)), today=today,
                                     known=known_week_ends)
        if found is None:
            return None
        return WeekPhrase(found, understood_as=f"week {week_number_for(found)}")

    on = _as_date(_strip_leading(norm), today=today)
    if on is None:
        return None
    week_end = week_end_for(on)
    return WeekPhrase(
        week_end,
        understood_as=f"week {week_number_for(week_end)}, "
                      f"the week containing {on.isoformat()}",
    )


__all__ = ["WeekPhrase", "resolve_week_phrase"]
