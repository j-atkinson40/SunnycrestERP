"""Platform fragment types — code-declared, per the registry's split.

⚠️ THIS MODULE IS THE DISCRIMINATOR. The dispatch made it a required
deliverable: express `pulse/anomaly_layer_service.py` (264 LOC, the smallest
layer service with a real condition) as declared fragments, and report whether
it WRAPPED or required REWRITING, because that answer sizes the surface arc at
4 sessions versus 6-7.

The finding is recorded in full in the commit body and in
`docs/investigations/2026-09-04-pulse-salvage.md`; the short form is that it is
neither. See the three notes below, each attached to the thing it describes.

──────────────────────────────────────────────────────────────────────────
FINDING 1 — "express it as A fragment" is not expressible.

`anomaly_layer_service.compose_for_user` returns THREE items from one function:

  • `stream:anomaly_intelligence` — prose. Becomes a fragment.
  • `stream:compliance_flags`     — prose. Becomes a SECOND fragment.
  • `widget:anomalies`            — `kind="widget"`, the raw severity-sorted
                                    list with the Acknowledge action.

The third is not a fragment at all. It belongs to the STANDING SET register
per DECISIONS 2026-09-04 ("The note has two registers") — positionally stable,
always present, configured rather than composed. So one layer service maps to
two prose fragments plus one standing-set entry, and the singular framing in
the dispatch does not survive contact.

FINDING 2 — the queries wrap; the assembly is rewritten.

`get_anomalies(...)` and the Notification query are reused verbatim below,
including their tenant-isolation discipline (agent_anomalies has no
`company_id`; scoping flows through `agent_job_id` → `AgentJob.tenant_id`, and
`anomalies_widget_service` already enforces it). Nothing about the data layer
had to change.

What was rewritten is the LayerItem assembly — roughly 40 LOC per fragment —
plus the three declarations that did not previously exist ANYWHERE:

  • AUDIENCE had to be CHOSEN, not lifted. The layer service declares no
    permission at all; it relies on query-level tenant isolation, which is
    isolation, not audience. `financials.view` and `safety.view` below are
    authoring decisions made here for the first time, and both should be
    reviewed rather than inherited.
  • TARGET + SCOPE did not exist. The compliance item carried
    `"navigation_target": "/safety"` inside its payload — an unscoped href,
    precisely the anti-pattern DECISIONS 2026-09-04 names ("not a generic
    surface the user then filters").
  • END TRANSITION is N/A for both — they are non-prompt and exit by dismiss.

FINDING 3 — the one genuine architectural conflict: where synthesis happens.

`anomaly_layer_service` builds an AGGREGATE payload (counts + top 5) and states
deliberately that "the Tier 3 rule-based synthesis ... lives in Commit 5 inside
the frontend AnomalyIntelligenceStream component because the synthesized prose
is presentation-layer concern, not data-layer."

The fragment contract puts prose in `FragmentPayload.synthesized_text`, on the
server. This is not a preference: DECISIONS 2026-09-04 requires that "every
factual claim is a link, and the link is the provenance mark," and the linking
must know entity ids, which the renderer does not reliably have. Synthesis
therefore moves server-side, as it does below.

That is the real rewrite cost, and it is per-fragment rather than per-service —
it does not get cheaper with practice the way the assembly does.
"""

from __future__ import annotations

import logging

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.areas import CROSS_AREA
from app.models.user import User
from app.services.fragments.registry import register_fragment
from app.services.fragments.synthesis import compose, measured, plain
from app.services.fragments.types import (
    Audience,
    EndTransition,
    FragmentDeclaration,
    FragmentInstance,
    FragmentPayload,
    Outcome,
    ReferencedItem,
)

# ── Fragment ids ─────────────────────────────────────────────────────
logger = logging.getLogger(__name__)

ANOMALY_WATCHLIST = "anomaly_watchlist"
COMPLIANCE_FLAGS = "compliance_flags"
TASKS_DUE_TODAY = "tasks_due_today"
WEEKLY_DUES = "weekly_dues"
PAYROLL_WEEK_OPEN = "payroll_week_open"
PAYROLL_UNION_FORM = "payroll_union_form_due"
PAYROLL_VACATION_PAY = "payroll_vacation_pay"
PAYROLL_HOURS_ARRIVED = "payroll_hours_arrived"
PAYROLL_REGISTER_MATCHED = "payroll_register_matched"
PAYROLL_QUESTIONS_WAITING = "payroll_questions_waiting"
PAYROLL_QUESTION_FOR_YOU = "payroll_question_for_you"
PAYROLL_QUESTION_RETURNED = "payroll_question_returned"


# ── (2) CONDITIONS ───────────────────────────────────────────────────


def _anomaly_watchlist_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """Unresolved anomalies for this tenant → at most one watchlist fragment.

    Reuses `anomalies_widget_service.get_anomalies` verbatim — it already
    enforces the agent_job_id → AgentJob.tenant_id isolation that
    `agent_anomalies` requires, and re-deriving that here would be a second
    place to get it wrong.

    Zero unresolved anomalies yields ZERO instances, not an empty-state
    fragment. Per DECISIONS 2026-09-04, "a three-line note on a quiet day is
    correct behavior, not a failure" — the old layer service emitted an
    "All clear" advisory, which is a dashboard's obligation to fill its space
    and not a note's.
    """
    from app.services.widgets.anomalies_widget_service import get_anomalies

    response = get_anomalies(
        db, user=user, severity_filter=None, limit=20, include_resolved=False
    )
    total = int(response.get("total_unresolved", 0) or 0)
    if total == 0:
        return []

    anomalies = list(response.get("anomalies", []) or [])
    top = anomalies[:5]
    critical = int(response.get("critical_count", 0) or 0)

    # Every factual claim is a link: each named anomaly becomes a
    # ReferencedItem carrying its entity id, so the prose's claims are
    # individually resolvable rather than asserted.
    refs = tuple(
        ReferencedItem(
            kind="anomaly",
            entity_id=str(a.get("id")),
            label=str(a.get("anomaly_type") or a.get("description") or "anomaly"),
            href=None,
        )
        for a in top
        if a.get("id")
    )

    # Deterministic rule-based synthesis. Server-side per FINDING 3. Wording
    # is stable for a given input set, which is the precondition the contract
    # protects — a fragment that re-words itself on refresh cannot be trusted.
    lead = (
        f"{critical} critical anomal{'y' if critical == 1 else 'ies'}"
        if critical
        else f"{total} unresolved anomal{'y' if total == 1 else 'ies'}"
    )
    first = refs[0] if refs else None

    # ⚠️ **FIXED — THIS FRAGMENT RENDERED AS AN EMPTY PARAGRAPH ON THE NOTE.**
    #
    # It set `synthesized_text` and left `spans` empty. `NotePage` draws
    # `<Spans spans={f.spans} />` and nothing else, so the sentence came back
    # over the API and the reader saw a blank line. Pre-existing, not Payroll
    # 5a's — found by walking the note as a real user while verifying 5a, and
    # fixed here because the membership test added alongside it would
    # otherwise have to be weakened to let it pass.
    #
    # The count is MEASURED and the most-urgent anomaly keeps its reference, so
    # the provenance mark lands on the thing it is about rather than on the
    # whole sentence.
    spans = [
        measured(
            lead,
            ReferencedItem(kind="company", entity_id=user.company_id,
                           label="unresolved anomalies"),
        ),
        plain(" to watch."),
    ]
    if first is not None:
        spans.append(plain(" Most urgent: "))
        spans.append(measured(first.label, first))
        spans.append(plain("."))

    return [
        FragmentInstance(
            # (5) IDENTITY: one watchlist per tenant. Stable across every
            # sweep for as long as the tenant has unresolved anomalies.
            subject_id=user.company_id,
            payload=compose(spans, title="Today's watch list", priority=95),
            # (3) SCOPE — carried into the peek. The old item opened nothing.
            # (3) PREDICATE — what the entrance MEANS, and all a URL carries.
            predicate={
                "severity_filter": "critical" if critical else None,
                "include_resolved": False,
            },
            # EXPANSION — what that selected when composed. Payload only.
            expansion={"anomaly_ids": [r.entity_id for r in refs]},
            # (2) SNAPSHOT — the enumerable inputs. The surface arc's deferral
            # diffs these to wake a deferred prompt on divergence; for a
            # non-prompt they still drive per-fragment regeneration.
            condition_inputs={
                "unresolved_anomaly_ids": sorted(
                    str(a.get("id")) for a in anomalies if a.get("id")
                ),
                "total_unresolved": total,
                "critical_count": critical,
            },
        )
    ]


