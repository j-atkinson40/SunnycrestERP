"""Every registered fragment is declared either RENDERED through the note or NOT YET.

James, 2026-12-09: *"fragment tests go through emit_for_user (the composed
note), never only the condition function. Add a guard that every registered
fragment has at least one test rendering it through the note."*

⚠️ **WHAT PROVOKED IT.** `payroll_question_for_you` shipped in #67 returning
`predicate={}`, which `_validate_instance` refuses. Every instance it produced
was rejected and the Tuesday reminder appeared on **nobody's note** for a week.
Its tests were not absent — they called `needs_reminder` directly and asserted
the right rows came back. `emit_for_user` detected the breakage on the first
evaluation and logged *"produced 1 instance(s) and ALL were rejected — broken,
not quiet"* at ERROR, correctly, into a green test run that nobody re-read.

**Two halves, and only together do they close it:**

  1. `tests/conftest.py` flips `emission._RAISE_ON_TOTAL_REJECTION`, so a
     fragment in that state FAILS a test run instead of logging. That catches
     #67's defect for every fragment, present and future, at whatever moment
     any test happens to drive its condition — which is what actually found it.
  2. The declaration below. A fragment is listed as rendered through the note,
     or listed as not yet with what it needs. **A new fragment is in neither
     list and fails this file**, so it cannot be added without its author
     deciding which it is.

⚠️ **THE SECOND HALF IS A RATCHET, NOT A GATE, AND SAYING SO IS THE POINT.**
8 of 14 fragments have no test that renders them. Requiring all 14 today would
mean seeding eight domains in this commit; CLAUDE.md §11 is explicit that
removal is the LAST step and that the honest interim is an enforced DIRECTION.
`CEILING` may only ever be edited downward.

⚠️ **AND THIS FILE CANNOT PROVE THE POSITIVE CLAIM.** It cannot check that some
other test renders `weekly_dues`; nothing inside a test file can see the rest of
the suite. `RENDERED_THROUGH_THE_NOTE` is a DECLARATION measured by hand (see
the docstring on it), and its reliability rests on half (1), which is a
mechanism rather than a claim. A reader who takes this file as evidence that six
fragments are covered is reading it for more than it says.
"""
from __future__ import annotations

import pytest

from app.services.fragments import emission
from app.services.fragments.registry import _REGISTRY, get_registry
from app.services.fragments.types import (
    Audience,
    FragmentDeclaration,
    FragmentInstance,
)
from app.services.fragments.synthesis import compose, plain

#: Fragments a test drives through `emit_for_user` or `GET /note/today`.
#:
#: ⚠️ **MEASURED, NOT ASSUMED — AND THE METHOD MATTERS.** Taken 2026-12-09 by
#: patching `emission._validate_instance` to record every (fragment_id,
#: accepted) pair and running every test file that can reach the composer. That
#: population was enumerated from the APP side rather than by grepping test
#: files for a name: `emit_for_user` has exactly two callers in `app/`, both in
#: `api/routes/note.py` (`GET /today`, `POST /defer`), so the files that can
#: render a fragment are the ones referencing `emit_for_user`, `note/today` or
#: `note/defer` — nine of them.
#:
#: ⚠️ A first attempt patched `emission.emit_for_user` and observed NOTHING,
#: because the tests import that name directly; `_validate_instance` is looked
#: up as a module global at call time and does reach them. An instrument that
#: cannot see returns what a true absence returns.
#:
#: ⚠️ The run carried 38 pre-existing failures, so a fragment listed below as
#: not-yet-rendered MIGHT render in a green world. That direction is the safe
#: one — the list claims less coverage than may exist — and it resolves when
#: somebody moves an id up and the ceiling comes down.
RENDERED_THROUGH_THE_NOTE: frozenset[str] = frozenset({
    "collections_outstanding",
    "payroll_question_for_you",
    "payroll_questions_waiting",
    "payroll_union_form_due",
    "payroll_week_open",
    "tasks_due_today",
    # ⚠️ Added 2026-12-10, both by `test_payroll_note_lines_through_the_note.py`.
    # James: *"Those are the lines Susan relies on, so test them through the
    # note now instead of waiting."* `weekly_dues` is the fragment the area
    # suite names as THE payroll fragment while asserting it from the
    # registry; `payroll_question_returned` shipped in the same commit as the
    # one that turned out to be broken.
    "weekly_dues",
    "payroll_question_returned",
    # ⚠️ Added 2026-12-10 per James's ruling 2, all three by
    # `test_payroll_note_lines_through_the_note.py`, each on the note route as
    # well as the composer.
    "payroll_hours_arrived",
    "payroll_register_matched",
    "payroll_vacation_pay",
})

