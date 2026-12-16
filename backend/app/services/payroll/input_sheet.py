"""The week's input sheet — the workbook's `Input` tab.

James, 2026-12-16: *"It's the sheet Susan works from to enter payroll in
Payentry, and it's the one she'll miss most."*

Measured against the real workbook (`Payroll 2026 INPUT.xlsx`, md5
`b07dcd0a7b3b26fec786b80a034c799b`, week 44) rather than described: departments
101, 201, 103, 106, 107, 108, 111 in that order; salaried people showing `s`
where their REG hours would be; a totals row; and `MISC$ 3500` against one
person in 108.

### Where each column comes from

    REG / OT / PERS / SICK   the hours import, plus live corrections
    BERV / WINTER            the week line's own columns  ⚠️ see below
    VAC $ / VAC HRS          approved vacation PAYMENTS for this week
    UNION DUES $             stored results — never recomputed
    MISC $                   `payroll_week_misc`, which Susan types (r250)
    DEPT                     ⚠️ see below

⚠️ **BEREAVEMENT AND WINTER ARE SHOWN AND ARE STRUCTURALLY ALWAYS ZERO TODAY.**
`PayrollWeekLine` has the columns; nothing fills them. `PAY_TYPE_TO_BUCKET` maps
exactly four Payentry pay types — `REG`, `OT1`, `PTO`, `Sick` — and
`_bucket_totals` CONTINUES past anything else. So if Payentry ever emits a
bereavement or winter pay type, those hours are dropped from the buckets and
this column goes on printing 0 with nothing saying otherwise. Week 44's real
export carries only the four mapped types, which is why nobody has noticed.
`unbucketed` below is the guard: the sheet reports any pay type the week
carried that no column covers, so a zero that should not be zero announces
itself instead of being read.

⚠️ **DEPARTMENT IS NOT RECORDED ON THE ROSTER AND CANNOT BE FOR EVERYBODY.**
Measured read-only on production 2026-12-16: **0 of 30** roster rows carry a
`dept`, and nothing in `app/` ever writes one — the only `dept=` writes are on
punch rows. This sheet therefore takes a department from THIS WEEK'S HOURS
LINES (`home_dept`, which the parser does read) and falls back to the roster.
For week 44 that covers 18 of 25 people; the other seven appear in the export
with a name, no hours and no department, and four of them are in the workbook's
201 and 111 — departments no export this week mentions at all.

⚠️ **PEOPLE WITH NO DEPARTMENT ARE GROUPED LAST UNDER A STATED HEADING, NEVER
GUESSED INTO ONE AND NEVER DROPPED.** Putting them in 103 because most people
are would be inventing the one fact the sheet is organised by; leaving them out
would hand Susan a sheet missing four people she has to enter.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import (
    PayrollHoursLine,
    PayrollReportEmployee,
    PayrollVacation,
    PayrollVacationPayment,
    PayrollWeek,
    PayrollWeekLine,
    PayrollWeekMisc,
)
from app.services.payroll import service as payroll_service

#: The document kind its copies are filed under.
DOCUMENT_KIND = "weekly_input_sheet"

ZERO = Decimal("0.00")
ZERO_HRS = Decimal("0")

#: ⚠️ **THE WORKBOOK'S OWN ORDER, READ OFF THE SHEET**, not sorted numerically:
#: 201 sits between 101 and 103 and 111 comes last. Sorting would quietly
#: reorder the page Susan reads top to bottom.
DEPT_ORDER = ("101", "201", "103", "106", "107", "108", "111")

#: Where somebody with no department lands. ⚠️ A STATED GROUP, not a guess and
#: not an omission — see the module docstring.
NO_DEPT = "not recorded"

#: The columns, in the workbook's order. ⚠️ `STN-BUCKS` is deliberately absent:
#: the bonus is retired (James, twice), and its column is 0 for every row of
#: every week. `NY COVID` and `WKS PAY` are absent because James ruled them
#: ignored on 2026-12-16 — removed from the sheet and the page entirely, with
#: no "unanswered" note. ⚠️ This comment described an `open_questions` field
#: for one revision after that field was deleted.
COLUMNS: tuple[tuple[str, str], ...] = (
    ("dept", "DEPT"),
    ("file_number", "FILE #"),
    ("display_name", "NAME"),
    ("reg_hrs", "REG HRS"),
    ("ot_hrs", "OT HRS"),
    ("personal_hrs", "PERS HRS"),
    ("sick_hrs", "SICK HRS"),
    ("bereavement_hrs", "BERV HRS"),
    ("winter_hrs", "Winter Hr."),
    ("misc_amt", "MISC$"),
    ("vac_amt", "VAC $"),
    ("vac_hrs", "VAC HRS"),
    ("union_dues", "UNION DUES $"),
)

#: ⚠️ **`NY COVID` AND `WKS PAY` ARE GONE, RULED 2026-12-16.** They were
#: carried as open questions on the page; James: *"ignore both. Remove them
#: from the sheet and the page entirely; no 'unanswered' note."* `STN-BUCKS`
#: went the same way earlier, as retired. The week line still HAS an
#: `ny_covid_hrs` and a `weeks_pay` column — nothing fills either, and nothing
#: now reads either.

#: Hour fields the sheet reads off the week line.
_HOUR_FIELDS = ("reg_hrs", "ot_hrs", "personal_hrs", "sick_hrs",
                "bereavement_hrs", "winter_hrs")

#: Which week-line field a live correction's `pay_type` adjusts.
#: ⚠️ Mirrors `hours_parser.PAY_TYPE_TO_BUCKET`, which is the map the import
#: uses. Stated again rather than imported so a correction for a pay type the
#: import cannot bucket is visible here as a KeyError-free miss rather than
#: landing in the wrong column.
_CORRECTION_FIELD = {"REG": "reg_hrs", "OT1": "ot_hrs",
                     "PTO": "personal_hrs", "Sick": "sick_hrs"}


def _dept_of(home_depts: dict[str, str], emp: PayrollReportEmployee | None,
             file_number: str) -> str:
    """This week's worked department, else the roster's, else `NO_DEPT`."""
    got = home_depts.get(file_number) or (emp.dept if emp else None)
    return str(got).strip() if got else NO_DEPT


def _dept_sort_key(dept: str) -> tuple[int, str]:
    """The workbook's order, then anything new, then `NO_DEPT` last."""
    if dept == NO_DEPT:
        return (len(DEPT_ORDER) + 1, "")
    if dept in DEPT_ORDER:
        return (DEPT_ORDER.index(dept), "")
    # ⚠️ A department the workbook does not list is REAL and goes after the
    # known ones rather than being dropped — a new department is a thing that
    # happens, and a person vanishing from the sheet is not an acceptable way
    # to learn about it.
    return (len(DEPT_ORDER), dept)


