"""payroll_weeks.dues_source — where this week's deductions came from.

Revision ID: r248_payroll_week_dues_source
Revises: r247_hours_import_supersedes
Create Date: 2026-12-15

James, 2026-12-15: *"Each week records where its deductions came from: 'Dues
entered from: the workbook / Bridgeable's list', which Susan answers once when
she approves (default: the workbook until she says otherwise)."*

⚠️ **THIS IS THE SWITCH-OVER MARKER, AND IT IS WHAT MAKES THE REGISTER
COMPARISON MEAN TWO DIFFERENT THINGS.** While Payentry is deducting the figures
Sue types from her workbook, a difference against Bridgeable is expected and
carries no decision. The first week Susan enters Bridgeable's own deduction
list, a register that matches to the cent is the proof that Bridgeable is
right — and from then on every difference is real.

⚠️ **NULLABLE, AND NULL IS NOT "WORKBOOK".** NULL means NOBODY WAS ASKED, which
is true of every week approved before this column existed and of every week
imported and not yet approved. It READS as the workbook, because that is what
was happening, and the reading is done in `register_match` where it can be seen
rather than written into the rows by this migration.

CLAUDE.md §5 is explicit that a column added to a populated table may not assert
a value nobody measured, "whether it arrives from a `DEFAULT` or from a literal
in the migration's own data". `'workbook'` is a PLAUSIBLE VALUE — which is
precisely the form of that defect that nothing announces — and backfilling it
would put "Susan answered: the workbook" on weeks she was never shown the
question for. The default belongs in the UI, which pre-selects it, and in the
reader, which treats an unanswered week as a workbook week and says so.
"""
from alembic import op
import sqlalchemy as sa

revision = "r248_payroll_week_dues_source"
down_revision = "r247_hours_import_supersedes"
branch_labels = None
depends_on = None

#: The two answers. Declared in the CHECK so a third cannot arrive by typo —
#: the reader branches on exactly these, and an unrecognised value would fall
#: through to the workbook branch silently.
DUES_SOURCES = ("workbook", "bridgeable_list")


def upgrade() -> None:
    op.add_column(
        "payroll_weeks",
        sa.Column("dues_source", sa.String(32), nullable=True),
    )
    op.create_check_constraint(
        "ck_payroll_week_dues_source",
        "payroll_weeks",
        "dues_source IS NULL OR dues_source IN ('workbook', 'bridgeable_list')",
    )
    op.add_column(
        "payroll_weeks",
        sa.Column("dues_source_set_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_constraint("ck_payroll_week_dues_source", "payroll_weeks",
                       type_="check")
    op.drop_column("payroll_weeks", "dues_source_set_at")
    op.drop_column("payroll_weeks", "dues_source")
