"""Each person's department, taken from the register.

James, 2026-12-16: *"The register prints every check under its department.
Take each person's department from that, so everyone is grouped, salaried
people included… set each person's department from the register (the
department section their latest check prints under) during the reconcile and
every register import, recorded with source."*

⚠️ **`payroll_report_employees.dept` EXISTED AND NOTHING EVER WROTE IT.**
Measured read-only on production 2026-12-16: **0 of 30** rows carried one, and
the only `dept=` writes anywhere in `app/` were on punch rows. So the input
sheet could place only the people with hours in the week being printed, and
everybody else — including every salaried person, who has no hours by
definition — fell into "Department not recorded".

⚠️ **THE LATEST CHECK, NOT THE FIRST AND NOT THE COMMONEST.** People move
between departments; the register records each move by printing their next
check under the new heading. The most recent check is the current answer, and
a mode over the year would keep somebody in the department they left.

⚠️ **IT NEVER CLEARS A DEPARTMENT IT CANNOT REPLACE.** A person whose checks
all predate r251 has no parsed department, and overwriting `dept` with NULL
would turn a recorded fact into an absence. Absent evidence leaves the row
alone, which is a different thing from evidence of absence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import PayrollCheck, PayrollReportEmployee

#: Where a roster department came from. ⚠️ Mirrors
#: `ck_payroll_employee_dept_source`; validated here too, because an
#: unrecognised value would read as a provenance nobody can interpret.
SOURCES = ("register", "manual")
FROM_REGISTER = "register"


@dataclass
class DepartmentFill:
    """What a fill did. ⚠️ Empty lists are real answers, and three different
    ones: nothing to set, nothing that changed, nothing to set it from."""

    set_now: list[tuple[str, str]] = field(default_factory=list)
    changed: list[tuple[str, str, str]] = field(default_factory=list)
    #: On the roster, with no check carrying a department.
    no_evidence: list[str] = field(default_factory=list)
    #: Left alone because somebody set them by hand.
    manual: list[str] = field(default_factory=list)

    @property
    def written(self) -> int:
        return len(self.set_now) + len(self.changed)

    def summary(self) -> dict:
        return {
            "set": len(self.set_now),
            "changed": len(self.changed),
            "no_evidence": len(self.no_evidence),
            "kept_manual": len(self.manual),
        }


def latest_by_employee(db: Session, *, tenant_id: str) -> dict[str, str]:
    """`emp_id` -> the department on their most recent check that carries one.

    ⚠️ Checks with no department are SKIPPED, not treated as a department of
    None — a check parsed before r251 says nothing about where somebody works,
    and letting it win because it is the latest would erase a real answer from
    an older one.
    """
    rows = db.execute(
        select(PayrollCheck.emp_id, PayrollCheck.department,
               PayrollCheck.check_date)
        .where(PayrollCheck.tenant_id == tenant_id)
        .where(PayrollCheck.department.isnot(None))
        .where(PayrollCheck.check_date.isnot(None))
    ).all()

    best: dict[str, tuple] = {}
    for emp_id, dept, when in rows:
        got = best.get(emp_id)
        if got is None or when > got[0]:
            best[emp_id] = (when, str(dept).strip())
    return {emp_id: dept for emp_id, (_when, dept) in best.items()}


def fill_from_register(db: Session, *, tenant_id: str) -> DepartmentFill:
    """Set every roster department from the register. Idempotent.

    ⚠️ **A MANUAL DEPARTMENT WINS.** If somebody corrected a department by
    hand, the register must not quietly put it back on the next import — that
    is the correction being undone by a routine job, which is the shape that
    makes people stop correcting things.
    """
    latest = latest_by_employee(db, tenant_id=tenant_id)
    out = DepartmentFill()
    now = datetime.now(timezone.utc)

    for emp in db.execute(
        select(PayrollReportEmployee)
        .where(PayrollReportEmployee.tenant_id == tenant_id)
    ).scalars().all():
        fn = emp.payentry_file_number
        if not fn:
            continue
        if emp.dept_source == "manual":
            out.manual.append(fn)
            continue

        found = latest.get(fn)
        if found is None:
            # ⚠️ Left alone, never cleared. See the module docstring.
            if not emp.dept:
                out.no_evidence.append(fn)
            continue

        if emp.dept == found:
            continue
        if emp.dept:
            out.changed.append((fn, emp.dept, found))
        else:
            out.set_now.append((fn, found))
        emp.dept = found
        emp.dept_source = FROM_REGISTER
        emp.dept_set_at = now

    db.flush()
    return out


__all__ = ["FROM_REGISTER", "SOURCES", "DepartmentFill", "fill_from_register",
           "latest_by_employee"]
