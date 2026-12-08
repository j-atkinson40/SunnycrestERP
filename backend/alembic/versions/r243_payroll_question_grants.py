"""payroll_question_grants — the scope that travels with a question.

Revision ID: r243_payroll_question_grants
Revises: r242_payroll_inbound_attachment_retention
Create Date: 2026-12-08

`payroll.hours_answer` is the capability; a row here is the scope. One row per
(asked person, person asked about, week), open while the question is open. See
`app/models/payroll_question_grant.py` for why the scope is not on the role.

⚠️ **NO ROW IS WRITTEN BY THIS CHANGE, AND NONE IS BACKFILLED.** There is
nothing to backfill: before PR B no question has ever been asked, so every
(user, person, week) triple is genuinely "never granted" rather than "granted
and unrecorded". An empty table is the measured truth here, which is the
distinction CLAUDE.md §5 asks a migration to preserve — and the empty state
refuses, so getting it wrong in the absent direction cannot leak.

⚠️ **`question_id` CARRIES NO FOREIGN KEY ON PURPOSE.** The questions table
lands in PR B. A column declared as an FK to a table that does not exist cannot
be created; a column declared as an FK later is a migration PR B owns. Until
then this is an opaque string that PR B fills, and it is nullable because a
grant written by hand has no question behind it.
"""
from alembic import op
import sqlalchemy as sa


revision = "r243_payroll_question_grants"
down_revision = "r242_payroll_inbound_attachment_retention"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payroll_question_grants",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
        # No FK — PR B owns the questions table. See the module docstring.
        sa.Column("question_id", sa.String(36), nullable=True),
        sa.Column("user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        # ⚠️ The Payentry file number, not payroll_report_employees.id.
        sa.Column("emp_id", sa.String(32), nullable=False),
        sa.Column("week_end_date", sa.Date, nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("granted_by_user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        # ⚠️ Revoked, never deleted — who could see whose hours is a fact worth
        # being able to answer after the question closes.
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_payroll_question_grant_tenant",
                    "payroll_question_grants", ["tenant_id"])
    op.create_index("ix_payroll_question_grant_user",
                    "payroll_question_grants", ["user_id"])
    op.create_index("ix_payroll_question_grant_question",
                    "payroll_question_grants", ["question_id"])
    # The read path's only query shape. Partial, so closed history never slows
    # the live check.
    op.create_index(
        "ix_payroll_question_grant_open", "payroll_question_grants",
        ["tenant_id", "user_id", "emp_id", "week_end_date"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_payroll_question_grant_open",
                  table_name="payroll_question_grants")
    op.drop_index("ix_payroll_question_grant_question",
                  table_name="payroll_question_grants")
    op.drop_index("ix_payroll_question_grant_user",
                  table_name="payroll_question_grants")
    op.drop_index("ix_payroll_question_grant_tenant",
                  table_name="payroll_question_grants")
    op.drop_table("payroll_question_grants")
