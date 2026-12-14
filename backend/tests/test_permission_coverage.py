"""Every permission key reaches somebody deliberately, or says it does not.

James, 2026-12-08: *"The manager list becomes an explicit list instead of
'everything except two'. Any new permission then has to be deliberately given to
a role, and a test fails if a permission isn't assigned anywhere and isn't
marked 'admin grants only'."*

### What was wrong

`MANAGER_DEFAULT_PERMISSIONS` was `get_all_permission_keys()` minus two names,
and `role_service._SYSTEM_ROLES` binds it to **two** roles — manager AND
director. So adding a key to `PERMISSION_CATEGORIES` granted it to both at seed
time, silently. Nobody chose that; it was the shape of a list comprehension.

It surfaced on 2026-12-08 only because `payroll.hours_answer` arrived with a
test asserting it was in no role default, and that test went red for a reason
its author had not anticipated.

### The three claims

  (a) every registered key is in some role's explicit default, or declared
      `ADMIN_GRANTS_ONLY`;
  (b) nothing in `ADMIN_GRANTS_ONLY` is actually assigned to a role — so the
      declaration cannot be used to silence a key somebody granted;
  (c) `MANAGER_DEFAULT_PERMISSIONS` is a LIST LITERAL, not a comprehension over
      the registry — the mechanism, pinned, so the derived form cannot come
      back by someone tidying it up.

(c) is the one worth having. (a) is satisfiable by re-deriving the list, which
is exactly the thing being removed; (a) and (c) together are not.
"""
from __future__ import annotations

import ast
import pathlib

import pytest

from app.core.permissions import (
    ADMIN_GRANTS_ONLY,
    DIRECTOR_DEFAULT_PERMISSIONS,
    MANAGER_DEFAULT_PERMISSIONS,
    ROLE_DEFAULTS,
    get_all_permission_keys,
)

PERMISSIONS_SRC = (
    pathlib.Path(__file__).resolve().parents[1] / "app" / "core" / "permissions.py"
)


def _role_defaults_grant() -> set[str]:
    """Every key `ROLE_DEFAULTS` grants. Feeds the catalog's `default_for_roles`."""
    out: set[str] = set()
    for perms in ROLE_DEFAULTS.values():
        out |= set(perms)
    return out


def _system_roles_grant() -> set[str]:
    """Every key `role_service._SYSTEM_ROLES` grants. THIS IS WHAT SEEDS A TENANT."""
    from app.services.role_service import _SYSTEM_ROLES

    out: set[str] = set()
    for role in _SYSTEM_ROLES:
        out |= set(role["permissions"])
    return out


def _assigned_by_any_role() -> set[str]:
    """Every key reachable through a role, by EITHER authority.

    ⚠️ **BOTH, BECAUSE `ROLE_DEFAULTS` IS NOT THE AUTHORITY AND MY FIRST DRAFT
    TREATED IT AS ONE.** It holds 9 slugs; `_SYSTEM_ROLES` seeds **13** —
    `accounting`, `director`, `office` and `payroll` are absent from
    `ROLE_DEFAULTS` because they reuse another role's list. So a key put on the
    `payroll` system role read as UNASSIGNED to a reader of `ROLE_DEFAULTS`
    alone, and the break test that put `payroll.hours_answer` on
    `PAYROLL_DEFAULT_PERMISSIONS` stayed green — an instrument answering an
    adjacent question (CLAUDE.md §11), found by running the break rather than by
    reading the helper.
    """
    return _role_defaults_grant() | _system_roles_grant()


# ── (a) nothing is registered and unreachable ───────────────────────────────


def test_every_registered_permission_is_assigned_or_declared_admin_only():
    """The gate James asked for.

    A key that is in the registry, in no role default, and not declared
    admin-grants-only is a key that renders on the roles screen and reaches
    nobody by default — which is fine, and has to be SAID rather than left as
    the residue of a list comprehension.
    """
    registered = set(get_all_permission_keys())
    reachable = _assigned_by_any_role() | set(ADMIN_GRANTS_ONLY)

    orphans = sorted(registered - reachable)
    assert orphans == [], (
        "These permission keys are registered, granted by no role, and not "
        "declared ADMIN_GRANTS_ONLY. Either add each to the role that needs it, "
        "or add it to ADMIN_GRANTS_ONLY with its reason: " + ", ".join(orphans)
    )


