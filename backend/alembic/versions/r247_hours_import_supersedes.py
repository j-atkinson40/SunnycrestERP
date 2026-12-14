"""payroll_hours_imports.superseded_* — a re-imported week has ONE current file.

Revision ID: r247_hours_import_supersedes
Revises: r246_punch_change_ticked
Create Date: 2026-12-14

James, 2026-12-14: *"Re-importing a week counts its hours twice. That's a real
bug… It would happen exactly when a week comes in twice: emailed Monday, then
uploaded again after a correction."*

`import_hours` ADDS `payroll_hours_lines` rows for a re-imported week and never
removes the old ones, and every reader of that table summed all of them. So a
week that arrived twice read as the sum of both files. Measured before the fix
in `test_hours_import_supersedes.py`: 8.00 then 9.00 read back as 17.00.

⚠️ **THE EARLIER IMPORT IS KEPT, NOT DELETED.** Its lines are the only record of
what Payentry printed the first time, and the first rule of this arc is that a
stored figure must be re-derivable from the import. Superseding makes it stop
COUNTING without making it stop EXISTING — the same convention
`PayrollHourCorrection` and `PayrollWeekDecision` already use, so there is one
answer to "what does live mean" rather than three.

### The backfill marks the older ones superseded, and that is measured

⚠️ **A PARTIAL UNIQUE INDEX ON "ONE CURRENT PER WEEK" CANNOT BE CREATED WHILE
TWO ROWS QUALIFY**, so the backfill is not a convenience — the migration fails
without it on any environment where a week arrived twice. Measured on this
machine 2026-12-14: **no week has more than one `employee_hours` import** and
there is one such import in total, so the backfill is a no-op here. It is
written for the environments that are not this one.

The ordering comes from `created_at`, which is data rather than an assumption,
and `superseded_at` takes the SUCCESSOR'S `created_at` — the moment it actually
stopped being current. Not `now()`: that would date every historical supersession
to this migration and make "when did this stop counting" unanswerable.

⚠️ **`source_kind` IS IN THE KEY.** A punch-location import must not supersede an
Employee Hours one; they are different files about the same week and both are
current.
"""
from alembic import op
import sqlalchemy as sa


revision = "r247_hours_import_supersedes"
down_revision = "r246_punch_change_ticked"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payroll_hours_imports",
                  sa.Column("superseded_at", sa.DateTime(timezone=True),
                            nullable=True))
    op.add_column("payroll_hours_imports",
                  sa.Column("superseded_by", sa.String(36),
                            sa.ForeignKey("payroll_hours_imports.id",
                                          ondelete="SET NULL"),
                            nullable=True))

    # ⚠️ Backfill BEFORE the index — see the docstring. Each row that is not the
    # newest for its (tenant, week, kind) is superseded by the next one up, and
    # dated at that successor's own creation.
    op.execute("""
        WITH ordered AS (
            SELECT id, tenant_id, week_end_date, source_kind, created_at,
                   lead(id)         OVER w AS next_id,
                   lead(created_at) OVER w AS next_at
            FROM payroll_hours_imports
            WINDOW w AS (PARTITION BY tenant_id, week_end_date, source_kind
                         ORDER BY created_at, id)
        )
        UPDATE payroll_hours_imports i
           SET superseded_by = o.next_id,
               superseded_at = o.next_at
          FROM ordered o
         WHERE i.id = o.id AND o.next_id IS NOT NULL
    """)

    op.create_index(
        "ix_payroll_hours_import_one_current_per_week",
        "payroll_hours_imports",
        ["tenant_id", "week_end_date", "source_kind"],
        unique=True, postgresql_where=sa.text("superseded_at IS NULL"))


def downgrade() -> None:
    op.drop_index("ix_payroll_hours_import_one_current_per_week",
                  table_name="payroll_hours_imports")
    op.drop_column("payroll_hours_imports", "superseded_by")
    op.drop_column("payroll_hours_imports", "superseded_at")
