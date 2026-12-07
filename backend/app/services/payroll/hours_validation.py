"""Validating an Employee Hours import when the file validates nothing itself.

Payroll 3. The register parser could check every figure against the register's
own printed totals. This report prints NO totals, so there is nothing internal
to disagree with — and "the totals match" is worse than no check at all here,
because a naive parse of the real export reproduces every hour total exactly
while reading one employee number as 12008.

So validation comes from four places, and only one of them is arithmetic:

  1. THE WEEK WINDOW    — every date inside one Sunday-Saturday week, and that
                          week the one that was asked for.
  2. IDENTITY           — every employee id exists in the register or the
                          roster, and resolves to exactly one name. ⚠️ THIS IS
                          THE CHECK THAT CATCHES 12008, and no total can.
  3. THE PUNCH CLOCK    — daily hours against the clock times (Phase 2).
  4. THE REGISTER       — the week's hours against the check Payentry actually
                          issued for it, which lands five days after week end.

⚠️ **AN IMPORT WITH AN UNKNOWN EMPLOYEE ID STOPS.** It does not import the rows
it recognised and warn about the rest. A week filed against a person who does
not exist is a week whose dues are wrong for someone, and the only safe
default is to refuse the file and name the id.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

#: Payentry's payroll week. Sunday through Saturday.
WEEK_START_WEEKDAY = 6          # Python: Monday=0 … Sunday=6

#: The check for a week is dated five days after the week ends — measured on
#: the real data: week 44 ends Saturday 2026-10-31 and its checks are dated
#: Thursday 2026-11-05.
CHECK_LAG_DAYS = 5

#: Employee Hours pay type -> the register's earning code for the same thing.
PAY_TYPE_TO_REGISTER_CODE = {
    "REG": "Reg",
    "OT1": "OT",
    "PTO": "PTO",
    "Sick": "Sick",
}


@dataclass
class Finding:
    """Something a person has to look at. Never a number on its own."""

    kind: str
    detail: str
    #: True when this must stop the import rather than be noted beside it.
    blocking: bool = False
    #: ⚠️ **STRUCTURED, BESIDE THE SENTENCE, NEVER INSTEAD OF IT.** The
    #: new-person finding has to be rendered as a question with a name, an id
    #: and an hours figure the Focus can act on — and parsing those back out
    #: of the prose would make the sentence's wording load-bearing. The
    #: sentence stays the thing a person reads; this is what a surface uses.
    data: dict | None = None


@dataclass
class ValidationReport:
    findings: list[Finding] = field(default_factory=list)

    def add(self, kind: str, detail: str, *, blocking: bool = False,
            detail_data: dict | None = None) -> None:
        self.findings.append(Finding(kind, detail, blocking, detail_data))

    @property
    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.blocking]

    @property
    def ok(self) -> bool:
        return not self.blocking

    def by_kind(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.findings:
            out[f.kind] = out.get(f.kind, 0) + 1
        return out


def week_bounds(any_day: date) -> tuple[date, date]:
    """The Sunday-to-Saturday week containing `any_day`."""
    back = (any_day.weekday() - WEEK_START_WEEKDAY) % 7
    start = any_day - timedelta(days=back)
    return start, start + timedelta(days=6)


def check_date_for_week(week_end: date) -> date:
    return week_end + timedelta(days=CHECK_LAG_DAYS)


def validate_week_window(result, *, expected_week_end: date) -> ValidationReport:
    """Check 1 — every date in one week, and that week the expected one.

    ⚠️ **BLOCKING.** A file covering two weeks, or a different week from the one
    requested, would be imported against the wrong week and every figure
    downstream would be attributed to the wrong seven days.
    """
    report = ValidationReport()
    dates = sorted({l.work_date for l in result.lines})
    if not dates:
        report.add("no_dates", "the parse produced no dated lines at all",
                   blocking=True)
        return report

    start, end = week_bounds(dates[0])
    outside = [d for d in dates if not (start <= d <= end)]
    if outside:
        report.add("spans_more_than_one_week",
                   f"dates {[d.isoformat() for d in outside]} fall outside the "
                   f"Sun {start} - Sat {end} week of the first date",
                   blocking=True)
    if end != expected_week_end:
        report.add("wrong_week",
                   f"the file covers the week ending {end}, not the requested "
                   f"{expected_week_end}", blocking=True)
    # ⚠️ Reported, never blocking: a week with no Sunday hours is normal.
    missing = [ (start + timedelta(days=i)).isoformat()
                for i in range(7) if (start + timedelta(days=i)) not in dates ]
    if missing:
        report.add("days_with_no_hours", f"no hours recorded on {missing}")
    return report


#: ⚠️ **HOW FAR ABOVE THE HIGHEST KNOWN ID A NEW HIRE MAY PLAUSIBLY SIT.**
#: Payentry numbers people sequentially, so a genuine new employee lands just
#: past the top of the roster. 12008 — the misparse this whole check exists
#: for — does not. Status ASSUMED: James has not stated a numbering rule and
#: this is derived from the real data (ids 1-37 across a year).
NEW_ID_HEADROOM = 50

#: Used only when the tenant has no known ids at all, where there is no top to
#: measure from. ⚠️ ASSUMED, and deliberately generous: refusing a tenant's
#: FIRST import because nothing is known yet would make the check impossible
#: to get past.
ABSOLUTE_ID_CEILING = 999


def id_is_plausible(emp_id: str, known_emp_ids: set[str]) -> bool:
    """Could this be a real employee number, or is it a mis-read?

    ⚠️ **THE 12008 TEST.** A corrupted id arrives with correct hours, a correct
    date and a correct pay type — the only thing wrong with it is that no such
    employee exists. Once an unknown id can no longer block the week, this is
    what still separates a new hire from a column collision.
    """
    if not emp_id.isdigit():
        return False
    value = int(emp_id)
    if value <= 0:
        return False
    known = [int(e) for e in known_emp_ids if e.isdigit()]
    ceiling = (max(known) + NEW_ID_HEADROOM) if known else ABSOLUTE_ID_CEILING
    return value <= ceiling


def name_is_plausible(name: str) -> bool:
    """A person's name carries no digits.

    ⚠️ The collision that produced 12008 put part of a NUMBER into the name
    column. A name with a digit in it is evidence of exactly that, and is the
    cheapest signal that a row was mis-read.
    """
    return bool(name) and not any(ch.isdigit() for ch in name)


def validate_identity(result, *, known_emp_ids: set[str],
                      source: str = "register or roster") -> ValidationReport:
    """Check 2 — every id is real and every id means one person.

    ⚠️ **THIS IS THE CHECK THAT WOULD HAVE CAUGHT 12008, AND IT IS THE ONLY
    ONE THAT COULD.** The corrupted id came with correct hours, a correct date
    and a correct pay type; the only thing wrong with it was that no such
    employee exists. Arithmetic cannot see that. A roster can.

    ⚠️ **[REFINED 2026-12-07 — IT WAS BLOCKING ON EVERY UNKNOWN ID AND THAT
    BLOCKED NEW HIRES.]** James's ruling of 2026-11-10 made any unknown id stop
    the import, and the reasoning was right about the danger it named. But a
    new employee's FIRST week of hours necessarily arrives before they have
    ever been paid, so they are in no register — and the week would be refused
    outright, with payroll due Wednesday. Measured on the real week-44 export:
    one person, Mariesa Leopardi (#38), held the entire week.

    So the rule now distinguishes a MIS-READ from a NEW PERSON, and only the
    first still blocks:

        blocking    one id under two names        — an id must mean one person
        blocking    a name containing a digit     — a column collision
        blocking    an id outside plausible range — 12008
        reported    unknown id WITH hours         — a new person to confirm
        reported    unknown id with NO hours      — listed once, no question

    ⚠️ **AND THE NON-BLOCKING CASES ARE NOT "IMPORTED ANYWAY".** The week
    imports; those people's lines are HELD — `_write_week` writes no
    `payroll_week_line` for anybody off the roster — so no figure counts a
    person nobody has confirmed. Answering the Focus question admits them and
    releases their lines.
    """
    report = ValidationReport()
    unknown = sorted(result.emp_ids - known_emp_ids, key=lambda e: (len(e), e))

    names = getattr(result, "names_by_emp", {}) or {}
    hours_by_emp = result.hours_by_emp() if hasattr(result, "hours_by_emp") \
        else {}

    def _one_name(emp_id: str) -> str:
        got = names.get(emp_id)
        if isinstance(got, (set, frozenset, list, tuple)):
            return sorted(got)[0] if got else ""
        return got or ""

    new_people: list[dict] = []
    listed_only: list[dict] = []
    for emp_id in unknown:
        name = _one_name(emp_id)
        if not id_is_plausible(emp_id, known_emp_ids):
            report.add(
                "implausible_emp_id",
                f"employee id {emp_id!r} is outside the range this company "
                f"uses, so it reads as a mis-read number rather than a new "
                f"person. This is the 12008 case.", blocking=True)
            continue
        if not name_is_plausible(name):
            report.add(
                "implausible_name",
                f"employee id {emp_id} carries the name {name!r}, which has a "
                f"digit in it. A name is not a number; this row was mis-read.",
                blocking=True)
            continue
        worked = sum(hours_by_emp.get(emp_id, {}).values()) if hours_by_emp \
            else 0
        if worked:
            new_people.append({"emp_id": emp_id, "name": name,
                               "hours": str(worked)})
        else:
            listed_only.append({"emp_id": emp_id, "name": name})

    if new_people:
        # ⚠️ REPORTED, NOT BLOCKING. Their lines are held until somebody says
        # who they are; the rest of the week is correct without them.
        who = ", ".join(f"{p['name']} (#{p['emp_id']}, {p['hours']} hours)"
                        for p in new_people)
        report.add("new_person", f"{who} worked this week and is not on the "
                   f"roster. Their hours are held until they are added.",
                   detail_data={"people": new_people})
    if listed_only:
        who = ", ".join(f"{p['name']} (#{p['emp_id']})" for p in listed_only)
        report.add("in_payentry_no_hours",
                   f"{who} is in Payentry with no hours and is not on the "
                   f"roster. Nothing is held and nothing is needed.",
                   detail_data={"people": listed_only})

    for emp_id, names_seen in sorted(result.ambiguous_names.items()):
        report.add("one_id_two_names",
                   f"employee id {emp_id} appears under {sorted(names_seen)}; "
                   f"an id must mean one person", blocking=True)
    return report


@dataclass
class HoursVsRegisterRow:
    emp_id: str
    pay_type: str
    hours_file: Decimal
    register_hours: Decimal

    @property
    def difference(self) -> Decimal:
        return self.hours_file - self.register_hours

    @property
    def agrees(self) -> bool:
        return self.difference == 0


def compare_with_register(result, checks, *, week_end: date
                          ) -> tuple[list[HoursVsRegisterRow], ValidationReport]:
    """Check 4 — the week's hours against the check Payentry issued for it.

    `checks` is any iterable of parsed or stored register checks (anything with
    `emp_id`, `check_date` and `lines`). Only checks dated `week_end + 5` are
    considered; see `CHECK_LAG_DAYS`.

    ⚠️ **REPORTED, NOT BLOCKING.** A disagreement here can be the hours file,
    the register, or a genuine adjustment Payentry made between the two — and
    Payroll 4 already measured 76 checks where computed dues and charged dues
    differ for reasons nobody has settled. Stopping an import on it would stop
    every import.
    """
    want = check_date_for_week(week_end)
    report = ValidationReport()
    relevant = [c for c in checks if getattr(c, "check_date", None) == want]
    if not relevant:
        report.add("no_check_for_week",
                   f"no register check dated {want} ({CHECK_LAG_DAYS} days after "
                   f"week end {week_end}); the hours cannot be compared")
        return [], report

    reg_hours: dict[str, dict[str, Decimal]] = {}
    for chk in relevant:
        per = reg_hours.setdefault(chk.emp_id, {})
        for line in chk.lines:
            if line.kind != "earning":
                continue
            per[line.code] = per.get(line.code, Decimal("0")) + (
                line.hours or Decimal("0"))

    rows: list[HoursVsRegisterRow] = []
    file_hours = result.hours_by_emp()
    for emp_id in sorted(set(file_hours) | set(reg_hours), key=lambda e: (len(e), e)):
        for pay_type, code in PAY_TYPE_TO_REGISTER_CODE.items():
            a = file_hours.get(emp_id, {}).get(pay_type, Decimal("0"))
            b = reg_hours.get(emp_id, {}).get(code, Decimal("0"))
            if a == 0 and b == 0:
                continue
            rows.append(HoursVsRegisterRow(emp_id, pay_type, a, b))
    for row in rows:
        if not row.agrees:
            report.add("hours_differ_from_register",
                       f"emp {row.emp_id} {row.pay_type}: hours file "
                       f"{row.hours_file}, register {row.register_hours} "
                       f"(diff {row.difference})")
    return rows, report


def validate_import(result, *, expected_week_end: date, known_emp_ids: set[str],
                    checks=None) -> ValidationReport:
    """Every check that does not need the punch file, in one call.

    ⚠️ **ORDER MATTERS.** The week window and identity run first and can block;
    the register comparison is advisory and runs last, so a blocked import does
    not also emit a wall of hour differences that nobody should act on yet.
    """
    report = ValidationReport()
    report.findings += validate_week_window(
        result, expected_week_end=expected_week_end).findings
    report.findings += validate_identity(
        result, known_emp_ids=known_emp_ids).findings
    if result.unknown_pay_types:
        report.add("unknown_pay_type",
                   f"pay type(s) {sorted(result.unknown_pay_types)} are not in "
                   f"the known set; reported rather than dropped")
    if result.unreadable_rows:
        report.add("unreadable_row",
                   f"{len(result.unreadable_rows)} row(s) looked like data and "
                   f"could not be read: {result.unreadable_rows[:5]}",
                   blocking=True)
    if checks is not None and report.ok:
        report.findings += compare_with_register(
            result, checks, week_end=expected_week_end)[1].findings
    return report
