"""The misc dollars Susan types onto a week's input sheet.

James, 2026-12-16: *"Misc $ (e.g. Reilley's commission) is a new per-person
entry Susan makes in the Focus, with a note, audited."*

⚠️ **AN OVERLAY, NOT `payroll_week_lines.misc_amt`, AND THAT COLUMN ALREADY
EXISTS — which is exactly what makes this worth stating.** Writing there looks
obviously right. `import_week` and `import_hours` DELETE AND RE-CREATE every
line for a week; a figure Susan typed would be destroyed by the next hours
upload for that week, silently, and the input sheet would print a smaller
number with nothing saying anything had gone. Hour corrections are an
append-only overlay for precisely this reason, and this follows them.

⚠️ **A CHANGE SUPERSEDES RATHER THAN UPDATES**, so what the sheet said when it
was printed survives the correction. `superseded_at` is what "live" means
everywhere in this arc.

⚠️ **ONE LIVE ENTRY PER (week, person)**, enforced by a partial unique index.
Unlike an hour correction — where two on one day are two deltas and both count
— a misc amount is a single figure for the week. Two live rows would make the
sheet's total depend on which one a reader summed.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import PayrollWeekMisc

ZERO = Decimal("0.00")


class MiscError(ValueError):
    """A refusal with a sentence in it."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def live(db: Session, *, tenant_id: str, week_end_date: date
         ) -> list[PayrollWeekMisc]:
    """Every live entry on one week."""
    return list(db.execute(
        select(PayrollWeekMisc)
        .where(PayrollWeekMisc.tenant_id == tenant_id)
        .where(PayrollWeekMisc.week_end_date == week_end_date)
        .where(PayrollWeekMisc.superseded_at.is_(None))
    ).scalars().all())


def record(db: Session, *, tenant_id: str, week_end_date: date, emp_id: str,
           amount: Decimal, note: str, user_id: str) -> PayrollWeekMisc:
    """Record a misc amount, superseding any live entry for the same person.

    ⚠️ **THE SUPERSEDE HAPPENS FIRST AND IS FLUSHED BEFORE THE INSERT.** The
    partial unique index forbids two live rows, so inserting first would raise
    — the same ordering `payroll_week_decisions` records, and for the same
    reason: liveness has to be settable before the replacement exists.
    """
    note = (note or "").strip()
    if not note:
        raise MiscError(
            "a misc amount needs a note. '$3,500' with nothing beside it is "
            "unreadable six weeks later, which is when anybody asks."
        )
    if amount is None:
        raise MiscError("a misc amount needs a figure.")

    previous = db.execute(
        select(PayrollWeekMisc)
        .where(PayrollWeekMisc.tenant_id == tenant_id)
        .where(PayrollWeekMisc.week_end_date == week_end_date)
        .where(PayrollWeekMisc.emp_id == emp_id)
        .where(PayrollWeekMisc.superseded_at.is_(None))
    ).scalars().first()

    entry = PayrollWeekMisc(
        id=str(uuid.uuid4()), tenant_id=tenant_id,
        week_end_date=week_end_date, emp_id=emp_id,
        amount=amount, note=note, entered_by=user_id)

    if previous is not None:
        previous.superseded_at = _now()
        db.flush()
    db.add(entry)
    db.flush()
    if previous is not None:
        # Provenance, filled in after the replacement exists — never read to
        # decide whether a row is live.
        previous.superseded_by = entry.id
        db.flush()
    return entry


def shape(entry: PayrollWeekMisc) -> dict[str, Any]:
    return {
        "id": entry.id,
        "emp_id": entry.emp_id,
        "week_end_date": entry.week_end_date.isoformat(),
        "amount": str(entry.amount),
        "note": entry.note,
        "entered_at": entry.entered_at.isoformat() if entry.entered_at else None,
    }


__all__ = ["MiscError", "live", "record", "shape"]
