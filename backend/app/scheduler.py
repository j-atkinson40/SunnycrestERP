"""APScheduler-based cron scheduling for all agent jobs.

Starts with the FastAPI app, runs jobs on their defined schedules,
catches errors without crashing, and logs execution details.
"""

import logging
import time
import uuid
from datetime import date, datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.database import SessionLocal

logger = logging.getLogger(__name__)

#: The business timezone every hour-bearing job in this file is written for.
#:
#: ⚠️ EVERY `CronTrigger` MUST BE PASSED A TIMEZONE EXPLICITLY. It is not inherited
#: from the scheduler, and until 2026-10-16 none of them had one — so every job in
#: this file fired on UTC while its comment said ET. Four hours early in EDT, five
#: in EST; the end-of-day invoice batch ran at 2 PM Eastern.
#:
#: The mechanism, because it is not guessable from the call site:
#: `BaseScheduler._create_trigger` opens `if isinstance(trigger, BaseTrigger): return
#: trigger`, so a trigger OBJECT is returned untouched and never reaches
#: `trigger_args.setdefault("timezone", self.timezone)` — that line only runs for
#: STRING triggers (`add_job(fn, "cron", hour=18)`). `CronTrigger.__init__` then falls
#: through to `self.timezone = get_localzone()`, which is UTC on the container.
#:
#: `tests/test_scheduler_timezone.py` fails if any `CronTrigger` here is built without
#: one, and asserts it against the registered jobs as well as the source.
BUSINESS_TZ = "America/New_York"

#: For jobs whose declared time is genuinely UTC rather than business-local.
#:
#: ⚠️ THIS IS NOT A FALLBACK — pick it deliberately or not at all. Two kinds qualify:
#: a coverage WINDOW that has to open early enough for every tenant's own local time
#: (`dispatch_auto_finalize`, whose real gate is in-service), and a minute-only
#: cadence (`*/15`, `:07`) which fires at the same instants in either zone and whose
#: UTC declaration keeps it out of DST reasoning entirely.
UTC_TZ = "UTC"

#: ⚠️ KEPT, AND INERT FOR EVERY TRIGGER IN THIS FILE. It governs string triggers only
#: (there are none today). It is not deleted because its absence would read as "no
#: business timezone intended", which is the opposite of true — and because a future
#: string trigger should land in Eastern rather than in the container's zone.
scheduler = BackgroundScheduler(timezone=BUSINESS_TZ)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_active_tenant_ids() -> list[str]:
    """Get all active tenant IDs."""
    db = SessionLocal()
    try:
        from app.models.company import Company
        tenants = db.query(Company.id).filter(Company.is_active.is_(True)).all()
        return [t.id for t in tenants]
    except Exception as e:
        logger.error(f"Failed to get active tenants: {e}")
        return []
    finally:
        db.close()


def _log_job_run(
    job_type: str,
    trigger: str = "scheduled",
    status: str = "running",
    **kwargs,
) -> str:
    """Insert a job_runs record and return its ID. Best-effort — never raises."""
    run_id = str(uuid.uuid4())
    db = SessionLocal()
    try:
        from app.models.job_run import JobRun
        run = JobRun(
            id=run_id,
            job_type=job_type,
            trigger=trigger,
            status=status,
            started_at=datetime.now(timezone.utc),
            **kwargs,
        )
        db.add(run)
        db.commit()
    except Exception as e:
        logger.debug(f"job_runs logging skipped: {e}")
    finally:
        db.close()
    return run_id


def _complete_job_run(run_id: str, status: str, duration: float, **kwargs):
    """Update a job_runs record on completion. Best-effort."""
    db = SessionLocal()
    try:
        from app.models.job_run import JobRun
        run = db.query(JobRun).filter(JobRun.id == run_id).first()
        if run:
            run.status = status
            run.duration_seconds = duration
            run.completed_at = datetime.now(timezone.utc)
            for k, v in kwargs.items():
                if hasattr(run, k):
                    setattr(run, k, v)
            db.commit()
    except Exception as e:
        logger.debug(f"job_runs update skipped: {e}")
    finally:
        db.close()


def _outcome_of(result):
    """A `JobOutcome` if the target returned one, else None.

    ⚠️ THE `else None` IS PERMANENT DESIGN, NOT A MIGRATION WINDOW.

    It was built as commit 1 of 3, with commit 3 intended to delete it and make
    the wrapper REFUSE anything that is not a `JobOutcome`. That commit was
    stopped and the tolerance was ruled permanent on 2026-09-14, because the
    refusal's population is every wrapper caller (27) while the defect's
    population was only the targets that SWALLOW (13). Refusing today would
    raise TypeError nightly in 14 jobs that never had the defect.

    The direction is held by `tests/test_wrapper_return_population_ratchet.py`
    instead: the count of wrapper targets not returning a `JobOutcome` may only
    shrink, and it derives that count from this module's call sites rather than
    from a maintained list. A new wrapper call site either returns a
    `JobOutcome` or moves a number.

    ⚠️ Do not "finish the migration" by deleting this branch. Fourteen callers
    depend on it and eleven of them are outside item (c) entirely.
    """
    from app.services.job_outcome import JobOutcome

    return result if isinstance(result, JobOutcome) else None


def _reported_error(result) -> str | None:
    """An error a target REPORTED rather than raised.

    ⚠️ THE VISIBILITY GAP WAS A DISCARDED CAPABILITY, NOT A MISSING ONE
    (2026-09-11). Three job targets own their whole body in a try/except —
    `run_ar_aging_monitor`, `run_collections_sequence`,
    `run_ap_upcoming_payments`, measured at 0.96/0.96/0.80 try-span over
    function-span. All three catch, record `agent_jobs.status='failed'`, AND
    `return {"error": str(e)}`. Then this module threw the return value away
    and counted the tenant a success.

    Measured on production before this landed: `job_runs` held 264
    AR_AGING_MONITOR runs, every one `completed` with `error_count=0`, while
    `agent_jobs` held 163 failures for the same job over the same window. The
    table an operator consults to ask "did the nightly jobs run?" had said yes
    264 times about a job that aborted on three of four tenants every night
    since 2026-07-16.

    ⚠️ ONLY AN EXPLICIT MARKER COUNTS. A falsy return, `None` included, is
    still treated as success here.

    ⚠️ SUPERSEDED 2026-09-14. This used to call that "the REMAINING gap" and
    point at a separate build to close it. Item (c) was that build and it is
    CLOSED: all thirteen swallowing targets now return a `JobOutcome`, and none
    of them reaches this branch any more — `_outcome_of` answers first.

    What still reaches here is the fourteen wrapper targets that RAISE on
    failure rather than swallowing. They never had the silent-success defect, so
    treating their falsy returns as success is correct rather than tolerated.
    Widening this function to treat `None` as failure would break them and fix
    nothing. Do not do it; see the ratchet for what holds the line instead.
    """
    outcome = _outcome_of(result)
    if outcome is not None:
        # An abort is the typed form of the `{"error": ...}` marker below.
        return outcome.reason
    if isinstance(result, dict):
        err = result.get("error")
        if err:
            return str(err)
    return None