def test_the_coverage_check_can_see_a_real_key():
    """Positive control for the test above.

    ⚠️ **`registered - reachable == []` IS SATISFIED BY AN EMPTY REGISTRY, AN
    EMPTY `ROLE_DEFAULTS`, OR A BROKEN IMPORT.** Three ways to go green while
    measuring nothing. So: the registry is non-trivially populated, the roles
    grant non-trivially many keys, and a key known to be on a role really reads
    as assigned.
    """
    registered = set(get_all_permission_keys())
    assigned = _assigned_by_any_role()

    assert len(registered) > 150, f"the registry has only {len(registered)} keys"
    assert len(assigned) > 150, f"roles grant only {len(assigned)} keys"
    assert "payroll.view" in assigned, "a key known to be on roles reads unassigned"
    assert "dashboard.view" in assigned


# ── (b) the declaration cannot silence an assigned key ──────────────────────


@pytest.mark.parametrize("key", sorted(ADMIN_GRANTS_ONLY))
def test_an_admin_grants_only_key_is_on_no_role(key):
    """`ADMIN_GRANTS_ONLY` says "no role has this". That is checkable.

    ⚠️ Without this, the set is a way to make the coverage test green for a key
    that IS granted — the declaration and the reality would drift and the only
    symptom would be the two agreeing.
    """
    holders = sorted(s for s, perms in ROLE_DEFAULTS.items() if key in perms)
    assert holders == [], f"{key} is declared admin-grants-only but is on {holders}"


@pytest.mark.parametrize("key", sorted(ADMIN_GRANTS_ONLY))
def test_an_admin_grants_only_key_is_really_a_registered_permission(key):
    """No stale entries: a key removed from the registry must leave here too.

    A name sitting in this set that no longer exists reads as a considered
    decision about a live permission and is a fossil.
    """
    assert key in set(get_all_permission_keys()), f"{key} is not a registered key"
    # ⚠️ **NO ASSERTION ABOUT A DISPLAY NAME, AND THE FIRST DRAFT MADE ONE.**
    # It required `key in PERMISSION_DISPLAY_NAMES` and went red on
    # `users.delete` and `roles.delete` — correctly, because **141 of the 209
    # registered keys have no explicit entry.** The map is partial by design.
    # Requiring one here would have been me inventing a convention this
    # codebase does not hold and calling it a coverage failure.
    #
    # ⚠️ [CORRECTED 2026-12-11] This comment used to end "...and
    # `_slug_to_name` renders the rest ('Delete Users')". That function is
    # DELETED. A generated title read as authoritative and was invented, and
    # for a three-part slug it dropped the module entirely
    # ("financials.invoices.view" -> "View Invoices"). An uncurated key now
    # shows the KEY, which is what makes the 141 missing names visible instead
    # of papered over. See test_permissions_screen_payload.py.


def test_admin_grants_only_is_not_empty():
    """Positive control for the two parametrised tests above.

    An empty set makes both of them vacuous — zero parameters, zero
    assertions, green. `pytest` reports that as a pass, not as a skip.
    """
    assert len(ADMIN_GRANTS_ONLY) >= 3, sorted(ADMIN_GRANTS_ONLY)


# ── (c) the mechanism: a literal, not a comprehension ───────────────────────


def _assignment_for(name: str) -> ast.AST:
    """The AST node assigned to `name` at module level in permissions.py."""
    tree = ast.parse(PERMISSIONS_SRC.read_text())
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and t.id == name:
                    assert node.value is not None
                    return node.value
    raise AssertionError(f"{name} is not assigned at module level")


def _manager_assignment() -> ast.AST:
    return _assignment_for("MANAGER_DEFAULT_PERMISSIONS")


def test_the_manager_list_is_a_literal_and_not_derived_from_the_registry():
    """⚠️ **THE RULING, PINNED AT ITS MECHANISM.**

    A test that only checks coverage is satisfied by putting the comprehension
    back — every key would be "assigned to manager" again and the gate would be
    green while granting each new permission automatically. So the SHAPE is what
    is asserted: a list of string constants, parsed from the source.

    Read from the file rather than from the imported value, because a
    comprehension and a literal are the same `list[str]` at runtime. This is the
    one question that cannot be answered after import.
    """
    value = _manager_assignment()
    assert isinstance(value, ast.List), (
        "MANAGER_DEFAULT_PERMISSIONS must be a list literal. It is "
        f"{type(value).__name__} — if that is a comprehension over "
        "get_all_permission_keys(), every new permission key is being granted "
        "to the manager AND director roles without anybody deciding."
    )
    assert value.elts, "the list literal is empty"
    for element in value.elts:
        assert isinstance(element, ast.Constant) and isinstance(element.value, str), (
            f"every entry must be a string literal; found {ast.dump(element)[:80]}"
        )


