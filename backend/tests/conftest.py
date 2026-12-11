"""Shared test plumbing.

THE COMPANY-LITTER TRIPWIRE (map-performance arc, 2026-07-20 — the
class killer). Test suites without teardown left 515 synthetic
companies on dev; their nightly fan-out and months of churn bloated the
database to 7.3 GB and slowed every map page. The generalized purge
removed them once — this tripwire keeps the class dead:

The whole pytest session FAILS if it ends with more `companies` rows
than it started with. A suite that creates a company must tear it down
(module-fixture teardown runs even when its tests fail — see the S&O
pin suites for the pattern). Set BRIDGEABLE_ALLOW_COMPANY_LITTER=1 to
bypass deliberately (e.g. a seed-authoring session that MEANS to keep
rows).

RATCHET CONVENTION (Accounting Substrate Arc, 2026-07-29). This is a
ratchet, not a courtesy: the net company count per session can only
stay flat or SHRINK. Every NEW test file that creates a company MUST
tear its own companies down in a module-scoped teardown fixture (the
`_cleanup_test_workflows`-style pattern in
test_workflow_scheduler_pair_isolation.py). "The other files already
leak" is never a licence to add another leaker — the debt has a
direction (down), and the offender set is meant to be enumerated and
drained (routed to S-6 test-hygiene), not grown. Its signal is only as
good as the baseline; pre-existing leakers keep it red, which is
exactly why new files must not add to the pile.

⚠️ CORRECTED 2026-08-16 — this said "CI's backend job runs imports +
migration-heads + `alembic upgrade` only — it does NOT run pytest, so
this tripwire is a LOCAL guardrail." That is FALSE and was believed
while acting on it. `.github/workflows/ci.yml` runs
`python -m pytest $(… ci_gate.txt …)` against a fresh Postgres, which
is how three seed-dependent tests in test_completeness_review.py were
finally caught. The gate is not local-only, and a bare-database axis
runs on every push.

⚠️ AND THE BARE AXIS IS NOT OPTIONAL COVERAGE — see tests/_tenant.py.
Passing on a bare database is not evidence a test is independent of
seeded state; it is evidence that THAT PATH did not need it. A file can
be nine-tenths green on a fresh database while resting entirely on a row
nobody creates, because read paths tolerate a missing tenant and write
paths do not.
"""
from __future__ import annotations

import os

import pytest
from sqlalchemy import text


def _company_count() -> int | None:
    try:
        from app.database import SessionLocal
        db = SessionLocal()
        try:
            return db.execute(text("SELECT count(*) FROM companies")).scalar()
        finally:
            db.close()
    except Exception:
        return None  # no DB in this run — the tripwire stands down


# ── litter the company tripwire cannot see ───────────────────────────────
#
# ⚠️ THE COMPANY TRIPWIRE WATCHES ONE TABLE, AND TWO CLASSES ESCAPE IT.
# Measured 2026-09-14 on the development database:
#
#   55,013 tenant_health_scores rows whose owning company NO LONGER EXISTS.
#          The table has NO FOREIGN KEY on tenant_id, so nothing cascaded and
#          nothing complained. It is the ONLY table of 391 carrying a
#          company/tenant column that holds orphans — the FK cascades and
#          purge_companies_by_slug handle the other 390.
#
#    1,960 workflows with company_id IS NULL and an id not declared in
#          app/data/default_workflows.py. Global rows belong to no tenant, so
#          deleting a company never reaches them.
#
# ⚠️ A DELTA, NOT A CEILING, AND THE REASON IS NOT STYLE. A ceiling needs the
# right number. The right number here is zero, but only AFTER
# scripts/purge_test_litter.py has been run — and that is a write against a
# shared database that James runs, not this suite. A delta detects accumulation
# at any absolute level, so it works today at 55,013 and tomorrow at 0. Once the
# purge has run, a ceiling of 0 becomes available and is strictly stronger; this
# should be revisited then.