def _run_per_tenant(job_name: str, func, *extra_args):
    """Run a function for each active tenant with its own DB session."""
    run_id = _log_job_run(job_name)
    t0 = time.monotonic()
    tenant_ids = _get_active_tenant_ids()
    logger.info(f"[{job_name}] Starting for {len(tenant_ids)} tenants")
    success = 0
    errors = 0
    last_error = None
    # ⚠️ SEPARATE FROM `errors`, WHICH COUNTS TENANTS. A tenant whose target
    # reports item-level failures COMPLETED — it is not a failed tenant — but
    # the RUN is not clean. Folding item failures into `error_count` would
    # give that column two meanings depending on the job, which is the defect
    # `skipped` already has one layer down.
    degraded = False
    for tid in tenant_ids:
        db = SessionLocal()
        try:
            result = func(db, tid, *extra_args)
            reported = _reported_error(result)
            if reported is None:
                success += 1
                outcome = _outcome_of(result)
                if outcome is not None and outcome.failed:
                    degraded = True
            else:
                # Caught by the target, reported back, and previously discarded.
                errors += 1
                last_error = reported
                logger.error(
                    f"[{job_name}] Reported error for tenant {tid}: {reported}"
                )
        except Exception as e:
            errors += 1
            last_error = str(e)
            logger.error(f"[{job_name}] Error for tenant {tid}: {e}", exc_info=True)
        finally:
            db.close()
    duration = time.monotonic() - t0
    logger.info(f"[{job_name}] Complete: {success} ok, {errors} errors ({duration:.1f}s)")
    _complete_job_run(
        run_id,
        status=(
            "failed" if errors
            else "completed_with_errors" if degraded
            else "completed"
        ),
        duration=duration,
        tenant_count=len(tenant_ids),
        success_count=success,
        error_count=errors,
        error_message=last_error,
    )


def _run_global(job_name: str, func):
    """Run a function once with its own DB session (not per-tenant)."""
    run_id = _log_job_run(job_name)
    t0 = time.monotonic()
    logger.info(f"[{job_name}] Starting")
    db = SessionLocal()
    try:
        result = func(db)
        duration = time.monotonic() - t0
        reported = _reported_error(result)
        outcome = _outcome_of(result)
        if reported is None:
            degraded = outcome is not None and bool(outcome.failed)
            logger.info(f"[{job_name}] Complete: {result} ({duration:.1f}s)")
            _complete_job_run(
                run_id,
                status="completed_with_errors" if degraded else "completed",
                duration=duration,
                success_count=outcome.succeeded if outcome else None,
                error_count=outcome.failed if outcome else None,
            )
        else:
            logger.error(f"[{job_name}] Reported error: {reported}")
            _complete_job_run(
                run_id, status="failed", duration=duration,
                error_count=1, error_message=reported,
            )
    except Exception as e:
        duration = time.monotonic() - t0
        logger.error(f"[{job_name}] Error: {e}", exc_info=True)
        _complete_job_run(run_id, status="failed", duration=duration, error_message=str(e))
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Job wrappers — each catches its own errors
# ---------------------------------------------------------------------------


def job_payroll_question_return():
    """Wednesday 09:00, tenant-local: unanswered hours questions go to Susan.

    ⚠️ **EVERY 15 MINUTES, NOT ONCE A DAY.** The deadline is wall-clock in the
    tenant's own zone; a single daily trigger fires at one UTC instant and is
    09:00 for at most one timezone. Briefings' per-user pattern (CLAUDE.md
    §10): one global trigger, the clock resolved per tenant in code. The sweep
    only moves `open` rows, so the extra passes find nothing to do.
    """
    from app.services.payroll.question_sweep import run_question_return

    _run_per_tenant("PAYROLL_QUESTION_RETURN", run_question_return)


def job_ar_aging_monitor():
    from app.services.agent_service import run_ar_aging_monitor
    _run_per_tenant("AR_AGING_MONITOR", run_ar_aging_monitor)


def job_collections_sequence():
    from app.services.agent_service import run_collections_sequence
    _run_per_tenant("COLLECTIONS_SEQUENCE", run_collections_sequence)


def job_ap_upcoming_payments():
    from app.services.agent_service import run_ap_upcoming_payments
    _run_per_tenant("AP_UPCOMING_PAYMENTS", run_ap_upcoming_payments)


def job_reorder_suggestion():
    from app.services.proactive_agents import run_reorder_suggestion_job
    _run_per_tenant("REORDER_SUGGESTION", run_reorder_suggestion_job)


def job_receiving_discrepancy_monitor():
    from app.services.proactive_agents import run_receiving_discrepancy_monitor
    _run_per_tenant("RECEIVING_DISCREPANCY", run_receiving_discrepancy_monitor)


def job_balance_reduction_advisor():
    from app.services.proactive_agents import run_balance_reduction_advisor
    _run_per_tenant("BALANCE_REDUCTION", run_balance_reduction_advisor)


def job_missing_entry_detector():
    from app.services.proactive_agents import run_missing_entry_detector
    _run_per_tenant("MISSING_ENTRY_DETECTOR", run_missing_entry_detector)


def job_tax_filing_prep():
    from app.services.proactive_agents import run_tax_filing_prep
    _run_per_tenant("TAX_FILING_PREP", run_tax_filing_prep)


def job_uncleared_check_monitor():
    from app.services.proactive_agents import run_uncleared_check_monitor
    _run_per_tenant("UNCLEARED_CHECK_MONITOR", run_uncleared_check_monitor)


