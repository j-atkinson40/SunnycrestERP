"""Collapse the doubled comma every register-parsed name carries.

⚠️ **THE PARSE FAULT IS FIXED AT THE SOURCE IN THE SAME CHANGE** —
`register_parser._person_from_rows` no longer appends a second comma to a
surname that already ends in one. This migration repairs the rows written
before that fix. Shipping only the parser fix would leave every existing name
wrong forever; shipping only this would see them rewritten on the next import.

⚠️ **MEASURED ON PRODUCTION 2026-12-19: ALL 30 ROSTER ROWS.** `Baran,, Riley
T`, `Mclaurin,, Karl`, `Staring, Sr.,, Jeffrey S`. Those names are what the
people list, the person pane, every finding and every printed sheet show.

⚠️ **IT COLLAPSES RUNS OF COMMAS ONLY — NEVER EVERY COMMA.** `Staring, Sr.,,
Jeffrey S` must become `Staring, Sr., Jeffrey S`, keeping the suffix's own
comma. A blanket strip would read `Staring Sr. Jeffrey S` and lose the two
halves the format exists to separate.

⚠️ **`payroll_checks.person` IS REPAIRED TOO, AND THAT IS NOT A REWRITE OF
HISTORY.** That column's own note says a register is a historical document and
the name it printed is the name it printed — correct, and this is not a
counter-example. The register printed the surname and the given name on two
lines; `Baran,, Riley T` is OUR rendering of them, never anything Payentry
emitted. Collapsing the run restores what was printed rather than editing it.
"""
from alembic import op
import sqlalchemy as sa

revision = "r252_collapse_doubled_commas_in_names"
down_revision = "r251_department_from_register"
branch_labels = None
depends_on = None

#: ⚠️ Two or more commas, with any spacing between them, become one comma and
#: one space. Anchored on the RUN, so a single comma is never touched.
_RUN = r",(\s*,)+\s*"


def upgrade() -> None:
    conn = op.get_bind()
    for table, column in (("payroll_report_employees", "display_name"),
                          ("payroll_checks", "person")):
        # ⚠️ Idempotent: a name with no run of commas does not match, so a
        # re-run changes nothing. Reported, so the log says what moved rather
        # than only that the migration ran.
        result = conn.execute(sa.text(
            f"UPDATE {table} SET {column} = regexp_replace({column}, :pat, ', ', 'g') "  # noqa: S608
            f"WHERE {column} ~ :pat"
        ), {"pat": _RUN})
        print(f"r252: {table}.{column}: {result.rowcount} row(s) repaired")


def downgrade() -> None:
    # ⚠️ **DELIBERATELY A NO-OP, AND THE REASON IS NOT LAZINESS.** Putting the
    # second comma back would mean guessing which names had one, and every
    # guess would corrupt a name that was always correct — the register has
    # been imported by tenants whose surnames carry no trailing comma. The
    # doubled comma was never a fact about anybody; there is nothing to
    # restore. A downgrade that invents data is worse than one that declines.
    pass