#: ⚠️ A DELTA CEILING THAT MAY ONLY SHRINK — NOT A LICENCE.
#:
#: A STRICT delta (ceiling 0) is the destination and is RED TODAY: one full-tree
#: run leaks +34 global workflows and +1,364 orphaned health scores. Landing that
#: red would install a permanently-failing check, and CLAUDE.md is explicit that
#: an already-red check cannot report a new failure — it conceals the next
#: regression in its own noise. So the direction is enforced instead: the leak
#: per run may fall and may not rise.
#:
#: ⚠️ ONE ENTRY, AND THE OTHER WAS DELETED RATHER THAN TUNED.
#:
#: `orphaned_health_scores` used to sit here at 1,364, then 1,400 after a
#: two-row overshoot showed the first value was a sample minimum mistaken for a
#: bound. It is GONE as of r183, which added the foreign key
#: `tenant_health_scores.tenant_id -> companies.id ON DELETE CASCADE`.
#:
#: ⚠️ THE ABSENCE OF A KEY HERE IS STRICTER THAN A ZERO, NOT WEAKER. The
#: comparison below reads `_LEAK_CEILING.get(k, 0)`, so a class with no entry
#: tolerates NO growth at all. The counter still counts it; what changed is that
#: any growth now fails the session.
#:
#: And it is structurally unreachable rather than merely unobserved: deleting a
#: company now deletes its health scores, so the mechanism that produced 60,469
#: orphans — create tenant, compute scores, purge tenant, leave scores — cannot
#: complete. That is the difference between a class that cannot recur and one
#: that cannot recur silently.
#:
#: `global_workflows` remains, unaffected by r183 and previously measured at
#: exactly +34 on four separate full-tree runs. Those rows have
#: `company_id IS NULL`, so no company-scoped constraint can ever reach them;
#: closing that one needs fixture teardown, not a foreign key. Lower it as
#: fixtures gain teardown; at 0, delete this dict and let the strict delta stand
#: alone.
#:
#: ⚠️ RATCHETED 34 -> 11 ON 2026-09-15, AND THE 23 THAT LEFT HAVE A NAME.
#:
#: The +34 was never one leak. Attributed per test on a full-tree run — by the
#: row class this dict defines, not by a name pattern — it was:
#:
#:     23  test_workflow_scope_latency_phase8a::test_workflow_fork_latency
#:      4  test_workflow_scope_phase8a  (TestForkEndpoint x3, TestCountTenants x1)
#:      5  tasks/test_b3_consumer_integration::TestWorkflowNodeTypes
#:      1  test_moc_ponder      1  test_classification_tier_3_registry
#:      1  test_moc_tenant_map, and -1 from a later test in the same file
#:     --
#:     34
#:
#: The fork gate now tears down by recorded id and contributes 0, measured over
#: three runs of the file and one full tree. 11 remains, re-measured on the
#: full-tree run that set this number.
#:
#: ⚠️ THE REMAINING 11 IS NOT THE SAME SHAPE and should not be swept up as more
#: of the same. The fork gate CLAIMED in its docstring to delete what it left;
#: none of these five does. One (`test_workflow_scope_phase8a`) has no
#: row-deleting teardown at all; the other three have substantial teardown that
#: does not reach these particular rows. That is a different item.
_LEAK_CEILING = {
    "global_workflows": 11,
}


def _litter_counts() -> dict | None:
    """Rows of the two classes the company tripwire is blind to."""
    try:
        from app.data.default_workflows import ALL_DEFAULT_WORKFLOWS
        from app.database import SessionLocal

        canonical = sorted({w["id"] for w in ALL_DEFAULT_WORKFLOWS})
        db = SessionLocal()
        try:
            return {
                "orphaned_health_scores": db.execute(text(
                    "SELECT count(*) FROM tenant_health_scores x WHERE x.tenant_id IS NOT NULL "
                    "AND NOT EXISTS (SELECT 1 FROM companies c WHERE c.id = x.tenant_id)"
                )).scalar(),
                "global_workflows": db.execute(text(
                    "SELECT count(*) FROM workflows WHERE company_id IS NULL "
                    "AND NOT (id = ANY(:c))"
                ), {"c": canonical}).scalar(),
            }
        finally:
            db.close()
    except Exception:
        return None  # no DB in this run — the tripwire stands down


