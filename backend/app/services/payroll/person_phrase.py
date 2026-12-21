"""Understanding a name or a file number as one person on the roster.

⚠️ **THIS EXISTS BECAUSE "MCLAURIN" REACHED NOTHING.** The roster controls
could only be opened from a week the person worked, so the eight people whose
records needed changing — none of them on a week — had no entrance at all.
Opas's catalogue cannot hold them either: who is on the roster is DATA, and it
changes with every hire.

⚠️ **NOTHING HERE READS THE CLOCK OR THE DATABASE.** It is a pure function of
the phrase and the people it is given, so the gating stays in one place and a
test can state its own roster.

⚠️ **AND IT REFUSES TO GUESS.** A wrong answer here opens somebody else's pay
record. Exact file number first, then an exact name, then a unique surname
match — and an ambiguous surname returns NOTHING rather than the first hit.
Opas asking again is cheaper than Opas opening the wrong person.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

#: "#10", "10", "no 10", "number 10", "file 10", "emp 10".
_FILE_NUMBER = re.compile(
    r"^(?:#|no\.?\s*|number\s*|file\s*#?\s*|emp(?:loyee)?\s*#?\s*)?(\d{1,6})$"
)


@dataclass(frozen=True)
class PersonMatch:
    employee_id: str
    display_name: str
    file_number: str
    #: How it was read, so the caller can say so rather than opening silently.
    understood_as: str


def _normalise(text: str) -> str:
    return " ".join((text or "").strip().lower().replace("’", "'").split())


def _clean_name(name: str) -> str:
    """A stored name, comparable.

    ⚠️ **THE DOUBLED COMMA IS STRIPPED HERE TOO, AND IT STAYS NOW THAT THE
    DATA IS CLEAN.** Every stored name on production carried one —
    `'Mclaurin,, Karl'` — because the register parser appended a second comma
    to a surname that already ended in one. That is fixed at the source, and
    `r252` repaired the rows written before the fix.

    ⚠️ This cleaning is now DEFENCE, not a crutch, and the distinction is
    worth stating rather than leaving for someone to infer from a green test:
    a register imported by a tenant who has not yet taken `r252`, or a name
    arriving from a source nobody has audited, can still carry a run of
    commas. It costs nothing on clean data and the entrance stays usable on
    dirty data. The fixtures in `test_payroll_person_phrase.py` deliberately
    keep the doubled form for exactly that reason.
    """
    return _normalise(re.sub(r",\s*,+", ",", name or "").replace(",", " "))


def _surname(name: str) -> str:
    """What comes before the first comma — how payroll files a person."""
    cleaned = re.sub(r",\s*,+", ",", name or "")
    return _normalise(cleaned.split(",")[0])


def resolve_person_phrase(text: str, people: list[dict]) -> PersonMatch | None:
    """Read `text` as one person, or return None.

    `people` are the rows this caller may see — passed in, never queried here.
    """
    norm = _normalise(text)
    if not norm:
        return None

    number = _FILE_NUMBER.match(norm)
    if number:
        wanted = number.group(1).lstrip("0") or "0"
        for p in people:
            fn = (p.get("file_number") or "").lstrip("0") or "0"
            if fn == wanted:
                return PersonMatch(
                    employee_id=p["employee_id"],
                    display_name=p["display_name"],
                    file_number=p["file_number"],
                    understood_as=f"file number {p['file_number']}")
        return None

    # ⚠️ **THE QUERY IS CLEANED THE SAME WAY AS THE STORED NAME**, and the
    # first version was not — so "Mclaurin, Karl" normalised to
    # "mclaurin, karl" and never matched the stored "mclaurin karl". Caught by
    # the test, not by reading: comparing two strings through two different
    # cleaners looks symmetrical and is not.
    wanted_name = _clean_name(text)
    exact = [p for p in people
             if _clean_name(p.get("display_name", "")) == wanted_name]
    if len(exact) == 1:
        p = exact[0]
        return PersonMatch(employee_id=p["employee_id"],
                           display_name=p["display_name"],
                           file_number=p["file_number"],
                           understood_as=p["display_name"])

    # Then a surname, but ONLY if it names exactly one person.
    by_surname = [p for p in people
                  if _surname(p.get("display_name", "")) == wanted_name]
    if len(by_surname) == 1:
        p = by_surname[0]
        return PersonMatch(employee_id=p["employee_id"],
                           display_name=p["display_name"],
                           file_number=p["file_number"],
                           understood_as=p["display_name"])

    # ⚠️ **TWO BELLS ON THIS ROSTER**, so "bell" resolves to neither. Opening
    # the first would be a wrong pay record opened silently.
    return None


__all__ = ["PersonMatch", "resolve_person_phrase"]