def job_incomplete_customer_profile():
    """TAX-2 B-2 — ⚠️ WRITTEN, CORRECT, AND NEVER SCHEDULED UNTIL NOW.

    `run_incomplete_customer_profile_job` has existed in `PROACTIVE_JOBS` since
    it was written. That registry is reachable — `POST /jobs/run/{job_name}`
    (`api/routes/proactive_agents.py:29`, admin-only) triggers it by hand — but
    NOTHING SWEEPS IT. `scheduler.py` imports its nine siblings by name and this
    was not among them. Two registries, one of them swept, and the unswept one
    read as working because its entries were present and correct.

    It is scheduled here rather than deleted because the condition it watches is
    live: `quick_create_customer` stamps zip-less customers from two live call
    sites, and after TAX-2 B-2 added the ZIP field to the create form, this is
    the mechanism that catches the population problem regrowing.
    """
    from app.services.proactive_agents import run_incomplete_customer_profile_job
    _run_per_tenant("INCOMPLETE_CUSTOMER_PROFILE", run_incomplete_customer_profile_job)


def job_financial_health_score():
    from app.services.financial_health_service import run_daily_score
    today = date.today()
    _run_per_tenant("FINANCIAL_HEALTH_SCORE", run_daily_score, today)


def job_audit_health_tasks():
    """HC-1 A-3 — push the audit health findings at somebody.

    `run_health_check` computed correct findings and nothing ever called it:
    two on-demand API routes, no scheduler, no briefing, no widget. Production
    carried 15 stale draft journal entries for twenty days behind a working
    "Review Drafts" action nobody was told about.

    Runs BEFORE the 5am financial-health job so a fresh finding is already a
    task by the time anyone reads a morning briefing (briefings sweep from
    ~7am, and tasks surface there via `_collect_pending_tasks_summary`).
    """
    from app.services.audit_health_tasks import raise_tasks_for_health_findings

    _run_per_tenant("AUDIT_HEALTH_TASKS", raise_tasks_for_health_findings)


def job_cross_system_synthesis():
    from app.services.cross_system_insight_service import detect_all_insights
    _run_per_tenant("CROSS_SYSTEM_SYNTHESIS", detect_all_insights)


def job_network_snapshot():
    from app.services.network_intelligence_service import build_platform_health_snapshot
    _run_global("NETWORK_SNAPSHOT", build_platform_health_snapshot)


def job_profile_update():
    """Cemetery enrichment pass for funeral home behavioral profiles."""
    from app.services.behavioral_analytics_service import enrich_funeral_home_profiles
    _run_per_tenant("PROFILE_UPDATE", enrich_funeral_home_profiles)


def job_draft_invoice_generator():
    from app.services.draft_invoice_service import generate_draft_invoices
    _run_per_tenant("DRAFT_INVOICE_GENERATOR", generate_draft_invoices)


def job_ar_balance_reconciliation():
    """Daily: reconcile stored customer AR balances against actual invoice totals."""
    from app.services.proactive_agents import run_ar_balance_reconciliation
    _run_per_tenant("AR_BALANCE_RECONCILIATION", run_ar_balance_reconciliation)


def job_tax_accumulation():
    """Daily: rebuild the current sales-tax period's accumulator rows
    from invoices' stored truth (idempotent recompute-and-replace).

    CLOCK HONESTY (T-0): fired by APScheduler directly — no workflows-
    table runtime row exists yet; the runtime-row/adopt question joins
    the standing adopt queue with the other APScheduler residents.
    """
    def _accumulate(db, tenant_id):
        from app.services.tax_filing_service import accumulate_period
        return accumulate_period(db, tenant_id)
    _run_per_tenant("TAX_ACCUMULATION", _accumulate)


def job_discount_expiry_monitor():
    """Daily at 8am: alert on early payment discounts expiring within 3 days."""
    from app.services.proactive_agents import run_discount_expiry_monitor
    _run_per_tenant("DISCOUNT_EXPIRY_MONITOR", run_discount_expiry_monitor)


def job_payment_pattern_enrichment():
    """Weekly: enrich customer behavioral profiles with payment patterns."""
    from app.services.proactive_agents import enrich_payment_patterns
    _run_per_tenant("PAYMENT_PATTERN_ENRICHMENT", enrich_payment_patterns)


def job_network_readiness():
    """Weekly: find new cemetery tenants and create connection suggestions for nearby manufacturers."""
    from app.services.network_intelligence_service import suggest_cemetery_connections_for_new_tenants
    _run_global("NETWORK_READINESS", suggest_cemetery_connections_for_new_tenants)


def _onboarding_pattern_for_tenant(db, tenant_id: str):
    """One tenant's onboarding-timeline prediction.

    Split out so `job_onboarding_pattern` can use `_run_per_tenant` rather than
    reimplementing it. The `preset` lookup lives here because
    `predict_onboarding_timeline` needs a tenant_type and the wrapper passes
    only (db, tenant_id).
    """
    from app.models.company import Company
    from app.services.network_intelligence_service import predict_onboarding_timeline

    company = db.query(Company).filter(Company.id == tenant_id).first()
    tenant_type = (
        getattr(company, "preset", "manufacturing") if company else "manufacturing"
    )
    predict_onboarding_timeline(db, tenant_id, tenant_type)


def job_onboarding_pattern():
    """⚠️ REIMPLEMENTED `_run_per_tenant` UNTIL 2026-09-11, MINUS THE LOGGING.

    21 lines that called `_get_active_tenant_ids()`, looped per tenant with its
    own `SessionLocal`, caught per-tenant, counted success/errors, and logged a
    summary — every behaviour of the wrapper except `_log_job_run`. So it wrote
    no `job_runs` row, and the question "did the monthly onboarding prediction
    run" had no durable answer.

    Behaviour is preserved exactly: the wrapper also isolates per tenant,
    continues past a failure, and counts both. What it adds is the row.
    """
    _run_per_tenant("ONBOARDING_PATTERN", _onboarding_pattern_for_tenant)


def job_quote_auto_expiry():
    """Nightly — flip sent/draft quotes past their expiry_date to 'expired'."""
    from app.services.sales_service import expire_stale_quotes
    _run_per_tenant("QUOTE_AUTO_EXPIRY", expire_stale_quotes)


