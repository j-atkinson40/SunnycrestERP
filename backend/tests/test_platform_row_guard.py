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

from tests._platform_rows import (
    describe_drift,
    platform_tables,
    row_map,
    seed_fixed_point_drift,
)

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


def test_the_offender_list_is_empty_and_stays_empty():
    """Control 7: there is nowhere left to park a module that moves platform rows.

    James, 2026-12-11: "bring the count to zero". Both modules that genuinely
    mishandled platform rows are fixed rather than listed —
    `test_focus_compositions` owns a slug prefix, and
    `test_admin_visual_editor_widgets` removes exactly the rows it created. A
    new offender now FAILS; raising this ceiling is what this test refuses.
    """
    from tests.conftest import _KNOWN_PLATFORM_OFFENDERS

    OFFENDER_CEILING = 0
    assert len(_KNOWN_PLATFORM_OFFENDERS) <= OFFENDER_CEILING, (
        f"_KNOWN_PLATFORM_OFFENDERS has {len(_KNOWN_PLATFORM_OFFENDERS)} "
        f"entries (ceiling {OFFENDER_CEILING}): "
        f"{sorted(_KNOWN_PLATFORM_OFFENDERS)}. A module that moves rows every "
        "tenant reads gets FIXED — tests/_edge_panel_scope.py and "
        "tests/_focus_scope.py are the two worked examples. This list going "
        "back above zero needs James's ruling, not a commit."
    )


def test_seed_subject_modules_actually_run_a_seed():
    """Control 8: the seed-subject category cannot be used as a dumping ground.

    ⚠️ THIS IS THE CONTROL THAT MAKES THE CATEGORY HONEST. Six modules are
    allowed to write platform rows because running a canonical seed IS their
    subject. That claim is checkable: every one must import a `scripts.seed_*`
    module. A suite with merely untidy cleanup cannot satisfy it.

    ⚠️ AND THE GATE WAS VERIFIED TO DISCRIMINATE RATHER THAN ASSUMED TO. The
    two modules fixed in this PR move platform rows and import NO seed, so the
    criterion splits the eight measured modules exactly 6/2. A gate that
    admitted everything it was pointed at would be no gate; this one is
    asserted in both directions below.
    """
    import re
    from pathlib import Path

    from tests.conftest import _PLATFORM_SEED_SUBJECT_MODULES

    SEED_SUBJECT_CEILING = 6  # modules, not tables
    assert len(_PLATFORM_SEED_SUBJECT_MODULES) <= SEED_SUBJECT_CEILING, (
        f"the seed-subject list grew to "
        f"{len(_PLATFORM_SEED_SUBJECT_MODULES)} (ceiling "
        f"{SEED_SUBJECT_CEILING}). It may only shrink."
    )
    # NON-ZERO: there is something to have checked.
    assert len(_PLATFORM_SEED_SUBJECT_MODULES) > 0

    tests_dir = Path(__file__).parent
    imports_a_seed = re.compile(r"(?:from|import)\s+scripts\.seed_[a-z0-9_]+")

    for name, (tables, reseed) in _PLATFORM_SEED_SUBJECT_MODULES.items():
        path = tests_dir / f"{name}.py"
        assert path.exists(), f"{name} is listed but does not exist"
        assert imports_a_seed.search(path.read_text()), (
            f"{name} is declared a seed-subject module but imports no "
            "scripts.seed_* module. Then writing platform rows is not its "
            "subject, and it belongs in neither this list nor the offender "
            "list — it belongs fixed."
        )
        # Scoped per table, so a seed test cannot roam the platform surface.
        assert tables, (
            f"{name} is listed with an EMPTY table set, which permits "
            "everything"
        )
        # ⚠️ AND IT MUST NAME THE SEED IT WRITES THROUGH (James's condition,
        # 2026-12-11). Without a reseed there is nothing to compare the
        # post-module state against, and the entry would be a bare exemption.
        assert callable(reseed), (
            f"{name} declares no canonical seed to re-run, so the guard "
            "cannot check its rows are seed-shaped"
        )

    # THE OTHER DIRECTION: the two modules fixed in this PR move platform rows
    # and import no seed, so they could not have been parked here. If either
    # ever acquires a seed import, this stops being evidence and the split has
    # to be re-measured.
    for fixed in (
        "test_focus_compositions",
        "test_admin_visual_editor_widgets",
    ):
        assert fixed not in _PLATFORM_SEED_SUBJECT_MODULES
        assert not imports_a_seed.search(
            (tests_dir / f"{fixed}.py").read_text()
        ), (
            f"{fixed} now imports a seed script, which means the behavioural "
            "gate no longer separates it from the seed-subject modules. "
            "Re-measure the split before trusting that category."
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


def test_a_row_written_outside_the_seed_is_caught():
    """Control 9: the seed fixed-point check fires on a non-seed write.

    James's condition on the seed-subject category, 2026-12-11: those suites
    "may change platform rows only by running the canonical seed, and the guard
    asserts the post-module state equals a fresh seed's state". That assertion
    is `seed_fixed_point_drift`, and an assertion nobody has seen fail is
    documentation (CLAUDE.md §11).

    The reseed here is a STUB that writes a known row, standing in for a
    canonical seed. Using a real seed would make the control depend on that
    seed's idempotence, which is a different claim; what is under test is
    whether the comparison NOTICES a row the seed disagrees with.
    """
    from app.database import SessionLocal

    tables = platform_tables()
    assert tables is not None
    watched = [(t, pk) for (t, pk) in tables if t == "feature_flags"]
    assert watched, "feature_flags is not in the platform surface"

    db = SessionLocal()
    try:
        # A row the "seed" did not write, sitting in a watched table.
        rogue = _insert_probe_flag(db, f"{_PROBE_KEY_PREFIX}rogue")
        try:
            created: list[str] = []

            def _reseed_that_corrects() -> None:
                # Stands in for a canonical seed that reasserts its own rows:
                # it writes one, and in doing so disagrees with what is there.
                created.append(
                    _insert_probe_flag(db, f"{_PROBE_KEY_PREFIX}reseeded")
                )

            drift = seed_fixed_point_drift(watched, _reseed_that_corrects)
            # NON-ZERO: the stub really ran and really wrote.
            assert len(created) == 1
            assert drift is not None, (
                "the fixed-point check did not notice a row the seed wrote "
                "over the top — then a seed-subject module could leave "
                "anything behind and stay excused"
            )
            assert "feature_flags" in drift
            for flag_id in created:
                assert _delete_probe_flag(db, flag_id) == 1
        finally:
            _delete_probe_flag(db, rogue)

        # THE OTHER DIRECTION: a seed that changes nothing reports nothing, so
        # the check is not simply always-positive.
        quiet = seed_fixed_point_drift(watched, lambda: None)
        assert quiet is None
    finally:
        db.close()


def test_a_raising_seed_is_a_finding_not_a_silence():
    """Control 10: if the canonical seed cannot run, that IS the finding.

    A reseed that raises must not be swallowed into a pass — that would be the
    monitor-whose-failure-mode-is-silence shape in CLAUDE.md §11.
    """
    tables = platform_tables()
    assert tables is not None
    watched = [(t, pk) for (t, pk) in tables if t == "feature_flags"]

    def _boom() -> None:
        raise RuntimeError("the seed could not run")

    drift = seed_fixed_point_drift(watched, _boom)
    assert drift is not None
    assert "RuntimeError" in drift and "could not run" in drift
