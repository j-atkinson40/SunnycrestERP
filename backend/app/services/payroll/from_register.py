"""Adding one person to the roster from the register, without reconciling it all.

⚠️ **THIS EXISTS BECAUSE THE ONLY ENTRANCE WAS A 125-SECOND ONE.** Measured on
production 2026-12-21: `#38 Leopardi, Mariesa E` has six checks and no roster
row, so she is in no people list, resolves to nothing in Opas, and has no pane
to open. The machinery to create her row already existed TWICE —
`register_people.apply_fills`, which creates a missing row rather than skipping
it, and `new_person.admit`, which admits somebody who worked a week they are
not on the roster for.

Neither could be reached for her:

    apply_fills       reachable, via `/payroll/setup` card 3 — but it
                      reconciles EVERY fact about EVERY employee. Measured
                      2026-11-17: 1,330 statements, 111 s, the browser gave up
                      at 125 s with a 499 and the server committed 19 s later.
                      It had run exactly once, four weeks before her first
                      check arrived, and has not run since.
    new_person.admit  no frontend caller at all — the `/calculate` shape, and
                      `new_person.py` names her in its own docstring as the
                      case it was built for. It is also WEEK-scoped, and she
                      has no hours on the open week.

⚠️ **SO THE DEFECT WAS NEVER THE MECHANISM. IT WAS THE ENTRANCE**, which is the
same finding as the calculate button and gets the same fix: a control where the
person already is. James, 2026-12-21: *"reachable from the people list as 'Add
from the register', not only from a week."*

⚠️ **BOUNDED BY CONSTRUCTION, NOT BY BEING CAREFUL.** The full reconcile is
slow because it derives every fact for every employee, and every fact comes
from a check's LINES — so it is one query per check. Both functions here are
scoped to employee ids that have NO roster row, which on this tenant is one
person out of 1,415 checks. `missing_from_roster` resolves no rules and does no
per-check arithmetic at all; `add_one` loads only the named employee's checks.
A control that cost what card 3 costs would not be a fix.

⚠️ **IT PROPOSES NOTHING AND OVERWRITES NOTHING.** This path only ever CREATES
a row that does not exist. If the roster already holds the id, it refuses — the
curated-fact protections in `register_people` are what handle an existing row,
and a second writer of those facts is the hazard the person pane exists to end.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.payroll_report import (
    PayrollCheck,
    PayrollCheckLine,
    PayrollReportEmployee,
)
from app.services.payroll.register_people import observed_facts
from app.services.payroll.rules import PayrollRules  # noqa: F401  (type only)

#: The deduction code that proves union membership on a check.
UNION_CODE = "Union"


class AlreadyOnTheRoster(Exception):
    """The id already has a roster row. Nothing to add."""


class NotInTheRegister(Exception):
    """No check has ever been imported for this id."""


@dataclass(frozen=True)
class Candidate:
    """Somebody the register has paid who is on no roster.

    Every field is answerable from `payroll_checks` and its lines by one
    grouped query. Nothing here is derived from the rulebook.
    """

    emp_id: str
    display_name: str
    checks: int
    first_paid: date
    last_paid: date
    #: ⚠️ `True` only when a Union deduction is actually present. Absence
    #: proves nothing — a member on leave or between entitlements has no dues
    #: line — so this is "the register shows dues", not "not a member".
    register_shows_union_dues: bool

    def as_dict(self) -> dict:
        return {
            "emp_id": self.emp_id,
            "display_name": self.display_name,
            "checks": self.checks,
            "first_paid": self.first_paid.isoformat(),
            "last_paid": self.last_paid.isoformat(),
            "register_shows_union_dues": self.register_shows_union_dues,
        }


def missing_from_roster(db: Session, *, tenant_id: str) -> list[Candidate]:
    """Every employee id the register has paid that the roster has no row for.

    ⚠️ **ONE QUERY, NO RULES, NO PER-CHECK ARITHMETIC.** This is the check that
    tells somebody whether the control is worth pressing, so it must not cost
    what the control costs. `register_people_status` carries the same warning
    for the same reason: *"A check that costs what the thing it checks cost is
    not a check."*
    """
    union_dues = (
        select(PayrollCheck.emp_id)
        .join(PayrollCheckLine, PayrollCheckLine.check_id == PayrollCheck.id)
        .where(PayrollCheck.tenant_id == tenant_id)
        .where(PayrollCheckLine.kind == "deduction")
        .where(PayrollCheckLine.code == UNION_CODE)
        .distinct()
    )
    with_dues = {r[0] for r in db.execute(union_dues).all()}

    on_roster = select(PayrollReportEmployee.payentry_file_number).where(
        PayrollReportEmployee.tenant_id == tenant_id)

    rows = db.execute(
        select(
            PayrollCheck.emp_id,
            func.count(PayrollCheck.id),
            func.min(PayrollCheck.check_date),
            func.max(PayrollCheck.check_date),
            # ⚠️ The name the register printed MOST OFTEN, not the latest. A
            # single mis-parsed line should not rename somebody.
            func.mode().within_group(PayrollCheck.person),
        )
        .where(PayrollCheck.tenant_id == tenant_id)
        .where(PayrollCheck.emp_id.not_in(on_roster))
        .group_by(PayrollCheck.emp_id)
    ).all()

    out = [
        Candidate(emp_id=emp, display_name=name or "", checks=n,
                  first_paid=first, last_paid=last,
                  register_shows_union_dues=emp in with_dues)
        for emp, n, first, last, name in rows
    ]
    # Numerically where the id is a number — "10" after "9", as a roster reads.
    out.sort(key=lambda c: (0 if c.emp_id.isdigit() else 1,
                            int(c.emp_id) if c.emp_id.isdigit() else 0,
                            c.emp_id))
    return out


def add_one(
    db: Session,
    *,
    tenant_id: str,
    emp_id: str,
    rules_for_date: Callable[[date], PayrollRules],
) -> dict:
    """Create the roster row for one employee id, from the register alone.

    ⚠️ **DOES NOT COMMIT.** The caller owns the transaction, for the same
    reason `autocalculate` does: the row and whatever recompute follows it
    belong to one unit of work.

    ⚠️ **THE FACTS COME FROM `observed_facts`, THE SAME DERIVATION THE FULL
    RECONCILE USES.** Two derivations of "what does the register say about this
    person" would be two answers, and the one somebody happened to press would
    be the one nobody had checked. It is given only THIS employee's checks, so
    it costs one query rather than 1,415.
    """
    exists = db.execute(
        select(PayrollReportEmployee.id)
        .where(PayrollReportEmployee.tenant_id == tenant_id)
        .where(PayrollReportEmployee.payentry_file_number == emp_id)
    ).scalars().first()
    if exists is not None:
        raise AlreadyOnTheRoster(
            f"#{emp_id} is already on the roster. Open them from the people "
            f"list to change what it holds.")

    checks = db.execute(
        select(PayrollCheck)
        .options(selectinload(PayrollCheck.lines))
        .where(PayrollCheck.tenant_id == tenant_id)
        .where(PayrollCheck.emp_id == emp_id)
    ).scalars().all()
    if not checks:
        raise NotInTheRegister(
            f"No check has ever been imported for #{emp_id}, so the register "
            f"says nothing about them.")

    facts = observed_facts(checks, rules_for_date).get(emp_id, {})

    row = PayrollReportEmployee(
        tenant_id=tenant_id,
        payentry_file_number=emp_id,
        # ⚠️ Every field the register cannot see is left UNSET, not defaulted.
        # `dept` especially: a department guessed here would read on the pane
        # exactly like one somebody recorded.
        display_name=facts.get("display_name") or "",
    )
    for field in ("is_union_member", "initiation_fee_paid_date"):
        value = facts.get(field)
        if value is not None:
            setattr(row, field, value)
    db.add(row)
    db.flush()

    return {
        "employee_id": row.id,
        "emp_id": emp_id,
        "display_name": row.display_name,
        "is_union_member": row.is_union_member,
        "from_the_register": True,
    }


__all__ = ["UNION_CODE", "AlreadyOnTheRoster", "NotInTheRegister", "Candidate",
           "missing_from_roster", "add_one"]