# job_safety_program_generation retired — Workflow Arc Phase 8d.1.
# The wf_sys_safety_program_gen workflow now owns the monthly firing
# via workflow_scheduler's `scheduled` dispatch (cron="0 6 1 * *",
# timezone="America/New_York" — tenant-local 6am, an improvement over
# the prior APScheduler cron which fired at container-UTC). The
# workflow's single call_service_method step invokes
# safety_program.run_generation_pipeline which calls the existing
# `run_monthly_generation`. Keeping the APScheduler entry here would
# double-fire on the 1st of each month, so it was removed in lockstep
# with the migration. Template v2.2 §7.7 documents this convention
# for future migrations whose targets have a dedicated APScheduler
# cron calling the exact same pipeline function the adapter wraps.


def job_price_version_activation():
    """Midnight job — activate any scheduled price versions whose effective date has arrived."""
    from app.services.price_increase_service import activate_scheduled_versions
    _run_global("PRICE_VERSION_ACTIVATION", activate_scheduled_versions)


def job_payroll_attachment_retention():
    """Daily: delete payroll attachment bytes past their 14-day retry window.

    ⚠️ **IT CANNOT TOUCH A FILE WAITING TO BE PARSED, AND NOT BECAUSE IT
    CHECKS.** James's rule of 2026-12-07 has three states, and the middle one
    — accepted but not yet read — has NO expiry at all, enforced by a CHECK
    constraint in `r242`. The sweep's query is bounded by `expires_at IS NOT
    NULL`, so a waiting file is outside its domain rather than excluded by a
    condition a later edit could invert. Phase 1 has no parser, so every
    accepted file is waiting: a sweep written on age alone would delete the
    first real Payentry emails and report a clean run doing it.

    Each deletion is logged with the tenant, the message, the filename, the
    hash and how many days it was held — a count alone cannot answer "which
    file went".
    """
    from app.services.payroll.inbound_retention import (
        run_payroll_attachment_retention_sweep,
    )
    _run_global("PAYROLL_ATTACHMENT_RETENTION",
                run_payroll_attachment_retention_sweep)


def job_credential_probe():
    """Daily: one authenticated no-op per configured external credential.

    ⚠️ IT EXISTS BECAUSE A DEAD CREDENTIAL WAS DISCOVERABLE FOR 42 HOURS AND NOBODY
    LOOKED (James, 2026-10-23). The Anthropic key went invalid mid-rotation; 36 briefings
    went out with a one-line narrative instead of a written one, at $0.00 cost, and
    nothing said the model had been skipped.

    ⚠️ A BUSINESS HOUR EASTERN, BY RULING, and that is not cosmetic: a notification that
    arrives at 03:00 is read at 09:00 anyway, and the whole point is to shorten the gap
    between breaking and knowing.
    """
    from app.services.health.jobs import run_credential_probe

    _run_global("CREDENTIAL_PROBE", run_credential_probe)


def job_model_failure_watch():
    """Hourly: has any prompt been attempted and never succeeded in the window?

    ⚠️ IT READS THE TABLE THAT ALREADY HELD THE ANSWER. `intelligence_executions`
    recorded `api_error` from the first minute of the 2026-10-22 incident and kept
    recording it for 42 hours.

    ⚠️ AND IT ASKS "ANY SUCCESS?", NOT "ANY FAILURE?" — a 529 overload or a schema miss
    is ordinary and this table holds plenty of both. A prompt that never succeeds across
    a whole window is a credential or configuration problem.
    """
    from app.services.health.jobs import run_model_failure_watch

    _run_global("MODEL_FAILURE_WATCH", run_model_failure_watch)


def job_briefing_sweep():
    """Phase 6 — per-user morning/evening briefing sweep.

    First per-user scheduled pattern on the platform. Runs every 15 min.
    For each user whose configured morning_delivery_time or
    evening_delivery_time falls in the trailing 15-minute window AND
    who hasn't already received that briefing today (per the briefings
    table's daily-plus-type unique), generates + delivers one briefing.

    Idempotent: a second run inside the same 15-min window finds the
    row via the window check and skips. Per-user failures log + continue.
    """
    from app.services.briefings import sweep_briefings_to_generate
    _run_global("BRIEFING_SWEEP", sweep_briefings_to_generate)


def job_note_settling_sweep():
    """The note surface's live-to-settled transition.

    ⚠️ THIS IS THE NOTE ARC'S FIRST SCHEDULED WRITER. Every other job the arc
    added reads; this one writes daily to every user's note. Registered in its
    own commit so the deploy that turns it on is identifiable rather than
    incidental.

    One global cron; per-tenant local timing in application code against
    `Company.timezone` — the briefings precedent. A trigger per tenant would
    scale with tenant count and hide scheduling state.

    ⚠️ THE WINDOW IS EVALUATED ~96 TIMES A DAY PER TENANT and settling must
    happen once per user per day. That is NOT enforced by the sweep being
    careful about the window — it is enforced by `settle_note` being idempotent
    on (note, fragment, instance, outcome). A wrong window costs a redundant
    call, not a duplicated summary.

    Two passes: settle the just-ended day at the tenant's settling hour, and
    re-run settling for notes settled in the last 24h so that an action
    occurring after settling still lands on the day it happened — the settled
    note is append-only, not immutable.
    """
    from app.services.note.settling_sweep import sweep_notes_to_settle
    _run_global("NOTE_SETTLING_SWEEP", sweep_notes_to_settle)


def job_dispatch_auto_finalize():
    """Phase B Session 1 — auto-finalize pending schedules at 1pm
    tenant-local.

    Per-tenant tz pattern (matches briefings sweep): runs every 15 min
    starting at 13:00 UTC. For each active tenant, resolves the
    tenant's local time; if local time has reached 13:00, iterates
    draft schedules (today + any past dates that slipped) and either
    finalizes them or defers if a dispatcher has the Scheduling Focus
    open for that date. Hard cutoff 13:15 local — never defer past.

    Auto-finalized rows carry `auto_finalized=True` +
    `finalized_by_user_id=NULL` so audit can distinguish from
    user-driven finalizes. Idempotent — running on an already-
    finalized row is a no-op.
    """
    run_id = _log_job_run("DISPATCH_AUTO_FINALIZE")
    t0 = time.monotonic()
    db = SessionLocal()
    try:
        from app.services.delivery_schedule_service import (
            auto_finalize_pending_schedules,
        )
        results = auto_finalize_pending_schedules(db)
        duration = time.monotonic() - t0
        # One summary line per tenant that actually had activity.
        active = [r for r in results if r.finalized_dates or r.deferred_dates or r.skipped_dates]
        logger.info(
            "[DISPATCH_AUTO_FINALIZE] tenants=%d active=%d elapsed=%.2fs",
            len(results), len(active), duration,
        )
        for r in active:
            logger.info(
                "[DISPATCH_AUTO_FINALIZE] company_id=%s local=%s finalized=%s deferred=%s skipped=%s",
                r.company_id,
                r.tenant_local_now.isoformat(),
                r.finalized_dates,
                r.deferred_dates,
                r.skipped_dates,
            )
        _complete_job_run(
            run_id,
            status="completed",
            duration=duration,
            success_count=sum(len(r.finalized_dates) for r in results),
            tenant_count=len(results),
        )
    except Exception as exc:
        duration = time.monotonic() - t0
        logger.exception("[DISPATCH_AUTO_FINALIZE] failed: %s", exc)
        _complete_job_run(
            run_id, status="failed", duration=duration, error_message=str(exc)
        )
    finally:
        db.close()