def _compliance_flags_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """Unread critical/high safety alerts addressed to this user.

    Query lifted verbatim from `anomaly_layer_service._build_compliance_flags_item`,
    including its per-user scoping: Phase V-1d's fan-out already routed
    safety_alert notifications to the right users, so this filters on
    `user_id == user.id` rather than re-deciding who should see a breach.
    """
    from app.models.notification import Notification

    rows = (
        db.query(Notification)
        .filter(
            Notification.company_id == user.company_id,
            Notification.user_id == user.id,
            Notification.category == "safety_alert",
            Notification.is_read.is_(False),
            Notification.severity.in_(["critical", "high"]),
        )
        .order_by(Notification.created_at.desc())
        .limit(5)
        .all()
    )
    if not rows:
        return []

    refs = tuple(
        ReferencedItem(
            kind="safety_alert",
            entity_id=n.id,
            label=n.title or "safety alert",
            href=n.link,
        )
        for n in rows
    )
    n = len(rows)
    text = (
        f"{n} compliance flag{'' if n == 1 else 's'} open. "
        f"Most recent: {refs[0].label}."
    )

    return [
        FragmentInstance(
            # (5) IDENTITY: one flags fragment per user.
            subject_id=user.id,
            payload=FragmentPayload(
                title="Compliance",
                synthesized_text=text,
                referenced_items=refs,
                priority=85,
            ),
            # The old payload carried `"navigation_target": "/safety"` — an
            # unscoped href. This carries the actual flag set instead.
            # ⚠️ `severity_in` IS A PREDICATE THAT HAPPENS TO BE A LIST, and
            # `notification_ids` is an expansion that happens to be one. Type
            # cannot tell them apart, which is why the halves are declared.
            predicate={
                "category": "safety_alert",
                "severity_in": ["critical", "high"],
            },
            expansion={"notification_ids": [r.entity_id for r in refs]},
            condition_inputs={
                "unread_alert_ids": sorted(r.entity_id for r in refs),
                "count": n,
            },
        )
    ]


#: Terminal task states, DERIVED from the lifecycle tables rather than listed.
#: A state added there with no outgoing transitions is terminal by construction,
#: and this picks it up without anyone remembering to.
def _terminal_task_states() -> tuple[str, ...]:
    from app.services.tasks.lifecycle import ACTION_TRANSITIONS, REMINDER_TRANSITIONS

    return tuple(sorted(
        {s for s, nxt in ACTION_TRANSITIONS.items() if not nxt}
        | {s for s, nxt in REMINDER_TRANSITIONS.items() if not nxt}
    ))


_TERMINAL_TASK_STATES = _terminal_task_states()


def _tasks_due_today_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """Tasks assigned to this user and due today → one PROMPT fragment.

    ⚠️ THIS IS THE SUB-ARC'S ONLY PROMPT, and it is deliberately a real one
    rather than a fixture. It rides the task substrate that the retired
    `pulse_subscriber`
    already watches — the same five lifecycle events (task_created,
    task_assigned, task_status_changed, task_completed, task_cancelled) — so
    the surface arc's fragment-keyed regeneration has a live source to wire to
    rather than a synthetic one.

    ⚠️ AND IT CURRENTLY HAS NO EXIT PATH. A prompt has no dismiss by
    construction, and deferral is surface-arc work, so today this fragment
    leaves the note only when its declared end transition actually occurs — the
    task reaching a terminal state. That is correct for a substrate with no
    users and is the reason the surface arc follows immediately.
    """
    from app.models.task_details import TaskDetails
    from app.models.vault_item import VaultItem

    today = date.today()
    rows = (
        db.query(TaskDetails, VaultItem)
        .join(VaultItem, TaskDetails.vault_item_id == VaultItem.id)
        .filter(
            VaultItem.company_id == user.company_id,
            TaskDetails.assignee_user_id == user.id,
            TaskDetails.due_date == today,
            # ⚠️ CORRECTED 2026-09-09. This filtered `completed_at IS NULL`,
            # which reads as "not finished" and MEANS "not marked done".
            # `lifecycle.py` sets completed_at only on `to_state == "done"`, so
            # CANCELLED, ACKNOWLEDGED and DISMISSED tasks all leave it NULL —
            # three of the four terminal states. The fragment would have
            # prompted a person about a task somebody had already cancelled.
            #
            # Filtering on the state itself is what the layer service always
            # did; the fragment paraphrased it and the paraphrase was wrong.
            # Terminal set read from ACTION_TRANSITIONS / REMINDER_TRANSITIONS
            # rather than restated here, so a new terminal state cannot leave
            # this filter behind.
            TaskDetails.current_state.notin_(_TERMINAL_TASK_STATES),
        )
        .order_by(TaskDetails.priority.desc())
        .limit(10)
        .all()
    )
    if not rows:
        return []

    refs = tuple(
        ReferencedItem(
            kind="task",
            entity_id=td.id,
            label=(vi.title or "task"),
            href=None,
        )
        for td, vi in rows
    )
    n = len(refs)
    text = (
        f"{n} task{'' if n == 1 else 's'} due today. "
        f"First: {refs[0].label}."
    )

    return [
        FragmentInstance(
            # (5) IDENTITY: the subject genuinely IS (this user, this day) —
            # tomorrow is a different fragment, today is the same one no
            # matter how often the sweep runs. The date is a property of the
            # subject, not of the evaluation.
            subject_id=f"{user.id}:{today.isoformat()}",
            payload=FragmentPayload(
                title="Due today",
                synthesized_text=text,
                referenced_items=refs,
                priority=90,
            ),
            # The ids ARE what due_date + assignee select, so the URL carries
            # the two and re-derives the list.
            predicate={
                "due_date": today.isoformat(),
                "assignee_user_id": user.id,
            },
            expansion={"task_detail_ids": [r.entity_id for r in refs]},
            condition_inputs={
                "open_task_ids": sorted(r.entity_id for r in refs),
                "due_date": today.isoformat(),
            },
        )
    ]


# ── Session 2 — the two fragments composed server-side ───────────────

COLLECTIONS_OUTSTANDING = "collections_outstanding"
EXPENSE_POSTING_MAP = "expense_posting_map"

#: Types the collections agent writes against a customer subject. Enumerated
#: from `ar_collections_agent`, not guessed: escalate / critical / follow_up.
_COLLECTIONS_TYPES = (
    "collections_escalate", "collections_critical", "collections_follow_up",
)


def _collections_outstanding_condition(db: Session, *, user: User) -> Sequence[FragmentInstance]:
    """One instance per CUSTOMER with an open collections finding.

    ⚠️ THE SUBJECT IS THE CUSTOMER, and it survives the arc's test: the act that
    ends this is contacting them about the balance, and that act is per-customer.
    Two customers would need two conversations, so a subject of "the receivables
    book" is too coarse by the arc's own guard.

    ⚠️ AND ONE CUSTOMER YIELDS ONE INSTANCE EVEN WITH SEVERAL FINDINGS. A customer
    carrying both a follow_up and a critical is one conversation, not two — the
    severities are attributes of the subject, not separate subjects. This is the
    category ruling applied one table over.
    """
    from app.models.agent import AgentJob
    from app.models.agent_anomaly import AgentAnomaly
    from app.models.customer import Customer

    rows = (
        db.query(AgentAnomaly, Customer)
        .join(AgentJob, AgentJob.id == AgentAnomaly.agent_job_id)
        .join(Customer, Customer.id == AgentAnomaly.entity_id)
        .filter(
            AgentJob.tenant_id == user.company_id,
            AgentAnomaly.entity_type == "customer",
            AgentAnomaly.anomaly_type.in_(_COLLECTIONS_TYPES),
            AgentAnomaly.open_filter(),
        )
        .order_by(AgentAnomaly.created_at.desc())
        .all()
    )

    by_customer: dict[str, list] = {}
    for anom, cust in rows:
        by_customer.setdefault(cust.id, []).append((anom, cust))

    out: list[FragmentInstance] = []
    for customer_id, pairs in by_customer.items():
        anom, cust = pairs[0]
        amount = anom.amount
        href = f"/customers/{customer_id}"

        spans = [
            plain(""),
            measured(
                cust.name or "This customer",
                ReferencedItem(kind="customer", entity_id=customer_id,
                               label=cust.name or customer_id, href=href),
            ),
            plain(" has "),
            # ⚠️ MEASURED BUT UNLINKED — an operator-review experiment, 2026-09-09,
            # not a settled design. Linked, the amount pulled the eye harder than
            # the customer name, which is the badge question arriving in prose
            # rather than in a count: the number competing for attention with the
            # thing the sentence is actually about.
            #
            # It stays MEASURED — it is a fact and carries its provenance in the
            # payload — with `href=None`, so the renderer marks it semantically
            # and does not style it as a second link. The customer name remains
            # the only place to click, which is where the decision starts.
            #
            # Revisit with the aesthetics arc: measured-and-unlinked currently
            # renders visually as plain, which is the experiment, not a claim
            # that the distinction does not matter.
            measured(
                f"${float(amount):,.2f}" if amount is not None else "a balance",
                ReferencedItem(kind="customer_balance", entity_id=customer_id,
                               label="outstanding balance", href=None),
            ),
            plain(" outstanding"),
        ]
        if len(pairs) > 1:
            spans.append(plain(f", across {len(pairs)} findings"))
        spans.append(plain("."))

        out.append(FragmentInstance(
            subject_id=customer_id,
            payload=compose(spans, title="Outstanding balance", priority=60),
            # No expansion: one customer is already the thing itself.
            predicate={
                "customer_id": customer_id,
                "queue_id": "ar_collections_triage",
            },
            #: (2) enumerable and snapshottable — the gate digests THIS, not the
            #: sentence. Amount and finding-count are what "did anything move?"
            #: means for a collections conversation.
            condition_inputs={
                "amount": str(amount) if amount is not None else None,
                "finding_count": len(pairs),
                "types": sorted({a.anomaly_type for a, _ in pairs}),
            },
        ))
    return out


