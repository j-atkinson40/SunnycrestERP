"""Who may see one person's hours, for one week, because they were asked.

⚠️ **THE PERMISSION IS THE CAPABILITY. THIS TABLE IS THE SCOPE, AND WITHOUT A
ROW THE PERMISSION REACHES NOTHING.** `payroll.hours_answer` says "this person
may answer payroll questions"; it does not say whose hours they may read. James,
2026-12-08: *"answer payroll questions and see hours and punches for the people
in questions put to you"* — so the scope travels with the asking, not with the
role, and a holder with no open grant is refused every person and every week.

That ordering is deliberate and it is the safe one. A permission that carried
standing access to the whole roster would be a permission that leaks on the day
somebody grants it and forgets; a permission that carries nothing until a
question exists cannot.

⚠️ **ONE ROW PER (PERSON, WEEK) ASKED ABOUT, NOT ONE PER PERSON.** Two questions
about the same man in two different weeks are two grants, and answering the
first must not open the second. `week_end_date` is in the uniqueness and in the
check because a week is the unit Susan asks about.

⚠️ **`emp_id` IS THE PAYENTRY FILE NUMBER, NOT `payroll_report_employees.id`,
AND THE TWO ARE EASY TO SWAP.** `week_focus.timecard_pane(db, week, emp_id)`
filters `payroll_hours_lines.emp_id`, which holds the file number — the existing
route spells its path parameter `employee_id` and passes it straight in as
`emp_id`, so the misnomer is already in the tree. This column is named for what
it holds. A grant written with a UUID would match no hours line and refuse
everything, which is the harmless direction, but it would refuse silently.

### No writer in this change, and that is declared rather than discovered

**PR A: no production caller. PR B (`Susan asks, Tom answers`) writes exactly
one row per question from the ask endpoint, and revokes it when the question is
answered or withdrawn.** `tests/test_payroll_hours_answer_permission.py::
test_NOTHING_IN_PRODUCTION_GRANTS_A_QUESTION_YET` pins that, and PR B deletes
that test deliberately as it adds the caller — the same marker Payroll 6 used
for `inbound_retention.release_parsed`.

A registered no-op is indistinguishable at runtime from a working one, so the
declaration above is load-bearing (CLAUDE.md, the deferred-handler pattern). The
consequence while it stands: after PR A a user holding `payroll.hours_answer`
can read nothing at all. The permission is grantable, Tom can hold it, and he
sees his first timecard on the day PR B puts a question to him.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class PayrollQuestionGrant(Base):
    """One person's access to one person's hours for one week, while asked."""

    __tablename__ = "payroll_question_grants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)

    #: The question this grant belongs to. Nullable because the questions table
    #: lands in PR B; a grant written by hand (a test, a repair) carries no
    #: question and is still a real grant. ⚠️ NOT a foreign key for the same
    #: reason — the target table does not exist yet, and a column that promises
    #: integrity it cannot enforce is worse than one that promises nothing.
    question_id: Mapped[str | None] = mapped_column(String(36), nullable=True,
                                                    index=True)

    #: Who was asked.
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True)

    #: ⚠️ The Payentry FILE NUMBER of the person asked about. See the module
    #: docstring — this is not `payroll_report_employees.id`.
    emp_id: Mapped[str] = mapped_column(String(32), nullable=False)

    #: The Saturday the payroll week ends on.
    week_end_date: Mapped[date] = mapped_column(Date, nullable=False)

    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now,
        server_default=text("now()"))

    #: Who asked. Nullable: a grant may outlive the asker's user row.
    granted_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    #: ⚠️ **REVOKED, NEVER DELETED.** "Tom could see Staring's week on the 3rd"
    #: is a fact about who saw pay-adjacent data, and deleting the row would
    #: make it unanswerable. NULL means open; a timestamp closes it.
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)

    __table_args__ = (
        #: The read path's index, and the only query shape there is: is there an
        #: OPEN grant for this user, person and week? Partial on `revoked_at IS
        #: NULL` so a tenant's closed history never slows the live check.
        Index("ix_payroll_question_grant_open",
              "tenant_id", "user_id", "emp_id", "week_end_date",
              postgresql_where=text("revoked_at IS NULL")),
    )
