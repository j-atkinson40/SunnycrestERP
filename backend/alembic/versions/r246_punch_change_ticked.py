"""payroll_punch_changes.ticked_* — Susan ticks each change as she enters it.

Revision ID: r246_punch_change_ticked
Revises: r245_payroll_punch_changes
Create Date: 2026-12-14

The prototype's "Enter in Payentry" card renders each line as a checkbox and
says *"Tick each one as you go."* In the prototype that tick is session state
(`S.payentry[id]`). Here it has to survive a reload, because the whole point of
the card is that Susan works down it over an afternoon and comes back to it —
a tick that vanished would be worse than no tick, since it would read as "not
done yet" for work already done.

⚠️ **TWO COLUMNS, NOT A BOOLEAN.** `ticked_at` carries WHEN and
`ticked_by_user_id` carries WHO, for the same reason every other write in this
arc does: six weeks later "who said this was entered" is the question, and a
boolean cannot answer it. NULL on both means not yet ticked.

⚠️ **NULLABLE, AND NO SERVER DEFAULT.** Every existing row is a change nobody
has ticked — there was no tick to make until this migration. That is the
measured truth rather than a filled column: CLAUDE.md §5 requires "not
established" to stay distinguishable from a measured value, and here the two
coincide only because the table is new.

⚠️ **THE TICK IS NOT THE CHECK.** Ticking records that Susan entered it in
Payentry; whether Payentry then printed what the rule expected is a separate
fact, derived from the next Employee Hours import. A row can be ticked and
still differ, and that is exactly the case worth seeing.
"""
from alembic import op
import sqlalchemy as sa


revision = "r246_punch_change_ticked"
down_revision = "r245_payroll_punch_changes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payroll_punch_changes",
                  sa.Column("ticked_at", sa.DateTime(timezone=True),
                            nullable=True))
    op.add_column("payroll_punch_changes",
                  sa.Column("ticked_by_user_id", sa.String(36),
                            sa.ForeignKey("users.id", ondelete="SET NULL"),
                            nullable=True))


def downgrade() -> None:
    op.drop_column("payroll_punch_changes", "ticked_by_user_id")
    op.drop_column("payroll_punch_changes", "ticked_at")
