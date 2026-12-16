"""The weekly-40 overtime check, run against a stored week.

James, 2026-12-16, on Sanchez's week 44:

    *"He worked 34 hours and took 8 sick, 42 paid in all. Sue entered 32
    regular, 2 overtime and 8 sick: paid time counted toward the 40, which is
    what the registers showed across the year. Payentry's time system doesn't
    apply that, so Sue fixes it by hand. Bridgeable should catch it as a
    question in the week, with the fix worked out."*

⚠️ **`overtime_rules.check_overtime_split` HAD NO PRODUCTION CALLER.**
Enumerated 2026-12-16: the only things that imported `overtime_rules` were
`computed_correction` (for two constants) and two test files. The rule was
written on 2026-11-10, is correct, and had never once been run against a real
week — so the one disagreement on week 44 went to the accountant's hand
instead of to the Focus. CLAUDE.md §11's complete-machinery-behind-an-
unprovisioned-entrance; this module is the entrance.

⚠️ **IT REPORTS, AND PROPOSES. IT DOES NOT APPLY.** `overtime_rules` opens by
ruling that *"Bridgeable doesn't recalculate overtime. Payentry already splits
REG and OT1."* That stands: the split Payentry produced is what people were
paid. What this adds is a QUESTION with the arithmetic shown and a correction
Susan can press once — which is the same shape the clock-out changes take, and
for the same reason: the hours move only when a person says so.

⚠️ **THE HOURS ARE REBUILT FROM STORED `payroll_hours_lines`, NOT RE-PARSED.**
The export is not kept; the lines it produced are. A check that re-read the PDF
would answer about a file rather than about the week, and would stop working
the moment the file moved.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import (
    PayrollHoursLine,
    PayrollReportEmployee,
    PayrollWeek,
)
from app.services.payroll.overtime_rules import (
    OvertimeDisagreement,
    WEEKLY_OT_THRESHOLD,
    check_overtime_split,
)

ZERO = Decimal("0")

#: The finding's kind, and the key a decision about it is recorded against.
FINDING_KIND = "weekly_overtime_short"


@dataclass(frozen=True)
class _Line:
    """The shape `check_overtime_split` reads. ⚠️ A shim, not a second model:
    the rule takes a parse result and the stored rows carry the same four
    facts, so the rule stays the one implementation."""

    emp_id: str
    work_date: date
    pay_type: str
    hours: Decimal
    home_dept: str | None


@dataclass(frozen=True)
class _Result:
    lines: list[_Line]


#: How a pay type reads in a sentence. ⚠️ James's own wording is *"34 worked +
#: 8 sick"*, not "8 paid" — naming the kind of leave is what makes the finding
#: checkable against the timecard without opening it.
PAID_WORDS = {"PTO": "personal", "Sick": "sick", "Ber": "bereavement",
              "Hol": "holiday", "Vac": "vacation"}


@dataclass(frozen=True)
class WeeklyOvertimeFinding:
    """One person's weekly shortfall, with the leave that made it."""

    disagreement: OvertimeDisagreement
    #: pay type -> hours, for the paid-not-worked half. Empty is impossible
    #: here: without paid time the week would not have crossed the threshold.
    paid: dict[str, Decimal]

    #: The last day this person worked in the week. ⚠️ Carries the correction;
    #: see `proposal`. None when they worked no day at all, which cannot
    #: happen here — a week with no worked hours cannot cross forty.
    last_worked: date | None = None

    @property
    def emp_id(self) -> str:
        return self.disagreement.emp_id

    def paid_phrase(self) -> str:
        """"8 sick", or "4 sick + 8 personal" when there is more than one."""
        parts = [f"{_n(h)} {PAID_WORDS.get(t, t.lower())}"
                 for t, h in sorted(self.paid.items()) if h]
        return " + ".join(parts) if parts else "0 paid"


def _week_lines(db: Session, week: PayrollWeek) -> list[_Line]:
    """This week's stored hours lines, as the rule wants them."""
    from app.services.payroll.service import CHECK_DATE_OFFSET

    rows = db.execute(
        select(PayrollHoursLine)
        .where(PayrollHoursLine.tenant_id == week.tenant_id)
        .where(PayrollHoursLine.work_date >= week.week_end_date - CHECK_DATE_OFFSET)
        .where(PayrollHoursLine.work_date <= week.week_end_date)
    ).scalars().all()
    return [_Line(emp_id=r.emp_id, work_date=r.work_date, pay_type=r.pay_type,
                  hours=r.hours, home_dept=r.home_dept) for r in rows]