@pytest.fixture(scope="session", autouse=True)
def _unowned_litter_tripwire():
    before = _litter_counts()
    yield
    if before is None or os.environ.get("BRIDGEABLE_ALLOW_COMPANY_LITTER"):
        return
    after = _litter_counts()
    if after is None:
        return
    over = {
        k: (before[k], after[k], _LEAK_CEILING[k])
        for k in after
        if after[k] - before[k] > _LEAK_CEILING.get(k, 0)
    }
    if over:
        detail = "; ".join(
            f"{k}: +{a - b} (ceiling {c})" for k, (b, a, c) in sorted(over.items())
        )
        pytest.fail(
            "UNOWNED LITTER GREW BEYOND ITS CEILING: rows the COMPANY LITTER "
            f"tripwire cannot see — {detail}. These belong to no company, so "
            "deleting a test tenant never reaches them. Either give the "
            "offending fixture a teardown that deletes the rows it creates by "
            "id, or — if the growth is legitimate — state why here. ⚠️ THE "
            "CEILING MAY ONLY BE LOWERED. Raising it retires the guard.",
            pytrace=False,
        )


@pytest.fixture(scope="session", autouse=True)
def _platform_user_run_teardown(_platform_user_run_tripwire):
    """Delete every `platform_users` row THIS session minted, keyed on RUN_ID.

    ⚠️ THE ARGUMENT IS THE ORDERING AND IT IS EASY TO GET BACKWARDS. Finalisers
    run in REVERSE order of setup. Taking the tripwire as an argument sets the
    tripwire up FIRST, which makes this teardown's finaliser run FIRST — delete,
    then check. The opposite wiring (tripwire depending on teardown) checks
    before deleting and fails every run; it was written that way, shipped to a
    full-tree run, and the tripwire reported 81 rows that the teardown then
    deleted a moment later.

    ⚠️ KEYED ON THE RUN ID, NOT ON A NAME PATTERN. A pattern-based delete
    (`platform-%@bridgeable.test`) would reach another session's rows and, if a
    real address ever matched, a real user. `RUN_ID` is not shared and not
    guessable, so this touches only what this session created. See
    `tests/_ids.py` for why the run id exists at all.

    ⚠️ THIS RUNS EVEN WHEN TESTS FAIL. Everything after `yield` in a
    session-scoped fixture executes at session end regardless of test outcome —
    which is the point, because the first failing run would otherwise reinstate
    the leak permanently. It does NOT run if the interpreter is killed
    (SIGKILL, a crash); for that case set `BRIDGEABLE_TEST_RUN_ID` before the
    run and sweep on the known id afterwards.

    It deliberately does NOT assert. Its job is to stop the growth; reporting
    whether the growth stopped belongs to the tripwires, and a teardown that
    also fails the session would mask which of the two noticed.
    """
    yield
    try:
        from app.database import SessionLocal

        from tests._ids import RUN_ID, RUN_ID_LIKE

        db = SessionLocal()
        try:
            n = db.execute(
                text("DELETE FROM platform_users WHERE email LIKE :p"),
                {"p": RUN_ID_LIKE},
            ).rowcount
            db.commit()
            if n:
                print(f"\n[run teardown] deleted {n} platform_users for run {RUN_ID}")
        finally:
            db.close()
    except Exception as exc:  # no DB in this run, or the table is absent
        print(f"\n[run teardown] skipped: {type(exc).__name__}: {exc}")


