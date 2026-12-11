"""The PLATFORM ROW guard's own positive controls.

Ruled 2026-12-09 (James): platform-level tables get a before/after check on
every test module, failing loudly with the module named. The guard asserts an
ABSENCE — "nothing moved" — and CLAUDE.md §11 is explicit that an absence looks
identical whether the instrument works or not. So every part of it gets a
control that reads a NON-ZERO value.

⚠️ THE GUARD REPORTS TWO FINDINGS, AND THEY ARE NOT THE SAME DEFECT:

    DESTROYED   a row that existed before the module is gone or altered.
                Every tenant reads these rows; this is the hazard James named.
    LITTER      a row the module inserted and left behind. Real, lesser, and
                ratcheted rather than hard-failed.

Controls below prove each one fires on its own shape, that neither is reported
for the other's shape, and that an EQUAL-SIZED SWAP — the case a row count
cannot see at all — reports both.

⚠️ This module commits to ``feature_flags``, a platform-level table, and is
therefore watched by the very guard it tests. It removes every probe row it
creates, so it reads clean — which is a further control: if the restore were
wrong, this module would be named by its own guard.
"""

from __future__ import annotations

import uuid

from sqlalchemy import text

from tests._platform_rows import describe_drift, platform_tables, row_map

_PROBE_KEY_PREFIX = "platform_row_guard_probe_"


def _insert_probe_flag(db, key: str) -> str:
    flag_id = str(uuid.uuid4())
    db.execute(
        text(
            "INSERT INTO feature_flags (id, key, name, category, "
            "default_enabled, is_global) VALUES "
            "(:id, :key, :name, 'general', false, false)"
        ),
        {"id": flag_id, "key": key, "name": "platform row guard probe"},
    )
    db.commit()
    return flag_id


def _delete_probe_flag(db, flag_id: str) -> int:
    result = db.execute(
        text("DELETE FROM feature_flags WHERE id = :id"), {"id": flag_id}
    )
    db.commit()
    return result.rowcount


def test_classification_selects_the_platform_surface_and_nothing_else():
    """Control 1: the population is right at both edges.

    The literal predicate in the ruling — "no tenant column" — selects 111 of
    530 tables, and ~70 of those are transitively tenant-scoped: order lines,
    invoice lines, task details and the like carry no tenant column and belong
    to a tenant through their parent. Guarding those would fire on every suite
    that writes an order, so `_classify` walks the FK graph instead.
    """
    tables = platform_tables()
    assert tables is not None, "no database in this run"
    names = {t for t, _ in tables}

    # NON-ZERO: a real set, so the assertions below are not vacuous.
    assert len(names) > 10, f"suspiciously small platform surface: {names}"

    # IN: no tenant owns an edge-panel template — the table the ruling named.
    assert "edge_panel_templates" in names
    # OUT: no tenant column, but owned by a tenant through the parent order.
    assert "sales_order_lines" not in names
    assert "invoice_lines" not in names
    # OUT: companies IS the tenant table.
    assert "companies" not in names


def test_a_deleted_pre_existing_row_is_reported_as_destroyed():
    """Control 2: the hazard itself — a row that was there and is now gone."""
    from app.database import SessionLocal

    tables = platform_tables()
    assert tables is not None
    db = SessionLocal()
    try:
        # Create it and commit FIRST, so it is "pre-existing" for the snapshot.
        flag_id = _insert_probe_flag(db, f"{_PROBE_KEY_PREFIX}destroy")
        before = row_map(tables)
        assert before is not None
        # NON-ZERO: the row really is in the snapshot the guard will compare.
        assert sum(1 for (t, _pk) in before if t == "feature_flags") > 0

        assert _delete_probe_flag(db, flag_id) == 1
        after = row_map(tables)
        assert after is not None

        destroyed, added, touched = describe_drift(before, after)
        assert destroyed is not None, "the guard missed a deleted platform row"
        assert "feature_flags" in destroyed
        assert "1 DELETED" in destroyed
        # A deletion is not litter.
        assert added is None
        # The table set the ratchet compares against is populated.
        assert touched == frozenset({"feature_flags"})
    finally:
        db.close()


