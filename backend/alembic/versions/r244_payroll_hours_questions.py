"""payroll_hours_questions — Susan asks, somebody answers.

Revision ID: r244_payroll_hours_questions
Revises: r243_payroll_question_grants
Create Date: 2026-12-09

See `app/models/payroll_hours_question.py` for why the question text is copied
rather than referenced, and why only one question per finding may be open.

⚠️ **NO BACKFILL, AND NONE IS POSSIBLE.** Before this change no question had
ever been asked, so every finding is genuinely "never asked about" rather than
"asked and unrecorded" — the distinction CLAUDE.md §5 requires a migration to
preserve. An empty table is the measured truth.
"""
from alembic import op
import sqlalchemy as sa


revision = "r244_payroll_hours_questions"
down_revision = "r243_payroll_question_grants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payroll_hours_questions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("week_end_date", sa.Date, nullable=False),
        # ⚠️ The Payentry file number. Nullable: a week-level finding
        # (`unmapped_export_columns`) is about nobody in particular.
        sa.Column("emp_id", sa.String(32), nullable=True),
        sa.Column("finding_key", sa.String(200), nullable=False),
        sa.Column("finding_code", sa.String(64), nullable=False),
        sa.Column("question_text", sa.Text, nullable=False),
        sa.Column("why_lines", sa.JSON, nullable=False,
                  server_default=sa.text("'[]'::json")),
        sa.Column("asked_by_user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("asked_of_user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("passed_from_user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(16), nullable=False,
                  server_default="open"),
        sa.Column("answer_option_id", sa.String(64), nullable=True),
        sa.Column("answer_text", sa.Text, nullable=True),
        sa.Column("answered_by_user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'answered', 'returned', 'withdrawn')",
            name="ck_payroll_hours_question_status"),
        # ⚠️ An `answered` row with no answer renders as a decision Susan never
        # received and cannot be told from a bug.
        sa.CheckConstraint(
            "status <> 'answered' OR "
            "(answer_option_id IS NOT NULL OR answer_text IS NOT NULL)",
            name="ck_payroll_hours_question_answered_has_an_answer"),
    )
    # ⚠️ The load-bearing one: Ask pressed twice must not stack two questions
    # about one finding, nor two grants whose first revocation leaves the
    # second open.
    op.create_index(
        "ix_payroll_hours_question_one_open_per_finding",
        "payroll_hours_questions",
        ["tenant_id", "week_end_date", "finding_key"],
        unique=True, postgresql_where=sa.text("status = 'open'"))
    op.create_index("ix_payroll_hours_question_open_for_user",
                    "payroll_hours_questions", ["asked_of_user_id", "status"])
    op.create_index("ix_payroll_hours_question_week",
                    "payroll_hours_questions", ["tenant_id", "week_end_date"])
    op.create_index("ix_payroll_hours_question_tenant",
                    "payroll_hours_questions", ["tenant_id"])


def downgrade() -> None:
    for name in ("ix_payroll_hours_question_tenant",
                 "ix_payroll_hours_question_week",
                 "ix_payroll_hours_question_open_for_user",
                 "ix_payroll_hours_question_one_open_per_finding"):
        op.drop_index(name, table_name="payroll_hours_questions")
    op.drop_table("payroll_hours_questions")
