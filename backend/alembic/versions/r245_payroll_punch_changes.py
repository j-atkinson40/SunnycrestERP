"""payroll_punch_changes — the clock-out Susan changes, and what we expect after.

Revision ID: r245_payroll_punch_changes
Revises: r244_payroll_hours_questions
Create Date: 2026-12-14

See `app/models/payroll_punch_change.py` for why this is a row rather than a
live derivation, and why `derived_from_import_id` is the load-bearing column.

⚠️ **NO BACKFILL, AND NONE IS POSSIBLE.** No punch change has ever been issued —
the computed correction's first build wrote `payroll_hour_corrections` rows and
never shipped, so there is nothing to convert. Every finding is genuinely
"never instructed" rather than "instructed and unrecorded", which is the
distinction CLAUDE.md §5 requires a migration to preserve. An empty table is the
measured truth.

⚠️ **AND NO COLUMN HERE CARRIES A VALUE NOBODY MEASURED.** `ot_rule` takes a
server default only because every row this table will ever hold is written by
one caller under one rule — `computed_correction.apply`, under the daily rule,
which is the only rule a department with a shift end can be subject to. It is
not filling a column on rows that already exist, because there are none.
"""
from alembic import op
import sqlalchemy as sa


revision = "r245_payroll_punch_changes"
down_revision = "r244_payroll_hours_questions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payroll_punch_changes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("week_end_date", sa.Date, nullable=False),
        # ⚠️ NOT NULL. The question may be about several people; a change is
        # about one, and a row that did not name one could not be made.
        sa.Column("emp_id", sa.String(32), nullable=False),
        sa.Column("work_date", sa.Date, nullable=False),
        # ⚠️ Naive, matching `payroll_punches.punch_at`. The clock reports wall
        # time and the shift end is a wall-clock rule; an aware column invites
        # a UTC conversion that moves 15:30 by five hours.
        sa.Column("from_punch_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("to_punch_at", sa.DateTime(timezone=False), nullable=False),
        # ⚠️ EXPECTED, never entered. Compared against what Payentry printed;
        # never read as hours owed.
        sa.Column("expected_reg", sa.Numeric(10, 4), nullable=False),
        sa.Column("expected_ot", sa.Numeric(10, 4), nullable=False),
        sa.Column("ot_rule", sa.String(32), nullable=False,
                  server_default="daily_over_8"),
        sa.Column("ot_rule_status", sa.String(32), nullable=False),
        sa.Column("shift_status", sa.String(32), nullable=False),
        sa.Column("dept_code", sa.String(8), nullable=True),
        sa.Column("question_id", sa.String(36),
                  sa.ForeignKey("payroll_hours_questions.id",
                                ondelete="SET NULL"), nullable=True),
        sa.Column("finding_key", sa.String(200), nullable=False),
        # ⚠️ **SET NULL, AND NULL MEANS CANNOT TELL.** An import deleted out
        # from under a change leaves no way to say whether a newer one has
        # arrived; raising nothing and saying why is the honest answer, and
        # treating the absence as "a newer import arrived" would fire the
        # split-differs finding on every orphaned row.
        sa.Column("derived_from_import_id", sa.String(36),
                  sa.ForeignKey("payroll_hours_imports.id",
                                ondelete="SET NULL"), nullable=True),
        sa.Column("entered_by", sa.String(36),
                  sa.ForeignKey("users.id"), nullable=False),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_by", sa.String(36),
                  sa.ForeignKey("payroll_punch_changes.id",
                                ondelete="SET NULL"), nullable=True),
        # ⚠️ A punch change only ever moves a clock-out LATER. "Pay to the end
        # of the shift" has no reading where the shift end precedes the punch.
        sa.CheckConstraint("to_punch_at > from_punch_at",
                           name="ck_payroll_punch_change_moves_later"),
        sa.CheckConstraint("expected_reg >= 0 AND expected_ot >= 0",
                           name="ck_payroll_punch_change_expectation_is_hours"),
    )
    # ⚠️ The load-bearing one: pressing twice must not put the same clock-out
    # on Susan's list twice, and two live rows for one day would make "what
    # does Payentry owe us for Tuesday" have two answers.
    op.create_index(
        "ix_payroll_punch_change_one_live_per_person_day",
        "payroll_punch_changes",
        ["tenant_id", "week_end_date", "emp_id", "work_date"],
        unique=True, postgresql_where=sa.text("superseded_at IS NULL"))
    op.create_index("ix_payroll_punch_change_week",
                    "payroll_punch_changes", ["tenant_id", "week_end_date"])
    op.create_index("ix_payroll_punch_change_tenant",
                    "payroll_punch_changes", ["tenant_id"])


def downgrade() -> None:
    for name in ("ix_payroll_punch_change_tenant",
                 "ix_payroll_punch_change_week",
                 "ix_payroll_punch_change_one_live_per_person_day"):
        op.drop_index(name, table_name="payroll_punch_changes")
    op.drop_table("payroll_punch_changes")
