"""Scoped cleanup for the edge-panel suites — delete only what the test created.

⚠️ WHY THESE SUITES NEEDED CHANGING AT ALL. Four suites each ran an autouse
fixture whose ``_wipe()`` did ``s.query(EdgePanelTemplate).delete()`` — every
row, before AND after every test. ``edge_panel_templates`` is platform-level:
the platform seeds exactly two rows (``vertical_default`` for ``funeral_home``
and for ``manufacturing``, both ``panel_key='default'``) and every tenant reads
them. Running any one of those suites deleted both, which 404s
``GET /api/v1/edge-panel/resolve`` for every tenant in the database and is what
broke the week-44 walk-through.

⚠️ AND DELETION WAS NOT THE WHOLE HAZARD, WHICH IS WHY THE FIX IS A PANEL KEY
AND NOT JUST A NARROWER DELETE. The suites created their fixtures at
``panel_key='default'`` — the SAME (scope, vertical, panel_key) tuple as the
seeded rows — and ``create_template`` deactivates the prior active row at a
tuple before inserting its successor. So a cleanup that merely deleted "the rows
this test created" would have restored the row count and the key set exactly
while leaving the platform's seeded template ``is_active = false``: the resolve
endpoint still 404s, and a row-count check still reports clean. The only way to
stop a test from deactivating a seeded row is for the test never to write at
that row's tuple.

Hence each suite owns a panel-key PREFIX. Its templates live at keys no seed and
no other suite uses, so:

  - ``create_template`` never deactivates a seeded row — different tuple;
  - version assertions like ``version == 1`` hold by construction rather than by
    the table happening to be empty (three tests in the service suite were
    asserting exactly that, and failed at version 50 once residue accumulated);
  - cleanup is exact — everything at the prefix is the suite's, and nothing of
    the suite's is outside it.

A prefix rather than a single key because these suites also create templates at
``"bad"``, ``"dup"`` and ``"test"`` for validation and duplicate-detection
cases, and those rows are just as platform-level as the rest.
"""

from __future__ import annotations

from app.database import SessionLocal
from app.models.edge_panel_composition import EdgePanelComposition
from app.models.edge_panel_template import EdgePanelTemplate


def purge_edge_panel_scope(panel_key_prefix: str) -> int:
    """Delete every edge-panel template whose panel_key starts with the prefix.

    Returns the number of templates deleted, so a caller can use it as a
    positive control rather than trusting a silent zero.
    """
    if not panel_key_prefix:
        raise ValueError(
            "a blank prefix would purge every platform template — that is the "
            "defect this helper exists to remove"
        )

    session = SessionLocal()
    try:
        pattern = f"{panel_key_prefix}%"
        owned = [
            row[0]
            for row in session.query(EdgePanelTemplate.id)
            .filter(EdgePanelTemplate.panel_key.like(pattern))
            .all()
        ]
        if not owned:
            return 0

        # The compositions FK is ON DELETE RESTRICT, so children go first.
        session.query(EdgePanelComposition).filter(
            EdgePanelComposition.inherits_from_template_id.in_(owned)
        ).delete(synchronize_session=False)

        deleted = (
            session.query(EdgePanelTemplate)
            .filter(EdgePanelTemplate.panel_key.like(pattern))
            .delete(synchronize_session=False)
        )
        session.commit()
        return deleted
    finally:
        session.close()
