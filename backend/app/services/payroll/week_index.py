"""Every payroll week this tenant can open, newest first.

⚠️ **BUILT BECAUSE THERE WAS NO WAY BACK.** Measured in production
2026-12-18 as the payroll-only user: the week Focus opened on the week being
processed and offered no control to reach any other. Week 44 had imported
hours and open questions and could only be reached by typing a URL nobody had
been given. A Focus that can only ever show one week is a Focus with one
entrance, and the entrance moves every Saturday.

⚠️ **THE CURRENT WEEK IS LISTED EVEN WITH NO ROW, AND THAT IS THE POINT.** A
`PayrollWeek` row is created BY the hours upload, so the week being worked on
a Monday morning has none. Listing only rows would mean the picker could not
offer the week the user is most likely to want, and — worse — somebody who
stepped back to week 44 would have no way forward to today.

⚠️ **THE QUESTION COUNT IS THE STORED ONE, NOT THE FOCUS'S.** The Focus shows
"6 to answer" from findings RECOMPUTED on open, minus decisions. Recomputing
findings for every week to build a dropdown would run the whole pairing
pipeline tens of times for one click. What is counted here is a different,
cheaper and exactly-known fact — hours questions that are stored and still
open — and the field is named for what it counts rather than for what the
Focus happens to show.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.payroll_hours_question import PayrollHoursQuestion
from app.models.payroll_report import PayrollWeek
from app.services.payroll.service import CHECK_DATE_OFFSET
from app.services.payroll.week_calendar import (
    current_week_end,
    week_number_for,
)

#: What a week with no row is called. ⚠️ Matches the Focus's own synthesised
#: status, which the page already switches on — `payroll_weeks.status` has a
#: CHECK constraint of ('imported','calculated','approved') and can never hold
#: this, so a second name for the same state would be a second vocabulary.
AWAITING_HOURS = "awaiting_hours"

#: Open, in the question table's own vocabulary.
_OPEN = "open"


@dataclass(frozen=True)
class WeekEntry:
    """One row of the picker."""

    #: None for a week that has no row yet — the Focus opens it on `week_end`.
    week_id: str | None
    week_number: int
    week_start_date: date
    week_end_date: date
    check_date: date
    status: str
    #: Stored hours questions still waiting on somebody. See the module note.
    open_questions: int
    #: The week being processed today. Exactly one entry carries it.
    is_current: bool

    def as_dict(self) -> dict:
        return {
            "week_id": self.week_id,
            "week_number": self.week_number,
            "week_start_date": self.week_start_date.isoformat(),
            "week_end_date": self.week_end_date.isoformat(),
            "check_date": self.check_date.isoformat(),
            "status": self.status,
            "open_questions": self.open_questions,
            "is_current": self.is_current,
        }


def _open_question_counts(db: Session, *, tenant_id: str) -> dict[date, int]:
    """Open questions per week end, in ONE grouped query.

    ⚠️ A count per week in a loop is the shape that makes a dropdown cost
    thirty round trips, and it would get slower every week forever.
    """
    rows = db.execute(
        select(PayrollHoursQuestion.week_end_date, func.count())
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.status == _OPEN)
        .group_by(PayrollHoursQuestion.week_end_date)
    ).all()
    return {when: n for when, n in rows}


def weeks_for_picker(db: Session, *, tenant_id: str,
                     today: date) -> list[WeekEntry]:
    """Every week this tenant can open, newest first.

    ⚠️ `today` is a parameter, never read here. A list whose contents depend
    on the clock cannot be tested without the test asserting against itself.
    """
    counts = _open_question_counts(db, tenant_id=tenant_id)
    current = current_week_end(today)

    rows = db.execute(
        select(PayrollWeek)
        .where(PayrollWeek.tenant_id == tenant_id)
        .order_by(PayrollWeek.week_end_date.desc())
    ).scalars().all()

    out = [
        WeekEntry(
            week_id=w.id,
            week_number=w.week_number,
            week_start_date=w.week_end_date - timedelta(days=6),
            week_end_date=w.week_end_date,
            check_date=w.check_date,
            status=w.status,
            open_questions=counts.get(w.week_end_date, 0),
            is_current=w.week_end_date == current,
        )
        for w in rows
    ]

    # ⚠️ **ONLY WHEN IT IS NOT ALREADY THERE.** Appending unconditionally
    # would show today twice on every week that HAS been uploaded, which is
    # most of them.
    if not any(e.week_end_date == current for e in out):
        out.insert(0, WeekEntry(
            week_id=None,
            week_number=week_number_for(current),
            week_start_date=current - timedelta(days=6),
            week_end_date=current,
            check_date=current + CHECK_DATE_OFFSET,
            status=AWAITING_HOURS,
            open_questions=counts.get(current, 0),
            is_current=True,
        ))

    # ⚠️ Re-sorted rather than assumed: the synthesised current week is
    # inserted at the front and is only newest when no later week exists —
    # a week uploaded ahead of today would otherwise sort behind it.
    out.sort(key=lambda e: e.week_end_date, reverse=True)
    return out


__all__ = ["AWAITING_HOURS", "WeekEntry", "weeks_for_picker"]
