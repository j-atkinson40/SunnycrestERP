"""The month's dues per member — the workbook's `Sheet1`.

James, 2026-12-16: *"each union member's dues deducted in the month (by check
date, from the register), with the total, matching R-115's Total Remittance."*

Measured against the real workbook (`Payroll 2026 INPUT.xlsx`, md5
`b07dcd0a7b3b26fec786b80a034c799b`), September 2026: thirteen members and a
total of **834.74**, with `DEC 78.29` and `SKUTT 70.42` at the top. The same
query over the real year register reproduces all thirteen figures and the
total to the cent — so this report is a layout over a number the register
already proved, not a second calculation of it.

### Deducted, not calculated

⚠️ **EVERY FIGURE IS WHAT PAYENTRY TOOK, READ OFF THE REGISTER'S OWN `Union`
DEDUCTION LINES.** It is deliberately NOT our own dues: the R-115 is filed
against money that actually left, and `r115_form` takes the same position for
the same reason. A month assembled from `payroll_week_results` would be a
claim about what should have been deducted, which is a different document and
would stop matching the remittance the moment the two diverged — and they do
diverge, by the pennies the register comparison reports every week.

⚠️ **GROUPED BY CHECK DATE, NOT BY WEEK END.** A month's remittance covers the
checks ISSUED in it. The two disagree for any week straddling a month boundary
— week 44 ends 2026-10-31 and is paid on 2026-11-05 — and `monthly_remittance`
records that the grouping is a rule set's choice. Here there is no choice to
make: the register has only check dates.

⚠️ **SUMMED PER PERSON, NEVER "THE FIRST LINE".** A correcting run can put two
`Union` lines on one check, and a member can have more than one check in a
month — thirteen of September's rows span three or four check dates each.
"""
from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import (
    PayrollCheck,
    PayrollCheckLine,
    PayrollReportEmployee,
)

#: The document kind its copies are filed under.
DOCUMENT_KIND = "monthly_dues_by_member"

#: The register's deduction code for union dues. ⚠️ Stated here and in
#: `register_match`; both read the same column for the same reason, and a
#: third spelling would be a third answer to "what is a dues line".
UNION_CODE = "Union"

ZERO = Decimal("0.00")


def month_bounds(year: int, month: int) -> tuple[date, date]:
    """First and last day. ⚠️ `calendar.monthrange`, not a 31-day guess."""
    return (date(year, month, 1),
            date(year, month, calendar.monthrange(year, month)[1]))


def build(db: Session, *, tenant_id: str, year: int, month: int) -> dict[str, Any]:
    """Each member's dues deducted in one month, and the total."""
    first, last = month_bounds(year, month)

    rows = db.execute(
        select(PayrollCheck.emp_id,
               PayrollCheckLine.amount,
               PayrollCheck.person,
               PayrollCheck.check_date)
        .join(PayrollCheckLine, PayrollCheckLine.check_id == PayrollCheck.id)
        .where(PayrollCheck.tenant_id == tenant_id)
        .where(PayrollCheck.check_date >= first)
        .where(PayrollCheck.check_date <= last)
        .where(PayrollCheckLine.kind == "deduction")
        .where(PayrollCheckLine.code == UNION_CODE)
    ).all()

    # ⚠️ The ROSTER's display name where there is one, falling back to the name
    # the register printed. The register is a historical document and prints
    # the name it printed; the roster is what Susan maintains, and a report she
    # reads should use her spelling. Neither is invented.
    roster = {
        e.payentry_file_number: e.display_name
        for e in db.execute(
            select(PayrollReportEmployee)
            .where(PayrollReportEmployee.tenant_id == tenant_id)
        ).scalars().all() if e.payentry_file_number
    }

    per: dict[str, dict[str, Any]] = {}
    for emp_id, amount, person, check_date in rows:
        got = per.setdefault(emp_id, {
            "emp_id": emp_id,
            "person": roster.get(emp_id) or person or emp_id,
            "dues": ZERO,
            "check_dates": set(),
        })
        got["dues"] += (amount or ZERO)
        got["check_dates"].add(check_date)

    members = [
        {"emp_id": v["emp_id"], "person": v["person"], "dues": str(v["dues"]),
         # ⚠️ Carried because it is the first question a reader asks of an odd
         # figure: three check dates in a four-check month is somebody who
         # missed one, which is a fact about the month rather than an error.
         "check_count": len(v["check_dates"])}
        for v in sorted(per.values(),
                        key=lambda v: (-v["dues"], len(v["emp_id"]), v["emp_id"]))
    ]
    total = sum((Decimal(m["dues"]) for m in members), ZERO)

    return {
        "year": year,
        "month": month,
        "month_name": calendar.month_name[month],
        "first_check_date": first.isoformat(),
        "last_check_date": last.isoformat(),
        "members": members,
        "member_count": len(members),
        "total_dues": str(total),
        # The check dates the month actually contained, so a reader can see
        # whether it was a four- or five-check month without counting.
        "check_dates": sorted({d.isoformat() for _e, _a, _p, d in rows}),
    }


def copy_content(report: dict[str, Any]) -> dict[str, Any]:
    """What a frozen copy keeps: the figures, not the layout."""
    return {
        "year": report["year"],
        "month": report["month"],
        "members": report["members"],
        "member_count": report["member_count"],
        "total_dues": report["total_dues"],
        "check_dates": report["check_dates"],
    }


__all__ = ["DOCUMENT_KIND", "UNION_CODE", "build", "copy_content",
           "month_bounds"]
