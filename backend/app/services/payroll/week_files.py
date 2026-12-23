"""What Payentry files a week has, when they arrived, and from whom.

⚠️ **THIS EXISTS BECAUSE A WEEK THAT HAS BEEN IMPORTED HAS NOWHERE TO PUT A
FILE.** Measured 2026-12-21: week 44 needed its hours re-read, the week's own
screen offers an upload card only while the week is empty, and the register
upload on the SETUP page accepted a 262-page register and said so — so the
right file had no door and the wrong one had a wide one. James: *"Never send
someone to the setup page for a week's files."*

⚠️ **ONE TABLE, TWO KINDS.** `payroll_hours_imports` holds both the Employee
Hours export and the Punch Location workbook, separated by `source_kind`
(`CheckConstraint("source_kind IN ('employee_hours', 'punch_location')")`).
"Live" is `superseded_at IS NULL`; a replaced file is KEPT, because its lines
are the only record of what Payentry printed the first time.

⚠️ **THE FIGURE IS PEOPLE AND HOURS, NOT ROWS.** James, 2026-12-22, having
read the card in production: *"'170 rows' means nothing to Susan. '25 people
· 708.61 hours' is what she'd check against Payentry."* Rows are pay LINES —
an artefact of how Payentry prints a week, seven days wide.

⚠️ **AND PAYENTRY PRINTS NO GRAND TOTAL TO CHECK IT AGAINST.** All 7 pages of
the real week-44 export were scanned for `total`/`grand`/`sum` on 2026-12-23:
no match. 708.61 is the net sum of its 170 printed values and is the only
total that exists — reachable by adding the column, not by reading a figure at
the foot of the page. Recorded here so nobody later assumes a printed total
was compared and matched.

⚠️ **"HOW IT ARRIVED" IS DERIVED AND SAYS SO, RATHER THAN BEING INVENTED.**
There is no `arrived_by` column. `uploaded_by_user_id` is nullable AND carries
`ondelete="SET NULL"`, so a NULL means EITHER "nobody uploaded it" OR "the
person who did has been deleted". Those are different facts and this module
refuses to collapse them: a resolvable user gives `how="upload"` with a name,
and anything else gives `how=None` — *not* `"email"`. When emailed files land
they will write an explicit kind, and this derivation retires rather than
being stretched to cover a case it cannot see.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.payroll_report import (
    PayrollHoursImport,
    PayrollHoursLine,
    PayrollPunch,
    PayrollWeek,
)
from app.models.user import User

#: The two kinds a week can hold, and whether the week needs one.
EMPLOYEE_HOURS = "employee_hours"
PUNCH_LOCATION = "punch_location"

#: ⚠️ Only the hours file makes a week. The punch workbook adds the clock-time
#: questions and a week without one is complete, not incomplete — the timecard
#: pane already says so rather than letting the absence read as "all clear".
REQUIRED_KINDS = (EMPLOYEE_HOURS,)


@dataclass(frozen=True)
class ArrivedFile:
    kind: str
    filename: str
    arrived_at: datetime
    rows_parsed: int
    #: People the file covers. See `_people_on_hours` / `_people_on_punches`
    #: — the two files count people by different keys because they print
    #: different things.
    people: int | None
    #: ⚠️ **NET hours, and ONLY for the Employee Hours file.** `None` on the
    #: punch workbook, which holds clock events and has no hours to total.
    hours: Decimal | None
    #: Who uploaded it, if that is still answerable. See the module note.
    uploaded_by: str | None
    #: "upload" when a user is resolvable; None when it cannot be told.
    how: str | None
    #: How many earlier files for this week this one replaced.
    replaced: int

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "filename": self.filename,
            "arrived_at": self.arrived_at.isoformat(),
            "rows_parsed": self.rows_parsed,
            "people": self.people,
            # ⚠️ A string, not a float. Hours are exact and a float would
            # print 708.6099999999999 on somebody's machine.
            "hours": None if self.hours is None else f"{self.hours:.2f}",
            "uploaded_by": self.uploaded_by,
            "how": self.how,
            "replaced": self.replaced,
        }



def _people_on_hours(db: Session, imp: PayrollHoursImport) -> int | None:
    """How many people the Employee Hours report PRINTED.

    ⚠️ **NOT `COUNT(DISTINCT emp_id)` OVER THE LINES, AND THE TWO DIFFER BY
    SEVEN ON WEEK 44.** Measured against the real export on 2026-12-23 with
    the app's own parser: 25 people are printed, 18 of them have at least one
    hour line, and the other 7 print with their name and nothing else. Those
    7 — 15, 17, 23, 24, 25, 29, 38 — are not a rounding difference. **They
    ARE the week's questions**, Stevenson (#25) among them, which is exactly
    why a figure that silently dropped them would be worse than no figure.

    The import already shapes `emp_ids` into its report, so the printed set is
    recorded and nothing new has to be stored. The union below is belt and
    braces for a row written before that shaping landed (`53404e6b`,
    2026-11-10): lines ∪ listed-without-hours still reconstructs the printed
    set, and only a report with NEITHER key falls back to the lines alone.

    Returns `None` rather than 0 when nothing can be established — a week
    whose people cannot be counted must not claim "0 people".
    """
    report = imp.report if isinstance(imp.report, dict) else {}
    printed = {str(e) for e in (report.get("emp_ids") or [])}
    # ⚠️ **A DICT ON PRODUCTION — `{file_number: name}`** — read off the real
    # week-44 import 2026-12-23. Iterating it yields the KEYS, which is what
    # is wanted; this line was written against a list and was correct by luck
    # until somebody looked. `test_listed_without_hours_is_a_DICT_on_
    # production_not_a_list` holds the real shape.
    printed |= {str(e) for e in (report.get("listed_without_hours") or [])}

    with_lines = {
        e for (e,) in db.execute(
            select(PayrollHoursLine.emp_id)
            .where(PayrollHoursLine.import_id == imp.id)
            .distinct()
        ).all() if e
    }
    everyone = printed | with_lines
    return len(everyone) or None


def _hours_on(db: Session, imp: PayrollHoursImport) -> Decimal | None:
    """The NET total of every hour value the report printed.

    ⚠️ **NET, AND THERE IS NOTHING TO CHECK IT AGAINST.** `hours` is stored
    signed and as printed: the automatic lunch deduction prints as `-0.50` and
    is summed in. On week 44 that gives **708.61** over 170 pay lines, which
    is the figure James quoted — and all 7 pages of that export were scanned
    for `total`/`grand`/`sum` on 2026-12-23 and **Payentry prints no grand
    total of its own.** So this is not a figure Susan can tick against a
    number at the foot of the PDF; it is one she can reach by adding the
    column, and it is the only total that exists. Said plainly here because a
    later reader will otherwise assume a printed total was compared and
    matched.
    """
    total = db.execute(
        select(func.sum(PayrollHoursLine.hours))
        .where(PayrollHoursLine.import_id == imp.id)
    ).scalar()
    return None if total is None else Decimal(total)


def _people_on_punches(db: Session, imp: PayrollHoursImport) -> int | None:
    """How many people the punch workbook covers, counted BY NAME.

    ⚠️ **BY NAME, BECAUSE THE PUNCH FILE CARRIES NO EMPLOYEE NUMBER.**
    `PayrollPunch.emp_id` is nullable by design — it is resolved by matching,
    and an unresolved punch is a finding that waits for a person rather than a
    guess. Counting distinct `emp_id` would therefore collapse every
    unmatched person into one NULL and report a number that drops exactly the
    people somebody still has to look at.
    """
    n = db.execute(
        select(func.count(func.distinct(PayrollPunch.person_name)))
        .where(PayrollPunch.import_id == imp.id)
    ).scalar()
    return int(n) if n else None


def files_for_week(db: Session, week: PayrollWeek) -> dict:
    """The live file of each kind for this week, plus what it replaced.

    ⚠️ **ABSENT IS `None`, NEVER AN EMPTY SHAPE.** "No punch workbook" and "a
    punch workbook with no rows" are different facts, and a screen that cannot
    tell them apart says "0 punches" for a file nobody sent.
    """
    rows = db.execute(
        select(PayrollHoursImport)
        .where(PayrollHoursImport.tenant_id == week.tenant_id)
        .where(PayrollHoursImport.week_end_date == week.week_end_date)
        .order_by(PayrollHoursImport.created_at.desc())
    ).scalars().all()

    out: dict[str, dict | None] = {EMPLOYEE_HOURS: None, PUNCH_LOCATION: None}
    for kind in (EMPLOYEE_HOURS, PUNCH_LOCATION):
        of_kind = [r for r in rows if r.source_kind == kind]
        live = next((r for r in of_kind if r.superseded_at is None), None)
        if live is None:
            continue
        who = None
        if live.uploaded_by_user_id:
            user = db.get(User, live.uploaded_by_user_id)
            if user is not None:
                who = (f"{user.first_name or ''} {user.last_name or ''}".strip()
                       or user.email)
        out[kind] = ArrivedFile(
            kind=kind,
            filename=live.filename,
            arrived_at=live.created_at,
            rows_parsed=live.rows_parsed,
            # ⚠️ Different keys per kind — see each helper's note.
            people=(_people_on_hours(db, live) if kind == EMPLOYEE_HOURS
                    else _people_on_punches(db, live)),
            hours=_hours_on(db, live) if kind == EMPLOYEE_HOURS else None,
            uploaded_by=who,
            # ⚠️ Never "email" from an absence — see the module note.
            how="upload" if who else None,
            replaced=len(of_kind) - 1,
        ).as_dict()

    return {
        "files": out,
        # ⚠️ **WHETHER A REPLACEMENT IS ALLOWED IS DECIDED HERE, ONCE.** An
        # approved week's figures have been signed off; rewriting its hours
        # underneath that signature is the one thing this control must not
        # offer. The server gates it too — this only decides what is SHOWN.
        "can_replace": week.status != "approved",
        "missing": [k for k in REQUIRED_KINDS if out.get(k) is None],
    }


__all__ = ["EMPLOYEE_HOURS", "PUNCH_LOCATION", "REQUIRED_KINDS",
           "ArrivedFile", "files_for_week"]
