"""Scoped cleanup for focus-template suites — delete only what the test created.

The same defect and the same fix as `tests/_edge_panel_scope.py`, on a
different platform table. `test_focus_compositions` ran an autouse fixture
whose `_wipe()` deleted EVERY `focus_compositions`, `focus_templates` and
`focus_cores` row, before AND after every test, and created its own rows at the
platform's own slugs — `core_slug="scheduling-kanban"`,
`template_slug="scheduling-default"` / `"scheduling-fh"`. The platform seeds
three focus templates and three cores and every tenant resolves against them.

⚠️ SO THE SUITE OWNS A SLUG PREFIX, NOT JUST A NARROWER DELETE. Writing at a
seeded slug is the hazard, not only deleting it: a cleanup that removed exactly
the rows the test created would still have replaced the row the platform's
resolver reaches for, and on a value-digest guard a same-slug replacement with
different ids reads as DELETED + ADDED. Owning the prefix makes the collision
unexpressible rather than merely tidied up (CLAUDE.md §11, "removal before
recognition").

⚠️ AND THE SIX SEED-SUBJECT MODULES ARE A DIFFERENT CASE, deliberately not
addressed here. `test_demo_artifact_focuses_seed`, `test_moc_fh_map`,
`test_moc_mfg_focuses_backport` and the rest RUN the canonical platform seeds as
their subject — `seed_demo_artifact_focuses`, `seed_moc_funeral_home`,
`seed_moc_manufacturing`. Giving those a private prefix would mean no longer
testing the thing they exist to test. They are declared in conftest as
seed-subject modules, gated behaviourally on importing a `scripts.seed_*`
module; this suite imports none, which is what separates it from them.
"""

from __future__ import annotations

from app.database import SessionLocal
from app.models.focus_composition import FocusComposition
from app.models.focus_core import FocusCore
from app.models.focus_template import FocusTemplate


def purge_focus_scope(slug_prefix: str) -> int:
    """Delete every focus core/template at the prefix, and their compositions.

    Returns the number of templates plus cores deleted, so a caller can read a
    non-zero number rather than trusting a silent zero.
    """
    if not slug_prefix:
        raise ValueError(
            "a blank prefix would purge every platform focus template — that "
            "is the defect this helper exists to remove"
        )

    session = SessionLocal()
    try:
        pattern = f"{slug_prefix}%"
        template_ids = [
            row[0]
            for row in session.query(FocusTemplate.id)
            .filter(FocusTemplate.template_slug.like(pattern))
            .all()
        ]
        core_ids = [
            row[0]
            for row in session.query(FocusCore.id)
            .filter(FocusCore.core_slug.like(pattern))
            .all()
        ]

        # Compositions reference templates; children go first.
        if template_ids:
            session.query(FocusComposition).filter(
                FocusComposition.inherits_from_template_id.in_(template_ids)
            ).delete(synchronize_session=False)

        deleted = 0
        if template_ids:
            deleted += (
                session.query(FocusTemplate)
                .filter(FocusTemplate.id.in_(template_ids))
                .delete(synchronize_session=False)
            )
        if core_ids:
            deleted += (
                session.query(FocusCore)
                .filter(FocusCore.id.in_(core_ids))
                .delete(synchronize_session=False)
            )
        session.commit()
        return deleted
    finally:
        session.close()