#: Fragments NO test renders. Each entry says what it would take.
#:
#: ⚠️ **AN ENTRY HERE IS A FRAGMENT WHOSE "BROKEN" AND "QUIET" ARE STILL
#: INDISTINGUISHABLE.** `payroll_question_returned` is the sharp one: it shipped
#: in the same commit as the fragment that turned out to be broken, and the only
#: reason we know it is not broken the same way is that somebody read its
#: predicate.
NOT_YET_RENDERED_THROUGH_THE_NOTE: dict[str, str] = {
    "anomaly_watchlist":
        "Needs unresolved AgentAnomaly rows for the caller's tenant.",
    "compliance_flags":
        "Needs compliance items in a flagged state.",
    "expense_posting_map":
        "Needs an expense category with no GL mapping.",
}

#: ⚠️ **MAY ONLY EVER BE EDITED DOWNWARD.** A literal, so lowering it is a
#: visible decision in a diff rather than a number that drifts. Raising it is
#: the one edit this file exists to make conspicuous.
#:
#: 8 -> 6 -> 3 on 2026-12-10. First `weekly_dues` and
#: `payroll_question_returned` — the two James named as the lines Susan relies
#: on — then, on his ruling 2, the three remaining payroll lines:
#: `payroll_hours_arrived`, `payroll_register_matched`, `payroll_vacation_pay`.
#:
#: ⚠️ **THE THREE LEFT ARE NOT PAYROLL'S AND NOT ANYONE'S YET.**
#: `anomaly_watchlist`, `compliance_flags` and `expense_posting_map` belong to
#: the accounting substrate. Every payroll note line now renders through the
#: note, which is the claim `test_note_composed_by_area.py` has been leaning on
#: since Payroll 5a.
CEILING = 3


# ── the partition: a new fragment cannot arrive undeclared ─────────────────


def test_every_registered_fragment_is_declared_one_way_or_the_other():
    """⚠️ **THE GUARD.** A fragment added without a note test and without an
    entry in the not-yet list fails here, naming itself.

    This is the whole enforcement of "every registered fragment has at least
    one test rendering it through the note": not that the coverage exists
    today — it does not for eight of them — but that its absence has to be
    written down by the person adding the fragment.
    """
    registered = set(get_registry())
    declared = RENDERED_THROUGH_THE_NOTE | set(NOT_YET_RENDERED_THROUGH_THE_NOTE)

    undeclared = registered - declared
    assert not undeclared, (
        f"{sorted(undeclared)} are registered and declared neither rendered "
        "through the note nor not-yet. Add a test that asserts the fragment id "
        "on `emit_for_user` output (see "
        "test_note_own_questions_regardless_of_area.py) and list it in "
        "RENDERED_THROUGH_THE_NOTE — or list it in "
        "NOT_YET_RENDERED_THROUGH_THE_NOTE with what it would take, and leave "
        "CEILING alone."
    )

    stale = declared - registered
    assert not stale, (
        f"{sorted(stale)} are declared here and no longer registered. A stale "
        "entry makes the ceiling read lower than the real gap."
    )


def test_the_two_lists_are_disjoint():
    """A fragment in both would be counted as covered and as owed."""
    both = RENDERED_THROUGH_THE_NOTE & set(NOT_YET_RENDERED_THROUGH_THE_NOTE)
    assert not both, sorted(both)


def test_the_ratchet_only_goes_down():
    """⚠️ Two assertions, because one is satisfiable by the defect.

    `len <= CEILING` alone passes forever if CEILING is above the real count —
    a ceiling with slack has stopped ratcheting and rejects nothing. So the
    equality is asserted too, which forces the literal down in the same commit
    that fixes a fragment. CLAUDE.md §11: a ratchet needs two positive controls.
    """
    n = len(NOT_YET_RENDERED_THROUGH_THE_NOTE)
    assert n <= CEILING, (
        f"{n} fragments are unrendered against a ceiling of {CEILING}. The "
        "ceiling may only be edited DOWNWARD."
    )
    assert n == CEILING, (
        f"{n} unrendered against CEILING={CEILING}: the ceiling has slack and "
        f"has stopped ratcheting. Set CEILING = {n}."
    )


def test_every_not_yet_entry_says_what_it_would_take():
    """A bare id is a backlog item nobody can pick up."""
    for fid, reason in NOT_YET_RENDERED_THROUGH_THE_NOTE.items():
        assert reason.strip(), f"{fid} is listed with no reason"
        assert len(reason.strip()) > 20, f"{fid}: {reason!r} says nothing actionable"


def test_the_lists_are_not_empty():
    """⚠️ The control. Every assertion above is satisfied by two empty lists
    and an empty registry."""
    assert len(get_registry()) >= 14, len(get_registry())
    assert RENDERED_THROUGH_THE_NOTE, "nothing is claimed rendered"
    assert NOT_YET_RENDERED_THROUGH_THE_NOTE, (
        "nothing is owed — if that is true, delete this file and require the "
        "coverage outright")