def _expense_posting_map_condition(db: Session, *, user: User) -> Sequence[FragmentInstance]:
    """One instance per classifier category that is BLOCKING A REAL LINE.

    ⚠️ GROUNDED ON BLOCKED WORK, NOT ON CONFIGURATION COMPLETENESS, and that is
    the whole difference between this fragment and the one first dispatched.
    "Categories with no GL account" is true of 15 of 15, for every tenant,
    indefinitely — because no type -> account surface exists. As a prompt that
    emits fifteen unresolvable items every day, which is the failure the note
    surface exists to prevent, arriving through its first prompt.

    Conditioned on a line that cannot post, it emits when work is actually stuck
    and resolves when that category gets an account. Today it emits ZERO, and
    that is the composition gate's own thesis rather than a defect: production
    holds ten vendor bill lines.

    ⚠️ INVALID CATEGORIES ARE EXCLUDED DELIBERATELY. Two production lines carry
    `nonexistent_category`, which is not in the classifier's vocabulary. A line
    categorised into something that does not exist is a data defect, not a
    missing posting map, and folding it in here would report the wrong problem
    with confidence.
    """
    from app.models.vendor_bill import VendorBill
    from app.models.vendor_bill_line import VendorBillLine
    from app.services.agents.expense_categorization_agent import EXPENSE_CATEGORIES

    # ⚠️ VendorBillLine HAS NO company_id. It is tenant-scoped through its bill,
    # the same shape agent_anomalies had before r176 — so the tenant filter must
    # be a join, not a column, and writing `VendorBillLine.company_id` fails at
    # import rather than leaking across tenants. Checked, not assumed.
    lines = (
        db.query(VendorBillLine)
        .join(VendorBill, VendorBill.id == VendorBillLine.bill_id)
        .filter(
            VendorBill.company_id == user.company_id,
            VendorBillLine.deleted_at.is_(None),
            VendorBillLine.expense_category.isnot(None),
            VendorBillLine.expense_category.in_(list(EXPENSE_CATEGORIES)),
        )
        .all()
    )

    blocked: dict[str, int] = {}
    for line in lines:
        # ⚠️ NO PARENT RESOLUTION. `tenant_gl_mappings` answers account -> type;
        # the inverse is one-to-many (42 accounts carry `expense`), so resolving
        # to a parent would post payroll to whichever row came back. Refusing to
        # post is strictly better than posting confidently to the wrong account.
        blocked[line.expense_category] = blocked.get(line.expense_category, 0) + 1

    out: list[FragmentInstance] = []
    for category, line_count in sorted(blocked.items()):
        out.append(FragmentInstance(
            subject_id=category,
            payload=compose(
                [
                    measured(
                        f"{line_count} expense line{'s' if line_count != 1 else ''}",
                        ReferencedItem(kind="vendor_bill_line", entity_id=category,
                                       label=f"{category} lines", href=None),
                    ),
                    plain(f" classified as {category} cannot post: there is no "
                          f"account recorded for that category."),
                ],
                title="Expense posting map", priority=55,
            ),
            predicate={"platform_category": category},
            condition_inputs={"category": category, "blocked_lines": line_count},
        ))
    return out


# ── Payroll 5a ───────────────────────────────────────────────────────────


def week_range_words(start: date, end: date) -> str:
    """"Nov 8–14", or "Oct 25–Nov 1" when the week crosses a month.

    ⚠️ ONE MONTH NAME WHEN THE WEEK DOES NOT CROSS ONE. "Nov 8–Nov 14" says
    November twice to tell the reader something they read in the first word.
    James asked for "Nov 8–14" by name. A week that does cross needs both and
    gets both; the year is compared too, so the Dec–Jan week is not collapsed
    on the month number alone.
    """
    if (start.year, start.month) == (end.year, end.month):
        return f"{start:%b} {start.day}–{end.day}"
    return f"{start:%b} {start.day}–{end:%b} {end.day}"


def cutoff_words(cutoff_at: datetime, today: date) -> str:
    """The deadline sentence, in whichever of three tenses is true today.

    ⚠️ **THREE TENSES, BECAUSE ALL THREE OCCUR AND ONLY ONE WAS WRITTEN.** The
    week being worked ended on the last Saturday and the cutoff is the
    Wednesday after it — so over the seven days this line can render, the
    deadline is AHEAD on four, TODAY on one, and BEHIND on two (Thursday and
    Friday). The single "by {weekday} {clock}" form read, on a Friday, as a
    deadline four days out when it had passed two days earlier.

    "Today" is named rather than the weekday on the cutoff day — James asked
    for it by name, and "by 5:00pm today" is what a person checks a clock
    against, where "by Wednesday 5:00pm" on a Wednesday makes them work out
    what day it is before they know whether they have hours or minutes.

    The past form REPORTS rather than demands. "The cutoff has passed" is a
    fact; the prompt's target is where acting happens, and `compose` refuses
    prose that does a badge's work through language.

    ⚠️ **PURE, AND AT MODULE LEVEL, SO ALL SEVEN DAYS ARE TESTABLE WITHOUT
    MOVING THE CLOCK.** Inlined in the condition, the only way to reach the
    past-tense branch was to monkeypatch `date.today` out from under a module
    that reads it elsewhere — so the branch that was WRONG was the branch
    hardest to test, which is how it shipped.

    ⚠️ NO `%-I`. A glibc extension; the hour is formatted from the integer.
    A strftime that raises inside a condition is SWALLOWED by emission
    ("fragment condition failed, skipping") — a silent empty note, which is
    the failure this fragment exists to fix.
    """
    hour = cutoff_at.hour % 12 or 12
    clock = f"{hour}:{cutoff_at:%M}{'am' if cutoff_at.hour < 12 else 'pm'}"
    day = cutoff_at.date()
    if day == today:
        return f"Payentry needs it by {clock} today."
    if day < today:
        return f"Payentry's {day:%A} {clock} cutoff has passed."
    return f"Payentry needs it by {day:%A} {clock}."


