"""Everything the payroll roster knows about a person, and the list of them.

⚠️ **THIS EXISTS BECAUSE THE CONTROLS FOR A PERSON WERE REACHABLE ONLY THROUGH
A WEEK THEY WORKED.** Measured on production 2026-12-19. `EmployeeStatusRow`
and `UnionMembershipRow` are both built and tested, and both live inside
`UnionMemberPaneBody`, which opens only from the week table — which renders
only once the week is CALCULATED and lists only people with hours that week.

So the six people whose status needed recording — Mclaurin, Johnson, Pille,
Reeves, Baran, Klock, none paid for months — could not be reached by any
route, and neither could Staring or Leopardi. **A control for "this person has
left" that requires them to be on this week's payroll cannot be used for its
own purpose.** Same shape as the calculate button nobody could press, which
the same day's investigation found: CLAUDE.md §11, *complete machinery behind
an unprovisioned entrance*.

⚠️ **ONE ASSEMBLER FOR TWO SURFACES, DELIBERATELY.** The person pane and the
context carried by a question in the week Focus want the same facts — status,
union, department, rate, last paid, recent hours. Two assemblers would be two
answers about the same person, and the one the question showed would be the
one nobody had checked.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.payroll_report import (
    PayrollCheck,
    PayrollCheckLine,
    PayrollRate,
    PayrollReportEmployee,
)

#: How many recent paid weeks a decision needs. James, 2026-12-19: *"last 4
#: weeks' hours"*. Four is enough to see a pattern and short enough to read.
RECENT_WEEKS = 4


@dataclass(frozen=True)
class PaidWeek:
    """One check, as evidence of a working week."""

    check_date: date
    hours: Decimal
    gross: Decimal

    def as_dict(self) -> dict:
        return {"check_date": self.check_date.isoformat(),
                "hours": str(self.hours), "gross": str(self.gross)}


def _recent_paid_weeks(db: Session, *, tenant_id: str,
                       file_number: str) -> list[PaidWeek]:
    """The last few checks, newest first — from the REGISTER, which is what
    was actually paid rather than what was entered."""
    rows = db.execute(
        select(PayrollCheck.check_date,
               func.coalesce(func.sum(PayrollCheckLine.hours), 0),
               func.coalesce(func.sum(PayrollCheckLine.amount), 0))
        .join(PayrollCheckLine, PayrollCheckLine.check_id == PayrollCheck.id)
        .where(PayrollCheck.tenant_id == tenant_id)
        .where(PayrollCheck.emp_id == file_number)
        .where(PayrollCheckLine.kind == "earning")
        .group_by(PayrollCheck.id, PayrollCheck.check_date)
        .order_by(PayrollCheck.check_date.desc())
        .limit(RECENT_WEEKS)
    ).all()
    return [PaidWeek(check_date=d, hours=h, gross=g) for d, h, g in rows]


def _latest_rate(db: Session, employee_id: str) -> PayrollRate | None:
    return db.execute(
        select(PayrollRate)
        .where(PayrollRate.employee_id == employee_id)
        .order_by(PayrollRate.effective_date.desc())
        .limit(1)
    ).scalars().first()


def describe(db: Session, *, tenant_id: str,
             employee: PayrollReportEmployee) -> dict:
    """One person, with what a decision about them needs.

    ⚠️ **ABSENT FACTS ARE `None`, NEVER A PLAUSIBLE DEFAULT.** "No status
    recorded" and "active" are different things, and conflating them is how a
    roster of 30 people with no statuses at all reads as 30 people at work.
    """
    fn = employee.payentry_file_number
    recent = _recent_paid_weeks(db, tenant_id=tenant_id, file_number=fn)
    rate = _latest_rate(db, employee.id)
    last_paid = db.execute(
        select(func.max(PayrollCheck.check_date))
        .where(PayrollCheck.tenant_id == tenant_id)
        .where(PayrollCheck.emp_id == fn)
    ).scalar()

    return {
        "employee_id": employee.id,
        "file_number": fn,
        "display_name": employee.display_name,
        "dept": employee.dept,
        "dept_source": employee.dept_source,
        "active": employee.active,
        # ⚠️ NULL is "nobody has recorded one", which is what all 30 rows on
        # production carry. The screen must say that rather than "active".
        "payroll_status": employee.payroll_status,
        "payroll_status_since": (employee.payroll_status_since.isoformat()
                                 if employee.payroll_status_since else None),
        "hire_date": (employee.hire_date.isoformat()
                      if employee.hire_date else None),
        "is_union_member": employee.is_union_member,
        "union_join_date": (employee.union_join_date.isoformat()
                            if employee.union_join_date else None),
        "probation_end_date": (employee.probation_end_date.isoformat()
                               if employee.probation_end_date else None),
        "dues_card_signed_date": (employee.dues_card_signed_date.isoformat()
                                  if employee.dues_card_signed_date else None),
        "initiation_fee_due": employee.initiation_fee_due,
        "last_paid": last_paid.isoformat() if last_paid else None,
        "recent_weeks": [w.as_dict() for w in recent],
        "reg_rate": str(rate.reg_rate) if rate else None,
        "ot_rate": str(rate.ot_rate) if rate and rate.ot_rate else None,
    }


def listing(db: Session, *, tenant_id: str) -> list[dict]:
    """Every person on the roster, for the people list.

    ⚠️ **EVERYONE, NOT EVERYONE WITH HOURS.** The list exists so that somebody
    who is not on this week — because they left in January — can be reached at
    all.

    ⚠️ **THE LAST-PAID DATES COME FROM ONE GROUPED QUERY**, not one per
    person. Thirty people is thirty round trips the obvious way, and it gets
    worse every hire.
    """
    paid = dict(db.execute(
        select(PayrollCheck.emp_id, func.max(PayrollCheck.check_date))
        .where(PayrollCheck.tenant_id == tenant_id)
        .group_by(PayrollCheck.emp_id)
    ).all())

    people = db.execute(
        select(PayrollReportEmployee)
        .where(PayrollReportEmployee.tenant_id == tenant_id)
    ).scalars().all()

    out = [
        {
            "employee_id": e.id,
            "file_number": e.payentry_file_number,
            "display_name": e.display_name,
            "dept": e.dept,
            "active": e.active,
            "payroll_status": e.payroll_status,
            "payroll_status_since": (e.payroll_status_since.isoformat()
                                     if e.payroll_status_since else None),
            "is_union_member": e.is_union_member,
            "last_paid": (paid[e.payentry_file_number].isoformat()
                          if paid.get(e.payentry_file_number) else None),
        }
        for e in people
    ]
    # ⚠️ Sorted by file number NUMERICALLY where it is a number — "10" after
    # "9", which a string sort gets wrong and which is how a roster reads.
    out.sort(key=lambda p: (
        0 if (p["file_number"] or "").isdigit() else 1,
        int(p["file_number"]) if (p["file_number"] or "").isdigit() else 0,
        p["file_number"] or "",
    ))
    return out


__all__ = ["RECENT_WEEKS", "PaidWeek", "describe", "listing"]
