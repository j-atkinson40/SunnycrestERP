"""payroll_week_misc — the misc dollars Susan types on the input sheet.

Revision ID: r250_payroll_week_misc
Revises: r249_dues_eligibility_dates
Create Date: 2026-12-16

James, 2026-12-16: *"Misc $ (e.g. Reilley's commission) is a new per-person
entry Susan makes in the Focus, with a note, audited."*

⚠️ **AN OVERLAY, NOT A COLUMN ON `payroll_week_lines`, AND THE REASON IS
MEASURED.** `payroll_week_lines` ALREADY HAS a `misc_amt` column, so writing
there looks obviously right and is wrong: `import_week` deletes and re-creates
every line for a week (`for stale in list(week.lines): db.delete(stale)`), and
`import_hours` does the same. A figure Susan typed would be destroyed by the
next hours upload for that week, silently, and the input sheet would simply
print a smaller number. Hour corrections are an append-only overlay for exactly
this reason; this follows them.

⚠️ **`superseded_at` IS WHAT "LIVE" MEANS**, as everywhere else in this arc —
decisions, corrections, hours imports. An entry made in error is superseded,
never updated, so the record of what was on the sheet when it was printed
survives the correction.

⚠️ **ONE LIVE ENTRY PER (week, person), ENFORCED BY A PARTIAL UNIQUE INDEX.**
Unlike hour corrections, which ACCUMULATE because two corrections on one day
are two deltas, a misc amount is a single figure for the week: "$3,500
commission". Two live rows would make the sheet's total depend on which one a
reader summed.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = "r250_payroll_week_misc"
down_revision = "r249_dues_eligibility_dates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payroll_week_misc",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("week_end_date", sa.Date(), nullable=False),
        # The Payentry employee number, as everywhere else in this arc.
        sa.Column("emp_id", sa.String(32), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        # ⚠️ REQUIRED. "$3,500" with no note is unreadable six weeks later,
        # which is when anybody asks — the same ruling as a correction's
        # reason, and enforced at the edge as well as here.
        sa.Column("note", sa.String(500), nullable=False),
        sa.Column("entered_by", sa.String(36),
                  sa.ForeignKey("users.id"), nullable=False),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_by", sa.String(36),
                  sa.ForeignKey("payroll_week_misc.id", ondelete="SET NULL"),
                  nullable=True),
    )
    op.create_index("ix_payroll_week_misc_week", "payroll_week_misc",
                    ["tenant_id", "week_end_date"])
    op.execute(text(
        "CREATE UNIQUE INDEX uq_payroll_week_misc_live ON payroll_week_misc "
        "(tenant_id, week_end_date, emp_id) WHERE superseded_at IS NULL"))


def downgrade() -> None:
    op.drop_index("uq_payroll_week_misc_live", table_name="payroll_week_misc")
    op.drop_index("ix_payroll_week_misc_week", table_name="payroll_week_misc")
    op.drop_table("payroll_week_misc")
