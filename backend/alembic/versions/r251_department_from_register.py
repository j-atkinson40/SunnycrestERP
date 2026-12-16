"""The department, read off the register and recorded on the roster.

Revision ID: r251_department_from_register
Revises: r250_payroll_week_misc
Create Date: 2026-12-16

James, 2026-12-16: *"The register prints every check under its department.
Take each person's department from that, so everyone is grouped, salaried
people included."*

⚠️ **`payroll_report_employees.dept` EXISTED AND NOTHING EVER WROTE IT.**
Measured read-only on production 2026-12-16: **0 of 30** rows carried one, and
the only `dept=` writes in `app/` were on punch rows. The input sheet could
therefore place only the people who had hours that week — 18 of 25 on week 44 —
and grouped the rest under "Department not recorded".

⚠️ **AND `RegisterCheck.department` WAS DECLARED AND ALWAYS SET TO `None`.**
The parser had the field from its first version and never filled it. The
register prints `Department: (101) Delivery` as a RUNNING SECTION HEADER that
does not repeat per page — measured on the real year register: 262 pages,
headers on 9 of them, seven departments, and once the header is carried
forward **all 1,275 checks have one**.

### What this adds

    payroll_checks.department        the section the check printed under
    payroll_report_employees.dept_source   where the roster's dept came from
    payroll_report_employees.dept_set_at   when

⚠️ **NO BACKFILL, AND THE DEPARTMENTS ARE NOT WRITTEN BY THIS MIGRATION.**
Existing `payroll_checks` rows were parsed before the parser could see the
header, so their department is genuinely unknown — writing one would be
asserting a value nobody measured (§5). They fill in when the register is
re-imported, which James does on his next upload. Until then the roster keeps
whatever it had, which is NULL, and the sheet says so.

⚠️ `dept_source` IS NULLABLE FOR THE SAME REASON: a row whose `dept` is NULL
has no source, and `'register'` on every existing row would claim a provenance
for a value that is not there.
"""
from alembic import op
import sqlalchemy as sa

revision = "r251_department_from_register"
down_revision = "r250_payroll_week_misc"
branch_labels = None
depends_on = None

#: Where a roster department came from. ⚠️ Declared in the CHECK so a third
#: source cannot arrive by typo; the reader branches on exactly these.
DEPT_SOURCES = ("register", "manual")


def upgrade() -> None:
    op.add_column("payroll_checks",
                  sa.Column("department", sa.String(16), nullable=True))
    op.create_index("ix_payroll_check_tenant_dept", "payroll_checks",
                    ["tenant_id", "department"])
    op.add_column("payroll_report_employees",
                  sa.Column("dept_source", sa.String(16), nullable=True))
    op.add_column("payroll_report_employees",
                  sa.Column("dept_set_at", sa.DateTime(timezone=True),
                            nullable=True))
    op.create_check_constraint(
        "ck_payroll_employee_dept_source", "payroll_report_employees",
        "dept_source IS NULL OR dept_source IN ('register', 'manual')")


def downgrade() -> None:
    op.drop_constraint("ck_payroll_employee_dept_source",
                       "payroll_report_employees", type_="check")
    op.drop_column("payroll_report_employees", "dept_set_at")
    op.drop_column("payroll_report_employees", "dept_source")
    op.drop_index("ix_payroll_check_tenant_dept", table_name="payroll_checks")
    op.drop_column("payroll_checks", "department")