def test_an_altered_pre_existing_row_is_reported_as_destroyed():
    """Control 3: mutation in place, with the row count unchanged.

    This is the shape the edge-panel suites would have left behind had the fix
    been a narrower DELETE instead of a distinct panel key: `create_template`
    deactivates the prior row at a tuple, so the seeded template survives with
    `is_active = false` and every count intact. A count-based guard reports
    that run clean; the resolve endpoint still 404s for every tenant.
    """
    from app.database import SessionLocal

    tables = platform_tables()
    assert tables is not None
    db = SessionLocal()
    try:
        flag_id = _insert_probe_flag(db, f"{_PROBE_KEY_PREFIX}alter")
        try:
            before = row_map(tables)
            assert before is not None
            n_before = sum(1 for (t, _pk) in before if t == "feature_flags")

            touched = db.execute(
                text(
                    "UPDATE feature_flags SET default_enabled = true "
                    "WHERE id = :id"
                ),
                {"id": flag_id},
            )
            db.commit()
            # NON-ZERO: the update really landed.
            assert touched.rowcount == 1

            after = row_map(tables)
            assert after is not None
            # The count is identical, and so is the key set.
            assert sum(1 for (t, _pk) in after if t == "feature_flags") == n_before

            destroyed, added, touched = describe_drift(before, after)
            assert destroyed is not None, (
                "the guard missed a row altered in place — it is comparing "
                "counts or keys, not whole rows, and a deactivated platform "
                "template is invisible to it"
            )
            assert "1 ALTERED" in destroyed
            assert added is None
        finally:
            assert _delete_probe_flag(db, flag_id) == 1
    finally:
        db.close()


def test_an_added_row_is_reported_as_litter_not_destruction():
    """Control 4: an insert left behind is litter, and is NOT destruction.

    The distinction is load-bearing: if adding a row read as destruction, the
    guard would fire on every suite that inserts a job-log record with the same
    severity as deleting a seeded template, and a guard that cannot tell those
    apart is one that gets switched off.
    """
    from app.database import SessionLocal

    tables = platform_tables()
    assert tables is not None
    db = SessionLocal()
    try:
        before = row_map(tables)
        assert before is not None

        flag_id = _insert_probe_flag(db, f"{_PROBE_KEY_PREFIX}litter")
        try:
            after = row_map(tables)
            assert after is not None

            destroyed, added, touched = describe_drift(before, after)
            assert added is not None, "the guard missed an added platform row"
            assert "feature_flags" in added
            assert "1 left behind" in added
            # Nothing pre-existing moved.
            assert destroyed is None
        finally:
            assert _delete_probe_flag(db, flag_id) == 1
    finally:
        db.close()


def test_an_equal_sized_swap_reports_both():
    """Control 5: the case a row count cannot see at all.

    One row out, one row in. The count is identical on both sides. A guard
    built on "the same row count before and after" — which is what the ruling
    literally asked for — reports this clean.
    """
    from app.database import SessionLocal

    tables = platform_tables()
    assert tables is not None
    db = SessionLocal()
    try:
        first_id = _insert_probe_flag(db, f"{_PROBE_KEY_PREFIX}swap_a")
        before = row_map(tables)
        assert before is not None
        n_before = sum(1 for (t, _pk) in before if t == "feature_flags")

        assert _delete_probe_flag(db, first_id) == 1
        second_id = _insert_probe_flag(db, f"{_PROBE_KEY_PREFIX}swap_b")
        try:
            after = row_map(tables)
            assert after is not None
            # THE COUNT IS UNCHANGED — this is the blind spot being covered.
            assert sum(1 for (t, _pk) in after if t == "feature_flags") == n_before

            destroyed, added, touched = describe_drift(before, after)
            assert destroyed is not None, (
                "the guard missed an equal-sized swap's destroyed half"
            )
            assert "1 DELETED" in destroyed
            assert added is not None, (
                "the guard missed an equal-sized swap's added half"
            )
            assert "1 left behind" in added
        finally:
            assert _delete_probe_flag(db, second_id) == 1
    finally:
        db.close()


