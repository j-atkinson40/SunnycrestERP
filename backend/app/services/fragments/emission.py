"""Fragment emission — audience gate, then condition, then instances.

⚠️ AUDIENCE FAILURE MEANS NON-EXISTENCE, NOT INERT RENDERING. Per DECISIONS
2026-09-04 ("Prose fragments declare four things"): "lacking the permission
means the fragment does not exist rather than rendering inert." So a fragment
whose audience predicate fails is never evaluated — its condition does not run,
it produces no instance, and nothing about it reaches the caller. This is
stronger than filtering the output, and the difference is observable: a
disabled-but-present fragment leaks the existence of work the user may not know
about, which on a prose surface means leaking a sentence about it.

The gate reads the EXISTING permission system —
`permission_service.user_has_permission` and `module_service.is_module_enabled`
— exactly as `command_bar/retrieval.py:241-249` does. No parallel system.

⚠️ WHAT THIS MODULE DELIBERATELY DOES NOT DO. Per the dispatch's do-not-build
line: there is no fragment-keyed cache invalidation here. The salvage
investigation established that `pulse.composition_cache.invalidate_for_user`
evicts every cached composition for a user across all work_areas hashes and
minute windows — whole-surface eviction, which re-composes everything and so
re-words everything, defeating the wording stability the contract exists to
protect. Fragment-keyed invalidation is real new work and belongs to the
surface arc.

THE SEAM IS HERE: `emit_for_user` is a pure read. Nothing caches its result and
nothing invalidates it. The surface arc adds a cache keyed on
`(user_id, fragment_id, instance_key)` and drives eviction from per-fragment
condition_inputs divergence rather than from whole-user eviction. Do not build
across this seam from either side.
"""

from __future__ import annotations

import json
from urllib.parse import quote

import logging
from dataclasses import dataclass
from typing import Sequence

from sqlalchemy.orm import Session

from app.core.areas import (
    allowed_area_grants,
    area_admits_read,
    is_grant_scoped_fragment,
)
from app.models.role import Role
from app.models.user import User
from app.services.fragments.registry import get_registry
#: ⚠️ DERIVED FROM MEASUREMENT, NOT PICKED. The largest real predicate is
#: `collections_outstanding` at 124 URL-encoded characters; the smallest real
#: EXPANSION that must be refused is a five-id list at 355. 256 sits between
#: them with room for a predicate roughly twice the largest real one, and
#: refuses even a short id list.
MAX_PREDICATE_URL_CHARS = 256

from app.services.fragments.types import (
    FragmentDeclaration,
    FragmentInstance,
)

logger = logging.getLogger(__name__)


class FragmentEmissionError(RuntimeError):
    """An instance violated a declaration at emission time."""


@dataclass(frozen=True)
class EmittedFragment:
    """A declaration paired with one of its instances, ready to compose.

    The note surface consumes a list of these. It carries the declaration by
    reference rather than by copy so the renderer reads `kind`, `dismissible`,
    `target_surface`/`target_key` off the single source of truth.
    """

    declaration: FragmentDeclaration
    instance: FragmentInstance

    @property
    def fragment_id(self) -> str:
        return self.declaration.fragment_id

    @property
    def instance_key(self) -> str:
        """(5) IDENTITY — DERIVED, never supplied by the condition.

        Two evaluations of the same condition over the same subject produce
        the same key, which is the whole property. The condition cannot key on
        its own run because it never gets to choose the key.
        """
        return (
            f"{self.declaration.fragment_id}"
            f":{self.declaration.subject_kind}"
            f":{self.instance.subject_id}"
        )

    @property
    def priority(self) -> int:
        return self.instance.payload.priority


def audience_admits(db: Session, user: User, decl: FragmentDeclaration) -> bool:
    """Evaluate declaration (1) against the existing permission system.

    Mirrors the command-bar gate pipeline, including the `admin` short-circuit
    that `permission_service.user_has_permission` already implements
    internally, so this function does not re-derive role logic.
    """
    from app.services.module_service import is_module_enabled
    from app.services.permission_service import user_has_permission

    aud = decl.audience

    if aud.required_permission and not user_has_permission(
        user, db, aud.required_permission
    ):
        return False

    if aud.required_module and not is_module_enabled(
        db, user.company_id, aud.required_module
    ):
        return False

    if aud.required_extension:
        from app.services.extension_service import is_extension_enabled

        if not is_extension_enabled(db, user.company_id, aud.required_extension):
            return False

    return True