def _payroll_week_open_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """The week being worked, when it has no hours yet.

    ⚠️ **THIS IS THE NOTE HALF OF THE 2026-11-17 BLOCKER, AND IT WAS MISSED.**
    James asked for the current-week line in BOTH places — the note and the
    Payroll page. PR B shipped the Payroll page and reported only that, so a
    payroll user still landed on "Nothing needs saying today" with no way in.
    The note is the first screen after sign-in and the one she lands on.

    ⚠️ **A PROMPT, NOT A NON-PROMPT, AND THE DISTINCTION DECIDES WHETHER SHE
    SEES IT.** Non-prompts render only on CHANGE against the previous note's
    digest for the same subject — correct for an observation, fatal here: the
    line would appear the first morning and vanish on every reload and every
    day after, while the hours were still missing. This carries a bounded
    decision (upload the week) and a declared ending (the week gains hours),
    which is exactly what makes it a prompt, and prompts render whenever their
    condition holds.

    ⚠️ **AND IT STOPS THE MOMENT THE WEEK HAS HOURS**, so it is not a standing
    line wearing a prompt's clothes. Once uploaded, `weekly_dues` takes over
    with the figures.

    The switch is checked first, as `_weekly_dues_condition` does: a tenant
    holding no payroll data must not be invited to load some from its note.
    """
    from app.models.company import Company
    from app.models.payroll_report import PayrollWeek
    from app.services.payroll.arrival import describe_hours_arrival
    from app.services.payroll.data_gate import is_payroll_data_enabled
    from app.services.payroll.rules import DEFAULT_RULES
    from app.services.payroll.week_calendar import current_payroll_week

    company = db.query(Company).filter(Company.id == user.company_id).first()
    if company is None or not is_payroll_data_enabled(company):
        return []

    # ⚠️ ONE READ OF THE CLOCK, USED FOR BOTH THE WEEK AND THE DEADLINE'S
    # TENSE. Calling `date.today()` twice would let a run that straddles
    # midnight pick its week from one day and phrase its cutoff against another.
    today = date.today()
    week = current_payroll_week(
        today,
        cutoff_weekday=DEFAULT_RULES.payentry_cutoff_weekday,
        cutoff_time=DEFAULT_RULES.payentry_cutoff_time,
        expected_weekday=DEFAULT_RULES.hours_expected_weekday,
        expected_time=DEFAULT_RULES.hours_expected_time,
    )
    row = (
        db.query(PayrollWeek)
        .filter(PayrollWeek.tenant_id == user.company_id,
                PayrollWeek.week_end_date == week.week_end_date)
        .first()
    )
    # ⚠️ **THE WEEK ROW EXISTING IS THE HOURS HAVING ARRIVED.** The row is
    # created BY the upload, so there is no state in which it exists and the
    # hours do not.
    #
    # ⚠️ This read `row.status not in ("awaiting_hours", "created")` until
    # 2026-12-10, and NEITHER VALUE IS WRITABLE: `ck_payroll_week_status`
    # admits only `imported`, `calculated`, `approved`; nothing in `app/`,
    # `scripts/` or `alembic/` writes either; the database holds none. So the
    # condition was always True for a real row and the comment above it — "a
    # row with no lines is still no hours" — described a row that cannot
    # exist. Removed rather than corrected, per CLAUDE.md §11: a branch that
    # cannot be reached is not a guard, and leaving it invited the next reader
    # to protect a case the schema already forbids.
    if row is not None:
        return []

    # ⚠️ **AND THE HOURS THEMSELVES ARE ASKED ABOUT, NOT ONLY THE WEEK ROW —
    # FOUND BY THE WALK, NOT BY A TEST.** With an hours import present but no
    # `payroll_weeks` row, the note rendered BOTH "Week 49 hours haven't
    # arrived from Payentry yet" AND "Week 49 hours arrived by email, Mon
    # 6:02am", one above the other. Each line was correct about what it
    # consulted; together they contradicted each other on the surface a person
    # reads first.
    #
    # This line's claim is about THE HOURS, so it asks about the hours. The
    # status check above stays: a row that exists with nothing in it is still
    # a week with no hours, and that is a different question from whether a
    # file arrived.
    if describe_hours_arrival(db, tenant_id=user.company_id,
                              week_end_date=week.week_end_date) is not None:
        return []

    # ⚠️ BOTH PHRASINGS ARE MODULE-LEVEL PURE FUNCTIONS — see their
    # docstrings. They were inlined here, which made the past-tense cutoff
    # branch reachable only by moving the clock.
    cutoff_day = week.cutoff_at.date()
    deadline = cutoff_words(week.cutoff_at, today)
    # ⚠️ A PLAIN LIST, THEN ONE `compose`. Every other fragment here does the
    # same; the first version composed twice, and the inner call returned a
    # payload where a span list was expected. It raised, emission swallowed it,
    # and the note rendered empty — passing its 200 and saying nothing.
    # ⚠️ **EVERY SPAN IS `plain`, AND THAT IS A SUBSTANTIVE CLAIM, NOT A
    # WORKAROUND.** The first version marked the week number and the cutoff as
    # `measured` with no reference, and `compose` refused it: "the link IS the
    # provenance mark; a measured span without one is a claim wearing a
    # provenance mark it has not earned." The guard is right twice over.
    #
    # Neither value is MEASURED in the sense that mark carries:
    #   • the week number is DERIVED from today's date — there is no record to
    #     link to, because the week has no row yet, which is the entire reason
    #     this fragment exists;
    #   • the cutoff is an `assumed` rule nobody has confirmed. Dressing an
    #     assumption as a measurement is exactly the confusion `rule_provenance`
    #     was built to remove.
    #
    # When the hours land, `weekly_dues` takes over and ITS total is genuinely
    # measured — it links to the report that produced it.
    # ⚠️ **TWO RULES, TWO SENTENCES, AND THE DIFFERENCE IS WHAT TO DO.**
    # James, 2026-12-07, correcting a report that read them as one rule stated
    # twice: `hours_expected_by` is when Payentry's email should have ARRIVED;
    # `payentry_cutoff` is when payroll must be ENTERED. Before the first, the
    # week is simply open. After it, the email is LATE and that is a different
    # thing to say — "chase Payentry" rather than "payroll is due".
    #
    # ⚠️ Both are `assumed`. Both spans stay `plain` for the reason set out
    # above: a measured span without a reference is a claim wearing a
    # provenance mark it has not earned, and an unconfirmed rule has not
    # earned one.
    expected_at = week.hours_expected_at
    overdue = expected_at is not None and datetime.now() >= expected_at
    if overdue:
        # The combined line: what is missing, and the deadline that still
        # applies. One sentence, because they are read in one glance.
        # ⚠️ **THE DATE RANGE IS KEPT, AND JAMES'S EXAMPLE SENTENCE DOES NOT
        # HAVE IT.** His wording was "Week 47's hours haven't arrived from
        # Payentry · Upload them." Dropping the range would reverse a
        # deliberate earlier decision — the range is what makes "Week 46"
        # unambiguous to somebody reading on a Wednesday, and a test added
        # with that ruling asserts it. Kept, and the deviation is stated
        # rather than taken silently.
        spans = [
            plain(
                f"Week {week.week_number} "
                f"({week_range_words(week.week_start_date, week.week_end_date)}) "
                f"hours haven't arrived from Payentry yet. {deadline}"
            ),
        ]
    else:
        spans = [
            plain(
                f"Week {week.week_number} "
                f"({week_range_words(week.week_start_date, week.week_end_date)}) "
                f"has no hours yet. {deadline}"
            ),
        ]
    return [
        FragmentInstance(
            # (5) IDENTITY: the WEEK, by its end date — which exists before any
            # row does, and is the only stable name this subject has.
            subject_id=week.week_end_date.isoformat(),
            payload=compose(
                spans,
                title="This week",
                priority=90,
                # ⚠️ THE LINK NAMES THE REQUEST, NOT THE SURFACE. The client's
                # fallback reads "Open Weekly payroll", which is where the
                # hours go rather than what this line is asking for. The
                # sentence says the week has no hours; the link says
                # "Upload hours".
                # ⚠️ **ONE LABEL FOR BOTH STATES, AND JAMES'S EXAMPLE SAYS
                # "Upload them".** His sentence reads "…haven't arrived from
                # Payentry · Upload them", where "them" has the hours right
                # beside it. A link label is also read DETACHED — in a list,
                # in a capability, in a screen reader's link rollup — and
                # "Upload them" means nothing there. That is the exact
                # reasoning that produced this label on 2026-11-18: the link
                # names the REQUEST, because "Open Weekly payroll" named the
                # surface instead. Deviation stated rather than taken quietly.
                action_label="Upload hours",
                # ⚠️ NO DEFERRAL PAST THE CUTOFF, AND NONE AT ALL ONCE IT IS
                # TODAY OR GONE. "See again — Tomorrow · Next week · Next
                # month" against a Wednesday 5pm deadline offers two options
                # that put the reader past it and one that is only honest while
                # the cutoff is still ahead. The client suppresses every option
                # landing after this date; on the cutoff day and after, that is
                # all of them.
                defer_not_after=cutoff_day,
            ),
            # (3) PREDICATE — carried into the Focus. `week_end`, not
            # `week_id`: the row does not exist yet, and addressing it by id
            # is precisely what made the upload unreachable.
            predicate={"week_end": week.week_end_date.isoformat()},
            # (2) The enumerable inputs this decision was made from. The
            # field is `condition_inputs`, not `snapshot` — the first version
            # guessed the name from a sibling comment and `FragmentInstance`
            # raised `unexpected keyword argument 'snapshot'`, which emission
            # then SWALLOWED into "condition failed, skipping" and an empty
            # note. A dataclass is the authority on its own field names.
            condition_inputs={"week_number": week.week_number,
                              "row_exists": row is not None},
        )
    ]


def _payroll_union_form_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """The month's union form, once its last check has been issued.

    ⚠️ **A PROMPT, AND IT ENDS BY BEING SENT.** It carries a bounded decision
    — approve this month's remittance and mark it sent — and a declared
    ending, which is the form reaching `filed`. A non-prompt would render once
    on the day the month closed and then go quiet while the form sat unsent,
    which is the failure the week line was fixed for in PR #38.

    ⚠️ **NOTHING IS SAID WHILE THE MONTH IS STILL FILLING.** A form built
    before the month's final check is short by a week, and a line inviting
    someone to approve it would be inviting a wrong filing. The condition
    returns `[]` until the last check date has passed — the same calendar fact
    the Focus shows as its stage.
    """
    from app.models.company import Company
    from app.services.payroll.data_gate import is_payroll_data_enabled
    from app.services.payroll import r115, r115_schedule

    company = db.query(Company).filter(Company.id == user.company_id).first()
    if company is None or not is_payroll_data_enabled(company):
        return []

    today = date.today()
    year, month = r115_schedule.current_form_period(today)
    form = r115.live_form(db, tenant_id=user.company_id, year=year, month=month)
    stage = r115_schedule.stage_of(form, year=year, month=month, today=today)

    # ⚠️ `sent` IS THE END TRANSITION, so the line withdraws itself. `filling`
    # cannot occur here — `current_form_period` only ever returns a month whose
    # last check has passed — but it is handled rather than assumed, because an
    # assumption about another module's return is the kind of thing that stops
    # being true quietly.
    if stage in ("sent", "filling"):
        return []

    period = date(year, month, 1)
    due = r115_schedule.due_date_for(company, year, month)
    # ⚠️ The DUE DATE IS A SETTING AND MAY BE ABSENT, and the sentence says so
    # rather than omitting the clause — "due Nov 15" and no mention of a date
    # read the same to someone skimming, and only one of them is true.
    if due is None:
        tail = "No due date set."
    elif due < today:
        tail = f"It was due {due:%b} {due.day}."
    else:
        tail = f"Due {due:%b} {due.day}."

    if stage == "approved":
        opening = f"{period:%B}'s union form is approved and not yet sent."
    elif form is None:
        opening = f"{period:%B}'s union form has not been started."
    else:
        opening = f"{period:%B}'s union form is ready to approve."

    spans = [plain(f"{opening} {tail}")]
    return [
        FragmentInstance(
            # (5) IDENTITY: the PERIOD, not the form row — the form may not
            # exist yet, and a correction supersedes it with a new row while
            # remaining the same month's obligation.
            subject_id=f"{year}-{month:02d}",
            payload=compose(
                spans,
                title="Union form",
                priority=85,
                # The act, not the surface. "Approve October's form" names
                # what the line is asking for; once approved it asks for the
                # other act, so the label follows the stage.
                action_label=("Mark it sent" if stage == "approved"
                              else "Open the union form"),
                defer_not_after=due,
            ),
            predicate={"period": f"{year}-{month:02d}"},
            condition_inputs={
                "period": f"{year}-{month:02d}",
                "stage": stage,
                "due_date": due.isoformat() if due else None,
                "form_id": form.id if form is not None else None,
            },
        )
    ]