def test_nothing_moved_reports_nothing():
    """Control 6: the guard's silence is informative rather than constant.

    Every control above reads a non-zero finding. This one proves the other
    direction — that an unchanged database produces no finding — so a green
    run is evidence rather than the guard's only possible output.
    """
    from app.database import SessionLocal

    tables = platform_tables()
    assert tables is not None
    db = SessionLocal()
    try:
        # ⚠️ A ROW IS CREATED FIRST RATHER THAN ASSUMED. CI runs migrations
        # with no seeds, so the platform surface can legitimately be empty
        # there — and "no drift over zero rows" is the vacuous pass this
        # control exists to rule out.
        flag_id = _insert_probe_flag(db, f"{_PROBE_KEY_PREFIX}quiet")
        try:
            snapshot = row_map(tables)
            assert snapshot is not None
            # NON-ZERO: there is something to have noticed.
            assert len(snapshot) > 0
            assert describe_drift(snapshot, snapshot) == (
                None,
                None,
                frozenset(),
            )
        finally:
            assert _delete_probe_flag(db, flag_id) == 1
    finally:
        db.close()


def test_the_known_offender_list_is_a_ratchet():
    """Control 7: the allowlist cannot quietly grow, and is not blanket.

    CLAUDE.md §11: "a manifest maintained by adding what passes converges on
    covering only what passes." The list exists so the channel can be GREEN
    while a measured backlog is worked off — the alternative is a suite that
    is "green except for seven", which is a channel that cannot report an
    eighth.

    Lowering the ceiling as modules are fixed is the point; raising it is what
    this test refuses.
    """
    from tests.conftest import (
        _KNOWN_PLATFORM_OFFENDERS,
        _PLATFORM_GUARD_EXEMPT_TABLES,
    )

    # 7 -> 8 and 5 -> 6 on 2026-12-11: `test_platform_tax_rates`, measured
    # by CI on a database a dev box cannot reproduce. The ratchet growing is
    # meant to be visible and reasoned, and the reason is at the entry.
    MODULE_CEILING = 8
    TABLE_CEILING = 6

    assert len(_KNOWN_PLATFORM_OFFENDERS) <= MODULE_CEILING, (
        f"_KNOWN_PLATFORM_OFFENDERS grew to "
        f"{len(_KNOWN_PLATFORM_OFFENDERS)} (ceiling {MODULE_CEILING}). A "
        "module that moves rows every tenant reads gets FIXED. If one "
        "genuinely cannot be fixed yet, lower this ceiling in the same commit "
        "that raises the list, and say why in STATE."
    )

    tables = set()
    for name, allowed in _KNOWN_PLATFORM_OFFENDERS.items():
        # NOT BLANKET: every entry names the tables it permits, so a listed
        # module that starts touching a new platform table still fails.
        assert allowed, (
            f"{name} is listed with an EMPTY table set, which permits "
            "everything — that is an exemption, not a ratchet entry"
        )
        tables |= set(allowed)

    assert len(tables) <= TABLE_CEILING, (
        f"the known-offender tables grew to {sorted(tables)} "
        f"(ceiling {TABLE_CEILING})"
    )

    # The exemption is one table with its own instrument, not an escape hatch.
    assert _PLATFORM_GUARD_EXEMPT_TABLES == frozenset(
        {"platform_users", "job_runs"}
    ), (
        "the exempt-table set changed. platform_users is exempt because "
        "_platform_user_run_tripwire + _platform_user_run_teardown already own "
        "it at session scope; job_runs is the scheduler's own run log, where "
        "appending a row and updating its status is what triggering a job "
        "does. Anything else added here is a table with NO instrument "
        "watching it, and needs its own measured reason in conftest."
    )


def test_the_exemption_does_not_hide_other_tables():
    """Control 8: exempting platform_users does not blind the rest.

    A set-subtraction bug here would silently shrink the watched surface, and
    the guard would go green by watching less — the denominator failure
    CLAUDE.md §11 names. This asserts the watched surface still contains the
    table the ruling was about.
    """
    from tests.conftest import _PLATFORM_GUARD_EXEMPT_TABLES

    tables = platform_tables()
    assert tables is not None
    watched = {
        t for (t, _pk) in tables if t not in _PLATFORM_GUARD_EXEMPT_TABLES
    }
    # NON-ZERO, and specifically still watching the ruling's table.
    assert "edge_panel_templates" in watched
    assert "focus_templates" in watched
    assert "widget_definitions" in watched
    assert len(watched) == len(tables) - len(_PLATFORM_GUARD_EXEMPT_TABLES), (
        "the watched surface should be every platform table minus the exempt "
        f"ones; it is {len(watched)} of {len(tables)}"
    )
