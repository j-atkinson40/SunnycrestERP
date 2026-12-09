"""Wednesday 09:00: an unanswered question goes back to Susan.

James, 2026-12-09: *"Wednesday 09:00 it returns to Susan: 'Tom hasn't answered
about Staring; decide yourself.'"*

⚠️ **A SWEEP, NOT A COMPUTED-LIVE STATE, AND THE REASON IS THE GRANT.** The
note could have shown "this is overdue" without changing anything. But the
question returning means the answerer no longer holds it — and the thing that
makes that true is the GRANT being revoked, which is a write. A line that said
"returned" over a live grant would be a sentence the database disagreed with.

⚠️ **TENANT-LOCAL, AND THAT IS WHY IT RUNS EVERY 15 MINUTES RATHER THAN ONCE.**
"Wednesday 09:00" is nine in the morning where the plant is. A single daily
trigger would fire at one UTC instant and be 09:00 for at most one timezone —
the `time_of_day` defect `WORKFLOW_MIGRATION_TEMPLATE.md §7.5` records as still
latent elsewhere. This follows the briefings pattern instead (CLAUDE.md §10,
per-user scheduled jobs): one global trigger, the per-tenant clock resolved in
application code.

⚠️ **IDEMPOTENT BY THE STATE IT READS.** It only ever moves `open` rows, so a
second pass in the same quarter hour finds nothing to do. There is no "have I
run today" flag to get wrong.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

#: The fallback when a tenant has no timezone set. The same one briefings and
#: the workflow scheduler use — a different default here would put two parts of
#: the platform on two clocks.
DEFAULT_TZ = "America/New_York"


def tenant_now(db: Session, tenant_id: str) -> datetime:
    """Local wall-clock time for this tenant, naive.

    Naive on purpose: the rules carry wall-clock times with no zone, and the
    comparison is "is it past nine in the morning HERE".
    """
    from app.models.company import Company

    company = db.query(Company).filter(Company.id == tenant_id).first()
    name = (getattr(company, "timezone", None) or DEFAULT_TZ) if company else DEFAULT_TZ
    try:
        zone = ZoneInfo(name)
    except Exception:
        # ⚠️ A bad timezone string falls back and SAYS SO, rather than raising
        # and stopping the sweep for every other tenant.
        logger.warning("tenant %s has unusable timezone %r — using %s",
                       tenant_id, name, DEFAULT_TZ)
        zone = ZoneInfo(DEFAULT_TZ)
    return datetime.now(timezone.utc).astimezone(zone).replace(tzinfo=None)


def run_question_return(db: Session, tenant_id: str) -> dict:
    """Return every question past its Wednesday 09:00. One tenant.

    Returns a dict the scheduler's wrapper reads. ⚠️ `returned` is a COUNT, not
    a boolean: "returned 0" and "the sweep did not run" must not read the same
    in a job log (CLAUDE.md §11).
    """
    from app.services import audit_service
    from app.services.payroll import hours_questions

    now_local = tenant_now(db, tenant_id)
    rows = hours_questions.return_unanswered(
        db, tenant_id=tenant_id, now_local=now_local)

    for row in rows:
        audit_service.log_action(
            db, tenant_id, "payroll_hours_question_returned",
            "payroll_hours_question", row.id,
            # ⚠️ NO ACTOR. Nobody did this; a deadline did. Recording the
            # scheduler as a user would put a name against a decision no
            # person made.
            user_id=None,
            changes={"finding_key": row.finding_key,
                     "was_with_user_id": row.asked_of_user_id,
                     "week_end_date": row.week_end_date.isoformat(),
                     "returned_at_local": now_local.isoformat()})
    db.commit()

    if rows:
        logger.info("[PAYROLL_QUESTION_RETURN] tenant=%s returned=%d local=%s",
                    tenant_id, len(rows), now_local.isoformat())
    return {"returned": len(rows), "local_time": now_local.isoformat()}
