"""What the permissions screen renders, asserted against the registry itself.

Briefed by James: the screen comes "from the registry — grouped by category,
display names with slug fallback, every registered key present by test,
admin-grants-only marked".

⚠️ WHY THIS FILE EXISTS, MEASURED RATHER THAN ASSERTED. The screen used to
render `TOGGLE_SECTIONS`, a HAND-MAINTAINED list in
`UserPermissionsSection.tsx`. Measured 2026-12-11: **46 slugs on the screen
against 209 in the registry — 163 permissions an admin could not see or
toggle.** Nothing reconciled the two, so every permission added after that list
was written was invisible by default, and an override on an unlisted key
rendered as nothing at all: no row, no "granted by" line, no sign it existed.

⚠️ AND THE REGISTRY-DRIVEN PATH WAS ALREADY BUILT AND UNCONSUMED. The API has
served all 209 from `GET /api/v1/permissions` the whole time, and
`permissionService.getPermissionsByCategory()` existed in the frontend with
**exactly one reference in the codebase: its own definition.** That is
CLAUDE.md §11's "complete machinery behind an unprovisioned entrance" — every
read site correct, nothing producing the input. These tests pin the payload so
the screen can depend on it.
"""

from __future__ import annotations

from app.core.permissions import (
    ADMIN_GRANTS_ONLY,
    PERMISSION_CATEGORIES,
    PERMISSION_DISPLAY_NAMES,
    get_all_permission_keys,
    get_permissions_by_category,
)


def _flat() -> list[dict]:
    return [p for perms in get_permissions_by_category().values() for p in perms]


def test_every_registered_key_is_on_the_screen():
    """The brief's central requirement: no permission is invisible.

    This is the check that would have failed against the hand-maintained list,
    on 163 of 209 keys.
    """
    served = [p["slug"] for p in _flat()]
    registered = set(get_all_permission_keys())

    # NON-ZERO: a registry that returned nothing would satisfy every
    # set-difference below vacuously.
    assert len(registered) > 100, f"only {len(registered)} registered keys?"

    missing = registered - set(served)
    assert missing == set(), (
        f"{len(missing)} registered permissions are not on the screen: "
        f"{sorted(missing)[:10]}"
    )


def test_the_screen_invents_no_permission():
    """The other direction: nothing on the screen that the registry does not hold.

    A slug the registry dropped would read as a live permission and is a
    fossil — the same stance `test_permission_coverage` takes on
    ADMIN_GRANTS_ONLY entries.
    """
    served = {p["slug"] for p in _flat()}
    registered = set(get_all_permission_keys())
    assert served - registered == set(), (
        f"the screen offers permissions the registry does not define: "
        f"{sorted(served - registered)}"
    )


def test_each_key_appears_once():
    """A key in two categories would render twice and toggle inconsistently."""
    served = [p["slug"] for p in _flat()]
    dupes = {s for s in served if served.count(s) > 1}
    assert dupes == set(), f"these slugs appear in more than one category: {sorted(dupes)}"


def test_grouped_by_the_registry_s_own_categories():
    """Grouped by category, and by the registry's categories — not a copy."""
    byc = get_permissions_by_category()
    assert set(byc) == set(PERMISSION_CATEGORIES), (
        "the payload's categories have drifted from PERMISSION_CATEGORIES"
    )
    # NON-ZERO, and every category carries something: an empty group renders a
    # heading with nothing under it.
    assert len(byc) >= 8
    empty = [c for c, perms in byc.items() if not perms]
    assert empty == [], f"categories with no permissions: {empty}"
    for p in _flat():
        assert p["category"] in PERMISSION_CATEGORIES


def test_admin_grants_only_is_marked_exactly():
    """Marked — and marked on exactly the right keys, in both directions."""
    marked = {p["slug"] for p in _flat() if p["admin_grants_only"]}
    # NON-ZERO: an empty ADMIN_GRANTS_ONLY would make this vacuous, which is
    # the control `test_permission_coverage` already keeps on that set.
    assert len(ADMIN_GRANTS_ONLY) >= 3
    assert marked == set(ADMIN_GRANTS_ONLY), (
        f"marked {sorted(marked)} but the registry says "
        f"{sorted(ADMIN_GRANTS_ONLY)}"
    )
    unmarked = [p["slug"] for p in _flat() if not p["admin_grants_only"]]
    # And the flag discriminates rather than being set everywhere.
    assert len(unmarked) > len(marked)


def test_a_display_name_is_curated_or_it_is_the_slug():
    """Display names with slug fallback — and NOTHING in between.

    ⚠️ THIS IS THE TEETH AGAINST A TITLE GENERATOR COMING BACK. The payload
    used to render `_slug_to_name`, which turned "users.delete" into "Delete
    Users" and, for a three-part slug, dropped the module entirely
    ("financials.invoices.view" -> "View Invoices"). 141 of the 209 keys have
    no curated name, so that generator wrote most of what an admin read while
    granting access. A name that is neither curated nor the key is a
    constructed name, and this test refuses one.
    """
    curated = 0
    fell_back = 0
    for p in _flat():
        slug, shown = p["slug"], p["display_name"]
        if slug in PERMISSION_DISPLAY_NAMES:
            assert shown == PERMISSION_DISPLAY_NAMES[slug], (
                f"{slug} has a curated name but the screen shows {shown!r}"
            )
            curated += 1
        else:
            assert shown == slug, (
                f"{slug} has no curated name, so the screen must show the key "
                f"itself; it shows {shown!r}. A generated title reads as "
                "authoritative and is invented."
            )
            fell_back += 1

    # NON-ZERO IN BOTH ARMS: this test is only evidence if both branches ran.
    # 68 curated / 141 fallback when written; asserted as ranges so the test
    # does not go red every time somebody writes a display name — which is the
    # direction we WANT this to move.
    assert curated > 20, f"only {curated} curated names exercised"
    assert fell_back > 20, f"only {fell_back} fallbacks exercised"
    assert curated + fell_back == len(_flat())
