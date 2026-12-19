"""Reading a name or a file number as one person.

⚠️ **THIS EXISTS BECAUSE "MCLAURIN" REACHED NOTHING.** Production, 2026-12-19:
the roster controls opened only from a week the person worked, so the eight
people whose records needed changing — none of them on a week — had no
entrance. Opas's catalogue cannot hold them either: who is on the roster is
data.

⚠️ **THE REFUSALS MATTER MORE THAN THE MATCHES.** A wrong answer here opens
somebody else's pay record, so an ambiguous surname must resolve to NOTHING.
"""
from __future__ import annotations

import pytest

from app.services.payroll.person_phrase import resolve_person_phrase

#: The real shape, doubled commas and all — that is what production stores.
ROSTER = [
    {"employee_id": "e10", "display_name": "Mclaurin,, Karl", "file_number": "10"},
    {"employee_id": "e6", "display_name": "Bell,, Edward J", "file_number": "6"},
    {"employee_id": "e36", "display_name": "Bell,, Joseph K", "file_number": "36"},
    {"employee_id": "e38", "display_name": "Leopardi,, Mariesa E", "file_number": "38"},
    {"employee_id": "e29", "display_name": "Staring, Sr.,, Jeffrey S", "file_number": "29"},
]


@pytest.mark.parametrize("phrase", [
    "10", "#10", "no 10", "number 10", "file 10", "emp 10", "employee 10",
    " 10 ", "010",
])
def test_a_file_number_resolves_however_it_is_written(phrase):
    got = resolve_person_phrase(phrase, ROSTER)
    assert got is not None, phrase
    assert got.employee_id == "e10"
    assert got.understood_as == "file number 10"


@pytest.mark.parametrize("phrase", [
    "Mclaurin", "mclaurin", "MCLAURIN", "  Mclaurin  ",
    "Mclaurin, Karl", "mclaurin karl", "Mclaurin,, Karl",
])
def test_a_name_resolves_however_it_is_written(phrase):
    """⚠️ **INCLUDING THE DOUBLED COMMA**, because that is what every stored
    name on production carries. A matcher that could not cope with the data as
    it actually is would be useless on exactly the rows it exists for."""
    got = resolve_person_phrase(phrase, ROSTER)
    assert got is not None, phrase
    assert got.employee_id == "e10"


def test_an_ambiguous_surname_resolves_to_NOTHING():
    """⚠️ **TWO BELLS.** Opening the first would be somebody else's pay record
    opened silently, which is worse than Opas asking again."""
    assert resolve_person_phrase("Bell", ROSTER) is None
    assert resolve_person_phrase("bell", ROSTER) is None
    # But the full name is not ambiguous.
    got = resolve_person_phrase("Bell, Joseph K", ROSTER)
    assert got is not None and got.employee_id == "e36"


def test_a_surname_with_a_suffix_still_resolves():
    """`Staring, Sr.,, Jeffrey S` — the surname is what precedes the FIRST
    comma, which is how payroll files a person."""
    got = resolve_person_phrase("Staring", ROSTER)
    assert got is not None and got.employee_id == "e29"


@pytest.mark.parametrize("phrase", [
    "", "   ", "nobody", "week 44", "payroll", "the dues report",
    "99",            # a file number nobody has
    "Mclaurin Smith",
])
def test_phrases_that_name_nobody_resolve_to_nothing(phrase):
    assert resolve_person_phrase(phrase, ROSTER) is None


def test_an_empty_roster_resolves_nothing_rather_than_raising():
    """The first-run case: a tenant with no roster yet."""
    assert resolve_person_phrase("Mclaurin", []) is None
    assert resolve_person_phrase("10", []) is None


def test_it_says_how_it_understood_the_phrase():
    """⚠️ A number and a name are read differently, and the caller says which
    — so a person opened by a surname can be checked at a glance."""
    assert resolve_person_phrase("#10", ROSTER).understood_as == "file number 10"
    assert resolve_person_phrase("Mclaurin", ROSTER).understood_as == "Mclaurin,, Karl"
