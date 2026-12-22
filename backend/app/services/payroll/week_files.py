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

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import PayrollHoursImport, PayrollWeek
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
            "uploaded_by": self.uploaded_by,
            "how": self.how,
            "replaced": self.replaced,
        }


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
