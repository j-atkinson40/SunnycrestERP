"""The column preflight, tested against the four real slips it exists for.

⚠️ **THE CASES ARE NOT INVENTED.** Every name here was typed against production
on 2026-12-19 by someone who had read the rule forbidding it. Two are columns
and are caught; two are not columns and are NOT caught, and that boundary is
asserted as hard as the catching is — a check believed to cover "identifiers"
while covering only columns would retire the attention that catches the rest.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

from app.database import SessionLocal
from scripts.prod.preflight import ConstructedIdentifier, Preflight


@pytest.fixture(scope="module")
def conn():
    s = SessionLocal()
    try:
        yield s.connection()
    finally:
        s.rollback()
        s.close()


def test_it_reads_the_real_columns(conn):
    pf = Preflight(conn, "payroll_week_results")
    # ⚠️ Read from the database here too, rather than typed into the assertion
    # — a test that hard-codes the answer is making the same claim the code is.
    real = [r[0] for r in conn.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'payroll_week_results' ORDER BY ordinal_position"
    )).fetchall()]
    assert pf.columns["payroll_week_results"] == real
    assert real, "the control: this table must actually have columns"


def test_it_catches_dues_amount(conn):
    """⚠️ SLIP 1, VERBATIM. `payroll_week_results` has no `dues_amount`; the
    figures live in `values`. This died eleven frames into a traceback."""
    pf = Preflight(conn, "payroll_week_results")
    with pytest.raises(ConstructedIdentifier) as e:
        pf.check("payroll_week_results", "dues_amount")
    # The real columns must be IN the message — the whole point is that the
    # answer arrives with the refusal, not after another round trip.
    assert "values" in str(e.value)


def test_it_catches_the_models_attribute_name_used_as_a_column(conn):
    """⚠️ SLIP 2, VERBATIM, AND THE SUBTLER ONE. The model declares
    `values_json: Mapped[dict] = mapped_column("values", JSON)` — an attribute
    alias, because `values` collides with `Mapping.values`. Reading the
    attribute name off the model and using it as a column fails, and I then
    called the mismatch model/DB drift before checking. It is not drift."""
    pf = Preflight(conn, "payroll_week_results")
    with pytest.raises(ConstructedIdentifier):
        pf.check("payroll_week_results", "values_json")
    pf.check("payroll_week_results", "values")      # the real one passes


def test_a_missing_table_is_a_finding_not_an_empty_list(conn):
    """⚠️ **THE BLIND-INSTRUMENT GUARD.** If an absent table yielded an empty
    column list, every `check` against it would pass vacuously — a green that
    means the instrument never looked. That is the shape this whole file is
    written against, so it must not be the shape of the file itself."""
    with pytest.raises(ConstructedIdentifier) as e:
        Preflight(conn, "payroll_weeks_typo")
    assert "no table named" in str(e.value)


def test_an_undeclared_table_is_refused_rather_than_assumed(conn):
    pf = Preflight(conn, "payroll_weeks")
    with pytest.raises(ConstructedIdentifier) as e:
        pf.check("payroll_checks", "emp_id")        # real column, undeclared table
    assert "was not declared" in str(e.value)


def test_one_returns_the_name_so_quoting_is_mechanical(conn):
    """The name in the query IS the name the database returned, because it
    came back out of this call rather than off a keyboard."""
    pf = Preflight(conn, "payroll_weeks")
    assert pf.one("payroll_weeks", "dues_source") == "dues_source"
    with pytest.raises(ConstructedIdentifier):
        pf.one("payroll_weeks", "dues_source_name")


def test_IT_DOES_NOT_CATCH_A_FUNCTION_OR_A_CAST(conn):
    """⚠️ **ASSERTED, BECAUSE THE BOUNDARY IS LOAD-BEARING.**

    Two of the four slips were not columns:

        rule_set_for                   a function name that does not exist
        xmin::text::bigint::xid8::…    an invented cast chain

    `information_schema.columns` has nothing to say about either, and this
    check cannot see them. If somebody later believes the preflight covers
    "identifiers", the plain rule gets dropped and those two come straight
    back. So the gap is pinned here rather than left to be discovered.
    """
    pf = Preflight(conn, "payroll_report_employees")
    # `xmin` IS a real system column and is not in information_schema at all,
    # so the preflight would reject it even though it is valid SQL — it is a
    # column check, not a SQL checker, in both directions.
    with pytest.raises(ConstructedIdentifier):
        pf.check("payroll_report_employees", "xmin")
    # And nothing anywhere in this module inspects functions.
    assert not hasattr(pf, "check_function")
    assert not hasattr(pf, "functions")