@pytest.fixture(scope="session", autouse=True)
def _platform_user_run_tripwire():
    """After teardown, ZERO `platform_users` rows may carry this run's id.

    ⚠️ RUN-SCOPED, NOT A RESIDENT TOTAL, AND THE CHOICE IS DELIBERATE. An
    absolute total (`after > 4`) would also catch another run's leftovers, which
    sounds stronger and is the wrong instrument here for two reasons: it fails
    when someone legitimately adds a real platform account, and it reports a
    condition this run cannot act on. Zero-rows-for-THIS-run asks only "did this
    session clean up after itself", which is the question a session can answer
    and the one that stays true as the table's legitimate population changes.

    ⚠️ It is NOT a delta. `after > before` was the shape that let 7,786 rows
    accumulate — it goes quiet once the damage is resident, and it reads an equal
    delete-and-create as clean. This asserts an absolute: the expected count for
    this run's id is zero, always, and no history can satisfy it accidentally.

    ⚠️ THE ORDERING LIVES ON THE TEARDOWN, NOT HERE. `_platform_user_run_teardown`
    takes THIS fixture as an argument, which sets this one up first and therefore
    finalises it last — delete, then check. Do not add a dependency here; that
    inverts it, and the inverted version checks before deleting and fails every
    run with a number equal to whatever the run legitimately created.
    """
    yield
    if os.environ.get("BRIDGEABLE_ALLOW_COMPANY_LITTER"):
        return
    try:
        from app.database import SessionLocal

        from tests._ids import RUN_ID, RUN_ID_LIKE

        db = SessionLocal()
        try:
            left = db.execute(
                text("SELECT count(*) FROM platform_users WHERE email LIKE :p"),
                {"p": RUN_ID_LIKE},
            ).scalar()
        finally:
            db.close()
    except Exception:
        return  # no DB in this run — the tripwire stands down
    if left:
        pytest.fail(
            f"PLATFORM USER LITTER: {left} platform_users row(s) still carry "
            f"this run's id ({RUN_ID}) after teardown. A fixture minted an "
            "identifier without the run id, or committed after the teardown "
            "ran. Mint via the `-{RUN_ID}-{suffix}@` shape (see tests/_ids.py) "
            "so teardown can find it.",
            pytrace=False,
        )


@pytest.fixture(scope="session", autouse=True)
def _company_litter_tripwire():
    before = _company_count()
    yield
    if before is None or os.environ.get("BRIDGEABLE_ALLOW_COMPANY_LITTER"):
        return
    after = _company_count()
    if after is not None and after > before:
        pytest.fail(
            f"COMPANY LITTER: the test session started with {before} "
            f"companies and ended with {after} — {after - before} row(s) "
            "were created without teardown. This is the class that bloated "
            "dev to 7.3 GB. Add teardown to the offending fixture (see "
            "tests/test_so_class_killers.py's world fixture for the "
            "pattern), or set BRIDGEABLE_ALLOW_COMPANY_LITTER=1 if the "
            "rows are deliberate.",
            pytrace=False,
        )

# ⚠️ THE SEEDED-TENANT FIXTURE IS REGISTERED AS A PLUGIN RATHER THAN IMPORTED PER
# FILE. `tests/_seeded_tenant.py` defines `seeded`, which hands back the canonical
# `testco` tenant with its real catalog, availability and aliases. Registering it
# here means a test file asks for `seeded` and gets it, with no import line to
# forget — and forgetting one would mean silently falling back to whatever local
# fixture happened to share the name, which is how a test ends up running against a
# bare tenant again.
#
# ⚠️ ITS SCOPE IS NARROWER THAN THE REASON IT WAS ORDERED — see
# `tests/_seeded_tenant.py`. Measured: the catalog, the aliases and the availability
# config are PLATFORM-level, so a bare tenant inherits them and four of the five
# 2026-10-12 live defects were reachable without this fixture. It is load-bearing for
# ONE of them (the cemetery name that overwrote the decedent) and is kept for the
# environment assertions it carries.
# `docs/investigations/2026-10-12-the-bare-tenant-gap.md` has the per-defect evidence
# run on both tenants.
# ⚠️ **A FRAGMENT THAT EMITS NOTHING BECAUSE EVERY INSTANCE WAS REJECTED FAILS
# THE RUN, RATHER THAN LOGGING AT ERROR INTO A PASSING ONE.**
#
# `payroll_question_for_you` shipped in #67 returning `predicate={}`, which
# `_validate_instance` refuses. The branch in `emit_for_user` detected it
# correctly and logged it correctly, every time, and the Tuesday reminder
# reached nobody's note for a week — because nothing reads an ERROR line in a
# green run. CLAUDE.md §1a now states the rule ("a fragment's tests go through
# `emit_for_user`"); this is the half that enforces it.
#
# ⚠️ Set at COLLECTION time, module-level, not in a fixture. A fixture can be
# forgotten by a file, and the files that forget it are the ones adding a new
# fragment. Production keeps the forgiving behaviour: one malformed fragment
# must not blank a user's whole note.
def _enable_fragment_strictness() -> None:
    from app.services.fragments import emission

    emission._RAISE_ON_TOTAL_REJECTION = True


