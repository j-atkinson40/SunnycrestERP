"""Platform-level row fingerprints — the instrument behind the PLATFORM ROW DRIFT guard.

A *platform-level* table is one no tenant owns: it carries no ``tenant_id`` /
``company_id``, and it is not reachable from a tenant-scoped table by foreign
key. Every company reads these rows; none of them owns a row. A test that
deletes one has deleted it for every tenant in the database.

⚠️ THE CLASSIFICATION IS DERIVED FROM THE CATALOGUE, NOT HAND-MAINTAINED.
The literal predicate the ruling named — "no tenant column" — selects 111 of
530 tables, and most of those extra 70 are *transitively* tenant-scoped:
``sales_order_lines``, ``invoice_lines``, ``task_details``, ``quote_lines``,
``payroll_week_lines`` and the like carry no tenant column and belong to a
tenant through their parent. Guarding them would fire on every suite that
writes an order. So ``_classify`` walks the FK graph recursively: a table is
tenant-scoped if it has a tenant column, or is ``companies`` itself, or has an
FK to something tenant-scoped. What is left — 41 tables, 23 of them non-empty
on a seeded dev database — is the platform surface.

Deriving it means a new platform table is guarded the day it is created, with
nobody remembering to add it. It also means the set is a function of the schema
rather than of anyone's recollection of the schema.

⚠️ PER-ROW, NOT A ROW COUNT. The ruling asked for "the same row count before and
after". A count is blind to churn — a module that deletes two rows and creates
two satisfies ``after == before`` exactly, which is the shape CLAUDE.md §11
records under "a check whose condition can be satisfied by the damage it
detects" (measured there at 430 of 435 companies turned over inside a run that
reported clean). So the guard records a digest PER ROW, keyed on primary key.

⚠️ AND IT DETECTS A CHANGE OF VALUES, NOT JUST A KEY APPEARING OR VANISHING,
because the worst case measured here does not change a key. The edge-panel suites created a template at
the SAME (scope, vertical, panel_key) tuple as a seeded one, and
``create_template`` deactivates the prior row at that tuple. A cleanup that
deleted only the rows the test created would therefore restore the row count and
the key set exactly, and leave the platform's seeded template with
``is_active = false`` — which 404s the resolve endpoint for every tenant just as
thoroughly as deleting it. A key-level check reports that run as clean.
Tracking each row's version does not.

⚠️ AND DESTRUCTION IS REPORTED SEPARATELY FROM LITTER, because they are not the
same defect and a guard that cannot tell them apart gets switched off. Deleting
or altering a row that was already there changes what every tenant reads;
inserting a job-log row and failing to remove it does not. ``describe_drift``
returns the two findings independently — see its docstring.
"""

from __future__ import annotations

from sqlalchemy import text

# Tenant-scoped = carries a tenant column, IS the tenant table, or hangs off
# something that does. Everything else is platform-level.
# ⚠️ pg_catalog, NOT information_schema. The same query over
# `information_schema.columns`/`.tables` measured 25.5 SECONDS on a dev
# database with 7,629 columns — information_schema views are built from
# permission-filtered joins and are slow at this size. Session-scoped or not,
# 25s landed on every invocation of the suite, including single-file runs.
# pg_catalog answers the same question directly.
_CLASSIFY = text(
    """
WITH RECURSIVE
all_t AS (
    SELECT c.oid, c.relname AS t
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.relkind = 'r' AND n.nspname = 'public'
),
direct AS (
    SELECT DISTINCT a.attrelid AS oid
    FROM pg_attribute a
    JOIN all_t ON all_t.oid = a.attrelid
    WHERE a.attnum > 0 AND NOT a.attisdropped
      AND a.attname IN ('tenant_id', 'company_id')
),
fk AS (
    SELECT k.conrelid AS child, k.confrelid AS parent
    FROM pg_constraint k
    WHERE k.contype = 'f'
),
scoped AS (
    SELECT oid FROM direct
    UNION
    SELECT oid FROM all_t WHERE t = 'companies'
    UNION
    SELECT fk.child FROM fk JOIN scoped ON fk.parent = scoped.oid
     WHERE fk.child <> fk.parent
)
SELECT a.t,
       (SELECT string_agg(quote_ident(att.attname), ', ' ORDER BY k.ord)
          FROM pg_constraint pk
          CROSS JOIN LATERAL unnest(pk.conkey) WITH ORDINALITY AS k(attnum, ord)
          JOIN pg_attribute att
            ON att.attrelid = pk.conrelid AND att.attnum = k.attnum
         WHERE pk.contype = 'p' AND pk.conrelid = a.oid
       ) AS pk_cols
FROM all_t a
WHERE a.oid NOT IN (SELECT oid FROM scoped)
ORDER BY a.t
"""
)


