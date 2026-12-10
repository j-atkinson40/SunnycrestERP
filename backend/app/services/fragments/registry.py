"""Fragment registry — code-declared types, config-enabled per tenant.

⚠️ THE SPLIT, AND WHY IT IS THIS WAY. Fragment TYPES are code-declared: a
condition is a real query, and queries live in code. Per-tenant and per-role
ENABLEMENT is configuration. The dispatch called this the expected shape and
instructed a STOP if the codebase contradicted it. It does not — the shape was
verified against three existing registries before this module was written:

  • `command_bar/registry.py` — module-level dict, lazy `_ensure_seeded()`,
    `reset_registry()` test escape hatch, gates stored as opaque strings and
    applied at query time by `retrieval.py:241-249`.
  • `vault/hub_registry.py` — the pattern command_bar's docstring says it
    mirrors.
  • `triage/platform_defaults.py` + `triage/registry.py::list_queues_for_user`
    — platform defaults declared in code, per-tenant config stored as data in
    `vault_items.metadata_json.triage_queue_config`, gates applied at read.

This module follows that lifecycle exactly. Registration is the code half;
`emission.emit_for_user` applies the audience gate at read time, which is the
config half's evaluation point.

⚠️ REGISTRATION IS WHERE THE DECLARATIONS ARE ENFORCED. A fragment type
missing any of them raises `FragmentDeclarationError` at import, not at render.
The enforcement is deliberately loud and early: a fragment that reaches a user
without a declared audience is a permission leak, one without a declared end
transition is a prompt that can never leave the note, and — since Payroll 5a —
one without a declared AREA cannot be filtered by a composed surface, which in
practice means shown to everybody.
"""

from __future__ import annotations

import logging
from typing import Mapping

from app.core.areas import (
    CROSS_AREA,
    GRANT_SCOPED_PERMISSION,
    KNOWN_AREAS,
    is_grant_scoped_fragment,
)
from app.services.fragments.types import (
    Audience,
    FragmentDeclaration,
    FragmentDeclarationError,
)

logger = logging.getLogger(__name__)

_REGISTRY: dict[str, FragmentDeclaration] = {}
_SEEDED = False

#: Surfaces a fragment may open. Kept as a tuple rather than re-deriving from
#: the Literal so the failure mode on a typo is a registration error naming the
#: valid set, not a silent pass.
_VALID_TARGET_SURFACES = ("peek", "focus", "window")
_VALID_KINDS = ("prompt", "non_prompt")