def _validate_instance(
    decl: FragmentDeclaration, inst: FragmentInstance
) -> None:
    """Enforce the per-instance half of declaration (3), plus (2)'s snapshot.

    ⚠️ NON-EMPTY SCOPE IS THE POINT. Per DECISIONS 2026-09-04: a fragment
    "opens the scheduling Focus already scoped to tomorrow, not a generic
    surface the user then filters," and "an href with no scope carry does not
    satisfy this." An empty scope IS an href with no scope carry wearing a
    dict, so it is rejected here rather than degrading silently into the
    behaviour the decision was written to prevent.
    """
    if not inst.subject_id or not str(inst.subject_id).strip():
        raise FragmentEmissionError(
            f"{decl.fragment_id}: declaration (5) requires a subject_id — what "
            "this instance is ABOUT. The instance key is derived from it, and "
            "the surface arc keys deferral and settling on that."
        )
    if not inst.predicate:
        raise FragmentEmissionError(
            f"{decl.fragment_id}/{inst.subject_id}: declaration (3) requires a "
            "NON-EMPTY predicate. A fragment must carry scope into what it "
            "opens; an empty predicate is an unscoped href in a dict."
        )
    # ⚠️ THE PREDICATE HAS TO FIT IN A URL, AND THAT IS ENFORCED HERE RATHER
    # THAN TRUSTED. Measured 2026-09-10: five anomaly ids cost 355 URL-encoded
    # characters, so ~30 reaches the practical ceiling. A predicate that
    # exceeded it would work locally and break the day someone shared a link —
    # a failure whose trigger is not the code path but the DATA VOLUME, which
    # is the kind that ships.
    #
    # The bound is on SIZE, not on type: `severity_in: ["critical","high"]` is
    # a genuine predicate that happens to be a list, while `anomaly_ids` is an
    # expansion that happens to be one. Type cannot separate them; the split
    # declares which is which, and this catches a predicate that is secretly
    # an expansion anyway.
    encoded = quote(json.dumps(dict(inst.predicate), sort_keys=True, default=str))
    if len(encoded) > MAX_PREDICATE_URL_CHARS:
        raise FragmentEmissionError(
            f"{decl.fragment_id}/{inst.subject_id}: the predicate is "
            f"{len(encoded)} URL-encoded characters, over the "
            f"{MAX_PREDICATE_URL_CHARS} limit. A predicate names what the "
            "entrance MEANS and must survive a shared link; an id list belongs "
            "in `expansion`, which is payload and never reaches the URL."
        )
    if inst.condition_inputs is None:
        raise FragmentEmissionError(
            f"{decl.fragment_id}/{inst.subject_id}: declaration (2) requires "
            "condition_inputs — the enumerable snapshot the surface arc's "
            "deferral diffs to wake a prompt on divergence."
        )


#: ⚠️ **TEST-ONLY STRICTNESS. SET BY `tests/conftest.py`, NEVER BY APP CODE.**
#:
#: When true, a fragment whose instances are ALL rejected raises instead of
#: logging. See the branch at the bottom of `emit_for_user` for why the log was
#: not enough, and why production keeps the forgiving behaviour.
#:
#: ⚠️ A flag that suppresses a guard is an inherited premise (CLAUDE.md §11),
#: so this one is the other way round: the default is the PRODUCTION behaviour
#: and the test harness opts IN. Nothing a session writes can silence a check
#: by forgetting a variable — forgetting it loses the strictness in tests,
#: which `test_fragment_note_rendering_ratchet.py` asserts is on.
_RAISE_ON_TOTAL_REJECTION = False