def _classify(db) -> list[tuple[str, str | None]]:
    """[(table, "pk_col, pk_col" or None)] for every platform-level table."""
    return [(r[0], r[1]) for r in db.execute(_CLASSIFY).fetchall()]


def _row_map_sql(tables: list[tuple[str, str | None]]) -> text:
    """One UNION ALL returning (table, pk, row_digest) for every platform row.

    Per-row rather than per-table because the two things that can happen to a
    platform table are NOT the same hazard, and a single digest cannot tell
    them apart:

        a row that EXISTED and is now gone or altered
            → every tenant relied on it; this is the defect the ruling named
        a row the module ADDED and left behind
            → litter, and bad, but it changes nothing a tenant was reading

    Collapsing both into "the digest moved" makes the guard fire on job-log
    inserts with the same severity as deleting a seeded template, which is how
    a guard earns a reputation for noise and gets switched off.
    """
    parts = []
    for i, (table, pk_cols) in enumerate(tables):
        key = f"ROW({pk_cols})::text" if pk_cols else f"{table}::text"
        # ⚠️ md5 OF THE ROW'S VALUES, NOT `xmin`. THE FIRST VERSION USED xmin
        # AND CI SHOWED WHY THAT WAS WRONG.
        #
        # xmin is a physical row version: an UPDATE bumps it even when it
        # writes identical values. The guard's own docstring declared that as
        # over-reporting "in the safe direction", which was true and much too
        # comfortable — the application RE-SEEDS its own platform defaults on
        # every startup (`Workflow defaults: {... 'updated': 36 ...}`), so an
        # idempotent no-change re-seed registered as damage. Measured on CI
        # run 48688379847: `widget_definitions: 42 ALTERED` reported against
        # six unrelated modules, plus `platform_tax_rates: 1 ALTERED` and
        # `safety_training_topics: 12 left behind`. Every one of them innocent.
        #
        # A VALUE digest is silent on a re-seed that changes nothing, which is
        # the only reading that distinguishes "the app reasserted its defaults"
        # from "a test altered a row every tenant reads".
        #
        # ⚠️ AND IT IS NOT EXPENSIVE — the 772ms figure that justified xmin was
        # a COLD measurement. Warm, over 640 rows in 41 tables, the md5 union
        # is ~160ms against xmin's ~40ms: roughly two minutes across a 330-file
        # gate, for a signal that does not cry wolf.
        # ⚠️ `updated_at` IS EXCLUDED FROM THE DIGEST, AND THE COLUMN WAS
        # MEASURED RATHER THAN GUESSED AT.
        #
        # A canonical seed re-asserting its own row bumps the write timestamp
        # even when every value is identical, so a digest over the whole row
        # makes an idempotent seed look like a change — the same defect `xmin`
        # had, one layer up. Measured 2026-12-11: running
        # `seed_demo_artifact_focuses` twice in a row ALTERS 2 focus_cores and
        # 2 focus_templates, and diffing the rows field by field shows the
        # difference is `updated_at` and NOTHING else. Without this exclusion
        # James's condition — post-module state equals a fresh seed's state —
        # is unachievable by any suite using that seed, through no fault of the
        # suite.
        #
        # `updated_at` records WHEN a row was last written, not what it says.
        # Two rows differing only there carry identical platform data, which is
        # what this guard claims to be about. Only that one column is dropped;
        # widening the exclusion without measuring it would be the speculative
        # move this comment exists to refuse. `to_jsonb(t) - 'key'` is a no-op
        # on the tables that have no such column.
        parts.append(
            f"SELECT '{table}' AS t, {key} AS pk, "
            f"md5((to_jsonb({table}) - 'updated_at')::text) AS d "
            f"FROM {table}"
        )
    return text(" UNION ALL ".join(parts))


_CACHE: dict[str, list[tuple[str, str | None]] | None] = {}