_enable_fragment_strictness()


pytest_plugins = ("tests._seeded_tenant",)


# ── platform row drift ───────────────────────────────────────────────────
#
# Ruled 2026-12-09 (James): "platform-level tables (no tenant column) have the
# same row count before and after every test module, failing loudly with the
# module named."
#
# The prompting defect: four edge-panel suites each ran an autouse fixture that
# did `s.query(EdgePanelTemplate).delete()` — ALL rows, before AND after every
# test. Running any of them destroyed the platform's two seeded edge-panel
# templates, which 404s `GET /api/v1/edge-panel/resolve` for every tenant in
# the database and broke the week-44 walk-through. James, on tracing it: "A test
# deleting rows every company relies on is the kind of thing that one day runs
# somewhere it shouldn't."
#
# ⚠️ WHY THIS IS MODULE-SCOPED AND NOT SESSION-SCOPED. A session tripwire
# reports that SOMETHING turned the rows over and cannot say what. The ruling
# asked for the module named, which is the whole operational value: the four
# suites above are indistinguishable in a session-level report and individually
# obvious in a module-level one.
#
# ⚠️ THE GUARD FINGERPRINTS PRIMARY KEYS, NOT ONLY COUNTS — see
# tests/_platform_rows.py for why a count alone is satisfied by an equal-sized
# swap.
#
# BRIDGEABLE_ALLOW_PLATFORM_ROW_DRIFT=1 stands it down. That is for bisecting a
# failure, not for a suite that cannot be made to clean up after itself.
@pytest.fixture(scope="session")
def _platform_tables():
    from tests._platform_rows import platform_tables

    return platform_tables()


@pytest.fixture(scope="session")
def _application_defaults_seeded():
    """Boot the app ONCE so its own platform seeding is in every baseline.

    ⚠️ WITHOUT THIS THE GUARD BLAMES WHICHEVER MODULE HAPPENS TO BOOT THE APP
    FIRST. Bridgeable seeds platform-level defaults on startup — widget
    definitions, safety training topics, workflow defaults, platform tax rates.
    On a database with no seeds (which is exactly what CI has: migrations, then
    pytest) those rows do not exist until some test constructs a TestClient,
    and the module that happens to do it first gets charged with creating
    them. Measured on CI run 48688379847:
    `PLATFORM ROW DRIFT in test_documents_d4_signing: safety_training_topics:
    12 left behind; widget_definitions: 42 left behind` — a module that has
    nothing to do with either table and did nothing wrong.
    ⚠️ It could not be seen locally, because a dev database already HAS those
    rows from `seed_dev.sh`. The guard's environment could not contain the
    defect (CLAUDE.md §11).

    So the application's own defaults are established before any module takes
    a baseline, and from then on they are part of the world rather than part of
    anyone's diff. A test that DELETES one is still caught — that is the point.

    Failures are swallowed deliberately: if the app cannot boot here, that is
    for the suites that boot it to report, not for a guard's setup step.
    """
    try:
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app):
            pass
    except Exception:
        pass
    return True


