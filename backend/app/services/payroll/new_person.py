"""Somebody worked this week who is not on the roster yet.

⚠️ **THE RULE THIS IMPLEMENTS, AND WHY IT CHANGED.** Payroll 3's identity check
blocked a week on any unknown employee id, to catch the mis-read that turned a
real id into 12008. Correct about the danger — and it blocks every new hire,
because a new person's FIRST week of hours necessarily arrives before they have
ever been paid, so they are in no register. Measured on the real week-44
export: one person, Mariesa Leopardi (#38), held the whole week, with payroll
due Wednesday.

James, 2026-12-07: the week goes in and the new person becomes a question.

    mis-read      one id under two names · a name with a digit · an id out of
                  range                              → still refuses the file
    new person    unknown id, consistent plausible name, hours worked
                  → the week imports, THEIR LINES ARE HELD, the Focus asks
    name only     unknown id, no hours               → listed once, no question

⚠️ **"HELD" IS NOT A NEW MECHANISM.** `_write_week` writes a
`payroll_week_line` only for people on the roster — so an unconfirmed person's
raw hours are stored and no figure counts them. Admitting them writes the line
that was never written. Nothing is deleted, nothing is recomputed from a
different source; the same stored lines are bucketed the same way.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def _hours_text(value) -> str:
    """Hours as the export prints them — two decimals.

    ⚠️ **THE COLUMN HOLDS FOUR AND THE FILE PRINTS TWO.** Measured on the real
    week-44 export: 41.36, 708.61. Rendering the stored scale would put
    "41.3600" in a question a person reads, which is noise dressed as
    precision. The stored value is untouched; this is the surface's form.
    """
    from decimal import Decimal

    if value is None:
        return "0.00"
    return f"{Decimal(value):.2f}"


@dataclass
class Admission:
    emp_id: str
    employee_id: str
    week_lines_written: int
    hours_released: str


def pending_for_week(db: Session, *, tenant_id: str, week_end_date: date
                     ) -> list[dict]:
    """Who worked this week, has hours stored, and is still not on the roster.

    ⚠️ **DERIVED FROM THE STORED LINES, NOT FROM THE IMPORT'S FINDING.** A
    finding is a sentence written once at import time; this is the live answer,
    so a person added by some other route simply stops appearing. Reading the
    finding would leave the question on screen after it had been answered.
    """
    from sqlalchemy import func, select

    from app.models.payroll_report import PayrollHoursLine, PayrollReportEmployee

    on_roster = {e for (e,) in db.execute(
        select(PayrollReportEmployee.payentry_file_number).where(
            PayrollReportEmployee.tenant_id == tenant_id)).all() if e}

    # ⚠️ **SCOPED TO THE WEEK'S CURRENT IMPORT.** A re-imported week holds both
    # files' lines, so an unscoped `sum(hours)` reads the sum of both — and this
    # one decides whether somebody "actually WORKED", so a doubled total could
    # turn a name-only row into a question about hours nobody worked. No current
    # import means nobody is in the export, not everybody who ever was.
    from app.services.payroll.hours_import import current_import_id

    current = current_import_id(db, tenant_id=tenant_id,
                                week_end_date=week_end_date)
    rows = db.execute(
        select(PayrollHoursLine.emp_id,
               func.max(PayrollHoursLine.name),
               func.sum(PayrollHoursLine.hours))
        .where(PayrollHoursLine.tenant_id == tenant_id,
               PayrollHoursLine.week_end_date == week_end_date,
               PayrollHoursLine.import_id == current)
        .group_by(PayrollHoursLine.emp_id)).all() if current else []

    out = []
    for emp_id, name, hours in rows:
        if emp_id in on_roster:
            continue
        # ⚠️ Only people who actually WORKED become a question. A name-only row
        # is listed by the import's finding and asks nothing — there is no
        # decision to make about somebody with no hours.
        if not hours:
            continue
        out.append({"emp_id": emp_id, "name": name or "",
                    "hours": _hours_text(hours)})
    return sorted(out, key=lambda p: (len(p["emp_id"]), p["emp_id"]))


def admit(db: Session, *, tenant_id: str, emp_id: str, week_end_date: date,
          display_name: str | None = None, hire_date: date | None = None,
          is_union_member: bool = False,
          union_join_date: date | None = None) -> Admission:
    """Put the person on the roster and release their held hours into the week.

    ⚠️ **THE ANSWER IS THE ACT.** The question the Focus asks is "add to the
    roster?", and answering it has to do both halves — a roster row with no
    week line would leave the week still missing their hours, silently, with
    the question gone.

    ⚠️ **A UNION JOB CARRIES A PROBATION END DATE** and it is derived here
    rather than typed, so the same arithmetic produces it for everybody. The
    rule set owns the length; this owns only that it starts at the union join
    date (or the hire date when that is all there is).
    """
    from app.models.payroll_report import (
        PayrollHoursLine,
        PayrollReportEmployee,
        PayrollWeek,
        PayrollWeekLine,
    )
    from app.services.payroll.hours_import import _bucket_totals

    # ⚠️ Scoped for the same reason, and it matters more here: these lines are
    # bucketed into the week's REG/OT figures for somebody being released onto
    # the roster. Both files' lines would release double the hours.
    from app.services.payroll.hours_import import current_import_id as _cur

    _current = _cur(db, tenant_id=tenant_id, week_end_date=week_end_date)
    lines = (db.query(PayrollHoursLine)
             .filter(PayrollHoursLine.tenant_id == tenant_id,
                     PayrollHoursLine.emp_id == emp_id,
                     PayrollHoursLine.week_end_date == week_end_date,
                     PayrollHoursLine.import_id == _current)
             .all()) if _current else []
    if not lines:
        raise ValueError(
            f"no stored hours for employee {emp_id} in the week ending "
            f"{week_end_date}. Nothing to release.")

    employee = (db.query(PayrollReportEmployee)
                .filter(PayrollReportEmployee.tenant_id == tenant_id,
                        PayrollReportEmployee.payentry_file_number == emp_id)
                .first())
    if employee is None:
        employee = PayrollReportEmployee(
            tenant_id=tenant_id,
            payentry_file_number=emp_id,
            display_name=(display_name
                          or next((l.name for l in lines if l.name), "")
                          or f"Employee {emp_id}"),
            hire_date=hire_date,
            is_union_member=is_union_member,
            union_join_date=union_join_date or (hire_date
                                                if is_union_member else None),
        )
        db.add(employee)
        db.flush()

    week = (db.query(PayrollWeek)
            .filter(PayrollWeek.tenant_id == tenant_id,
                    PayrollWeek.week_end_date == week_end_date)
            .first())
    written = 0
    if week is not None:
        existing = (db.query(PayrollWeekLine)
                    .filter(PayrollWeekLine.week_id == week.id,
                            PayrollWeekLine.employee_id == employee.id)
                    .first())
        if existing is None:
            buckets = _bucket_totals(lines)
            db.add(PayrollWeekLine(
                week_id=week.id, employee_id=employee.id,
                reg_hrs=buckets.get("reg_hrs"),
                ot_hrs=buckets.get("ot_hrs"),
                personal_hrs=buckets.get("personal_hrs"),
                sick_hrs=buckets.get("sick_hrs"),
            ))
            written = 1
    db.flush()
    total = sum((l.hours for l in lines), start=lines[0].hours * 0)
    logger.info("payroll: admitted %s (#%s) into week %s, %s hours released",
                employee.display_name, emp_id, week_end_date, total)
    return Admission(emp_id=emp_id, employee_id=employee.id,
                     week_lines_written=written,
                     hours_released=_hours_text(total))