def _weekly_dues_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """The most recent calculated week's union dues, for the payroll user.

    ⚠️ **THE DATA SWITCH IS CHECKED FIRST AND RETURNS NOTHING WHEN OFF.** The
    switch is tenant-wide and off by default, and a tenant that holds no payroll
    data must not have a payroll line appear on its home page — least of all one
    reporting a total. Returning `[]` is the honest answer: there is nothing to
    say, rather than something being withheld.

    ⚠️ Reports a CALCULATED week, not an imported one. An imported week has
    hours and no numbers; a dues total read off it would be zero, and a zero
    total on the note is a claim that this week's dues are nothing.
    """
    from app.models.company import Company
    from app.models.payroll_report import PayrollWeek
    from app.services.payroll.data_gate import is_payroll_data_enabled
    from app.services.payroll.service import build_report

    company = db.query(Company).filter(Company.id == user.company_id).first()
    if company is None or not is_payroll_data_enabled(company):
        return []

    week = (
        db.query(PayrollWeek)
        .filter(
            PayrollWeek.tenant_id == user.company_id,
            PayrollWeek.status.in_(("calculated", "approved")),
        )
        .order_by(PayrollWeek.week_end_date.desc())
        .first()
    )
    if week is None:
        return []

    try:
        report = build_report(db, week, "weekly_dues_detail")
    except Exception:
        logger.exception("weekly dues report failed for week %s", week.id)
        return []

    rows = list(report.rows or ())
    if not rows:
        return []

    # ⚠️ THE REPORT'S OWN TOTAL, NOT A SECOND SUM OVER ITS ROWS.
    # `weekly_dues_detail` computes `totals["dues"]` from the underlying
    # Decimals and documents that every row is in it — "no filter, no slice,
    # no skip-if-zero". Re-adding the formatted per-row strings here would be a
    # second implementation of the same number, free to disagree with the one
    # the Focus and the deduction register show.
    total = Decimal(report.totals.get("dues") or "0.00")
    paying = sum(1 for r in rows if Decimal(r.get("dues") or "0.00") > 0)

    approved = week.status == "approved"

    # ⚠️ **SPANS, NOT A BARE STRING — THE NOTE RENDERS SPANS AND NOTHING ELSE.**
    #
    # A first version set `synthesized_text` and left `spans` empty. The API
    # returned the sentence, every test passed, and the line rendered as an
    # EMPTY PARAGRAPH: `NotePage` draws `<Spans spans={f.spans} />`, so a
    # payload with no spans is a line with no text. Present in the DOM, zero
    # height, invisible on the one screen it exists for. Found by the
    # walkthrough, not by any assertion.
    #
    # `compose` derives `synthesized_text` from the spans, so the two cannot
    # drift — the thing read by a client that ignores spans is exactly what the
    # spans say.
    #
    # The total is MEASURED: it is a figure the system computed and can point
    # at. The rest is connective tissue and is plain.
    spans = [
        plain(f"Week {week.week_number} dues come to "),
        measured(
            f"${total:,.2f}",
            ReferencedItem(
                kind="payroll_week",
                entity_id=week.id,
                label=f"week {week.week_number} dues",
            ),
        ),
        plain(
            f" — {paying} member{'' if paying == 1 else 's'} paying, worked out "
            f"from what Payentry will pay. "
            + ("Approved." if approved else "Not approved yet.")
        ),
    ]

    return [
        FragmentInstance(
            # (5) IDENTITY: one line per WEEK, not per run and not per user.
            # Two people opening the note see the same subject, and tomorrow's
            # view of the same week is the same fragment rather than a new one.
            subject_id=week.id,
            payload=compose(
                spans,
                title="Union dues",
                priority=80,
                # The week HAS hours here and its numbers are worked out, so
                # the request is to check them rather than to load them. No
                # deadline: nothing about reading a calculated week expires.
                action_label=f"Review week {week.week_number}",
            ),
            predicate={"week_status_in": ["calculated", "approved"]},
            expansion={"week_id": week.id},
            condition_inputs={
                "week_id": week.id,
                "week_number": week.week_number,
                "members_paying": paying,
                # ⚠️ str, not float. This value is COMPARED against the stored
                # digest to decide whether the note repeats itself, and binary
                # float would make $193.93 compare unequal to itself.
                "total_dues": f"{total:.2f}",
                "status": week.status,
            },
        )
    ]


# ── Seed ─────────────────────────────────────────────────────────────


def _payroll_vacation_pay_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """A recorded vacation whose week has come up, and whose pay is unapproved.

    ⚠️ **ONE LINE PER VACATION, NOT ONE PER PERSON.** Two vacations in the same
    fortnight are two decisions with two different weeks and two different
    amounts; collapsing them into "2 vacations to pay" would make the reader
    open a surface to find out what they are being asked.

    ⚠️ **IT APPEARS WHEN THE WEEK COMES UP, NOT WHEN THE VACATION IS
    RECORDED.** A pick made in January is not a January decision. The window
    opens `LEAD_DAYS` before the vacation starts, which is the point at which
    the pay has to be on that week's Payentry list.
    """
    from app.models.company import Company
    from app.models.payroll_report import PayrollReportEmployee, PayrollVacation
    from app.services.payroll.data_gate import is_payroll_data_enabled

    company = db.query(Company).filter(Company.id == user.company_id).first()
    if company is None or not is_payroll_data_enabled(company):
        return []

    today = date.today()
    #: How far ahead a vacation's pay becomes this week's business. One pay
    #: cycle: the hours have to reach Payentry before the week is run.
    LEAD_DAYS = 7
    horizon = today + timedelta(days=LEAD_DAYS)

    rows = (
        db.query(PayrollVacation, PayrollReportEmployee)
        .join(PayrollReportEmployee,
              PayrollReportEmployee.id == PayrollVacation.employee_id)
        .filter(PayrollVacation.tenant_id == user.company_id,
                # ⚠️ `scheduled` ONLY — `paid` is the END TRANSITION and
                # `cancelled` is not a decision. The line withdraws itself by
                # the status moving, which is what an end transition means.
                PayrollVacation.status == "scheduled",
                PayrollVacation.start_date <= horizon)
        .order_by(PayrollVacation.start_date)
        .all()
    )

    out: list[FragmentInstance] = []
    for vacation, employee in rows:
        who = (employee.display_name or employee.payentry_file_number or "").strip()
        # "Hunt, Michael" -> "Hunt". The note is read quickly and the surname
        # is how Susan refers to people.
        surname = who.split(",")[0].strip() or who
        start, end = vacation.start_date, vacation.end_date
        when = (f"{start:%b} {start.day}–{end.day}" if start.month == end.month
                else f"{start:%b} {start.day} – {end:%b} {end.day}")
        spans = [plain(
            f"{surname}'s vacation {when}: {int(float(vacation.hours))} hours "
            "to pay."
        )]
        out.append(FragmentInstance(
            # (5) IDENTITY: the vacation row. Unlike a week or a month, a
            # recorded vacation IS a row and keeps its id through every
            # change to its pay.
            subject_id=vacation.id,
            payload=compose(
                spans,
                title="Vacation pay",
                priority=80,
                # The act, not the surface.
                action_label="Work out the pay",
                defer_not_after=start,
            ),
            predicate={"vacation_id": vacation.id},
            condition_inputs={
                "vacation_id": vacation.id,
                "start_date": start.isoformat(),
                "status": vacation.status,
            },
        ))
    return out


def _payroll_hours_arrived_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """The week's hours are in, and this says HOW they got here.

    ⚠️ **A NON-PROMPT, WHICH IS WHAT MAKES IT SAY ITSELF ONCE.** There is no
    decision in it and no end transition — it is an observation, so it renders
    on CHANGE against the previous note's digest for this subject and then
    stops. A prompt would repeat every morning for a week that was already
    filed, which is the opposite of what an arrival line is for.

    ⚠️ **AND THE SOURCE IS READ FROM THE LINK, NOT FROM AN ABSENCE.** See
    `arrival.describe_hours_arrival`: `uploaded_by_user_id IS NULL` also means
    a seed or a backfill, and reporting those as "arrived by email" would be a
    confident wrong sentence on a morning when nothing arrived.
    """
    from app.models.company import Company
    from app.services.payroll.arrival import arrival_words, describe_hours_arrival
    from app.services.payroll.data_gate import is_payroll_data_enabled
    from app.services.payroll.rules import DEFAULT_RULES
    from app.services.payroll.week_calendar import current_payroll_week

    company = db.query(Company).filter(Company.id == user.company_id).first()
    if company is None or not is_payroll_data_enabled(company):
        return []

    today = date.today()
    week = current_payroll_week(
        today,
        cutoff_weekday=DEFAULT_RULES.payentry_cutoff_weekday,
        cutoff_time=DEFAULT_RULES.payentry_cutoff_time,
    )
    arrival = describe_hours_arrival(db, tenant_id=user.company_id,
                                     week_end_date=week.week_end_date)
    if arrival is None:
        return []

    spans = [plain(
        f"Week {week.week_number} hours arrived {arrival_words(arrival)}."
    )]
    return [
        FragmentInstance(
            subject_id=week.week_end_date.isoformat(),
            payload=compose(
                spans,
                title="This week",
                priority=70,
                # ⚠️ The TARGET lives on the declaration, not here — `compose`
                # builds the payload a surface renders, and where it opens is
                # a property of the fragment type rather than of one instance.
                action_label="Review the week",
            ),
            # (3) PREDICATE — carried into the Focus. `week_end`, not a row
            # id, for the same reason the open-week line uses it.
            predicate={"week_end": week.week_end_date.isoformat()},
            condition_inputs={
                "week_end": week.week_end_date.isoformat(),
                "source": arrival.source,
                # ⚠️ THE TIME IS PART OF THE IDENTITY. A re-sent file arriving
                # Tuesday is a DIFFERENT arrival from Monday's, and a digest
                # that ignored it would render the first one and swallow the
                # correction.
                "at": arrival.at.isoformat(),
            },
        )
    ]