def job_platform_health_recalculate():
    """Daily 2am — recalculate tenant health scores from open incidents."""
    run_id = _log_job_run("PLATFORM_HEALTH_RECALCULATE")
    t0 = time.monotonic()
    logger.info("[PLATFORM_HEALTH_RECALCULATE] Starting")
    db = SessionLocal()
    try:
        from app.services.platform.platform_health_service import (
            calculate_all_tenant_health,
        )
        results = calculate_all_tenant_health(db)
        duration = time.monotonic() - t0
        logger.info(
            f"[PLATFORM_HEALTH_RECALCULATE] Complete: "
            f"{len(results)} tenants ({duration:.1f}s)"
        )
        _complete_job_run(run_id, status="completed", duration=duration)
    except Exception as e:
        duration = time.monotonic() - t0
        logger.error(
            f"[PLATFORM_HEALTH_RECALCULATE] Error: {e}", exc_info=True
        )
        _complete_job_run(
            run_id, status="failed", duration=duration, error_message=str(e)
        )
        # Self-report: log as a platform incident
        try:
            from app.services.platform.platform_health_service import log_incident
            log_incident(
                db,
                category="background_job",
                error_message="platform_health_recalculate failed",
                source="background_job",
                severity="medium",
                context={"error": str(e)},
            )
            db.commit()
        except Exception:
            logger.debug("Failed to self-report health job failure")
    finally:
        db.close()


def job_platform_incident_dispatcher():
    """Every 15 min — dispatch pending auto_fix / auto_remediate incidents."""
    run_id = _log_job_run("PLATFORM_INCIDENT_DISPATCHER")
    t0 = time.monotonic()
    logger.info("[PLATFORM_INCIDENT_DISPATCHER] Starting")
    db = SessionLocal()
    try:
        from app.services.platform.responders.dispatcher import (
            dispatch_pending_incidents,
        )

        result = dispatch_pending_incidents(db)
        db.commit()
        duration = time.monotonic() - t0

        if result["resolved"] > 0 or result["escalated"] > 0:
            logger.info(
                f"[PLATFORM_INCIDENT_DISPATCHER] "
                f"{result['resolved']} resolved, "
                f"{result['escalated']} escalated, "
                f"{result['no_handler']} no handler, "
                f"out of {result['total']} pending "
                f"({duration:.1f}s)"
            )
        else:
            logger.debug(
                f"[PLATFORM_INCIDENT_DISPATCHER] "
                f"{result['total']} pending, none actionable ({duration:.1f}s)"
            )
        _complete_job_run(run_id, status="completed", duration=duration)
    except Exception as e:
        duration = time.monotonic() - t0
        logger.error(
            f"[PLATFORM_INCIDENT_DISPATCHER] Error: {e}", exc_info=True
        )
        _complete_job_run(
            run_id, status="failed", duration=duration, error_message=str(e)
        )
        # Self-report
        try:
            from app.services.platform.platform_health_service import log_incident

            log_incident(
                db,
                category="background_job",
                error_message="platform_incident_dispatcher failed",
                source="background_job",
                severity="medium",
                context={"error": str(e)},
            )
            db.commit()
        except Exception:
            logger.debug("Failed to self-report dispatcher failure")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Job registry — maps names to wrapper functions (for manual trigger)
# ---------------------------------------------------------------------------

JOB_REGISTRY: dict[str, callable] = {
    # ⚠️ IN THE REGISTRY SO THEY CAN BE HAND-FIRED. A health check nobody can run on
    # demand is a health check nobody runs while diagnosing the thing it watches.
    "credential_probe": job_credential_probe,
    "model_failure_watch": job_model_failure_watch,
    "audit_health_tasks": job_audit_health_tasks,
    "tax_accumulation": job_tax_accumulation,
    "draft_invoice_generator": job_draft_invoice_generator,
    "network_readiness": job_network_readiness,
    "payroll_question_return": job_payroll_question_return,
    "ar_aging_monitor": job_ar_aging_monitor,
    "ar_balance_reconciliation": job_ar_balance_reconciliation,
    "discount_expiry_monitor": job_discount_expiry_monitor,
    "payment_pattern_enrichment": job_payment_pattern_enrichment,
    "collections_sequence": job_collections_sequence,
    "ap_upcoming_payments": job_ap_upcoming_payments,
    "reorder_suggestion": job_reorder_suggestion,
    "receiving_discrepancy_monitor": job_receiving_discrepancy_monitor,
    "balance_reduction_advisor": job_balance_reduction_advisor,
    "missing_entry_detector": job_missing_entry_detector,
    "tax_filing_prep": job_tax_filing_prep,
    "uncleared_check_monitor": job_uncleared_check_monitor,
    "incomplete_customer_profile": job_incomplete_customer_profile,
    "financial_health_score": job_financial_health_score,
    "cross_system_synthesis": job_cross_system_synthesis,
    "network_snapshot": job_network_snapshot,
    "onboarding_pattern": job_onboarding_pattern,
    "profile_update": job_profile_update,
    "price_version_activation": job_price_version_activation,
    "payroll_attachment_retention": job_payroll_attachment_retention,
    "platform_health_recalculate": job_platform_health_recalculate,
    "platform_incident_dispatcher": job_platform_incident_dispatcher,
    # "safety_program_generation" retired Phase 8d.1 — see comment above
    # job_safety_program_generation. Manual ad-hoc invocation goes through
    # the /safety/programs/generate API (bespoke) or the workflow's
    # /workflows/{id}/start endpoint.
    "quote_auto_expiry": job_quote_auto_expiry,
    "briefing_sweep": job_briefing_sweep,
    "note_settling_sweep": job_note_settling_sweep,
    "dispatch_auto_finalize": job_dispatch_auto_finalize,
}


