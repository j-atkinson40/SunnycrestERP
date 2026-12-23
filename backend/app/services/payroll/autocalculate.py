"""Keeping a week's figures current without anybody pressing a button.

⚠️ **THIS EXISTS BECAUSE THE CALCULATE STEP HAD NO ENTRANCE.** Measured on
production 2026-12-19: week 44 was uploaded, imported, and sat at
`status='imported'` with `calculated_at = NULL` and zero result rows. Dues read
`$0.00`, "The week" said *"No people on week 44 yet"*, and approve would have
refused — all of which were the same fact wearing three faces.

`POST /weeks/{week_id}/calculate` worked perfectly. Its only callers were
`register-match-walkthrough.spec.ts` and an e2e spec, both of which POST it
DIRECTLY. The one `/calculate` call in the frontend belongs to finance charges.
**No control on any payroll screen could calculate a week.**

⚠️ **AND THAT IS WHY EVERY WALK WAS GREEN WHILE THE SCREEN WAS STUCK.** The
walk reached the calculated state through a door Susan does not have —
CLAUDE.md §11, *complete machinery behind an unprovisioned entrance* and *the
instrumented path is not where the traffic goes*. The machinery was correct and
nobody could start it.

James, 2026-12-19: *"Calculating is automatic. Uploading hours calculates the
week; every answer, and every roster change that affects the week,
recalculates it. No calculate button."*

⚠️ **A FAILED RECALCULATION IS REPORTED, NEVER SWALLOWED.** The caller has
already done the thing the user asked for — stored an upload, recorded an
answer — and that must not be rolled back because the recompute afterwards
could not run. So this returns an outcome rather than raising, and every
caller passes it to the screen. A recompute that fails silently would leave
figures that are quietly one answer out of date, which is the worst of the
three possible behaviours.

⚠️ **WITH ONE EXCEPTION, STATED RATHER THAN HIDDEN: a database error is
re-raised.** It aborts the session, so the caller's commit fails anyway;
reporting "saved, but not calculated" there would be a sentence the
transaction cannot honour. See `recalculate`.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.payroll_report import PayrollWeek
from app.services.payroll import service as payroll_service

#: An approved week is locked. Recalculating it is refused by `calculate_week`
#: itself; this names the state so the screen can say why rather than show a
#: failure for something that is working as designed.
APPROVED = "approved"


@dataclass(frozen=True)
class Recalculation:
    """What the automatic recompute did, in terms a screen can render."""

    ran: bool
    #: The week's status afterwards.
    status: str
    #: Why it did not run, in plain words. None when it ran.
    skipped_because: str | None = None
    #: What went wrong, in plain words. None when it succeeded.
    failed_because: str | None = None
    #: How many people the week now carries figures for.
    members: int = 0

    def as_dict(self) -> dict:
        out: dict = {"ran": self.ran, "status": self.status,
                     "members": self.members}
        # Omitted rather than null when absent — the render-only-what-exists
        # contract the rest of these payloads keep.
        if self.skipped_because:
            out["skipped_because"] = self.skipped_because
        if self.failed_because:
            out["failed_because"] = self.failed_because
        return out


def recalculate(db: Session, week: PayrollWeek | None) -> Recalculation:
    """Recompute the week's figures. Never raises.

    ⚠️ **DOES NOT COMMIT.** The caller owns the transaction, because the
    recompute belongs to the same unit of work as whatever prompted it — an
    answer that is recorded and then not reflected in the figures is exactly
    the state this function exists to prevent.
    """
    if week is None:
        return Recalculation(ran=False, status="none",
                             skipped_because="there is no week yet")

    if week.status == APPROVED:
        return Recalculation(
            ran=False, status=week.status,
            skipped_because="the week is approved, so its figures are fixed")

    try:
        result = payroll_service.calculate_week(db, week)
    except payroll_service.WeekLocked as exc:
        return Recalculation(ran=False, status=week.status,
                             skipped_because=str(exc))
    except payroll_service.PayrollError as exc:
        # ⚠️ The week keeps whatever status it had. Reported, not raised: see
        # the module note — the caller's own write must survive this.
        return Recalculation(ran=False, status=week.status,
                             failed_because=str(exc))
    except SQLAlchemyError:
        # ⚠️ **NOT CAUGHT, AND THAT IS THE HONEST ANSWER.** A database error
        # leaves this session aborted, so the caller's own `db.commit()` will
        # fail whatever is returned here. "Your upload was saved but the
        # figures were not worked out" would be a promise the transaction
        # cannot keep — the upload is going with it. Let it surface as the
        # 500 it is.
        raise
    except Exception as exc:  # noqa: BLE001
        # ⚠️ **A DEFECT IN THE ENGINE IS STILL NOT THE USER'S UPLOAD'S
        # FAULT.** A `TypeError` on a null rate or an `InvalidOperation` on a
        # bad decimal would otherwise 500 the upload and discard an import
        # that parsed perfectly — so Susan re-uploads and reaches the same
        # failure. The type is named because "it broke" is not something she
        # can act on or forward.
        return Recalculation(
            ran=False, status=week.status,
            failed_because=f"{type(exc).__name__}: {exc}")

    return Recalculation(ran=True, status=week.status,
                         members=len(result.rows))



#: ⚠️ A week is "never calculated" only when BOTH say so. `status` alone would
#: catch a week mid-write, and `calculated_at` alone would miss a week whose
#: status was rolled back. Read from the model, not assumed:
#: `status IN ('imported','calculated','approved')` is the table's own CHECK.
IMPORTED = "imported"


def catch_up(db: Session, week: PayrollWeek | None, *,
             may_write: bool) -> Recalculation:
    """Calculate a week that was imported before calculation was automatic.

    ⚠️ **WEEK 44 IS THE REASON AND IT IS A ONE-TIME CLASS, NOT A FEATURE.**
    Automatic calculation shipped on 2026-12-19. Week 44 went in before it,
    so nothing has ever triggered it: `status='imported'`,
    `calculated_at IS NULL`, zero result rows, dues `$0.00`, and a header chip
    reading *"not calculated"* on a week whose hours were sitting right there.
    James, 2026-12-22: *"A week that's imported but never calculated should
    calculate when the Focus opens."*

    ⚠️ **SELF-LIMITING BY CONSTRUCTION.** The first run sets `calculated_at`,
    so the condition is false forever after. This is a backfill with a human
    as its trigger, not a recompute-on-every-read — `week_focus` already
    recomputes read-only on every open and deliberately does not persist.

    ⚠️ **A GET THAT WRITES, SAID OUT LOUD.** That is normally wrong and it is
    accepted here for exactly one transition, because the alternative is a
    button Susan has to know to press — which is the *unprovisioned entrance*
    this module was created to close. It is bounded three ways: the condition
    can only be true once, `may_write` keeps a view-only reader from writing
    anything at all, and the row is locked so two opens cannot both calculate.

    ⚠️ **`may_write` IS PASSED IN, NEVER DERIVED HERE.** The service layer has
    no business reading permissions — a second opinion about what a user may
    do is how two gates come to disagree. The route holds the gate.
    """
    if week is None:
        return Recalculation(ran=False, status="none",
                             skipped_because="there is no week yet")
    if week.status != IMPORTED or week.calculated_at is not None:
        return Recalculation(ran=False, status=week.status,
                             skipped_because="the week has been calculated")
    if not may_write:
        # ⚠️ Honest rather than silent: a read-only reader sees an uncalculated
        # week and is told why, instead of the screen implying the figures are
        # simply zero.
        return Recalculation(
            ran=False, status=week.status,
            skipped_because="this week has never been calculated, and you may "
                            "only view payroll")

    # ⚠️ **RE-READ UNDER A ROW LOCK AND RE-CHECK.** Two people opening week 44
    # at the same moment would otherwise both pass the condition above and both
    # write result rows. The second blocks here, then finds `calculated_at` set
    # and skips. Cheap because the condition is true at most once per week.
    locked = db.execute(
        select(PayrollWeek)
        .where(PayrollWeek.id == week.id)
        .with_for_update()
    ).scalar_one_or_none()
    if locked is None:
        return Recalculation(ran=False, status=week.status,
                             skipped_because="the week went away")
    # ⚠️ **DELIBERATELY THE SAME CHECK AS ABOVE, AND NOT DEAD CODE.** Breaking
    # either one alone leaves the behaviour correct, which is exactly how a
    # redundant guard gets deleted as redundant. The first check avoids taking
    # a lock on every open; THIS one is the one that is actually load-bearing,
    # because only it runs after the lock is held. Measured 2026-12-23:
    # breaking the first alone turned no test red; breaking both turned two red.
    if locked.status != IMPORTED or locked.calculated_at is not None:
        return Recalculation(ran=False, status=locked.status,
                             skipped_because="another open calculated it first")

    return recalculate(db, locked)


def recalculate_open_weeks(db: Session, *, tenant_id: str) -> list[Recalculation]:
    """Recompute every week that is still open, after a ROSTER change.

    ⚠️ **A ROSTER CHANGE IS NOT A WEEK CHANGE, AND THAT IS WHY THIS EXISTS.**
    Marking somebody a union member changes what every unapproved week owes —
    Davis becoming a member adds his dues to week 44, week 45 and whatever
    else is open. Recomputing only "the current week" would leave the others
    carrying figures that were right under the old roster.

    ⚠️ **BOUNDED TO UNAPPROVED WEEKS, which is the point rather than an
    optimisation.** An approved week's figures are what was paid; a roster
    correction made today must not silently rewrite a week that has already
    gone out. `recalculate` refuses them anyway — this does not ask.

    Returns one outcome per week attempted, so a caller can say which weeks
    moved rather than claiming all of them did.
    """
    weeks = db.execute(
        select(PayrollWeek)
        .where(PayrollWeek.tenant_id == tenant_id)
        .where(PayrollWeek.status != APPROVED)
        .order_by(PayrollWeek.week_end_date.desc())
    ).scalars().all()
    return [recalculate(db, w) for w in weeks]


def summarise(outcomes: list[Recalculation]) -> dict:
    """What a screen says about a batch. ⚠️ Names the failures rather than
    reporting a count that reads as success when some of them did not run."""
    return {
        "weeks": len(outcomes),
        "recalculated": sum(1 for o in outcomes if o.ran),
        "problems": [o.failed_because for o in outcomes if o.failed_because],
    }


__all__ = ["APPROVED", "IMPORTED", "Recalculation", "catch_up",
           "recalculate",
           "recalculate_open_weeks", "summarise"]