# ── half (1): the strictness is ON, and it really raises ───────────────────


_BROKEN = "ratchet_probe_all_instances_rejected"


@pytest.fixture
def broken_fragment():
    """A fragment whose every instance is refused — #67's exact shape.

    `predicate={}` is what `_validate_instance` rejects, so the condition
    yields one instance and nothing survives.
    """
    assert _BROKEN not in get_registry()
    from app.services.fragments.registry import register_fragment

    register_fragment(FragmentDeclaration(
        fragment_id=_BROKEN,
        label="Probe",
        audience=Audience.any_authenticated(),
        area="payroll",
        kind="non_prompt",
        condition=lambda db, *, user: [FragmentInstance(
            subject_id="probe",
            payload=compose([plain("x")], title="Probe", priority=1),
            predicate={},            # ← the #67 defect, on purpose
            condition_inputs={"n": 1})],
        target_surface="focus",
        target_key="weekly-payroll",
        subject_kind="payroll_week_end",
    ))
    try:
        yield _BROKEN
    finally:
        # ⚠️ `_REGISTRY`, not `get_registry()`, which returns a COPY — popping
        # the copy leaves the probe registered for every later test in the run.
        _REGISTRY.pop(_BROKEN, None)
        assert _BROKEN not in get_registry(), "the probe outlived its test"


def test_strictness_is_enabled_in_tests():
    """⚠️ Asserted, because it is set by `conftest.py` at collection time and
    a file that stopped importing it would lose the enforcement silently."""
    assert emission._RAISE_ON_TOTAL_REJECTION is True, (
        "the all-instances-rejected guard is OFF in this test run — "
        "`tests/conftest.py` sets it, and without it a fragment that emits "
        "nothing logs at ERROR into a passing run, which is how #67 survived "
        "a week"
    )


def test_an_all_rejected_fragment_FAILS_the_run(broken_fragment, seeded_user):
    """⚠️ **THE BREAK TEST, SHIPPED.** Half (1) is only worth something if it
    fires; this is a fragment in exactly #67's state and the run must fail."""
    from app.services.fragments.emission import FragmentEmissionError, emit_for_user
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        with pytest.raises(FragmentEmissionError, match="ALL were rejected"):
            emit_for_user(db, user=seeded_user, fragment_ids=[broken_fragment])
    finally:
        db.close()


def test_with_strictness_OFF_the_same_fragment_only_logs(
    broken_fragment, seeded_user, monkeypatch
):
    """⚠️ The control that the test above measures the FLAG and not something
    else. With the production behaviour restored, the identical fragment
    returns an empty list — which is #67, and is what a green run looked like
    for a week."""
    from app.services.fragments.emission import emit_for_user
    from app.database import SessionLocal

    monkeypatch.setattr(emission, "_RAISE_ON_TOTAL_REJECTION", False)
    db = SessionLocal()
    try:
        out = emit_for_user(db, user=seeded_user, fragment_ids=[broken_fragment])
    finally:
        db.close()
    assert out == [], "the production path must stay forgiving"


@pytest.fixture
def seeded_user():
    """An active user of the canonical tenant **whose role is UNLIMITED**.

    ⚠️ **THE FIRST DRAFT TOOK ANY ACTIVE USER AND THE BREAK TEST DID NOT
    RAISE** — which read as "the strictness is not wired" and was the opposite.
    The probe is tagged `area="payroll"`, so for a user whose role is limited
    to anything else the AREA gate drops it before the condition runs: no
    instances, nothing rejected, nothing to raise about. A result that could
    only ever have come out one way, presented as though it discriminated.
    (The role it happened to pick was testco's `office`, which on this database
    has acquired an area limit — the same state that makes
    `test_opas_capabilities.py` refuse to run.)

    So the role is required to be NULL-areas and that is asserted, not hoped
    for: a limited role here turns a working guard into a silent pass.
    """
    from app.database import SessionLocal
    from app.models.role import Role
    from app.models.user import User

    db = SessionLocal()
    try:
        row = (db.query(User, Role)
               .join(Role, Role.id == User.role_id)
               .filter(User.company_id == "staging-test-001")
               .filter(User.is_active.is_(True))
               .filter(Role.limited_to_areas.is_(None))
               .first())
        if row is None:
            pytest.skip(
                "testco has no active user on an unlimited role — the probe "
                "is payroll-tagged and a limited role would drop it before "
                "its condition ran, making the break test pass vacuously")
        u, role = row
        assert role.limited_to_areas is None, role.limited_to_areas
        db.expunge(u)
        return u
    finally:
        db.close()