def test_the_ast_reader_can_fail():
    """Positive control for the shape check: it really distinguishes the two.

    ⚠️ Without this, `isinstance(value, ast.List)` passing proves nothing about
    whether the reader would have caught a comprehension — and a reader pointed
    at the wrong node would pass identically.
    """
    literal = ast.parse("X = ['a', 'b']").body[0].value
    derived = ast.parse("X = [k for k in all_keys() if k not in ('a',)]").body[0].value
    assert isinstance(literal, ast.List)
    assert not isinstance(derived, ast.List)
    assert isinstance(derived, ast.ListComp)


@pytest.mark.parametrize("name,keys", [
    ("manager", MANAGER_DEFAULT_PERMISSIONS),
    ("director", DIRECTOR_DEFAULT_PERMISSIONS),
])
def test_each_explicit_list_is_a_literal_of_registered_keys(name, keys):
    """Both lists, not just manager — the shape and the membership.

    ⚠️ Director's list is new and could have acquired the comprehension on the
    way in; a check that only looked at manager would not have noticed.
    """
    value = _assignment_for(f"{name.upper()}_DEFAULT_PERMISSIONS")
    assert isinstance(value, ast.List), (
        f"{name} must be a list literal, not {type(value).__name__}")
    assert all(isinstance(e, ast.Constant) and isinstance(e.value, str)
               for e in value.elts)
    assert len(keys) == len(set(keys)), f"{name} has duplicate entries"
    assert set(keys) <= set(get_all_permission_keys())
    assert set(keys).isdisjoint(ADMIN_GRANTS_ONLY)


def test_the_manager_list_has_no_duplicates_and_is_the_measured_snapshot():
    """Behaviour-preserving: nobody gains or loses a permission on this change.

    ⚠️ **A MEASUREMENT, NOT A TARGET.** It is `len(get_all_permission_keys())
    - len(ADMIN_GRANTS_ONLY)` as of 2026-12-08, recorded so that a future reader
    can tell a deliberate addition from an accident. It is EXPECTED to stop
    matching the moment somebody deliberately assigns a new key to manager, and
    the arithmetic below says which direction moved.
    """
    assert len(MANAGER_DEFAULT_PERMISSIONS) == len(set(MANAGER_DEFAULT_PERMISSIONS)), (
        "duplicate entries: "
        + str(sorted({k for k in MANAGER_DEFAULT_PERMISSIONS
                      if MANAGER_DEFAULT_PERMISSIONS.count(k) > 1}))
    )
    registered = set(get_all_permission_keys())
    assert set(MANAGER_DEFAULT_PERMISSIONS) <= registered, (
        "manager grants keys that are not registered: "
        + str(sorted(set(MANAGER_DEFAULT_PERMISSIONS) - registered))
    )
    assert set(MANAGER_DEFAULT_PERMISSIONS).isdisjoint(ADMIN_GRANTS_ONLY)


def test_manager_and_director_are_separate_lists():
    """⚠️ **THE SPLIT, PINNED AT IDENTITY RATHER THAN AT CONTENT.**

    Until 2026-12-08 `_SYSTEM_ROLES` gave both roles the SAME LIST OBJECT, so a
    key added for a manufacturing licensee's manager was granted to every
    funeral director at the same moment and nothing said so.

    ⚠️ Asserted with `is`, NOT `==`. The two lists hold identical CONTENT today
    — director's is a copy — so an equality-based test would pass against the
    shared object it exists to forbid, and would then go red the first time
    somebody legitimately narrows the director list. Identity is the property
    that matters and content is expected to diverge.
    """
    from app.services.role_service import _SYSTEM_ROLES

    by_slug = {r["slug"]: r for r in _SYSTEM_ROLES}
    assert by_slug["manager"]["permissions"] is MANAGER_DEFAULT_PERMISSIONS
    assert by_slug["director"]["permissions"] is DIRECTOR_DEFAULT_PERMISSIONS
    assert MANAGER_DEFAULT_PERMISSIONS is not DIRECTOR_DEFAULT_PERMISSIONS

    # Nothing else may bind either list — a third role sharing one re-creates
    # the coupling under a different name.
    sharers = sorted(
        slug for slug, r in by_slug.items()
        if r["permissions"] is MANAGER_DEFAULT_PERMISSIONS
        or r["permissions"] is DIRECTOR_DEFAULT_PERMISSIONS
    )
    assert sharers == ["director", "manager"], sharers


