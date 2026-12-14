"""One clock-out Susan has to change in Payentry, and what we expect after it.

James, 2026-12-14, overruling the first version of the computed correction:
*"when you let people go early, Susan changes their clock-out times in Payentry
to the shift end, and Payentry works out regular and overtime itself. So the
useful result is the punch change, not an hours figure on a pay type Bridgeable
picks."*

⚠️ **THIS REPLACES A `payroll_hour_corrections` ROW, AND THE DIFFERENCE IS WHO
DECIDES THE PAY TYPE.** The first build computed a signed hours delta and put it
on a pay type — which meant Bridgeable choosing between REG and OT1 on a day
that crosses the daily threshold, on a figure somebody gets paid. It is not
Bridgeable's choice: Payentry splits REG and OT1 from the punches, and
`overtime_rules` already rules that *"Bridgeable doesn't recalculate overtime"*.
So this row says what Susan changes, and the expectation beside it is a CHECK on
Payentry rather than an instruction to it.

    from_punch_at -> to_punch_at    what Susan changes, by hand, in Payentry
    expected_reg / expected_ot      what the dept's rule says should come back
                                    ⚠️ LABELLED EXPECTED. Never written as hours.

### Why this is a row and not a live derivation

Everything else about it could be recomputed: the punch, the shift end, the
expected split. **What cannot is WHICH IMPORT WAS CURRENT WHEN SUSAN WAS TOLD.**
That is a fact about an event, and it is the whole of what makes the later check
readable — without it, "Payentry's split differs from the expectation" fires
immediately, because before Susan makes the change the week still holds the
pre-change hours and of course they differ.

So `derived_from_import_id` is the load-bearing column: a difference is only a
finding once an Employee Hours import NEWER than that one has arrived.

⚠️ `ondelete="SET NULL"` on it, and NULL means CANNOT TELL rather than
"immediately". An import deleted out from under a change leaves no way to say
whether the next one has arrived, and the honest answer is to raise nothing and
say why — not to treat the absence as a newer import.

### One live change per person per day

A partial unique index on `(tenant_id, week_end_date, emp_id, work_date) WHERE
superseded_at IS NULL`. Pressing twice must not put the same clock-out on
Susan's list twice, and two live rows for one day would make "what does Payentry
owe us for Tuesday" have two answers. `superseded_at` is what "live" means
everywhere in this arc, so there is one answer to that question rather than two.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

#: Mirrors `payroll_report.HOURS`. Imported rather than re-declared would be
#: circular; the width is pinned by a test instead.
HOURS = Numeric(10, 4)


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


#: The only overtime rule a punch change can be expected under today, and the
#: reason is structural rather than a simplification: a shift rule exists only
#: for departments 101 and 103, which are exactly `overtime_rules`'
#: `DAILY_OT_DEPTS`. A department with no shift end has no "pay to the shift
#: end" to compute, so the weekly-overtime branch is unreachable from here.
#: `test_the_shift_rule_departments_are_all_daily_overtime_departments` pins
#: the two sets together so adding a shift rule for an office department fails
#: rather than quietly expecting the wrong split.
OT_RULE_DAILY = "daily_over_8"


class PayrollPunchChange(Base):
    """A clock-out to change in Payentry, and the split expected afterwards."""

    __tablename__ = "payroll_punch_changes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)

    week_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    #: ⚠️ The Payentry FILE NUMBER, as everywhere in this arc — never the name.
    #: NOT NULL: a punch change is always about one person, even though the
    #: question that produced it may be about several.
    emp_id: Mapped[str] = mapped_column(String(32), nullable=False)
    work_date: Mapped[date] = mapped_column(Date, nullable=False)

    #: Naive, matching `PayrollPunch.punch_at` — the punch clock reports wall
    #: time and the shift rule is a wall-clock rule. An aware column here would
    #: invite a UTC conversion that moves a 15:30 shift end by five hours.
    from_punch_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False)
    to_punch_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False)

    #: ⚠️ **EXPECTED, NOT ENTERED.** Nothing reads these as hours owed. They are
    #: what the department's overtime rule says Payentry should print once the
    #: punch is changed, and the only thing done with them is comparing against
    #: what it actually printed.
    expected_reg: Mapped[Decimal] = mapped_column(HOURS, nullable=False)
    expected_ot: Mapped[Decimal] = mapped_column(HOURS, nullable=False)

    #: Which rule produced the expectation, and its provenance. Carried so a
    #: reader can tell a conclusion from a guess without looking the rule up —
    #: the same reason `PunchFinding.shift_status` travels with a finding.
    ot_rule: Mapped[str] = mapped_column(String(32), nullable=False,
                                         default=OT_RULE_DAILY)
    ot_rule_status: Mapped[str] = mapped_column(String(32), nullable=False)
    #: `default_unconfirmed` while nobody has agreed the shift times.
    shift_status: Mapped[str] = mapped_column(String(32), nullable=False)
    dept_code: Mapped[str | None] = mapped_column(String(8), nullable=True)

    #: The answer that produced this. SET NULL rather than CASCADE: the
    #: instruction outlives the question, because Susan still has to make the
    #: change after the week's questions are closed.
    question_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("payroll_hours_questions.id", ondelete="SET NULL"),
        nullable=True)
    finding_key: Mapped[str] = mapped_column(String(200), nullable=False)

    #: ⚠️ **THE LOAD-BEARING COLUMN — see the module docstring.** NULL means
    #: "cannot tell whether a newer import has arrived", never "it has".
    derived_from_import_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("payroll_hours_imports.id", ondelete="SET NULL"),
        nullable=True)

    entered_by: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False)
    entered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now,
        server_default=text("now()"))

    #: ⚠️ **THE TICK, AND IT IS NOT THE CHECK.** Susan works down the Payentry
    #: list over an afternoon and comes back to it, so the tick has to survive a
    #: reload — a tick that vanished would read as "not done yet" for work
    #: already done. WHO and WHEN rather than a boolean, because six weeks later
    #: "who said this was entered" is the question.
    #:
    #: Ticked records that she entered it in Payentry. Whether Payentry then
    #: PRINTED what the rule expected is a separate fact, derived from the next
    #: Employee Hours import — a row can be ticked and still differ, and that is
    #: exactly the case worth seeing.
    ticked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    ticked_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    #: NULL while this is the live change. Set when a later one replaces it, or
    #: when it is withdrawn. ⚠️ THIS, not `superseded_by`, is what "live" means.
    superseded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    superseded_by: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("payroll_punch_changes.id", ondelete="SET NULL"),
        nullable=True)

    __table_args__ = (
        # ⚠️ A punch change only ever moves a clock-out LATER — "pay to the end
        # of the shift" has no reading in which the shift end precedes the
        # punch. The service refuses this too and names the times; the
        # constraint is the half that survives a second writer.
        CheckConstraint("to_punch_at > from_punch_at",
                        name="ck_payroll_punch_change_moves_later"),
        # ⚠️ An expectation is hours, so it cannot be negative. Not a bound on
        # magnitude: a long day is a long day, and `payroll_hour_corrections`'
        # ±168 exists because a CORRECTION can be a decimal slip. This is
        # derived from two punch times and a rule.
        CheckConstraint("expected_reg >= 0 AND expected_ot >= 0",
                        name="ck_payroll_punch_change_expectation_is_hours"),
        Index("ix_payroll_punch_change_one_live_per_person_day",
              "tenant_id", "week_end_date", "emp_id", "work_date",
              unique=True, postgresql_where=text("superseded_at IS NULL")),
        Index("ix_payroll_punch_change_week",
              "tenant_id", "week_end_date"),
    )
