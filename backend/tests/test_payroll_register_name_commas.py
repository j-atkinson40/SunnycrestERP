"""The doubled comma in every register-parsed name, fixed at the source.

⚠️ **MEASURED, NOT IMAGINED.** On production 2026-12-19 ALL 30 roster rows read
with a doubled comma — `Baran,, Riley T`, `Mclaurin,, Karl`,
`Staring, Sr.,, Jeffrey S`. The register prints the comma as part of the
SURNAME line, and `_person_from_rows` then joined with `", "`, so every name
the parser has ever written carries it.

⚠️ **AND THE `.strip(",")` ON THE RESULT LOOKED LIKE IT COVERED THIS.** It
strips the ENDS of the finished string; the doubled pair is in the middle. A
guard that appears to handle a case is worse than no guard, because it stops
anyone looking — CLAUDE.md §11, *a guard whose protection is supplied by a
layer beneath it*, in its other direction.
"""
from __future__ import annotations

from decimal import Decimal

from app.services.payroll.register_parser import _person_from_rows


def _w(text: str, x0: float = 10.0) -> dict:
    """One word in the left-hand person band (`BAND_PERSON` is x0 < 70)."""
    return {"text": text, "x0": x0}


def _block(*lines: list[str]) -> list[list[dict]]:
    return [[_w(t, 10.0 + i * 5) for i, t in enumerate(line)] for line in lines]


def test_a_surname_printed_with_its_comma_yields_ONE_comma():
    """⚠️ THE PRODUCTION SHAPE, VERBATIM."""
    person, emp_id, _ = _person_from_rows(_block(
        ["Baran,"], ["Riley", "T"], ["Emp", "Id", "5"]))
    assert person == "Baran, Riley T"
    assert ",," not in person
    assert emp_id == "5"


def test_the_suffixs_own_comma_survives():
    """⚠️ **ONLY THE TRAILING COMMA, AND ONLY ON THE SURNAME.** `Staring, Sr.,`
    carries a real internal comma before its suffix. Collapsing every comma
    would render `Staring Sr., Jeffrey S` and lose the suffix's punctuation —
    so this is the test that forbids the obvious over-broad fix."""
    person, _, _ = _person_from_rows(_block(
        ["Staring,", "Sr.,"], ["Jeffrey", "S"], ["Emp", "Id", "29"]))
    assert person == "Staring, Sr., Jeffrey S"
    assert ",," not in person


def test_a_surname_printed_WITHOUT_a_comma_still_gets_one():
    """The parser must not depend on the register's punctuation. If a future
    export drops the comma, the name still reads `Surname, Given`."""
    person, _, _ = _person_from_rows(_block(
        ["Mclaurin"], ["Karl"], ["Emp", "Id", "10"]))
    assert person == "Mclaurin, Karl"


def test_a_single_name_row_is_not_given_a_trailing_comma():
    person, _, _ = _person_from_rows(_block(["Cher,"], ["Emp", "Id", "1"]))
    assert person == "Cher"


def test_the_rate_and_emp_id_are_untouched_by_the_name_fix():
    """⚠️ The control. A change to name assembly must not move the two other
    things this function returns, which the whole import keys on."""
    person, emp_id, rate = _person_from_rows(_block(
        ["Davis,"], ["Patrick", "J"], ["Emp", "Id", "37"], ["Rate", "22.5000"]))
    assert person == "Davis, Patrick J"
    assert emp_id == "37"
    assert rate == Decimal("22.5000")


def test_a_totals_block_with_no_emp_id_is_still_no_person():
    """Unchanged behaviour, asserted because the edit sits two lines above it:
    a page or company TOTAL block must not become a person."""
    person, emp_id, _ = _person_from_rows(_block(["Company", "Totals"]))
    assert person == ""
    assert emp_id == ""