def build(db: Session, week: PayrollWeek) -> dict[str, Any]:
    """The printable input sheet for one week.

    ⚠️ **SERVER-BUILT, BECAUSE THE COPY IS EVIDENCE** — the same position the
    weekly dues sheet and the R-115 copy route take.
    """
    from app.services.payroll.week_focus import live_corrections

    roster = {
        e.payentry_file_number: e
        for e in db.execute(
            select(PayrollReportEmployee)
            .where(PayrollReportEmployee.tenant_id == week.tenant_id)
        ).scalars().all() if e.payentry_file_number
    }
    by_id = {e.id: fn for fn, e in roster.items()}

    lines = {
        line.employee_id: line
        for line in db.execute(
            select(PayrollWeekLine).where(PayrollWeekLine.week_id == week.id)
        ).scalars().all()
    }

    # This week's worked department, from the hours lines the import stored.
    home_depts: dict[str, str] = {}
    for emp_id, home_dept in db.execute(
        select(PayrollHoursLine.emp_id, PayrollHoursLine.home_dept)
        .where(PayrollHoursLine.tenant_id == week.tenant_id)
        .where(PayrollHoursLine.work_date >= week.week_end_date - payroll_service.CHECK_DATE_OFFSET)
        .where(PayrollHoursLine.work_date <= week.week_end_date)
    ).all():
        if home_dept:
            home_depts.setdefault(emp_id, str(home_dept).strip())

    # ⚠️ Pay types the week carried that no column covers. See the docstring:
    # the alternative is a bereavement column that prints 0 for ever.
    unbucketed = sorted({
        pt for (pt,) in db.execute(
            select(PayrollHoursLine.pay_type)
            .where(PayrollHoursLine.tenant_id == week.tenant_id)
            .where(PayrollHoursLine.work_date >= week.week_end_date - payroll_service.CHECK_DATE_OFFSET)
            .where(PayrollHoursLine.work_date <= week.week_end_date)
        ).all() if pt not in _CORRECTION_FIELD
    })

    corrections: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: defaultdict(lambda: ZERO_HRS))
    for c in live_corrections(db, tenant_id=week.tenant_id,
                              week_end_date=week.week_end_date):
        field = _CORRECTION_FIELD.get(c.pay_type)
        if field:
            corrections[c.emp_id][field] += c.hours

    vac: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"vac_amt": ZERO, "vac_hrs": ZERO_HRS})
    for employee_id, pay, bonus, hours in db.execute(
        select(PayrollVacation.employee_id, PayrollVacationPayment.vac_pay,
               PayrollVacationPayment.vac_bonus, PayrollVacationPayment.hours)
        .join(PayrollVacation,
              PayrollVacation.id == PayrollVacationPayment.vacation_id)
        .where(PayrollVacationPayment.tenant_id == week.tenant_id)
        .where(PayrollVacationPayment.week_end_date == week.week_end_date)
    ).all():
        fn = by_id.get(employee_id)
        if fn is None:
            continue
        # ⚠️ Pay AND bonus. The workbook has one VAC $ column and Susan enters
        # one figure; splitting them here would make the sheet disagree with
        # what she types.
        vac[fn]["vac_amt"] += (pay or ZERO) + (bonus or ZERO)
        vac[fn]["vac_hrs"] += (hours or ZERO_HRS)

    misc = {
        m.emp_id: m
        for m in db.execute(
            select(PayrollWeekMisc)
            .where(PayrollWeekMisc.tenant_id == week.tenant_id)
            .where(PayrollWeekMisc.week_end_date == week.week_end_date)
            .where(PayrollWeekMisc.superseded_at.is_(None))
        ).scalars().all()
    }

    dues = {
        r["file_number"]: r
        for r in (payroll_service.build_report(
            db, week, "weekly_dues_detail").rows or ())
    }

    salaried = _salaried_ids(db, week)

    rows: list[dict[str, Any]] = []
    for fn, emp in roster.items():
        line = lines.get(emp.id)
        has_hours = line is not None
        in_vac = fn in vac
        in_misc = fn in misc
        # ⚠️ **EVERYONE ON THE ROSTER, which is the workbook's own population**
        # — it lists people with no hours (one on comp, one with none that
        # week) because Susan still looks for them. Somebody with nothing at
        # all this week still gets a row; the alternative is a sheet whose
        # length changes week to week for reasons that are not stated on it.
        row: dict[str, Any] = {
            "dept": _dept_of(home_depts, emp, fn),
            "file_number": fn,
            "display_name": emp.display_name,
            "salaried": fn in salaried,
        }
        for field in _HOUR_FIELDS:
            base = getattr(line, field, ZERO_HRS) if has_hours else ZERO_HRS
            row[field] = str(base + corrections[fn][field])
        row["misc_amt"] = str(misc[fn].amount) if in_misc else "0.00"
        row["misc_note"] = misc[fn].note if in_misc else None
        row["vac_amt"] = str(vac[fn]["vac_amt"]) if in_vac else "0.00"
        row["vac_hrs"] = str(vac[fn]["vac_hrs"]) if in_vac else "0"
        row["union_dues"] = dues[fn]["dues"] if fn in dues else "0.00"
        rows.append(row)

    rows.sort(key=lambda r: (_dept_sort_key(r["dept"]),
                             len(r["file_number"]), r["file_number"]))

    groups: list[dict[str, Any]] = []
    for row in rows:
        if not groups or groups[-1]["dept"] != row["dept"]:
            groups.append({"dept": row["dept"], "rows": []})
        groups[-1]["rows"].append(row)

    unplaced = _unplaced(db, week, rows)

    return {
        "week_number": week.week_number,
        "week_end_date": week.week_end_date.isoformat(),
        "check_date": week.check_date.isoformat(),
        "status": week.status,
        "columns": [{"key": k, "label": label} for k, label in COLUMNS],
        "groups": groups,
        "rows": rows,
        "row_count": len(rows),
        "totals": _totals(rows),
        # ⚠️ **NAMED AND REASONED, NOT COUNTED.** A sheet whose spine is the
        # department must say who it could not place and why. The count alone
        # carried a hardcoded explanation — *"the roster does not carry a
        # department for anybody yet"* — which was true before r251 and went
        # on printing under a sheet showing seven departments.
        "unplaced": unplaced,
        "unbucketed_pay_types": unbucketed,
    }