def platform_tables() -> list[tuple[str, str | None]] | None:
    """Platform-level tables, or None when this run has no database.

    Memoised for the process: the schema cannot change inside a run, and the
    per-module guard plus this module's own controls would otherwise each pay
    for the FK walk.
    """
    if "t" in _CACHE:
        return _CACHE["t"]
    try:
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            _CACHE["t"] = _classify(db)
            return _CACHE["t"]
        finally:
            db.close()
    except Exception:
        _CACHE["t"] = None  # no DB in this run — the guard stands down
        return None


def row_map(
    tables: list[tuple[str, str | None]],
) -> dict[tuple[str, str], str] | None:
    """{(table, pk): row_digest}, or None when this run has no database."""
    if not tables:
        return None
    try:
        from app.database import SessionLocal

        db = SessionLocal()
        try:
            rows = db.execute(_row_map_sql(tables)).fetchall()
            return {(r[0], r[1]): r[2] for r in rows}
        finally:
            db.close()
    except Exception:
        return None  # no DB in this run — the guard stands down


def describe_drift(
    before: dict[tuple[str, str], str],
    after: dict[tuple[str, str], str],
) -> tuple[str | None, str | None, frozenset[str]]:
    """(destroyed, added, touched_tables) — two findings and their tables.

    `destroyed` names rows that existed before and are now MISSING or
    ALTERED. That is the hazard: every tenant reads these rows and none of
    them owns one, so the change is platform-wide.

    `added` names rows the module created and left behind. Litter, reported
    separately so it cannot be mistaken for destruction and so destruction
    cannot hide inside a net-zero count.
    """
    gone: dict[str, int] = {}
    altered: dict[str, int] = {}
    for key, digest in before.items():
        table = key[0]
        if key not in after:
            gone[table] = gone.get(table, 0) + 1
        elif after[key] != digest:
            altered[table] = altered.get(table, 0) + 1

    extra: dict[str, int] = {}
    for key in after:
        if key not in before:
            extra[key[0]] = extra.get(key[0], 0) + 1

    destroyed_parts = []
    for table in sorted(set(gone) | set(altered)):
        bits = []
        if gone.get(table):
            bits.append(f"{gone[table]} DELETED")
        if altered.get(table):
            bits.append(f"{altered[table]} ALTERED")
        destroyed_parts.append(f"{table}: {', '.join(bits)}")

    added_parts = [f"{t}: {n} left behind" for t, n in sorted(extra.items())]
    touched = frozenset(set(gone) | set(altered) | set(extra))
    return (
        "; ".join(destroyed_parts) if destroyed_parts else None,
        "; ".join(added_parts) if added_parts else None,
        touched,
    )


def seed_fixed_point_drift(
    tables: list[tuple[str, str | None]],
    reseed,
) -> str | None:
    """Is the current state a FIXED POINT of the canonical seed?

    Ruled by James, 2026-12-11, as the condition on the seed-subject category:
    *"those suites may change platform rows only by running the canonical seed,
    and the guard asserts the post-module state equals a fresh seed's state
    (same md5 per row). A seed-subject suite that writes platform rows any other
    way is still an offender."*

    So: snapshot the declared tables, RUN THE SEED AGAIN, snapshot again. An
    idempotent seed over seed-shaped rows changes nothing, and the two
    snapshots are identical per row. If the module wrote a row some other way
    — a hand-built insert, an edited value — the seed either corrects it (the
    md5 moves) or inserts alongside it (a row appears), and either way this
    reports.

    Returns a description of what moved, or None.

    ⚠️ WHAT THIS CANNOT SEE, STATED RATHER THAN IMPLIED. A row the seed SKIPS
    rather than corrects is invisible to a fixed-point check, and at least one
    canonical seed skips deliberately: `seed_platform_tax_rates` leaves a
    locally-changed rate alone on purpose, because it cannot tell an operator's
    correction from an authority's change (its "Option A"). A doctored rate
    therefore survives this check. The seed's own `{inserted, updated, skipped,
    unchanged}` report would catch it, but those return shapes differ across
    the seeds this covers, so it is not read here. This is a real hole and it
    is narrower than no check at all.
    """
    before = row_map(tables)
    if before is None:
        return None
    try:
        reseed()
    except Exception as exc:  # noqa: BLE001 — the failure IS the finding
        return (
            f"re-running the canonical seed raised {type(exc).__name__}: {exc}"
        )
    after = row_map(tables)
    if after is None:
        return None

    destroyed, added, touched = describe_drift(before, after)
    if not touched:
        return None
    return "; ".join(p for p in (destroyed, added) if p)