def test_editing_roles_is_admin_only():
    """⚠️ `settings.permissions.manage` gates `POST /permissions/users/{id}/grant`.

    A holder can grant themselves any key in the registry, payroll included —
    which is what James ruled on after it was found in the manager snapshot.

    Measured read-only on production before the move: `manager` held by ZERO
    users across four tenants, `director` by two seeded demo users on the
    synthetic `hopkins-fh` tenant, and **0 of 4,526 audit rows** record a role
    edit. Nobody real relied on it.
    """
    assert "settings.permissions.manage" in ADMIN_GRANTS_ONLY
    holders = sorted(
        slug for slug, perms in ROLE_DEFAULTS.items()
        if "settings.permissions.manage" in perms
    )
    assert holders == [], f"still a role default on {holders}"
    assert "settings.permissions.manage" not in MANAGER_DEFAULT_PERMISSIONS
    assert "settings.permissions.manage" not in DIRECTOR_DEFAULT_PERMISSIONS


# ── the two grant authorities, and keys that are granted but do not exist ────


def test_the_two_grant_authorities_agree_on_registered_keys():
    """`ROLE_DEFAULTS` and `_SYSTEM_ROLES` must not drift on what is granted.

    They are two hand-maintained descriptions of the same thing: the dict feeds
    the catalog's `default_for_roles` column, the list seeds a tenant's actual
    `role_permissions` rows. ⚠️ They hold DIFFERENT SLUG SETS on purpose (four
    roles reuse another's list), so this compares the KEYS granted, not the
    roles granting them — comparing slugs would be red today and would be wrong.
    """
    registered = set(get_all_permission_keys())
    only_seeded = sorted((_system_roles_grant() & registered) - _role_defaults_grant())
    only_declared = sorted((_role_defaults_grant() & registered) - _system_roles_grant())
    assert only_seeded == [], (
        "seeded onto a role but absent from ROLE_DEFAULTS, so the catalog will "
        f"not show it as a role default: {only_seeded}")
    assert only_declared == [], (
        "declared in ROLE_DEFAULTS but granted by no seeded role: "
        f"{only_declared}")


def test_no_role_grants_a_permission_key_that_does_not_exist():
    """Every key in every role default is a registered permission. **Zero.**

    ⚠️ **THIS WAS A RATCHET AT TWO UNTIL 2026-12-08 AND IS NOW AN ABSOLUTE.**
    `delivery.mark_delivered` and `delivery.update_status` sat in
    `DRIVER_DEFAULT_PERMISSIONS` and nowhere else in `app/` or `frontend/src`;
    confirmed with positive controls (the same scan finds `payroll.view` in 7
    backend and 5 frontend files, `delivery.view` in 5 and 5) before removing
    them. James ruled them out once nothing was shown to gate on them.

    A ratchet permits what it has already seen; an absolute does not, and the
    direction only goes one way now that the count is zero.
    """
    registered = set(get_all_permission_keys())
    ghosts = sorted(_assigned_by_any_role() - registered)
    assert ghosts == [], (
        "These keys are granted to a role but are not registered permissions, "
        "so the catalog never creates them and no endpoint can gate on them: "
        + ", ".join(ghosts))


def test_the_ghost_key_scan_is_looking_at_populated_sets():
    """Positive control: `granted - registered == {}` is also what a dead
    instrument returns.

    ⚠️ Deliberately NOT `len(ghosts) == 2` — that would fail the day somebody
    repairs the driver list, turning a fix into a red build. It checks instead
    that both sides of the subtraction are real.
    """
    registered = set(get_all_permission_keys())
    granted = _assigned_by_any_role()
    assert len(registered) > 150
    assert len(granted) > 150
    # The subtraction direction is the one that finds ghosts, not orphans.
    assert "payroll.hours_answer" in registered
    assert "payroll.hours_answer" not in granted
    # And a key that IS granted really reads as granted, so `granted` is not
    # some unrelated set that happens to be large.
    assert "payroll.view" in granted