def _validate(decl: FragmentDeclaration) -> None:
    """Enforce the four declarations. Raises rather than warning.

    Each check names which of the four failed, because the whole point of the
    contract is that "underspecified" is a specific, reportable condition
    rather than a judgement call.
    """
    if not decl.fragment_id or not decl.fragment_id.strip():
        raise FragmentDeclarationError("fragment_id is required and non-empty.")

    if decl.kind not in _VALID_KINDS:
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: kind must be one of {_VALID_KINDS}, "
            f"got {decl.kind!r}."
        )

    # (1) AUDIENCE — must be declared. `Audience.any_authenticated()` is a
    # valid, explicit answer; `None` is not an answer at all.
    if not isinstance(decl.audience, Audience):
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: declaration (1) AUDIENCE is missing. Declare "
            "an Audience — use Audience.any_authenticated() to state "
            "explicitly that any authenticated tenant user sees it."
        )

    # (2) CONDITION — must be callable.
    if not callable(decl.condition):
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: declaration (2) CONDITION is missing or not "
            "callable. A condition is (db, *, user) -> Sequence[FragmentInstance]."
        )

    # (3) TARGET — the type-level half. The scope half is enforced per-instance
    # at emission, because scope varies by instance and a type-level check
    # cannot see it.
    if decl.target_surface not in _VALID_TARGET_SURFACES:
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: declaration (3) TARGET is invalid — "
            f"target_surface must be one of {_VALID_TARGET_SURFACES}, got "
            f"{decl.target_surface!r}."
        )
    if not decl.target_key or not decl.target_key.strip():
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: declaration (3) TARGET is incomplete — "
            "target_key names what is opened and is required."
        )

    # (5) IDENTITY — must name what instances are about. Enforced here so a
    # fragment whose author never answered "what is this about?" cannot
    # register; the alternative is discovering at deferral time that the answer
    # was "the run that found it".
    if not decl.subject_kind or not decl.subject_kind.strip():
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: declaration (5) IDENTITY is missing — "
            "subject_kind must name the KIND of thing instances are about "
            "(\"invoice\", \"vendor_bill_line\", \"user_day\"). The instance "
            "key is derived from it plus the instance's subject_id, so a "
            "condition can never supply a run-scoped key."
        )
    _RUN_SCOPED = ("run", "job", "execution", "sweep", "evaluation", "invocation")
    if decl.subject_kind.strip().lower() in _RUN_SCOPED:
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: declaration (5) IDENTITY names "
            f"{decl.subject_kind!r}, which is the EVALUATION rather than its "
            "subject. Two evaluations of the same condition must yield the "
            "same key; keying on the run guarantees they never do."
        )

    # (6) AREA — must be declared, and must name an area that exists.
    #
    # ⚠️ Enforced here, loudly, for the same reason as AUDIENCE: a fragment
    # that reaches a user without a declared area cannot be filtered by a
    # composed surface, and "cannot be filtered" resolves to "shown to
    # everyone" in every implementation that does not check. Registration is
    # where that is cheapest to catch — at import, in CI, naming the fragment.
    if not decl.area or not decl.area.strip():
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: declaration (6) AREA is missing. Name the "
            f"area this fragment's content belongs to (one of "
            f"{sorted(KNOWN_AREAS)}), or CROSS_AREA if it genuinely spans "
            "areas — a cross-area fragment is WITHHELD from an area-limited "
            "role rather than shown to them."
        )
    if decl.area != CROSS_AREA and decl.area not in KNOWN_AREAS:
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: declaration (6) AREA names {decl.area!r}, "
            f"which is not an area. Valid: {sorted(KNOWN_AREAS)}, or "
            "CROSS_AREA. A typo here would silently never match a grant, so "
            "the fragment would vanish for every limited role and nothing "
            "would look broken."
        )

    # (6) continued — THE GRANT-SCOPED EXEMPTION IS NOT SELF-SERVICE.
    #
    # ⚠️ A fragment listed in `GRANT_SCOPED_FRAGMENTS` skips the note's area
    # filter, so its condition RUNS for a user whose role does not admit its
    # area. The only thing then narrowing it is its own audience. So the
    # exemption is admissible for exactly one audience — the permission that
    # the grant hatch is built around — and that is checked here rather than
    # trusted.
    #
    # Without this, extending the exemption to a `payroll.view` fragment is a
    # one-line edit to a tuple in `areas.py`, and the result is a payroll
    # fragment running its query on a production-limited user's note. The list
    # would still read as narrow. This makes the wrong entry unregisterable
    # instead of merely discouraged.
    if is_grant_scoped_fragment(decl.fragment_id):
        required = decl.audience.required_permission if decl.audience else None
        if required != GRANT_SCOPED_PERMISSION:
            raise FragmentDeclarationError(
                f"{decl.fragment_id}: listed in GRANT_SCOPED_FRAGMENTS, which "
                "exempts it from the note's AREA filter — but its audience is "
                f"{required!r} rather than {GRANT_SCOPED_PERMISSION!r}. The "
                "exemption exists because a grant (one person, one week, open "
                "while the question is) is narrower than any area. A fragment "
                "with a different audience has no grant to be narrowed by, so "
                "exempting it would widen the area rules rather than bypass "
                "them. Either give it that audience or take it off the list."
            )

    # (4) END TRANSITION — required iff prompt, forbidden otherwise.
    if decl.kind == "prompt" and decl.end_transition is None:
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: declaration (4) END TRANSITION is missing. A "
            "prompt must declare how it resolves — it has no dismiss path, so "
            "without this it could never leave the note."
        )
    if decl.kind == "non_prompt" and decl.end_transition is not None:
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: a non_prompt fragment must NOT declare an end "
            "transition — it exits by dismiss. Declaring one means this is "
            "probably a prompt."
        )

    # (4) continued — HOW it can end, added 2026-09-10.
    #
    # ⚠️ A PROMPT DECLARES EVERY WAY IT ENDS, AND EACH ENDING'S OWN WORDS.
    # The single-template form could not carry `tasks_due_today`, which has four
    # terminal outcomes and had one sentence. Enforced at registration rather
    # than discovered at settling time, because a settled note that says the
    # wrong thing is read as evidence and never contradicted.
    if decl.end_transition is not None:
        et = decl.end_transition
        if not et.outcomes:
            raise FragmentDeclarationError(
                f"{decl.fragment_id}: declaration (4) END TRANSITION declares no "
                "OUTCOMES. A prompt states every way it can end and the words for "
                "each — a fragment that ends two ways and says one thing is what "
                "this replaced."
            )
        keys = [o.key for o in et.outcomes]
        dupes = {k for k in keys if keys.count(k) > 1}
        if dupes:
            raise FragmentDeclarationError(
                f"{decl.fragment_id}: declaration (4) has duplicate outcome keys "
                f"{sorted(dupes)}. The key selects the wording; two rows for one "
                "key means the settled record is decided by list order."
            )
        for o in et.outcomes:
            if not o.key or not o.key.strip():
                raise FragmentDeclarationError(
                    f"{decl.fragment_id}: an outcome has no key. The key is "
                    "matched against a STRUCTURED field on the recorded event."
                )
            if not o.past_tense or not o.past_tense.strip():
                raise FragmentDeclarationError(
                    f"{decl.fragment_id}: outcome {o.key!r} has no past_tense. "
                    "An ending with no words settles into silence."
                )


def register_fragment(decl: FragmentDeclaration) -> None:
    """Register one fragment type. Validates the four declarations first."""
    _validate(decl)
    if decl.fragment_id in _REGISTRY:
        raise FragmentDeclarationError(
            f"{decl.fragment_id}: already registered. Fragment ids are unique; "
            "re-registration is a collision, not an update."
        )
    _REGISTRY[decl.fragment_id] = decl
    logger.debug("fragment registered: %s (%s)", decl.fragment_id, decl.kind)


def _ensure_seeded() -> None:
    """Populate platform fragment types on first access.

    Lazy rather than import-time, mirroring `command_bar.registry`: the seed
    imports condition functions which import services, and an import-time seed
    makes that graph load-order-sensitive.
    """
    global _SEEDED
    if _SEEDED:
        return
    _SEEDED = True
    from app.services.fragments import platform_defaults

    platform_defaults.seed()


def get_registry() -> Mapping[str, FragmentDeclaration]:
    """All registered fragment types, keyed by fragment_id."""
    _ensure_seeded()
    return dict(_REGISTRY)


def get_fragment(fragment_id: str) -> FragmentDeclaration | None:
    _ensure_seeded()
    return _REGISTRY.get(fragment_id)


def reset_registry() -> None:
    """Test escape hatch. Mirrors `command_bar.registry.reset_registry`."""
    global _SEEDED
    _REGISTRY.clear()
    _SEEDED = False