def emit_for_user(
    db: Session,
    *,
    user: User,
    fragment_ids: Sequence[str] | None = None,
) -> list[EmittedFragment]:
    """Emit every fragment instance this user should see, highest priority first.

    `fragment_ids` restricts evaluation to named types (tests, and the surface
    arc's per-fragment regeneration). None means all registered types.

    A condition that raises is logged and skipped: one bad fragment type must
    not blank the note. This mirrors the task-subscriber registry's isolated
    try/except per subscriber.
    """
    out: list[EmittedFragment] = []

    # (6) AREA — resolved ONCE per call, not per fragment. `None` here means an
    # unlimited role and is NOT the same as `{}`; see `allowed_area_grants`.
    role = db.query(Role).filter(Role.id == user.role_id).first()
    grants = allowed_area_grants(role.limited_to_areas if role else None)

    for fragment_id, decl in get_registry().items():
        if fragment_ids is not None and fragment_id not in fragment_ids:
            continue

        # (6) AREA — checked BEFORE the audience and before the condition, so
        # an out-of-area fragment's query never runs at all. "Non-existence,
        # not inert" applies with more force here than to the audience: the
        # condition for an accounting fragment READS accounting data, and a
        # payroll-limited user's request must not cause that read even if the
        # result would have been discarded.
        # ⚠️ **AND ONE HATCH THROUGH IT, WHICH IS THE PAGE'S HATCH AGAIN.**
        #
        # A reminder about the caller's OWN open question belongs to the caller
        # whatever their role is limited to — `GRANT_SCOPED_FRAGMENTS` says
        # which, exactly, and why each one's condition is safe to run without
        # the area check in front of it.
        #
        # ⚠️ The ordering above is preserved and is the reason this is safe:
        # `audience_admits` runs next, so a user who does not hold
        # `payroll.hours_answer` still never reaches the condition. The
        # exemption moves the area check out of the way; it does not move the
        # audience check, and the audience is what makes the condition's
        # "filtered to the caller" claim mean anything.
        if (
            not area_admits_read(decl.area, grants)
            and not is_grant_scoped_fragment(fragment_id)
        ):
            continue

        # (1) AUDIENCE — non-existence, not inert. The condition below never
        # runs for a user the audience excludes.
        if not audience_admits(db, user, decl):
            continue

        try:
            instances = decl.condition(db, user=user) or []
        except Exception:
            logger.exception(
                "fragment condition failed, skipping: %s", fragment_id
            )
            continue

        accepted = 0
        for inst in instances:
            try:
                _validate_instance(decl, inst)
            except FragmentEmissionError:
                logger.exception(
                    "fragment instance rejected: %s", fragment_id
                )
                continue
            accepted += 1
            out.append(EmittedFragment(declaration=decl, instance=inst))

        # ⚠️ THE ONLY POINT WHERE BROKEN AND QUIET ARE DISTINGUISHABLE.
        #
        # A fragment whose condition yields nothing is having a quiet day, which
        # canon says is correct behaviour. A fragment whose condition yields
        # instances and has EVERY ONE rejected is broken — and both produce an
        # empty note. Registration cannot tell them apart without executing the
        # condition, and the per-instance log above cannot either: it fires
        # identically for one bad instance among ten good ones.
        #
        # This is the absent-signal shape at the contract layer, and the surface
        # arc declares four more fragments into it. So the total-rejection case
        # is raised to ERROR and named, because it is the one case that is never
        # a quiet day.
        if instances and accepted == 0:
            msg = (
                f"fragment {fragment_id} produced {len(instances)} instance(s) "
                "and ALL were rejected — this fragment has emitted nothing and "
                "is broken, not quiet. A condition that yields instances which "
                "never validate is indistinguishable from a false condition at "
                "every other layer."
            )
            # ⚠️ **AND THE ERROR LOG WAS NOT ENOUGH, WHICH IS WHY THIS RAISES
            # UNDER TEST.**
            #
            # This branch fired correctly for `payroll_question_for_you` from
            # the day #67 shipped it with `predicate={}` — and the reminder
            # reached NOBODY'S NOTE for a week, because a log line in a passing
            # test run is a signal with nothing listening. CLAUDE.md §11 names
            # that shape in two places ("a monitor whose failure mode is
            # silence"; "a channel is dark when it cannot report a NEW
            # failure") and this was an instance of both.
            #
            # `_RAISE_ON_TOTAL_REJECTION` is set by `tests/conftest.py`, so a
            # test run FAILS here instead of logging. ⚠️ It is deliberately NOT
            # the production behaviour: one malformed fragment must not blank a
            # user's whole note, which is the same reason a raising condition
            # is caught and skipped above.
            if _RAISE_ON_TOTAL_REJECTION:
                raise FragmentEmissionError(msg)
            logger.error("%s", msg)

    # Urgency order. DECISIONS 2026-09-04 ("two registers"): prose fragments
    # are "composed, ordered by urgency" — unlike the standing set, which is
    # positionally stable and must never reorder.
    out.sort(key=lambda e: (-e.priority, e.fragment_id, e.instance_key))
    return out