def _salaried_ids(db: Session, week: PayrollWeek) -> set[str]:
    """Who the register says is salaried, as of this week's check date.

    ⚠️ **READ OFF THE EMPLOYMENT FACT, NOT OFF "has no REG hours".** The
    workbook prints `s` for salaried people, and three of week 44's rows have
    neither `s` nor hours — one on comp and two with none that week. Inferring
    `s` from an empty REG column would print it against all three.

    ⚠️ `classify_employment` already owns this and says why its window is per
    employee: *"Somebody who stopped being paid a month ago has no checks
    inside a global window."* A second rule here would be a second answer to
    "is this person salaried", and the R-115 already depends on the first.
    """
    from app.models.payroll_report import PayrollCheck
    from app.services.payroll.employment import classify_employment

    checks = db.execute(
        select(PayrollCheck).where(PayrollCheck.tenant_id == week.tenant_id)
    ).scalars().all()
    return {
        emp_id for emp_id, e in
        classify_employment(checks, before=week.check_date).items()
        if e.is_salaried
    }


#: Why somebody has no department, in the words the sheet prints.
#: ⚠️ **TWO DIFFERENT FACTS, AND THE SHEET SAYS WHICH.** A new hire the
#: register has never paid cannot have a department; somebody the register HAS
#: paid, whose checks all predate the parser carrying the section header,
#: could have one and does not. The first resolves itself on the next payroll;
#: the second needs a register re-upload. A single sentence covering both told
#: Susan to wait for neither.
NEVER_PAID = "not yet on any register"
NO_DEPARTMENT_ON_CHECKS = "on the register, but no check carries a department"