# ⚠️ TWO TABLES ARE DELIBERATELY OUT OF THIS GUARD'S SCOPE, each for its own
# measured reason. Neither is "a module we gave up on" — they are tables where
# a write is the system working.
#
# `platform_users` already has a better-targeted instrument two fixtures up:
# `_platform_user_run_tripwire` plus `_platform_user_run_teardown`, which
# delete this run's rows at SESSION end and fail if any survive. Per-module
# leakage is therefore expected by design, and seven modules do it (3 to 11
# rows each). Reporting it here would mean two instruments on one table
# disagreeing about whether it is a defect, and the noisier one would win.
#
# `job_runs` is the SCHEDULER'S OWN RUN LOG — one row per job execution, with
# a status that moves from running to success as the job finishes. It carries
# no tenant column, so the FK walk classifies it as platform-level, but no
# company reads another company's run records as configuration: appending to
# it, and updating a row's status, is what triggering a job DOES. Measured
# 2026-12-10: three gate modules trip on it and all three are innocent —
# `test_capture_endpoints` (4 rows appended), `test_clean_run_does_not_park`
# and `test_epd_ar_account_ar0` (1 row's status updated each).
#
# ⚠️ The `moc_job*` tables are NOT exempted on this reasoning even though they
# are also job logs, because they were measured being DELETED rather than
# appended, and a test that deletes another run's records is doing something
# this guard should keep saying out loud. They stay in the ratchet below.
_PLATFORM_GUARD_EXEMPT_TABLES: frozenset[str] = frozenset(
    {"platform_users", "job_runs"}
)

# ⚠️ MODULES WHOSE SUBJECT IS A CANONICAL PLATFORM SEED.
#
# These RUN the platform's own seeds as the thing under test —
# `seed_demo_artifact_focuses`, `seed_moc_funeral_home`,
# `seed_moc_manufacturing`, `seed_moc_backfill_workflow_mirrors`,
# `seed_platform_tax_rates`. Writing platform rows is not a side effect here,
# it is the assertion, and `test_platform_tax_rates` says so in its own
# docstring: "that leaves the platform table populated, which is the correct
# end state everywhere".
#
# ⚠️ GIVING THESE A PRIVATE KEY PREFIX — the fix the edge-panel and focus
# suites needed — WOULD MEAN NO LONGER TESTING WHAT THEY EXIST TO TEST. A seed
# test that writes at a made-up slug has stopped exercising the seed.
#
# ⚠️ MEMBERSHIP IS GATED ON BEHAVIOUR, NOT ON BEING LISTED, and the gate was
# chosen because it MEASURABLY DISCRIMINATES. Every module here imports a
# `scripts.seed_*` module, and `test_platform_row_guard` asserts it — so this
# category cannot be used to park a suite that merely has untidy cleanup. The
# two modules fixed in this same PR, `test_focus_compositions` and
# `test_admin_visual_editor_widgets`, import no seed and therefore could not
# have been hidden here.
#
# ⚠️ IT IS STILL SCOPED PER TABLE. A seed-subject module that starts moving
# rows in a table its seed does not own fails exactly as any other module
# would — being a seed test is not a licence over the whole platform surface.
#
# ⚠️ AND THIS IS A RECLASSIFICATION I AM FLAGGING, NOT A RULING I MADE.
# James's 2026-12-11 ruling was "fix them the same way (own prefixes, never
# write at seeded tuples), ratchet ceiling to 0". That is exactly right for the
# two that were broken and inapplicable to these six, which were measured to be
# seed-subject tests after the ruling was written. The offender ceiling IS at
# zero; whether these six belong in a category at all is his call.
#
# ⚠️ AND EACH ENTRY CARRIES THE SEED IT IS ALLOWED TO WRITE THROUGH, because
# being a seed test is a licence to run A SEED and nothing else. James's
# condition, 2026-12-11: "those suites may change platform rows only by running
# the canonical seed, and the guard asserts the post-module state equals a fresh
# seed's state (same md5 per row)." After the module, the guard re-runs that
# seed and requires it to change NOTHING — see
# tests/_platform_rows.py::seed_fixed_point_drift, which also states what a
# fixed-point check cannot see.
#
# Each reseed mirrors the module's OWN setup, read off its fixtures rather than
# guessed.


def _reseed_demo_artifact_focuses(db) -> None:
    from scripts.seed_demo_artifact_focuses import seed as seed_focuses
    from scripts.seed_moc_manufacturing import seed as seed_moc

    seed_focuses(db)
    seed_moc(db)