# ---------------------------------------------------------------------------
# Schedule registration
# ---------------------------------------------------------------------------


def register_all_jobs():
    """Register all jobs with their cron schedules."""

    # DAILY at 6pm ET — end-of-day draft invoice generation
    scheduler.add_job(
        job_draft_invoice_generator,
        CronTrigger(hour=18, minute=0, timezone=BUSINESS_TZ),
        id="draft_invoice_generator",
        name="draft_invoice_generator",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # NIGHTLY at 11pm ET — core agent monitoring
    nightly_jobs = [
        ("ar_aging_monitor", job_ar_aging_monitor, "0"),
        ("collections_sequence", job_collections_sequence, "5"),
        ("ap_upcoming_payments", job_ap_upcoming_payments, "10"),
        ("receiving_discrepancy_monitor", job_receiving_discrepancy_monitor, "15"),
        ("balance_reduction_advisor", job_balance_reduction_advisor, "20"),
        ("missing_entry_detector", job_missing_entry_detector, "25"),
        ("tax_filing_prep", job_tax_filing_prep, "30"),
        ("uncleared_check_monitor", job_uncleared_check_monitor, "35"),
        ("quote_auto_expiry", job_quote_auto_expiry, "40"),
        ("incomplete_customer_profile", job_incomplete_customer_profile, "45"),
    ]
    for name, func, minute_offset in nightly_jobs:
        scheduler.add_job(
            func,
            CronTrigger(hour=23, minute=int(minute_offset), timezone=BUSINESS_TZ),
            id=name,
            name=name,
            replace_existing=True,
            misfire_grace_time=3600,
        )

    # DAILY at 2am ET — AR balance reconciliation (drift detection)
    scheduler.add_job(
        job_ar_balance_reconciliation,
        CronTrigger(hour=2, minute=0, timezone=BUSINESS_TZ),
        id="ar_balance_reconciliation",
        name="ar_balance_reconciliation",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # DAILY at 2:30am ET — sales-tax period accumulation (idempotent)
    scheduler.add_job(
        job_tax_accumulation,
        CronTrigger(hour=2, minute=30, timezone=BUSINESS_TZ),
        id="tax_accumulation",
        name="tax_accumulation",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # DAILY at 8am ET — discount expiry alerts
    scheduler.add_job(
        job_discount_expiry_monitor,
        CronTrigger(hour=8, minute=0, timezone=BUSINESS_TZ),
        id="discount_expiry_monitor",
        name="discount_expiry_monitor",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # WEEKLY Saturday at 2am ET — payment pattern enrichment
    scheduler.add_job(
        job_payment_pattern_enrichment,
        CronTrigger(day_of_week="sat", hour=2, minute=0, timezone=BUSINESS_TZ),
        id="payment_pattern_enrichment",
        name="payment_pattern_enrichment",
        replace_existing=True,
        misfire_grace_time=7200,
    )

    # DAILY at 4:40am — audit health findings become tasks (HC-1)
    scheduler.add_job(
        job_audit_health_tasks,
        CronTrigger(hour=4, minute=40, timezone=BUSINESS_TZ),
        id="audit_health_tasks",
        name="audit_health_tasks",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # DAILY at 5am — financial health score
    scheduler.add_job(
        job_financial_health_score,
        CronTrigger(hour=5, minute=3, timezone=BUSINESS_TZ),
        id="financial_health_score",
        name="financial_health_score",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # DAILY at 6am — cross-system synthesis
    scheduler.add_job(
        job_cross_system_synthesis,
        CronTrigger(hour=6, minute=7, timezone=BUSINESS_TZ),
        id="cross_system_synthesis",
        name="cross_system_synthesis",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # DAILY at 7:00am — vault reorder suggestions (delivery-aware)
    scheduler.add_job(
        job_reorder_suggestion,
        CronTrigger(hour=7, minute=0, timezone=BUSINESS_TZ),
        id="reorder_suggestion",
        name="reorder_suggestion",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # MONTHLY 1st at 2am — network snapshot
    scheduler.add_job(
        job_network_snapshot,
        CronTrigger(day=1, hour=2, minute=17, timezone=BUSINESS_TZ),
        id="network_snapshot",
        name="network_snapshot",
        replace_existing=True,
        misfire_grace_time=86400,
    )

    # MONTHLY 1st at 4am — onboarding pattern analysis
    scheduler.add_job(
        job_onboarding_pattern,
        CronTrigger(day=1, hour=4, minute=13, timezone=BUSINESS_TZ),
        id="onboarding_pattern",
        name="onboarding_pattern",
        replace_existing=True,
        misfire_grace_time=86400,
    )

    # WEEKLY Sunday at 3am — funeral home behavioral profile enrichment
    scheduler.add_job(
        job_profile_update,
        CronTrigger(day_of_week="sun", hour=3, minute=17, timezone=BUSINESS_TZ),
        id="profile_update",
        name="profile_update",
        replace_existing=True,
        misfire_grace_time=7200,
    )

    # WEEKLY Sunday at 3:30am — cemetery network readiness (new tenant connection suggestions)
    scheduler.add_job(
        job_network_readiness,
        CronTrigger(day_of_week="sun", hour=3, minute=30, timezone=BUSINESS_TZ),
        id="network_readiness",
        name="network_readiness",
        replace_existing=True,
        misfire_grace_time=7200,
    )

    # DAILY at 2:15am ET — platform health recalculation
    scheduler.add_job(
        job_platform_health_recalculate,
        CronTrigger(hour=2, minute=15, timezone=BUSINESS_TZ),
        id="platform_health_recalculate",
        name="platform_health_recalculate",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # EVERY 15 MINUTES — incident auto-fix dispatcher
    scheduler.add_job(
        job_platform_incident_dispatcher,
        CronTrigger(minute="*/15", timezone=UTC_TZ),
        id="platform_incident_dispatcher",
        name="platform_incident_dispatcher",
        replace_existing=True,
        misfire_grace_time=900,
    )

    # MONTHLY 1st at 6am — safety program generation
    # Retired in Workflow Arc Phase 8d.1. Monthly firing now owned by
    # wf_sys_safety_program_gen via workflow_scheduler's `scheduled`
    # dispatch (tenant-local 6am, cron="0 6 1 * *"). See retirement
    # note on the retired job_safety_program_generation function.

    # DAILY at midnight ET — price version activation
    scheduler.add_job(
        job_price_version_activation,
        CronTrigger(hour=0, minute=1, timezone=BUSINESS_TZ),
        id="price_version_activation",
        name="price_version_activation",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # DAILY at 03:20 ET — payroll attachment retention sweep.
    # ⚠️ Off the 11pm agent block on purpose: those jobs read payroll data,
    # and a sweep deleting files while they run would be two things touching
    # the same tenant for unrelated reasons at the same hour.
    scheduler.add_job(
        job_payroll_attachment_retention,
        CronTrigger(hour=3, minute=20, timezone=BUSINESS_TZ),
        id="payroll_attachment_retention",
        name="payroll_attachment_retention",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    # EVERY 15 MINUTES — Workflow time-based triggers (Phase W-1)
    # Handles time_of_day and time_after_event workflow triggers.
    # Lazy import to avoid boot-time circulars.
    def _run_workflow_time_check():
        """⚠️ ROUTED THROUGH `_run_global` 2026-09-11.

        This caught every exception and logged it, writing no `job_runs` row.
        Catching defeated the target's partial-failure signal exactly one layer
        up: anyone reading the target would conclude partial failures are
        visible; they were logged and forgotten. A target built to refuse
        silent partial success, silenced by its caller.

        ⚠️ SUPERSEDED 2026-09-14 by (c) commit 2b, AND THE SUPERSESSION IS THE
        WHOLE POINT OF THAT COMMIT. This paragraph used to say "the raise is
        the point" and described `check_time_based_workflows` RAISING
        `RuntimeError` on any pair failure. It no longer raises. It returns a
        `JobOutcome` whose `failed` count carries the same information, and
        `_run_global` records the run as `completed_with_errors` rather than
        `failed` — because the sweep DID complete for every other pair, which
        is what the raise was forced to misreport when the only two available
        states were clean and failed.

        `_run_global` records `failed` with the message if the target raises
        for some other reason, `completed_with_errors` when the outcome carries
        failures, `completed` otherwise.

        ⚠️ The lambda discards `_db` because `check_time_based_workflows()`
        takes no arguments and opens its own session (scheduler jobs must not
        share sessions). `_run_global` opens one it will not use; that is one
        idle connection per 15 minutes and is the cost of not changing a
        signature shared with other callers.
        """
        from app.services.workflow_scheduler import check_time_based_workflows

        _run_global(
            "WORKFLOW_TIME_BASED_CHECK",
            lambda _db: check_time_based_workflows(),
        )

    scheduler.add_job(
        _run_workflow_time_check,
        "interval",
        minutes=15,
        id="workflow_time_based_check",
        name="workflow_time_based_check",
        replace_existing=True,
        misfire_grace_time=300,
    )

    # EVERY 15 MINUTES — MoC schedule sweep (Canvas↔Runtime Bridge T-2.1a).
    # A SEPARATE, isolated APScheduler job (its own try/except) so a MoC-sweep
    # failure never touches the workflow scheduler above. Fires DUE MoC schedule-
    # triggers DRY-RUN through the T-2.0b engine — every fire is dry-run this
    # phase (go_live sourced from a constant False; no real effects). T-2.1b adds
    # the is_live promotion.
    def _run_moc_schedule_sweep():
        try:
            from app.services.maps_of_content.schedule_sweep import check_moc_task_schedules
            result = check_moc_task_schedules()
            logger.info(f"MoC schedule sweep (dry-run): {result}")
        except Exception as e:
            logger.error(f"MoC schedule sweep failed: {e}")

    scheduler.add_job(
        _run_moc_schedule_sweep,
        "interval",
        minutes=15,
        id="moc_schedule_sweep",
        name="moc_schedule_sweep",
        replace_existing=True,
        misfire_grace_time=300,
    )

    # EVERY MINUTE — MoC event-matcher sweep (Canvas↔Runtime Bridge T-2.2b).
    # The outbox consumer: reads unprocessed moc_domain_event rows, matches
    # them against event-kind MoC triggers, fires matches DRY-RUN through the
    # T-2.0b engine (go_live = a constant False this phase; T-2.2c converts to
    # is_live). Its own isolated job — a matcher failure never touches the
    # schedule sweep or the workflow scheduler. 1-min cadence per the T-2.2
    # investigation (events deserve tighter latency than the schedule sweep's
    # window-derived 15 min); the queue scan rides the r119 partial index and
    # is ~free when empty. Per-sweep cap inside the sweep (500 events/tick).
    def _run_moc_event_matcher():
        try:
            from app.services.maps_of_content.event_matcher import check_moc_domain_events
            result = check_moc_domain_events()
            if result.get("processed"):
                logger.info(f"MoC event matcher (dry-run): {result}")
        except Exception as e:
            logger.error(f"MoC event matcher failed: {e}")

    scheduler.add_job(
        _run_moc_event_matcher,
        "interval",
        minutes=1,
        id="moc_event_matcher",
        name="moc_event_matcher",
        replace_existing=True,
        misfire_grace_time=120,
    )

    # EVERY 15 MINUTES — Phase 6 per-user briefing sweep.
    # First per-user scheduled pattern on the platform — see
    # `app.services.briefings.scheduler_integration` for the window-fire
    # logic and `docs/briefings_architecture.md` for the pattern doc.
    scheduler.add_job(
        job_briefing_sweep,
        CronTrigger(minute="*/15", timezone=UTC_TZ),
        id="briefing_sweep",
        name="briefing_sweep",
        replace_existing=True,
        misfire_grace_time=900,
    )

    # EVERY 15 MINUTES — the note surface's live-to-settled transition.
    # ⚠️ FIRST SCHEDULED WRITER FROM THE NOTE ARC. Per-tenant settling hour
    # (default midnight, tenant-local) is checked in application code; see
    # `app.services.note.settling_sweep`. Idempotence is in `settle_note`, not
    # in the window check.
    scheduler.add_job(
        job_note_settling_sweep,
        CronTrigger(minute="*/15", timezone=UTC_TZ),
        id="note_settling_sweep",
        name="note_settling_sweep",
        replace_existing=True,
        misfire_grace_time=900,
    )

    # EVERY 15 MINUTES over hours 13-23 UTC — Phase B Session 1
    # dispatch auto-finalize. Only tenants whose own LOCAL time is past
    # 13:00 finalize on a given tick; in-service tz resolution + Focus-open
    # deferral live in
    # `delivery_schedule_service.auto_finalize_pending_schedules`.
    #
    # ⚠️ `UTC_TZ` IS DELIBERATE AND THIS IS THE ONE HOUR-BEARING JOB THAT MUST
    # NOT BECOME EASTERN. The window is a COVERAGE RANGE, not a business time:
    # it has to open early enough to catch the earliest tenant's 13:00 local.
    # Measured 2026-10-16 — all four production tenants carry
    # `companies.timezone = 'UTC'`, so they reach 13:00 local at 13:00 UTC and
    # the first tick catches them. An Eastern window would open at 17:00 UTC
    # and finalize every production tenant FOUR HOURS LATE.
    #
    # ⚠️ AND `auto_finalize_pending_schedules`'S OWN DOCSTRING CONTRADICTS THIS
    # — it says the cron "runs in the scheduler's timezone = America/New_York
    # by default". That was wrong in both halves: the scheduler-level timezone
    # never reached a pre-constructed trigger (see `BUSINESS_TZ` above), and
    # this window was never meant to be business-local anyway. Corrected there
    # in the same commit; if the two ever disagree again, this comment is the
    # one standing next to the code that decides.
    scheduler.add_job(
        job_dispatch_auto_finalize,
        CronTrigger(hour="13-23", minute="*/15", timezone=UTC_TZ),
        id="dispatch_auto_finalize",
        name="dispatch_auto_finalize",
        replace_existing=True,
        misfire_grace_time=900,
    )

    # ── Email Primitive Phase W-4b Layer 1 Step 2 sweeps ────────────
    # Polling-only IMAP sync per Step 2 canon clarification (canon
    # §3.26.15.4 "polling 5-min fallback"). Long-lived IMAP IDLE
    # connections deferred to Step 2.1 / Step 4 when inbox UI surfaces
    # real-time freshness pressure.
    from app.services.email.sweeps import (
        email_imap_polling_sweep,
        email_subscription_renewal_sweep,
        email_token_refresh_sweep,
    )

    scheduler.add_job(
        email_imap_polling_sweep,
        CronTrigger(minute="*/5", timezone=UTC_TZ),
        id="email_imap_polling_sweep",
        name="email_imap_polling_sweep",
        replace_existing=True,
        misfire_grace_time=300,
    )
    scheduler.add_job(
        email_token_refresh_sweep,
        CronTrigger(minute=7, timezone=UTC_TZ),  # hourly at :07
        id="email_token_refresh_sweep",
        name="email_token_refresh_sweep",
        replace_existing=True,
        misfire_grace_time=300,
    )
    scheduler.add_job(
        email_subscription_renewal_sweep,
        CronTrigger(minute=23, timezone=UTC_TZ),  # hourly at :23
        id="email_subscription_renewal_sweep",
        name="email_subscription_renewal_sweep",
        replace_existing=True,
        misfire_grace_time=300,
    )

    # ── Calendar Primitive Phase W-4b Layer 1 Calendar Step 2 sweeps ──
    # Token refresh + subscription renewal. No polling sweep (CalDAV
    # provider deferred per Q3 architectural decision; OAuth providers
    # use webhook-driven realtime in Step 2.1, not polling).
    from app.services.calendar.sweeps import (
        calendar_subscription_renewal_sweep,
        calendar_token_refresh_sweep,
    )

    scheduler.add_job(
        calendar_token_refresh_sweep,
        CronTrigger(minute=11, timezone=UTC_TZ),  # hourly at :11 (offset from email at :07)
        id="calendar_token_refresh_sweep",
        name="calendar_token_refresh_sweep",
        replace_existing=True,
        misfire_grace_time=300,
    )
    scheduler.add_job(
        calendar_subscription_renewal_sweep,
        CronTrigger(minute=27, timezone=UTC_TZ),  # hourly at :27 (offset from email at :23)
        id="calendar_subscription_renewal_sweep",
        name="calendar_subscription_renewal_sweep",
        replace_existing=True,
        misfire_grace_time=300,
    )

    # ── health checks (James, 2026-10-23: "no more silent failures") ──────
    #
    # ⚠️ A BUSINESS HOUR EASTERN FOR THE PROBE, BY RULING. 09:05 rather than 09:00 so it
    # does not contend with whatever else fires on the hour.
    scheduler.add_job(
        job_credential_probe,
        CronTrigger(hour=9, minute=5, timezone=BUSINESS_TZ),
        id="credential_probe",
        name="credential_probe",
        replace_existing=True,
        misfire_grace_time=3600,
    )
    # ⚠️ HOURLY AT :41, AND THE OFFSET IS DELIBERATE. The briefing prompts run on the
    # hour; checking at :41 means a window that already contains that hour's attempts
    # rather than racing them. See `model_failure_watch.WINDOW_MINUTES` for why the
    # window is 90 minutes and not 60.
    scheduler.add_job(
        job_model_failure_watch,
        CronTrigger(minute=41, timezone=UTC_TZ),
        id="model_failure_watch",
        name="model_failure_watch",
        replace_existing=True,
        misfire_grace_time=600,
    )

    # ⚠️ **EVERY 15 MINUTES, AND THE TIMEZONE HERE IS IRRELEVANT ON PURPOSE.**
    # The job resolves each tenant's own clock and acts only when that tenant's
    # Wednesday 09:00 has passed — so this trigger's only job is to come round
    # often enough that no tenant waits more than a quarter hour past theirs.
    # A `CronTrigger(day_of_week="wed", hour=9)` would fire at 09:00 in ONE
    # zone and be wrong everywhere else, which is the still-latent
    # `time_of_day` defect recorded in WORKFLOW_MIGRATION_TEMPLATE.md §7.5.
    scheduler.add_job(
        job_payroll_question_return,
        CronTrigger(minute="*/15", timezone=UTC_TZ),
        id="payroll_question_return",
        name="payroll_question_return",
        replace_existing=True,
        misfire_grace_time=600,
    )

    logger.info(f"Registered {len(scheduler.get_jobs())} scheduled jobs")


def start_scheduler():
    """Start the scheduler with all jobs registered."""
    register_all_jobs()
    scheduler.start()
    logger.info("APScheduler started")


def shutdown_scheduler():
    """Gracefully shut down the scheduler."""
    scheduler.shutdown(wait=False)
    logger.info("APScheduler shut down")