def _unplaced(db: Session, week: PayrollWeek,
              rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Who the sheet could not place, and why — in the sheet's own order."""
    from app.models.payroll_report import PayrollCheck

    missing = [r for r in rows if r["dept"] == NO_DEPT]
    if not missing:
        # ⚠️ The common case, and it costs no query. The sentence disappears
        # entirely rather than rendering "0 of 29".
        return []

    paid_ever = {
        emp_id for (emp_id,) in db.execute(
            select(PayrollCheck.emp_id)
            .where(PayrollCheck.tenant_id == week.tenant_id)
            .where(PayrollCheck.emp_id.in_([r["file_number"] for r in missing]))
            .distinct()
        ).all()
    }
    return [
        {
            "file_number": r["file_number"],
            "display_name": r["display_name"],
            "reason": (NO_DEPARTMENT_ON_CHECKS
                       if r["file_number"] in paid_ever else NEVER_PAID),
        }
        for r in missing
    ]


def _totals(rows: list[dict[str, Any]]) -> dict[str, str]:
    """The workbook's totals row.

    ⚠️ **SALARIED PEOPLE CONTRIBUTE NO REG HOURS**, which is what the workbook
    does: its REG total for week 44 is 616.45 over the hourly rows, with `s` in
    the salaried ones. A total that summed a zero for them would be the same
    number only by accident.
    """
    out: dict[str, Decimal] = {}
    for field in _HOUR_FIELDS + ("misc_amt", "vac_amt", "vac_hrs", "union_dues"):
        total = ZERO
        for row in rows:
            if field == "reg_hrs" and row["salaried"]:
                continue
            total += Decimal(row[field])
        out[field] = total
    return {k: str(v) for k, v in out.items()}


def copy_content(sheet: dict[str, Any]) -> dict[str, Any]:
    """What a frozen copy keeps: the figures, not the layout."""
    return {
        "week_number": sheet["week_number"],
        "week_end_date": sheet["week_end_date"],
        "check_date": sheet["check_date"],
        "rows": sheet["rows"],
        "row_count": sheet["row_count"],
        "totals": sheet["totals"],
        "unplaced": sheet["unplaced"],
        "unbucketed_pay_types": sheet["unbucketed_pay_types"],
    }


__all__ = ["COLUMNS", "DEPT_ORDER", "DOCUMENT_KIND", "NEVER_PAID",
           "NO_DEPARTMENT_ON_CHECKS", "NO_DEPT", "build", "copy_content"]