def _reseed_moc_fh_map(db) -> None:
    from app.data.seed_workflows import seed_default_workflows
    from scripts.seed_moc_backfill_workflow_mirrors import seed as seed_mirrors
    from scripts.seed_moc_funeral_home import seed as seed_fh_map

    seed_default_workflows(db)
    db.commit()
    seed_mirrors(db)
    seed_fh_map(db)


def _reseed_moc_mfg(db) -> None:
    from app.data.seed_workflows import seed_default_workflows
    from scripts import seed_demo_artifact_focuses as demo
    from scripts.seed_moc_backfill_workflow_mirrors import seed as seed_mirrors
    from scripts.seed_moc_manufacturing import seed as seed_mfg

    seed_default_workflows(db)
    db.commit()
    seed_mirrors(db)
    demo.seed(db)
    seed_mfg(db)


def _reseed_moc_mirrors(db) -> None:
    from app.data.seed_workflows import seed_default_workflows
    from scripts.seed_moc_backfill_workflow_mirrors import seed as seed_mirrors

    seed_default_workflows(db)
    db.commit()
    seed_mirrors(db)


def _reseed_map_accounting(db) -> None:
    from app.data.seed_workflows import seed_default_workflows
    from scripts.seed_accounting_jobs import main as seed_jobs
    from scripts.seed_moc_backfill_workflow_mirrors import seed as seed_mirrors
    from scripts.seed_plaid_b2 import main as seed_plaid
    from scripts.seed_suite_jobs import main as seed_suite

    seed_default_workflows(db)
    db.commit()
    seed_mirrors(db)
    seed_jobs()
    seed_suite()
    seed_plaid()


def _reseed_platform_tax_rates(db) -> None:
    from scripts.seed_platform_tax_rates import seed

    seed(apply=True)


_PLATFORM_SEED_SUBJECT_MODULES: dict[str, tuple[frozenset[str], object]] = {
    "test_demo_artifact_focuses_seed": (
        frozenset({"focus_cores", "focus_templates"}),
        _reseed_demo_artifact_focuses,
    ),
    "test_moc_fh_map": (
        frozenset({"focus_cores", "focus_templates"}),
        _reseed_moc_fh_map,
    ),
    "test_moc_mfg_focuses_backport": (
        frozenset({"focus_cores", "focus_templates"}),
        _reseed_moc_mfg,
    ),
    "test_map_accounting_content_r157": (
        frozenset({"moc_job", "moc_job_ref"}),
        _reseed_map_accounting,
    ),
    "test_moc_workflow_mirrors": (
        frozenset({"moc_job_ref"}),
        _reseed_moc_mirrors,
    ),
    "test_platform_tax_rates": (
        frozenset({"platform_tax_rates"}),
        _reseed_platform_tax_rates,
    ),
}


# ⚠️ EMPTY, AND RATCHETED AT ZERO (James, 2026-12-11: "bring the count to
# zero"). Both modules that genuinely mishandled platform rows are fixed in
# this PR rather than recorded here:
#
#   test_focus_compositions          deleted every focus template/core and
#                                    wrote at the platform's own slugs
#                                    → owns `fctest-` and purges by prefix
#                                      (tests/_focus_scope.py)
#   test_admin_visual_editor_widgets left 8 widget_definitions rows per run
#                                    → snapshot-diff cleanup of exactly what
#                                      it created
#
# A module that moves platform rows now FAILS. There is nowhere to list it.
_KNOWN_PLATFORM_OFFENDERS: dict[str, frozenset[str]] = {}


