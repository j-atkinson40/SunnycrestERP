"""Demo artifacts 3a/3b — the two focus seeds + the live MoC light-up keystone.

1. Idempotency: seed twice → exactly the 2 focus_cores + 2 focus_templates,
   no dup, pointing at the registered core components.
2. KEYSTONE: after the focus seed + the MoC seed, the manufacturing MoC LIGHTS
   UP with zero frontend change — the task-table focus cells populate (Funeral
   Home Billing → Decision Triage; New Legacy Order → Legacy Generation +
   Decision Triage) AND the Focuses card gains both entries. This is the live
   proof the dynamic resolver (proven in 2a) fires for real when an artifact
   is seeded.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text as sql_text

from app.database import SessionLocal
from app.services import maps_of_content as moc
from app.services.maps_of_content.task_catalog import resolve_task_catalog

from scripts.seed_demo_artifact_focuses import seed as seed_focuses
from scripts.seed_moc_manufacturing import seed as seed_moc

VERT = "manufacturing"
TEMPLATE_SLUGS = ("decision-triage", "legacy-generation")
CORE_SLUGS = ("decision-triage-core", "legacy-generation-core")
TASK_NAMES = ("Funeral Home Billing", "New Legacy Order")


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.rollback()
    # teardown: the task-catalog joins only.
    #
    # ⚠️ THE focus_templates AND focus_cores DELETIONS WERE REMOVED 2026-12-11.
    # They deleted the rows THE SEED CREATES, by slug — platform rows with no
    # tenant column that every tenant resolves against. Measured: this module
    # took `focus_cores` and `focus_templates` from 3 rows to 1, each run.
    #
    # Ruled by James the same day, as the condition on excusing seed-subject
    # suites from the platform-row guard: such a suite "may change platform
    # rows only by running the canonical seed, and the guard asserts the
    # post-module state equals a fresh seed's state". A hand-written DELETE of
    # the seed's own output is exactly the "any other way" that ruling names,
    # and leaving the rows IS a fresh seed's state — so not deleting them is
    # both the fix and the thing the guard now checks.
    #
    # The tests here do not need the rows gone: they assert ONE ACTIVE row per
    # slug after seeding, and the seed adopts by slug rather than inserting
    # blindly, so they hold whether or not the rows were already there.
    for name in TASK_NAMES:
        s.execute(
            sql_text("DELETE FROM moc_task_catalog WHERE vertical = :v AND name = :n"),
            {"v": VERT, "n": name},
        )
    s.commit()
    s.close()


def _count(db, table: str, col: str, val: str, vertical: bool = False) -> int:
    # ACTIVE rows only (post-V-2 world: version bumps retain prior rows
    # is_active=false — the dup-check invariant is one ACTIVE row per slug).
    q = f"SELECT COUNT(*) FROM {table} WHERE {col} = :v AND is_active = true"
    params = {"v": val}
    if vertical:
        q += " AND vertical = :vt"
        params["vt"] = VERT
    return db.execute(sql_text(q), params).scalar()


def test_focus_seed_idempotent(db):
    seed_focuses(db)
    seed_focuses(db)  # re-run must not dup

    for slug in TEMPLATE_SLUGS:
        assert _count(db, "focus_templates", "template_slug", slug, vertical=True) == 1
    for slug in CORE_SLUGS:
        assert _count(db, "focus_cores", "core_slug", slug) == 1

    # The cores point at the registered components (per the investigation).
    comp = db.execute(
        sql_text(
            "SELECT registered_component_name FROM focus_cores "
            "WHERE core_slug = 'decision-triage-core' AND is_active = true"
        )
    ).scalar()
    assert comp == "TriageQueueCore"
    comp2 = db.execute(
        sql_text(
            "SELECT registered_component_name FROM focus_cores "
            "WHERE core_slug = 'legacy-generation-core' AND is_active = true"
        )
    ).scalar()
    assert comp2 == "EditCanvasCore"


def test_keystone_moc_lights_up(db):
    seed_focuses(db)   # 3a/3b: the focuses now exist
    seed_moc(db)       # the MoC seed re-resolves them (card refs + task joins)

    # 1) Task-table focus cells POPULATE (deep-linkable).
    tasks = {t["name"]: t for t in resolve_task_catalog(db, vertical=VERT)}
    fhb = tasks["Funeral Home Billing"]
    nlo = tasks["New Legacy Order"]
    assert [f["label"] for f in fhb["focuses"]] == ["Decision Triage"]
    assert {f["label"] for f in nlo["focuses"]} == {"Legacy Generation", "Decision Triage"}
    # deep-linkable: available + a template_slug route (what mocDeepLink consumes)
    assert fhb["focuses"][0]["available"] is True
    assert fhb["focuses"][0]["routing"]["template_slug"] == "decision-triage"
    assert all(f["available"] for f in nlo["focuses"])

    # 2) The Focuses CARD gains both entries (the authored page refs).
    view = moc.read_for_context(db, vertical=VERT)
    card_focuses = [
        r["resolution"]["label"]
        for s in view["sections"]
        for r in s["rows"]
        if r["builder"] == "focuses"
    ]
    assert "Decision Triage" in card_focuses
    assert "Legacy Generation" in card_focuses
