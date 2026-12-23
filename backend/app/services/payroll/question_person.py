"""Who a question is about, in the words a decision needs.

⚠️ **THIS EXISTS BECAUSE A QUESTION SAID "OPEN 25'S TIMECARD".** James,
2026-12-22, reading the live screen as the payroll user: *"'Open 25's
timecard' / 'He didn't work' shows an id and assumes a 'he'. #25 is Stevenson,
the one person whose question really matters here."*

Two separate faults in six words:

  **An id is not a person.** `25` is a Payentry file number. Susan knows
  Stevenson; nobody holds thirty file numbers in their head, and the question
  that mattered most on week 44 was the one wearing the least identity.

  **"He" is a guess.** The roster carries no gender and never will. A sentence
  that assumes one is wrong about somebody eventually, in writing, on a pay
  record. The name is known — use it.

⚠️ **AND THE CONTEXT TRAVELS WITH THE QUESTION, NOT BEHIND A CLICK.** James
asked for last 4 weeks' hours, last paid, status, union, department, rate and
one plain sentence on why. The decision "did Stevenson work this week?" is
answerable from *"last paid 2026-10-29, 40 hours the week before, active, union,
dept 106"* and is not answerable from a file number — so the facts sit in the
question rather than one navigation away from it.

⚠️ **ABSENT IS SAID, NEVER FILLED IN.** `people.describe` already refuses to
turn a missing `payroll_status` into "active"; this keeps that contract and
adds one of its own: somebody with no check on the register reads **"never paid
on the register"**, not a blank. On production all 30 roster rows carry
`payroll_status = NULL`, which is exactly the condition that made six
unanswerable questions crowd out Stevenson's.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import PayrollReportEmployee
from app.services.payroll import people

#: ⚠️ Read from `people`, not restated. The "last 4 weeks" James asked for is
#: that module's `RECENT_WEEKS`, and a second 4 here would drift from it.
RECENT_WEEKS = people.RECENT_WEEKS

#: What a person with no check on the register reads as. ⚠️ A DATE OR THIS —
#: never an empty string, which renders as a gap in the screen rather than as
#: a fact about the person.
NEVER_PAID = "never paid on the register"


def label(display_name: str | None, file_number: str | None) -> str:
    """How a question names its subject: `"Stevenson, Harlan · #25"`.

    ⚠️ **THE NAME LEADS AND THE NUMBER FOLLOWS.** The number is kept because
    it is what Payentry prints and what Susan types into it — dropping it
    would trade one lookup for another. It is not kept as the identity.
    """
    name = (display_name or "").strip()
    fn = (file_number or "").strip()
    if name and fn:
        return f"{name} · #{fn}"
    if name:
        return name
    # ⚠️ Still not a bare number. "Employee #25" at least says what 25 is.
    return f"Employee #{fn}" if fn else "Someone not on the roster"


def context(db: Session, *, tenant_id: str, file_number: str) -> dict | None:
    """Everything a question about this person should carry. `None` if unknown.

    ⚠️ **`None` MEANS NOT ON THE ROSTER, WHICH IS ITSELF A FINDING.** A file
    number in the export that matches nobody is the unknown-employee case and
    has its own question; inventing a stub person here would hide it.
    """
    employee = db.execute(
        select(PayrollReportEmployee)
        .where(PayrollReportEmployee.tenant_id == tenant_id)
        .where(PayrollReportEmployee.payentry_file_number == file_number)
    ).scalars().first()
    if employee is None:
        return None

    d = people.describe(db, tenant_id=tenant_id, employee=employee)
    return {
        "employee_id": d["employee_id"],
        "file_number": d["file_number"],
        "display_name": d["display_name"],
        "label": label(d["display_name"], d["file_number"]),
        "dept": d["dept"],
        # ⚠️ NULL stays NULL. "No status recorded" and "active" are different
        # facts and the screen says which it has.
        "payroll_status": d["payroll_status"],
        "active": d["active"],
        "is_union_member": d["is_union_member"],
        "reg_rate": d["reg_rate"],
        "ot_rate": d["ot_rate"],
        "last_paid": d["last_paid"],
        # ⚠️ A sentence rather than a null, because the ABSENCE is the point:
        # somebody never paid on the register is the shape of a person who
        # should not be producing a "missing from the export" question at all.
        "last_paid_phrase": d["last_paid"] or NEVER_PAID,
        "recent_weeks": d["recent_weeks"],
    }


def attach(db: Session, *, tenant_id: str, findings: list[dict]) -> list[dict]:
    """Give every finding that names a person their context. Mutates in place.

    ⚠️ **ONE LOOKUP PER PERSON, NOT ONE PER FINDING.** Somebody with three
    questions this week would otherwise be described three times, and
    `describe` is several queries. The cache is request-scoped by being a
    local — nothing here outlives the call, so a roster change mid-week cannot
    be served from it.
    """
    cache: dict[str, dict | None] = {}
    for f in findings:
        fn = f.get("file_number")
        if not fn:
            # ⚠️ Left alone deliberately. A clock-time finding is about a DAY
            # and names several people in its detail; forcing a single subject
            # on it would pick one of them arbitrarily.
            continue
        if fn not in cache:
            cache[fn] = context(db, tenant_id=tenant_id, file_number=fn)
        f["person"] = cache[fn]
    return findings


__all__ = ["NEVER_PAID", "RECENT_WEEKS", "attach", "context", "label"]
