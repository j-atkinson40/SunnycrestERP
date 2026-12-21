"""The doubled-comma repair, exercised against a real database.

⚠️ **THE PATTERN IS TESTED THROUGH POSTGRES, NOT THROUGH PYTHON'S `re`.** The
migration runs `regexp_replace` server-side, and POSIX regex is not Python
regex. A test that proved the pattern in Python would be testing a different
engine from the one that does the work — the fixtures-modelled-on-the-
implementation shape, one layer down.
"""
from __future__ import annotations

import importlib.util
import pathlib
import uuid

import pytest
from sqlalchemy import text

from app.database import SessionLocal

# ⚠️ **THE PATTERN IS IMPORTED FROM THE MIGRATION, NEVER RETYPED HERE.**
# `alembic/versions/` is not a package, so it loads by path. A copy of the
# regex in this file would be a test of a second pattern that happens to look
# like the first — and the one that ships would be untested.
_MIGRATION = pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions" \
    / "r252_collapse_doubled_commas_in_names.py"
_spec = importlib.util.spec_from_file_location("_r252", _MIGRATION)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
_RUN = _mod._RUN


@pytest.fixture()
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


CASES = [
    # (what the parser wrote, what it should read)
    ("Baran,, Riley T", "Baran, Riley T"),
    ("Mclaurin,, Karl", "Mclaurin, Karl"),
    # ⚠️ The suffix keeps its own comma. This is the case that forbids a
    # blanket strip, and it is a real production name.
    ("Staring, Sr.,, Jeffrey S", "Staring, Sr., Jeffrey S"),
    # Already correct — must pass through untouched, which is what makes the
    # migration idempotent and safe for tenants whose register never doubled.
    ("Sanchez Jr, Roberto", "Sanchez Jr, Roberto"),
    ("Leopardi, Mariesa E", "Leopardi, Mariesa E"),
    # No comma at all.
    ("Cher", "Cher"),
    # Three in a row, and odd spacing, both collapse to one.
    ("Odd,,, Name", "Odd, Name"),
    ("Spaced, , Name", "Spaced, Name"),
]


@pytest.mark.parametrize("before,after", CASES)
def test_postgres_collapses_runs_but_never_a_single_comma(db, before, after):
    got = db.execute(text("SELECT regexp_replace(:s, :pat, ', ', 'g')"),
                     {"s": before, "pat": _RUN}).scalar()
    assert got == after


@pytest.mark.parametrize("before,after", CASES)
def test_running_it_twice_changes_nothing_the_second_time(db, before, after):
    once = db.execute(text("SELECT regexp_replace(:s, :pat, ', ', 'g')"),
                      {"s": before, "pat": _RUN}).scalar()
    twice = db.execute(text("SELECT regexp_replace(:s, :pat, ', ', 'g')"),
                       {"s": once, "pat": _RUN}).scalar()
    assert once == twice == after


def test_the_WHERE_clause_selects_only_rows_that_need_it(db):
    """⚠️ **THE MIGRATION'S OWN FILTER, NOT JUST ITS REPLACEMENT.** It updates
    `WHERE column ~ pattern`. If that matched everything, every name in every
    tenant would be rewritten — same bytes, but every row's `updated_at` and
    `xmin` would move, and the repair would stop being reportable as a count.
    """
    matches = db.execute(text(
        "SELECT s, s ~ :pat FROM (VALUES "
        "('Baran,, Riley T'), ('Sanchez Jr, Roberto'), ('Cher'), "
        "('Staring, Sr.,, Jeffrey S')) AS v(s)"
    ), {"pat": _RUN}).fetchall()
    got = {s: hit for s, hit in matches}
    assert got["Baran,, Riley T"] is True
    assert got["Staring, Sr.,, Jeffrey S"] is True
    assert got["Sanchez Jr, Roberto"] is False
    assert got["Cher"] is False


def test_it_runs_against_real_rows_and_reports_what_it_moved(db):
    """End to end on actual rows, rolled back.

    ⚠️ Asserts a NON-ZERO count. "0 rows repaired" is what a correct migration
    says on clean data AND what a broken pattern says on dirty data; only a
    seeded dirty row can tell them apart.
    """
    tid = db.execute(text("SELECT id FROM companies LIMIT 1")).scalar()
    assert tid, "this test needs a tenant to exist"
    rid = str(uuid.uuid4())
    db.execute(text(
        "INSERT INTO payroll_report_employees "
        "(id, tenant_id, payentry_file_number, display_name) "
        "VALUES (:i, :t, :f, :n)"
    ), {"i": rid, "t": tid, "f": f"R252-{rid[:8]}", "n": "Testcase,, A B"})

    n = db.execute(text(
        "UPDATE payroll_report_employees "
        "SET display_name = regexp_replace(display_name, :pat, ', ', 'g') "
        "WHERE display_name ~ :pat"
    ), {"pat": _RUN}).rowcount
    assert n >= 1, "the seeded dirty row was not matched"

    got = db.execute(text(
        "SELECT display_name FROM payroll_report_employees WHERE id = :i"
    ), {"i": rid}).scalar()
    assert got == "Testcase, A B"
    db.rollback()