def _payroll_questions_waiting_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """"Waiting on Tom: 2 questions about week 49." — Susan's side.

    ⚠️ **A PROMPT, UNLIKE THE ARRIVAL LINE.** It carries a bounded decision —
    chase him, or take the questions back — and it ends when the last one is
    answered or returned. So it renders whenever it holds, every morning,
    which is what waiting ON somebody warrants and what an observation does
    not.

    ⚠️ **GROUPED BY PERSON, NOT ONE LINE PER QUESTION.** "Waiting on Tom" twice
    is not the sentence. The count and the week come from the group.
    """
    from app.models.company import Company
    from app.services.payroll import hours_questions
    from app.services.payroll.data_gate import is_payroll_data_enabled

    company = db.query(Company).filter(Company.id == user.company_id).first()
    if company is None or not is_payroll_data_enabled(company):
        return []

    waiting = hours_questions.waiting_on(db, tenant_id=user.company_id)
    out: list[FragmentInstance] = []
    for who in waiting:
        n = who["count"]
        weeks = who["weeks"]
        # ⚠️ The WEEK is named, because "2 questions" without one sends Susan
        # looking through every open week for them.
        where = (
            f"week ending {weeks[0]}" if len(weeks) == 1
            else f"{len(weeks)} weeks"
        )
        spans = [plain(
            f"Waiting on {who['name']}: "
            f"{n} question{'s' if n != 1 else ''} about {where}."
        )]
        out.append(FragmentInstance(
            # ⚠️ KEYED ON THE PERSON. Two people being waited on are two
            # lines; the same person tomorrow is the same line, so the note
            # can tell "still waiting" from "a new person was asked".
            subject_id=who["user_id"],
            payload=compose(
                spans,
                title="Hours questions",
                priority=60,
                action_label="Open the week",
            ),
            predicate={"asked_of_user_id": who["user_id"]},
            condition_inputs={
                "count": n,
                "weeks": weeks,
            },
        ))
    return out


def _payroll_question_for_you_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """Tuesday 12:00: somebody is waiting on YOU — the answerer's nudge.

    ⚠️ **IT DOES NOT APPEAR THE MOMENT THE QUESTION IS ASKED.** Susan asks on
    Monday; this says nothing until Tuesday noon. A line that appeared
    immediately would be a notification, and the page is already where the
    question is — the point of this one is that time has passed.

    ⚠️ **AND IT STOPS AT WEDNESDAY 09:00.** Once a question has returned to
    Susan it is no longer his to do anything about, and a nudge about it would
    send him to a page where it is gone. The window is [reminder, return).
    """
    from app.models.company import Company
    from app.services.payroll import hours_questions
    from app.services.payroll.data_gate import is_payroll_data_enabled
    from app.services.payroll.question_sweep import tenant_now

    company = db.query(Company).filter(Company.id == user.company_id).first()
    if company is None or not is_payroll_data_enabled(company):
        return []

    due = hours_questions.needs_reminder(
        db, tenant_id=user.company_id, user_id=user.id,
        now_local=tenant_now(db, user.company_id))
    if not due:
        return []

    n = len(due)
    people = sorted({
        hours_questions._person_name(db, user.company_id, q.emp_id)
        for q in due if q.emp_id
    })
    # Name them when there are few enough to name; count them otherwise.
    who = ", ".join(people) if 0 < len(people) <= 2 else None
    spans = [plain(
        f"Susan is waiting on {'your answer' if n == 1 else f'{n} answers'}"
        + (f" about {who}." if who else ".")
        + " She has to finish the week by Wednesday."
    )]
    return [
        FragmentInstance(
            subject_id=sorted({q.week_end_date.isoformat() for q in due})[0],
            payload=compose(
                spans,
                title="Hours questions",
                priority=80,
                action_label="Answer them",
            ),
            # ⚠️ **(3) SCOPE — AND PR C SHIPPED THIS AS `{}`, WHICH MEANT THE
            # FRAGMENT NEVER EMITTED AT ALL.**
            #
            # `_validate_instance` refuses an empty predicate ("an unscoped
            # href in a dict"), so every instance this condition produced was
            # rejected and the reminder reached nobody — not Tom, not anybody.
            # It failed in the one way the contract's own ERROR line names as
            # "broken, not quiet", and PR C's tests called `needs_reminder`
            # directly rather than `emit_for_user`, so nothing read it.
            #
            # The scope is WHOSE questions the page will show, which is the
            # same predicate the asker's waiting line carries — the surface is
            # scoped by identity, and that is a real scope rather than a
            # filter the page would have to apply.
            predicate={"asked_of_user_id": user.id},
            condition_inputs={"open": n},
        )
    ]


def _payroll_question_returned_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """"Tom hasn't answered about Staring; decide yourself."

    ⚠️ **IT READS THE `returned` STATUS, NOT THE CLOCK.** A line computed from
    "is it past Wednesday 09:00" would appear while the question was still
    open and the answerer could still answer it — two surfaces disagreeing
    about whose question it is. The sweep writes the status and revokes the
    grant; this says what happened.

    ⚠️ **A PROMPT: there is a decision in it** — Susan has to settle the
    finding herself — and it ends when she does.
    """
    from app.models.company import Company
    from app.models.payroll_hours_question import PayrollHoursQuestion
    from app.services.payroll import hours_questions
    from app.services.payroll.data_gate import is_payroll_data_enabled

    company = db.query(Company).filter(Company.id == user.company_id).first()
    if company is None or not is_payroll_data_enabled(company):
        return []

    rows = db.execute(
        select(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == user.company_id)
        .where(PayrollHoursQuestion.status == "returned")
        .order_by(PayrollHoursQuestion.week_end_date)
    ).scalars().all()
    if not rows:
        return []

    out: list[FragmentInstance] = []
    for row in rows:
        who = hours_questions._display_name(db, row.asked_of_user_id) or "Nobody"
        person = hours_questions._person_name(db, user.company_id, row.emp_id)
        about = f" about {person}" if person else ""
        spans = [plain(
            f"{who} hasn't answered{about}; decide yourself."
        )]
        out.append(FragmentInstance(
            # ⚠️ Keyed on the QUESTION, not the week: two returned questions
            # about the same week are two decisions Susan has to make.
            subject_id=row.id,
            payload=compose(
                spans,
                title="Hours questions",
                priority=85,
                action_label="Decide it",
            ),
            predicate={"finding_key": row.finding_key,
                       "week_end": row.week_end_date.isoformat()},
            condition_inputs={"question_id": row.id},
        ))
    return out


def _payroll_register_matched_condition(
    db: Session, *, user: User
) -> Sequence[FragmentInstance]:
    """After Thursday's cheques: did every deduction match what we computed?

    ⚠️ **THE ANSWER IS THE WHOLE LINE, not a prompt to go and look.** "Every
    deduction matches" is the sentence worth reading on a Friday morning; the
    mismatches are worth reading because they name who. Either way the work is
    already done, so this is an observation.
    """
    from app.models.company import Company
    from app.models.payroll_report import PayrollCheck, PayrollRegisterImport
    from app.services.payroll.data_gate import is_payroll_data_enabled
    from app.services.payroll.register_dues import dues_for_check
    from app.services.payroll.rules import DEFAULT_RULES
    from app.services.payroll.week_calendar import current_payroll_week

    company = db.query(Company).filter(Company.id == user.company_id).first()
    if company is None or not is_payroll_data_enabled(company):
        return []

    today = date.today()
    week = current_payroll_week(
        today,
        cutoff_weekday=DEFAULT_RULES.payentry_cutoff_weekday,
        cutoff_time=DEFAULT_RULES.payentry_cutoff_time,
    )
    # The cheques for the week being worked land on its check date. Nothing to
    # say before they have.
    if today < week.check_date:
        return []

    checks = (db.query(PayrollCheck)
              .filter(PayrollCheck.tenant_id == user.company_id,
                      PayrollCheck.check_date == week.check_date)
              .all())
    if not checks:
        return []

    latest = (db.query(PayrollRegisterImport)
              .filter(PayrollRegisterImport.tenant_id == user.company_id)
              .order_by(PayrollRegisterImport.created_at.desc())
              .first())
    if latest is None:
        return []

    # ⚠️ ONLY THE CHECKS THAT CARRY DUES. A salaried check with no `Union`
    # line is not a mismatch; counting it would report a disagreement where
    # there is no claim.
    rows = [dues_for_check(c, DEFAULT_RULES) for c in checks]
    dues_rows = [r for r in rows if r.actual or r.computed.dues]
    if not dues_rows:
        return []
    mismatched = [r for r in dues_rows if not r.matches]

    when = latest.created_at
    hour = when.hour % 12 or 12
    clock = f"{hour}:{when:%M}{'am' if when.hour < 12 else 'pm'}"
    arrived = f"{week.check_date:%b %-d} register arrived {when:%a} {clock}"

    if not mismatched:
        spans = [plain(f"{arrived}; every deduction matches.")]
    else:
        who = ", ".join(
            f"#{r.emp_id} ({r.computed.dues} computed, {r.actual} charged)"
            for r in mismatched[:4])
        more = (f" and {len(mismatched) - 4} more"
                if len(mismatched) > 4 else "")
        spans = [plain(
            f"{arrived}; {len(mismatched)} of {len(dues_rows)} deductions "
            f"disagree — {who}{more}."
        )]
    return [
        FragmentInstance(
            subject_id=week.check_date.isoformat(),
            payload=compose(
                spans,
                title="The register",
                priority=75 if mismatched else 60,
                action_label="Check the deductions",
            ),
            predicate={"week_end": week.week_end_date.isoformat()},
            condition_inputs={
                "check_date": week.check_date.isoformat(),
                "import_id": latest.id,
                "mismatched": len(mismatched),
                "dues_rows": len(dues_rows),
            },
        )
    ]