def short_overtime(db: Session, week: PayrollWeek) -> list["WeeklyOvertimeFinding"]:
    """Weekly-rule disagreements where Payentry gave LESS overtime than due.

    ⚠️ **LESS, NOT "DIFFERENT".** Payentry giving MORE overtime than the rule
    implies is a real disagreement and a different question — it is money
    already paid, and proposing to take it back is not a one-press correction.
    Those are left to the general split check rather than raised here with a
    fix attached.
    """
    dept_of = {
        e.payentry_file_number: e.dept
        for e in db.execute(
            select(PayrollReportEmployee)
            .where(PayrollReportEmployee.tenant_id == week.tenant_id)
        ).scalars().all()
        if e.payentry_file_number and e.dept
    }
    lines = _week_lines(db, week)
    found = check_overtime_split(_Result(lines), dept_of=dept_of)

    paid_by_emp: dict[str, dict[str, Decimal]] = {}
    for line in lines:
        if line.pay_type in PAID_WORDS:
            got = paid_by_emp.setdefault(line.emp_id, {})
            got[line.pay_type] = got.get(line.pay_type, ZERO) + line.hours

    last_worked: dict[str, date] = {}
    for line in lines:
        if line.pay_type in ("REG", "OT1") and line.hours > ZERO:
            got = last_worked.get(line.emp_id)
            if got is None or line.work_date > got:
                last_worked[line.emp_id] = line.work_date

    return [
        WeeklyOvertimeFinding(d, paid_by_emp.get(d.emp_id, {}),
                              last_worked.get(d.emp_id))
        for d in found
        if d.scope == "week" and d.move_to_overtime > ZERO
    ]


def sentence(f: WeeklyOvertimeFinding, *, who: str) -> str:
    """James's own wording, with this person's arithmetic in it.

    *"Sanchez: 34 worked + 8 sick = 42 paid. With paid time counting toward
    40, 2 hours should be overtime; Payentry shows none."*
    """
    d = f.disagreement
    payentry = ("none" if d.payentry_ot == ZERO
                else f"{_n(d.payentry_ot)} hours")
    return (f"{who}: {_n(d.worked)} worked + {f.paid_phrase()} = "
            f"{_n(d.counted)} paid in all. With paid time counting toward "
            f"{_n(WEEKLY_OT_THRESHOLD)}, {_n(d.rule_ot)} hours should be "
            f"overtime; Payentry shows {payentry}.")


def proposal(f: WeeklyOvertimeFinding) -> dict[str, Any]:
    """The fix, with its arithmetic — a REG→OT move of the shortfall.

    ⚠️ **THE SHORTFALL, NOT THE WHOLE RULE FIGURE.** Payentry may already have
    given some overtime; moving `rule_ot` would double it. The move is what is
    missing, which is the only number that makes the two agree.
    """
    d = f.disagreement
    move = d.move_to_overtime
    return {
        "move_hours": str(move),
        "from_pay_type": "REG",
        "to_pay_type": "OT1",
        "working": (f"{_n(d.worked)} worked + {f.paid_phrase()} "
                    f"= {_n(d.counted)}; {_n(d.counted)} − "
                    f"{_n(WEEKLY_OT_THRESHOLD)} = {_n(d.rule_ot)} overtime, "
                    f"less the {_n(d.payentry_ot)} Payentry already gave "
                    f"= {_n(move)} to move"),
        "after": {"reg_hrs": _n(d.worked - d.payentry_ot - move),
                  "ot_hrs": _n(d.payentry_ot + move)},
        # ⚠️ **THE DATE IS A CARRIER, NOT A CLAIM.** The rule is WEEKLY — the
        # forty is crossed by the week, not by a day — and `payroll_hour_
        # corrections.work_date` is NOT NULL, so the pair of corrections has to
        # land on some date. The last day the person worked is used, and the
        # reason says the hours are not attributed to that day's work. Picking
        # the day the 40 was crossed would be worse: with paid time counting,
        # there is no such day.
        "on_date": f.last_worked.isoformat() if f.last_worked else None,
        "reason": (f"Weekly 40 with paid time counting toward it: "
                   f"{_n(d.counted)} paid, {_n(d.rule_ot)} overtime due, "
                   f"{_n(move)} short. Dated to the last worked day; the rule "
                   f"is weekly and these hours are not that day's work."),
    }


def _n(v: Decimal) -> str:
    """A number the way a sentence wants it: 2, not 2.00 — and 40, not 4E+1.

    ⚠️ **`Decimal.normalize()` GOES EXPONENTIAL ON ROUND NUMBERS.**
    `Decimal("40").normalize()` is `Decimal("4E+1")`, and the first run of this
    put *"paid time counting toward 4E+1"* in front of Susan. Caught by reading
    the sentence, which is the only thing that would have.
    """
    if not isinstance(v, Decimal):
        return str(v)
    t = format(v.normalize(), "f")
    return t.rstrip("0").rstrip(".") if "." in t else t


__all__ = ["FINDING_KIND", "PAID_WORDS", "WeeklyOvertimeFinding",
           "proposal", "sentence", "short_overtime"]
