"""payroll_register_imports gets the sha256 of the file it read

⚠️ **"THE SAME IDEMPOTENCY AS THE UPLOAD PATH" WAS TWO DIFFERENT
IDEMPOTENCIES.** `payroll_hours_imports` has carried `file_sha256` since
Payroll 3 — the only reliable way to tell "she uploaded the same file again"
from "she uploaded a corrected file", because the filename cannot and Payentry
regenerates reports with a new timestamp each time. `payroll_register_imports`
had no such column: the register deduplicates per CHECK, on (check number,
check date, employee id), which is a different question. So re-sending the
same register file counted 1,275 duplicate CHECKS and could not say that the
FILE was one it had already read.

Payroll 6 needs the file-level answer, because email re-delivers: a provider
retry, a forwarded copy, or Payentry's own scheduled resend all arrive as the
same bytes, and "a file already imported is counted as a duplicate" has to
mean the file.

⚠️ **NULLABLE, AND NULL MEANS "IMPORTED BEFORE THIS COLUMN EXISTED".** §5: a
column added to a populated table is nullable unless every existing row has
been SHOWN to satisfy a value, and the bytes of past imports are gone — the
register PDF is deliberately not stored (see `PayrollRegisterImport`), so
there is nothing left to hash. Backfilling a digest would require inventing
one. NULL is the honest record that the question was not asked for that row,
and it must stay distinguishable from a digest.

⚠️ **AN INDEX, NOT A UNIQUE CONSTRAINT, AND THAT IS LOAD-BEARING.** The same
register file is DELIBERATELY re-imported: it is how `rates_written` puts pay
rates onto checks that were loaded before the rate writer existed, and the
response reports that count precisely because such an upload inserts zero
checks. A unique constraint on (tenant, file_sha256) would refuse the one
re-upload the product relies on. The digest is recorded and REPORTED as a
duplicate; it never short-circuits the import — which is also exactly what
`import_hours` does with its own digest.

Revision ID: r240_register_import_file_hash
Revises: r239_vacation
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "r240_register_import_file_hash"
down_revision = "r239_vacation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "payroll_register_imports",
        sa.Column("file_sha256", sa.String(length=64), nullable=True),
    )
    # ⚠️ TENANT FIRST. Every lookup is "has THIS tenant seen this file", and a
    # digest-only index would let one tenant's hit answer another's question.
    op.create_index(
        "ix_payroll_register_import_tenant_sha",
        "payroll_register_imports",
        ["tenant_id", "file_sha256"],
    )


def downgrade() -> None:
    op.drop_index("ix_payroll_register_import_tenant_sha",
                  table_name="payroll_register_imports")
    op.drop_column("payroll_register_imports", "file_sha256")
