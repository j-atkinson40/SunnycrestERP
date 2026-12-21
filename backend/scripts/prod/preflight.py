"""Refuse to run a production query that names a column the database does not have.

⚠️ **THIS EXISTS BECAUSE THE RULE DID NOT WORK.** "Read every identifier from
the database; never type one" is in CLAUDE.md, and on 2026-12-19 it was broken
FOUR TIMES IN ONE SESSION by someone who had read it — three of those after
writing it into their own notes. The rule is correct. Asking a reader to
remember it at the moment they are typing a column name has been measured, and
it fails.

James, 2026-12-21: *"A check that runs every time beats a rule Claude Code has
to remember, and it has already shown it forgets."*

⚠️ **IT COVERS COLUMN NAMES AND NOTHING ELSE, AND THAT BOUNDARY IS THE POINT.**
Of the four slips, two were not columns:

    dues_amount                     column      ← caught here
    values_json as a column         column      ← caught here (it is the
                                                  MODEL's attribute name,
                                                  mapped to `values`)
    rule_set_for                    function    ← NOT caught here
    xmin::text::bigint::xid8::…     cast chain  ← NOT caught here

`information_schema` has nothing to say about a function or a cast. A check
believed to cover "identifiers" while covering only columns would be WORSE than
no check, because it would retire the attention that catches the other two —
the compensating-control shape. So the plain rule stands beside this for
functions, casts, ids and SHAs: quote it from something you ran this session,
or do not use it.

Usage — the preflight comes FIRST, before any query runs:

    from scripts.prod.preflight import connect_readonly, Preflight

    with connect_readonly() as c:
        pf = Preflight(c, "payroll_weeks", "payroll_report_employees")
        pf.show()                      # prints the real columns
        pf.check("payroll_weeks", "status", "calculated_at", "dues_source")
        ...                            # only now may a query be written
"""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager

from sqlalchemy import create_engine, text


class ConstructedIdentifier(Exception):
    """A column was named that the database does not have."""


class NotReadOnly(Exception):
    """The positive control failed: this connection can write."""


@contextmanager
def connect_readonly():
    """A connection that CANNOT write, proven by a write that must fail.

    ⚠️ **THE CONTROL IS AN UPDATE THAT RAISES, SET AT CONNECTION START.** Canon,
    2026-12-19: a `SHOW default_transaction_read_only` that agrees with you is
    not proof. It was measured not to be, twice — `CREATE TEMP TABLE` is
    permitted in a read-only transaction, and `SET default_transaction_read_only
    = on` issued through an engine whose transaction had already begun reported
    `on` while an UPDATE succeeded. Only `connect_args` works, and only a write
    that raises proves it.
    """
    url = os.environ["DATABASE_URL"].replace("postgres://", "postgresql://", 1)
    eng = create_engine(
        url, connect_args={"options": "-c default_transaction_read_only=on"})
    with eng.connect() as c:
        try:
            c.execute(text("UPDATE companies SET name = name WHERE 1 = 0"))
        except Exception as exc:          # noqa: BLE001 — any failure is read here
            if "read-only" not in str(exc).lower():
                raise NotReadOnly(
                    f"the control failed for an unrelated reason, so it proves "
                    f"nothing: {exc}") from exc
            c.rollback()
        else:
            raise NotReadOnly(
                "an UPDATE SUCCEEDED on this connection. It is not read-only; "
                "nothing read through it may be trusted as a read-only check.")
        print("control ok: an UPDATE raised read-only on this connection")
        yield c


class Preflight:
    """The real columns of the tables a script is about to touch."""

    def __init__(self, conn, *tables: str):
        self.conn = conn
        self.columns: dict[str, list[str]] = {}
        for t in tables:
            rows = conn.execute(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = :t ORDER BY ordinal_position"
            ), {"t": t}).fetchall()
            # ⚠️ An absent table is a FINDING, not an empty column list. An
            # empty list would make every `check` on it pass vacuously, which
            # is the blind-instrument shape this whole file exists to avoid.
            if not rows:
                raise ConstructedIdentifier(
                    f"no table named {t!r} in this database. Either the name "
                    f"is constructed, or you are connected to the wrong one.")
            self.columns[t] = [r[0] for r in rows]

    def show(self) -> None:
        for t, cols in self.columns.items():
            print(f"\n{t}:")
            for c in cols:
                print(f"    {c}")
        print()

    def check(self, table: str, *names: str) -> None:
        """Raise unless every name is a real column of `table`.

        ⚠️ Call this BEFORE writing the query, not after it fails. The whole
        value is that a constructed name dies at the top with the real columns
        beside it, rather than eleven frames into a traceback.
        """
        if table not in self.columns:
            raise ConstructedIdentifier(
                f"{table!r} was not declared to Preflight(...). Declare every "
                f"table the script touches, or the check cannot see it.")
        real = self.columns[table]
        missing = [n for n in names if n not in real]
        if missing:
            raise ConstructedIdentifier(
                f"{table}: no such column(s) {missing}. "
                f"The real columns are: {real}")

    def one(self, table: str, name: str) -> str:
        """Check a single column and return it, so it can be interpolated.

        Using this makes the quoting mechanical: the name in the query IS the
        name the database returned, because it came back out of this call.
        """
        self.check(table, name)
        return name


def main() -> int:
    """Print the columns of the tables named on the command line."""
    if len(sys.argv) < 2:
        print(__doc__)
        print("usage: python -m scripts.prod.preflight <table> [<table> ...]")
        return 2
    with connect_readonly() as c:
        Preflight(c, *sys.argv[1:]).show()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
