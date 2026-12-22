"""Which area a draft belongs to, decided by what it is ABOUT.

⚠️ **THE ROUTER CANNOT CARRY THE AREA, BECAUSE DRAFTS SPAN THEM.** A payroll
report draft is payroll; an invoice reminder is accounting. Tagging the router
`area:payroll` would make a platform layer payroll-only; leaving it untagged
would be refused by default-deny. So this is a COMPOSED route in the sense
`areas.py` already defines — the same position `tasks` takes, whose own
description reads *"Task substrate — every area creates tasks."*

⚠️ **AN UNMAPPED KIND IS REFUSED, NEVER SHOWN TO EVERYONE.** James,
2026-12-22. The dangerous default here is the permissive one: a new
`about_kind` added by some future caller must not become visible to every
role because nobody remembered to map it. `area_for` raises; `admits` returns
False. Both directions fail closed.

⚠️ **THE AREAS ARE READ FROM THE ROUTERS THAT OWN THE SUBJECT, NOT INFERRED
FROM ITS NAME.** `statements` and the AR routers carry `area:accounting`
(`app/api/v1.py`), so that is what invoice and statement drafts answer to —
"AR" is a department, not an area key.
"""
from __future__ import annotations

from app.core.areas import KNOWN_AREAS, area_admits_read


class UnmappedSubject(Exception):
    """This `about_kind` has no area, so nobody may see it."""


#: `about_kind` -> area key. Every value must be in `KNOWN_AREAS`; the module
#: asserts that below rather than trusting the typing.
SUBJECT_AREAS: dict[str, str] = {
    # Payroll — the first user: the week Focus's reports carousel.
    "payroll_week": "payroll",
    # Accounts receivable. Read from the routers that own these subjects.
    "invoice": "accounting",
    "statement": "accounting",
}

# ⚠️ **A CONTROL ON THE MAP ITSELF, AT IMPORT.** A typo'd area key would make
# every draft of that kind invisible to everybody — which looks exactly like
# "there are no drafts" and would never be reported as a fault.
_unknown = sorted(set(SUBJECT_AREAS.values()) - set(KNOWN_AREAS))
assert not _unknown, (
    f"SUBJECT_AREAS names areas that do not exist: {_unknown}. "
    f"Known areas: {sorted(KNOWN_AREAS)}")


def area_for(about_kind: str) -> str:
    """The area a draft about `about_kind` belongs to.

    Raises `UnmappedSubject` rather than guessing. A caller composing drafts
    of a new kind must map it here, in the same change.
    """
    try:
        return SUBJECT_AREAS[about_kind]
    except KeyError as exc:
        raise UnmappedSubject(
            f"no area is mapped for about_kind {about_kind!r}. Add it to "
            f"SUBJECT_AREAS; an unmapped subject is refused, never shown to "
            f"everyone.") from exc


def admits(about_kind: str, grants: dict[str, str] | None) -> bool:
    """May a caller holding `grants` see a draft about this kind?

    ⚠️ **FAILS CLOSED ON AN UNMAPPED KIND**, including for the unlimited role.
    `grants is None` admits every known area — but a kind with no area is not
    a permission question, it is a gap in this map, and showing it to an admin
    would be the quiet way that gap never gets closed.
    """
    try:
        area = area_for(about_kind)
    except UnmappedSubject:
        return False
    return area_admits_read(area, grants)


__all__ = ["SUBJECT_AREAS", "UnmappedSubject", "area_for", "admits"]