def seed() -> None:
    """Register the platform fragment types. Called by `registry._ensure_seeded`."""

    register_fragment(
        FragmentDeclaration(
            fragment_id=ANOMALY_WATCHLIST,
            label="Today's watch list",
            kind="non_prompt",
            # ⚠️ AUTHORED HERE, NOT LIFTED. The layer service declared no
            # permission. agent_anomalies are accounting-agent output, so
            # `financials.view` is the honest gate — but it is a decision made
            # in this commit and should be reviewed, not inherited.
            audience=Audience(required_permission="financials.view"),
            # (6) AREA — follows the gate above. `financials.view` is an
            # accounting permission, so this is accounting's content.
            area="accounting",
            condition=_anomaly_watchlist_condition,
            target_surface="peek",
            target_key="anomalies",
            subject_kind="company",
            metadata={
                "replaces": "pulse.anomaly_layer_service:stream:anomaly_intelligence",
            },
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=COMPLIANCE_FLAGS,
            label="Compliance flags",
            kind="non_prompt",
            audience=Audience(required_permission="safety.view"),
            area="safety",
            condition=_compliance_flags_condition,
            target_surface="peek",
            target_key="safety_alerts",
            subject_kind="user",
            metadata={
                "replaces": "pulse.anomaly_layer_service:stream:compliance_flags",
            },
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=TASKS_DUE_TODAY,
            label="Tasks due today",
            kind="prompt",
            audience=Audience.any_authenticated(),
            # ⚠️ (6) AREA — CROSS_AREA, AND THAT COSTS SOMETHING ON PURPOSE.
            # Every area creates tasks, so an instance here is whatever this
            # user happens to own: a payroll task, an order, a safety follow-up.
            # The declaration cannot tell them apart, so an area-limited role is
            # shown NONE of them rather than somebody else's.
            #
            # The alternative — treating "any_authenticated" as "safe for
            # everyone" — leaks other areas' subject lines into Susan's note
            # through the one fragment that admits it does not know which area
            # it is in. If per-instance areas are wanted later, the fix is for
            # the CONDITION to tag each instance and for emission to filter
            # instances rather than types; this field is the type-level half.
            area=CROSS_AREA,
            condition=_tasks_due_today_condition,
            target_surface="focus",
            target_key="task_triage",
            subject_kind="user_day",
            # (4) END TRANSITION — a prompt must declare how it leaves.
            # ⚠️ FOUR ENDINGS, FOUR SENTENCES. The terminal states are
            # ('acknowledged', 'cancelled', 'dismissed', 'done') — measured from
            # the lifecycle tables, not assumed — and only ONE of them is
            # completion. The key is the terminal state itself, which the
            # transition records structurally in `to`.
            end_transition=EndTransition(
                entity_kind="task",
                resolved_when="task_reaches_terminal_state",
                outcomes=(
                    Outcome("done",
                            "{actor} completed {count} task{plural} due today"),
                    Outcome("cancelled",
                            "{actor} cancelled {count} task{plural} due today"),
                    Outcome("acknowledged",
                            "{actor} acknowledged {count} task{plural} due today"),
                    Outcome("dismissed",
                            "{actor} dismissed {count} task{plural} due today"),
                ),
            ),
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=PAYROLL_WEEK_OPEN,
            label="This week",
            # (1) AUDIENCE — the same permission the Focus and the page use.
            audience=Audience(required_permission="payroll.view"),
            # (6) AREA — payroll, so an area-limited payroll user sees it and
            # nobody else's note acquires a payroll line.
            area="payroll",
            kind="prompt",
            condition=_payroll_week_open_condition,
            # (3) TARGET — the weekly Focus, scoped to a week that may have no
            # row. Kebab-case, like every registered Focus id.
            target_surface="focus",
            target_key="weekly-payroll",
            # ⚠️ **`payroll_week_end`, NOT `payroll_week`, AND THE DIFFERENCE
            # IS A WORKING LINK VERSUS A BROKEN ONE.** The frontend's
            # `focusTarget` maps subject kinds to query parameters, and
            # `payroll_week` means `week_id=<subject_id>`. This subject has no
            # row, so its id is a DATE — and `week_id=2026-11-14` would open
            # the Focus on a week that cannot be fetched, landing on "could
            # not be loaded" from a line that exists to offer the upload.
            #
            # A week addressed by its end date is genuinely a different kind
            # of subject from a week addressed by its row, so it gets its own
            # kind rather than a shape-sniffing special case on the id.
            subject_kind="payroll_week_end",
            # (4) END TRANSITION — it ends when the hours arrive, which is the
            # one thing it is asking for. One outcome, because there is one way
            # out: a week with hours.
            end_transition=EndTransition(
                entity_kind="payroll_week",
                resolved_when="payroll_week_has_hours",
                outcomes=(
                    Outcome("imported",
                            "{actor} uploaded week {count}'s hours"),
                ),
            ),
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=PAYROLL_HOURS_ARRIVED,
            label="This week",
            # (1) AUDIENCE — the same permission the Focus and the page use.
            audience=Audience(required_permission="payroll.view"),
            # (6) AREA — payroll. ⚠️ The composed-surface rule: anything shown
            # outside the setup page is payroll-area only, so an area-limited
            # payroll user sees it and nobody else's note acquires a payroll
            # line.
            area="payroll",
            # ⚠️ **NON-PROMPT, AND THE CHOICE IS THE WHOLE BEHAVIOUR.** It
            # carries no decision and has no end transition — it is an
            # observation, so it renders on CHANGE and then stops. As a prompt
            # it would repeat every morning for a week already filed.
            kind="non_prompt",
            condition=_payroll_hours_arrived_condition,
            target_surface="focus",
            target_key="weekly-payroll",
            subject_kind="payroll_week_end",
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=PAYROLL_QUESTIONS_WAITING,
            label="Hours questions",
            audience=Audience(required_permission="payroll.view"),
            area="payroll",
            # ⚠️ **A PROMPT, AND THE CHOICE IS DELIBERATE.** There is a bounded
            # decision in it — chase him, or take the question back — and a
            # declared end: the last question being answered or returned. So
            # it renders whenever it holds, every morning, which is what
            # waiting on somebody warrants and what the arrival line's
            # observation does not.
            kind="prompt",
            condition=_payroll_questions_waiting_condition,
            target_surface="focus",
            target_key="weekly-payroll",
            # Keyed on WHO is being waited on, not on the week.
            subject_kind="user",
            # ⚠️ **TWO ENDINGS, AND THEY ARE NOT THE SAME EVENT.** He answered,
            # or the Wednesday deadline took it back. A single phrase would
            # state one of them falsely about the other — the defect the
            # plural-outcomes rewrite of this contract exists to prevent.
            end_transition=EndTransition(
                entity_kind="payroll_hours_question",
                resolved_when="payroll_hours_question_closed",
                outcomes=(
                    Outcome("answered",
                            "{actor} answered {count} hours question{plural}"),
                    Outcome("returned",
                            "{count} hours question{plural} came back "
                            "unanswered"),
                    Outcome("withdrawn",
                            "{actor} withdrew {count} hours question{plural}"),
                ),
            ),
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=PAYROLL_QUESTION_FOR_YOU,
            label="Hours questions",
            # ⚠️ **THE ANSWERER'S PERMISSION, NOT `payroll.view`.** This is the
            # only fragment in the platform whose audience is somebody who may
            # not see pay. Gating it on `payroll.view` would have put it on
            # Susan's note — she is the one waiting, not the one waited on —
            # and left Tom with nothing.
            audience=Audience(required_permission="payroll.hours_answer"),
            # ⚠️ **TAGGED `payroll`, AND LISTED IN `GRANT_SCOPED_FRAGMENTS`
            # SO THE AREA FILTER STEPS ASIDE FOR IT.**
            #
            # PR C shipped this tagged `payroll` with the gap written on it: a
            # role limited to `production` is not admitted `payroll`, so an
            # area-limited answerer got his questions at `/payroll/questions`
            # and no reminder they were waiting. James ruled on 2026-12-09 —
            # *"A reminder about your own open question belongs to you,
            # whatever area your role is limited to"* — and the hatch is the
            # question routes' hatch one layer up. See
            # `GRANT_SCOPED_FRAGMENTS` for why the exemption is a list of
            # exact ids and not `CROSS_AREA`.
            #
            # ⚠️ **STILL `payroll`, NOT `CROSS_AREA`.** The tag is what a
            # PAYROLL-limited holder is admitted by; `CROSS_AREA` is refused
            # to every limited role, so retagging would have taken the
            # reminder away from them to give it to the yard.
            area="payroll",
            kind="prompt",
            condition=_payroll_question_for_you_condition,
            # ⚠️ **`window`, NOT `focus`, AND NOT BECAUSE IT IS A WINDOW.**
            # The contract offers peek / focus / window, and Tom's questions
            # are a page, not a bounded-decision Focus. `focus` with
            # `weekly-payroll` would have been a link to a 403 — that Focus
            # needs `payroll.view`, which is the one thing this audience must
            # not have. `window` carries a path and the note renders it as a
            # link; see NotePage, where this is the first fragment to use it.
            target_surface="window",
            target_key="/payroll/questions",
            subject_kind="payroll_week_end",
            # ⚠️ **"RETURNED" IS AN ENDING HE DID NOT CAUSE**, and it still
            # has to be declared: the prompt leaves his note at Wednesday
            # 09:00 whether he acted or not, and a contract that only knew
            # about his answer could not explain its disappearance.
            end_transition=EndTransition(
                entity_kind="payroll_hours_question",
                resolved_when="payroll_hours_question_closed",
                outcomes=(
                    Outcome("answered",
                            "{actor} answered {count} hours question{plural}"),
                    Outcome("returned",
                            "{count} hours question{plural} went back to "
                            "payroll unanswered"),
                    Outcome("withdrawn",
                            "{count} hours question{plural} were withdrawn"),
                ),
            ),
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=PAYROLL_QUESTION_RETURNED,
            label="Hours questions",
            audience=Audience(required_permission="payroll.view"),
            area="payroll",
            # A decision Susan now has to make herself, ending when she makes
            # it.
            kind="prompt",
            condition=_payroll_question_returned_condition,
            target_surface="focus",
            target_key="weekly-payroll",
            subject_kind="payroll_hours_question",
            # One ending: Susan settles the finding the question was about.
            end_transition=EndTransition(
                entity_kind="payroll_week_decision",
                resolved_when="payroll_finding_decided",
                outcomes=(
                    Outcome("decided",
                            "{actor} decided {count} finding{plural} "
                            "without an answer"),
                ),
            ),
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=PAYROLL_REGISTER_MATCHED,
            label="The register",
            audience=Audience(required_permission="payroll.view"),
            area="payroll",
            kind="non_prompt",
            condition=_payroll_register_matched_condition,
            target_surface="focus",
            target_key="weekly-payroll",
            subject_kind="payroll_week_end",
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=PAYROLL_UNION_FORM,
            label="Union form",
            # (1) AUDIENCE — the reviewer reads and approves it. Setting the
            # DUE DATE is admin-only; being told the form is waiting is not.
            audience=Audience(required_permission="payroll.view"),
            # (6) AREA — payroll, so it reaches the payroll-limited reader and
            # nobody else's note gains a union line.
            area="payroll",
            kind="prompt",
            condition=_payroll_union_form_condition,
            # (3) TARGET — the union-form Focus, scoped to the PERIOD.
            target_surface="focus",
            target_key="union-form",
            # ⚠️ **`payroll_form_period`, FOR THE REASON `payroll_week_end`
            # EXISTS.** The subject is a month, not a row: the form may not
            # have been built yet, and a correction replaces the row while
            # the month's obligation is unchanged. `focusTarget` switches on
            # this kind to build `period=YYYY-MM`; a kind meaning "a form row"
            # would send a row id where the Focus expects a month.
            subject_kind="payroll_form_period",
            # (4) END TRANSITION — it ends when the form is SENT. Approving is
            # a step along the way, not the end: an approved form that nobody
            # files is exactly the state this line should keep reporting.
            end_transition=EndTransition(
                entity_kind="payroll_union_form_r115",
                resolved_when="payroll_union_form_sent",
                outcomes=(
                    Outcome("filed", "{actor} sent the union form"),
                ),
            ),
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=PAYROLL_VACATION_PAY,
            label="Vacation pay",
            # (1) AUDIENCE — reading the working is `payroll.view`; APPROVING
            # is `payroll.approve`, gated by the Focus and by the server. A
            # reviewer who cannot approve should still be told it is waiting.
            audience=Audience(required_permission="payroll.view"),
            # (6) AREA — payroll, so it reaches the payroll-limited reader and
            # nobody else's note gains a vacation line.
            area="payroll",
            kind="prompt",
            condition=_payroll_vacation_pay_condition,
            # (3) TARGET — the vacation pay Focus, scoped to the vacation.
            target_surface="focus",
            target_key="vacation-pay",
            # ⚠️ ITS OWN KIND, like `payroll_week_end` and
            # `payroll_form_period`. `focusTarget` switches on this to build
            # `vacation_id=<id>`; a generic kind would send the id as whatever
            # parameter that kind means.
            subject_kind="payroll_vacation",
            # (4) END TRANSITION — it ends when the pay is APPROVED, which is
            # the thing it asks for. Recording the vacation is not the end:
            # a vacation on the calendar with no pay approved is exactly the
            # state this line exists to report.
            end_transition=EndTransition(
                entity_kind="payroll_vacation",
                resolved_when="payroll_vacation_paid",
                outcomes=(
                    Outcome("paid", "{actor} approved the vacation pay"),
                ),
            ),
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=WEEKLY_DUES,
            label="Union dues",
            kind="non_prompt",
            # Payroll 5 is reports-only, so this INFORMS and does not ask. A
            # prompt would have to declare how it ends, and the ending — the
            # week being approved — is 5's later work, not this one's.
            audience=Audience(required_permission="payroll.view"),
            area="payroll",
            condition=_weekly_dues_condition,
            target_surface="focus",
            # ⚠️ **HYPHENS. THIS STRING IS A FRONTEND FOCUS ID.**
            # Registered ids are kebab-case (`funeral-scheduling`,
            # `cash-receipts`). This read `weekly_payroll` and the note's
            # "Open" link silently did not render — `focusTarget` returns null
            # when the key names no registered Focus, which is the correct
            # fail-closed behaviour and therefore produced no error anywhere.
            # Found by walking the page. `test_fragment_target_keys_are_registered_focus_ids`
            # in the frontend now reads this literal and fails if it drifts.
            target_key="weekly-payroll",
            subject_kind="payroll_week",
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=COLLECTIONS_OUTSTANDING,
            label="Outstanding balances",
            kind="prompt",
            # ⚠️ LIFTED, NOT CHOSEN. `ar_collections_triage` gates on
            # `invoice.approve`, and this fragment's target IS that queue. A
            # fragment that surfaces work whose target the reader cannot open
            # would be telling them about someone else's decision.
            audience=Audience(required_permission="invoice.approve"),
            area="accounting",
            condition=_collections_outstanding_condition,
            target_surface="focus",
            target_key="ar_collections_triage",
            subject_kind="customer",
            # ⚠️ "YOU WORKED N BALANCES" WAS ONE SENTENCE FOR TWO OPPOSITE ACTS.
            # Emailing a customer and skipping them are not the same thing, and
            # the settled note is what "what did I decide Tuesday" reads. The key
            # matches `agent_anomalies.resolution_outcome`, added r180 — NOT the
            # free-text resolution_note, which would put the record downstream of
            # substring-matching prose a human typed.
            #
            # `request_review` is deliberately absent: it stamps a note and
            # leaves the item QUEUED. It is not a resolution, and a settled
            # record claiming it was would claim work that is still pending.
            end_transition=EndTransition(
                entity_kind="customer",
                resolved_when="collections_finding_resolved",
                outcomes=(
                    Outcome("emailed",
                            "{actor} emailed {count} customer{plural} about an "
                            "outstanding balance"),
                    Outcome("skipped",
                            "{actor} skipped {count} outstanding balance{plural}"),
                ),
            ),
        )
    )

    register_fragment(
        FragmentDeclaration(
            fragment_id=EXPENSE_POSTING_MAP,
            label="Expense posting map",
            kind="prompt",
            audience=Audience(required_permission="invoice.approve"),
            area="accounting",
            condition=_expense_posting_map_condition,
            target_surface="focus",
            # ⚠️ DECLARED AND NOT WIRED. The surface where a category's posting
            # account is chosen DOES NOT EXIST — that is its own build. Declared
            # so the target is stated rather than invented, and deliberately not
            # pointed at a placeholder: a destination that has to be removed
            # later is worse than one that was never offered. Same treatment the
            # standing set's peek targets got in session 1.
            target_key="expense_posting_map",
            subject_kind="expense_category",
            # One ending, and it is currently unreachable — this fragment emits
            # zero because the surface where a category's posting account is
            # chosen does not exist. Left DECLARED: unreachable-by-construction
            # is the honest state, and it becomes settleable when that surface
            # ships. Ruled 2026-09-10.
            end_transition=EndTransition(
                entity_kind="expense_category",
                resolved_when="category_posting_account_recorded",
                outcomes=(
                    Outcome(
                        "recorded",
                        # ⚠️ REWORDED 2026-09-10. This read "…for {count} "
                        # "categor{plural}", and `plural` is only ever "" or
                        # "s" — so it rendered "1 categor" and "3 categors".
                        # Both wrong, and invisible because this outcome is
                        # unreachable by construction and has never rendered.
                        # Phrased around a regular plural instead of teaching
                        # the interpolator irregular ones.
                        "{actor} recorded {count} category posting "
                        "account{plural}",
                    ),
                ),
            ),
        )
    )