@pytest.fixture(scope="module", autouse=True)
def _platform_row_drift_guard(
    request, _platform_tables, _application_defaults_seeded
):
    """Ruled 2026-12-09 (James): platform-level tables have the same rows
    before and after every test module, failing loudly with the module named.

    The prompting defect: four edge-panel suites each ran an autouse fixture
    doing `s.query(EdgePanelTemplate).delete()` — ALL rows, before AND after
    every test. `edge_panel_templates` is platform-level: the platform seeds
    two rows and every tenant reads them. Running any one of those suites
    deleted both, which 404s `GET /api/v1/edge-panel/resolve` for every tenant
    and is what broke the week-44 walk-through. James: "A test deleting rows
    every company relies on is the kind of thing that one day runs somewhere
    it shouldn't."

    Module-scoped rather than session-scoped because the ruling asked for the
    module NAMED, and that is the whole operational value — the four suites are
    indistinguishable in a session-level report.

    BRIDGEABLE_ALLOW_PLATFORM_ROW_DRIFT=1 stands it down, for bisecting a
    failure — not for a suite that cannot be made to clean up after itself.
    """
    from tests._platform_rows import describe_drift, row_map

    if _platform_tables is None or os.environ.get(
        "BRIDGEABLE_ALLOW_PLATFORM_ROW_DRIFT"
    ):
        yield
        return

    watched = [
        (t, pk)
        for (t, pk) in _platform_tables
        if t not in _PLATFORM_GUARD_EXEMPT_TABLES
    ]
    before = row_map(watched)
    yield
    if before is None:
        return
    after = row_map(watched)
    if after is None:
        return

    destroyed, added, touched = describe_drift(before, after)
    if not touched:
        return

    module = getattr(request.module, "__name__", "<unknown module>")
    short = module.rsplit(".", 1)[-1]
    seed_subject = _PLATFORM_SEED_SUBJECT_MODULES.get(short)
    allowed = _KNOWN_PLATFORM_OFFENDERS.get(short, frozenset()) | (
        seed_subject[0] if seed_subject else frozenset()
    )
    unrecorded = touched - allowed
    if not unrecorded:
        _assert_seed_shaped(short, seed_subject, _platform_tables)
        return

    findings = "; ".join(p for p in (destroyed, added) if p)
    note = (
        f" This module is on the known-offender list for {sorted(allowed)}, "
        f"but it also moved rows in {sorted(unrecorded)} — a NEW table is a "
        "new finding, not a continuation."
        if allowed
        else ""
    )
    pytest.fail(
        f"PLATFORM ROW DRIFT in {module}: {findings}.{note} "
        "These tables carry no tenant column and hang off no tenant-scoped "
        "parent — every company reads them and none of them owns a row, so "
        "deleting, altering or leaving one changes the platform for every "
        "tenant in the database. Four edge-panel suites did exactly this to "
        "the two seeded edge-panel templates, which 404s the resolve endpoint "
        "for everyone and broke the week-44 walk-through. Clean up only the "
        "rows the test created, and write at keys no seed uses — see "
        "tests/_edge_panel_scope.py for the worked fix.",
        pytrace=False,
    )

def _assert_seed_shaped(short, seed_subject, platform_tables) -> None:
    """A seed-subject module's rows must be what a fresh seed would produce.

    James's condition on accepting the category, 2026-12-11. The module is
    allowed to have moved rows in its declared tables; what it is NOT allowed to
    do is leave them in a state the canonical seed disagrees with. Re-running
    that seed must change nothing.

    ⚠️ This runs ONLY when the module actually moved rows in those tables. A
    seed test that touched nothing has nothing to be seed-shaped about, and
    re-running every canonical seed after every such module would cost the gate
    real time for no signal.
    """
    if seed_subject is None or platform_tables is None:
        return

    from tests._platform_rows import seed_fixed_point_drift

    tables, reseed = seed_subject
    watched = [(t, pk) for (t, pk) in platform_tables if t in tables]
    if not watched:
        return

    from app.database import SessionLocal

    db = SessionLocal()
    try:
        drift = seed_fixed_point_drift(watched, lambda: reseed(db))
    finally:
        db.close()

    if drift:
        pytest.fail(
            f"PLATFORM ROWS NOT SEED-SHAPED after {short}: re-running the "
            f"canonical seed changed {drift}. This module is excused from the "
            "platform-row guard because running the seed IS its subject — that "
            "licence covers the seed and nothing else. Rows a fresh seed would "
            "change were written some other way: a hand-built insert, or an "
            "edited value. Write them by running the seed, or the module is an "
            "offender like any other. See "
            "tests/_platform_rows.py::seed_fixed_point_drift for what this "
            "check cannot see.",
            pytrace=False,
        )
