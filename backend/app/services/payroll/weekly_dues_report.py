"""The weekly dues sheet Susan prints and sends — the workbook's Dues tab.

James, 2026-12-14: *"Her workbook's weekly dues detail goes to Tom and her.
Today Bridgeable shows it on screen only, so this needs a print view."*

### Nothing here computes dues

Every figure comes from `build_report(week, "weekly_dues_detail")`, which reads
STORED results and never recomputes — see `service._rows_from_stored_results`:
*"A report that recalculated on read would silently change after an approved
week if a rate or rule moved."* This module arranges those figures for paper and
adds the one thing the screen derives client-side: the deduction list.

⚠️ **THE COLUMNS ARE THE REPORT'S OWN, NOT A SECOND LIST.** `weekly_dues_detail`
declares `columns`, and that declaration IS the workbook's Dues tab (spec §3:
`a = dues_wage × dues_pct`, `b = (dues_wage / dues_hours) × cap`,
`c = dues_hours × per_hour`, `dues = min(a, b) + c`). A print view with its own
column list would drift from the screen the first time either changed, and the
two would disagree about what the workbook says.

### The deduction list is built here rather than on the page

The Focus derives it in a `useMemo` over the dues rows. The PRINT view cannot:
a copy is evidence, and `record_copy` refuses content the caller did not show —
so the server has to produce the same list the page shows, from the same rows,
or the frozen copy and the paper would differ. One producer, read twice.

⚠️ **`binds` IS CARRIED AND NAMED.** `min(a, b)` resolving to `a` or to `b` is
the question a reader reconciling a sheet against the workbook asks first, and
`engine.binds` already answers it per member — `a`, `b`, `tie` or `zero`.
Dropping it would leave the three components on the page with no statement of
which one the dues used.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.models.payroll_report import PayrollWeek
from app.services.payroll import service as payroll_service

#: The document kind its copies are filed under. Single producer: the registry,
#: the route and the tests all import this rather than spelling it again.
DOCUMENT_KIND = "weekly_dues"

ZERO = Decimal("0.00")


def _paying(row: dict) -> bool:
    """Whether this member's dues are above zero.

    ⚠️ Read off the figure rather than off a flag, exactly as the Focus's own
    deduction list does — `Number(m.dues) > 0`. A member with zero dues is on
    the SHEET (every row is in every total) and off the DEDUCTION LIST, and
    those are two different questions about the same row.
    """
    try:
        return Decimal(row.get("dues") or "0.00") > ZERO
    except Exception:
        return False


def build(db: Session, week: PayrollWeek) -> dict[str, Any]:
    """The printable weekly dues sheet for one week.

    ⚠️ **SERVER-BUILT, BECAUSE THE COPY IS EVIDENCE.** The same shape backs the
    on-screen print view and the frozen copy, so what was printed and what was
    recorded cannot differ. The R-115 copy route takes the same position and
    says why: *"A client posting its own content could freeze anything."*
    """
    from app.services.payroll.week_focus import union_dues_pane

    report = payroll_service.build_report(db, week, "weekly_dues_detail")
    pane = union_dues_pane(db, week)
    rows = list(report.rows or ())

    return {
        "week_number": week.week_number,
        "week_end_date": week.week_end_date.isoformat(),
        "check_date": week.check_date.isoformat(),
        "status": week.status,
        # The report's own column declaration — see the module docstring.
        "columns": [{"key": k, "label": label} for k, label in report.columns],
        "members": rows,
        "members_total": len(rows),
        "members_paying": pane["members_paying"],
        "total_dues": report.totals.get("dues"),
        "total_dues_hours": report.totals.get("dues_hours"),
        # ⚠️ **THE ROUNDED TOTAL, BECAUSE THE COLUMN ABOVE IT IS ROUNDED.**
        # `totals["dues_wage"]` is the EXACT sum and printed as 13277.29605
        # on week 44 — five decimals under a column of two, and 0.00395 away
        # from the sum of the twelve figures printed above it. Tom adds that
        # column up; a total that disagrees with its own column is the same
        # defect as a column that falls off the page, and it was invisible
        # until the columns stopped colliding. `dues_wage_rounded` has been
        # produced alongside it the whole time.
        "total_dues_wage": report.totals.get("dues_wage_rounded"),
        # ⚠️ What Susan hands to Payentry: name and amount, members paying
        # only. Built from the same rows as the sheet above it, so a figure
        # cannot appear in one and not the other.
        "deductions": [
            {"name": r.get("display_name") or r.get("file_number"),
             "file_number": r.get("file_number"),
             "dues": r.get("dues")}
            for r in rows if _paying(r)
        ],
        # The formula in words, with the numbers rather than written into the
        # template — the rule set is effective-dated, so a page that hard-coded
        # "1.45%" would keep saying it after the rate changed.
        "basis": pane["basis"],
    }


def copy_content(sheet: dict[str, Any]) -> dict[str, Any]:
    """What a frozen copy keeps.

    ⚠️ **THE FIGURES AND THE BASIS, NOT THE LAYOUT.** A copy records what the
    document SAID; the renderer and its version are stamped separately by
    `record_copy`, which is what lets a reader tell a reprint that would look
    different from one that would read different.
    """
    return {
        "week_number": sheet["week_number"],
        "week_end_date": sheet["week_end_date"],
        "check_date": sheet["check_date"],
        "members": sheet["members"],
        "members_total": sheet["members_total"],
        "members_paying": sheet["members_paying"],
        "total_dues": sheet["total_dues"],
        "total_dues_hours": sheet["total_dues_hours"],
        "deductions": sheet["deductions"],
        "basis": sheet["basis"],
    }


__all__ = ["DOCUMENT_KIND", "build", "copy_content"]
