"""payroll_report_employees: probation end and dues card signed.

Revision ID: r249_dues_eligibility_dates
Revises: r248_payroll_week_dues_source
Create Date: 2026-12-15

James, 2026-12-15: *"Dues only for someone who is a union member that week,
past probation and with a signed dues card."* The roster could express the
first and not the other two: it carries `is_union_member` and
`union_join_date` and nothing about probation or the card.

⚠️ **BOTH NULLABLE, AND NULL DOES NOT BLOCK DUES.** NULL means nobody
established the fact. It is NOT "still on probation" and NOT "never signed" —
and it is the state EVERY row is in today, because neither has ever been
recorded for anybody. A migration that wrote a probation end or an unsigned
card onto thirty existing people would be asserting something nobody measured,
which §5 forbids in terms; and because both are plausible values, nothing
afterwards would have looked wrong.

So the gate in `dues_eligibility` reads "where recorded", which is James's own
qualifier, and these columns let the fact be recorded when somebody knows it.
Until then the rule that bites is `is_union_member`, which is NOT NULL, is set
from the register's own Union deductions, and is the one that was being
ignored.
"""
from alembic import op
import sqlalchemy as sa

revision = "r249_dues_eligibility_dates"
down_revision = "r248_payroll_week_dues_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "payroll_report_employees",
        sa.Column("probation_end_date", sa.Date(), nullable=True),
    )
    op.add_column(
        "payroll_report_employees",
        sa.Column("dues_card_signed_date", sa.Date(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("payroll_report_employees", "dues_card_signed_date")
    op.drop_column("payroll_report_employees", "probation_end_date")
