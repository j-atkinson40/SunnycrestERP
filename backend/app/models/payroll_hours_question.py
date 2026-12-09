"""One question Susan put to somebody about one person's hours.

James, 2026-12-08: *"In the weekly Focus, every finding gets an 'Ask' answer …
It lands in the asked person's triage as a payroll question item … Every
question and answer is recorded with who and when."*

⚠️ **THE QUESTION IS THE SCOPE'S CARRIER.** Asking writes a row here AND a
`payroll_question_grants` row; answering closes both. That is why the grant
table shipped in PR A with no writer and a declared version — this is the
version, and `hours_questions.ask` is the caller.

⚠️ **ONE OPEN QUESTION PER FINDING, ENFORCED IN THE SCHEMA.** A partial unique
index on `(tenant_id, week_end_date, finding_key) WHERE status = 'open'`. Susan
clicking Ask twice must not put two questions in Tom's list about the same
thing, and must not open two grants whose first revocation leaves the second
standing — the failure `hours_answer.grant`'s idempotency already guards from
the other side. Belt and braces, deliberately: the index is the half that
survives a second process.

⚠️ **THE QUESTION TEXT IS COPIED, NOT REFERENCED.** `question_text` and
`why_lines` hold Opas's sentence as it stood when Susan asked. Findings are
recomputed live on every Focus open (`week_focus.week_focus`), so a question
that pointed at a finding key would re-render tomorrow's wording over
yesterday's question — and a correction entered in between changes what the
finding says. Tom answered the sentence he was shown.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    CheckConstraint, Date, DateTime, ForeignKey, Index, JSON, String, Text, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


#: ⚠️ FOUR STATES, AND `returned` IS NOT `withdrawn`. "Nobody answered in time,
#: so Susan decides herself" (PR C's Wednesday 09:00 rule) and "Susan took the
#: question back" are different facts about the same row, and a reader asking
#: *why is this unanswered* needs them apart.
STATUSES = ("open", "answered", "returned", "withdrawn")

#: Still waiting on somebody. The one value the partial unique index covers.
OPEN = "open"


class PayrollHoursQuestion(Base):
    """A question about one person's hours in one week, and its answer."""

    __tablename__ = "payroll_hours_questions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)

    #: The week and the person it is about. ⚠️ `emp_id` is the Payentry FILE
    #: NUMBER, matching `payroll_hours_lines.emp_id` and the grant table — not
    #: `payroll_report_employees.id`.
    week_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    emp_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    #: Which finding. `finding_key` is `week_focus.finding_key(...)` — the same
    #: key a `PayrollWeekDecision` carries, so a question and the decision it
    #: produces name the same thing.
    finding_key: Mapped[str] = mapped_column(String(200), nullable=False)
    finding_code: Mapped[str] = mapped_column(String(64), nullable=False)

    #: Opas's sentence and its reasons, as they stood when asked. See the
    #: module docstring for why these are copied rather than looked up.
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    why_lines: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    asked_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    asked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now,
        server_default=text("now()"))
    asked_of_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True)

    #: Set when a question is handed on. ⚠️ The row is re-pointed rather than
    #: copied, so "who is this with now" has one answer; this records where it
    #: came from so the chain is readable.
    passed_from_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default=OPEN)

    #: The numbered answer chosen, if one was. NULL with `answer_text` set is a
    #: "Something else…" answer, which PR C hands back to Susan to decide.
    answer_option_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    answer_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    answered_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'answered', 'returned', 'withdrawn')",
            name="ck_payroll_hours_question_status"),
        # ⚠️ **AN ANSWERED QUESTION MUST CARRY AN ANSWER.** Without this a row
        # could read `answered` with both answer columns NULL — which renders
        # as a decision Susan never received and cannot tell from a bug.
        CheckConstraint(
            "status <> 'answered' OR "
            "(answer_option_id IS NOT NULL OR answer_text IS NOT NULL)",
            name="ck_payroll_hours_question_answered_has_an_answer"),
        Index("ix_payroll_hours_question_one_open_per_finding",
              "tenant_id", "week_end_date", "finding_key",
              unique=True, postgresql_where=text("status = 'open'")),
        Index("ix_payroll_hours_question_open_for_user",
              "asked_of_user_id", "status"),
        Index("ix_payroll_hours_question_week",
              "tenant_id", "week_end_date"),
    )
