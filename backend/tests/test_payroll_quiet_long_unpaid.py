"""Missing-member questions held back for people long gone from payroll.

⚠️ **THE SIX ARE REAL AND SO ARE THEIR DATES.** Production, 2026-12-21, read
from the register: Johnson 2025-12-31, Mclaurin 2026-01-29, Reeves 2026-04-30,
Pille 2026-05-14, Baran 2026-06-25, Klock 2026-10-01 — all `active`, all
`is_union_member`, all `payroll_status = NULL`, none with hours in week 44.
Each produced a question asking why an active member was missing from a week
they had no business being in.
"""
from __future__ import annotations

from datetime import date

from app.services.payroll.validation import (
    LONG_UNPAID_WEEKS,
    ValidationFlag,
    quiet_long_unpaid,
)

WEEK_44_END = date(2026, 10, 31)

LAST_PAID = {
    "8": date(2025, 12, 31),    # Johnson
    "10": date(2026, 1, 29),    # Mclaurin
    "34": date(2026, 4, 30),    # Reeves
    "33": date(2026, 5, 14),    # Pille
    "5": date(2026, 6, 25),     # Baran
    "19": date(2026, 10, 1),    # Klock — four weeks before week 44 ends
}


def _missing(*file_numbers: str) -> list[ValidationFlag]:
    return [ValidationFlag.of("configured_member_missing_from_export",
                              file_number=fn) for fn in file_numbers]


def test_the_five_long_gone_are_held_back_and_klock_is_not():
    """⚠️ **FIVE, NOT SIX, AND THE DIFFERENCE IS THE POINT.** Measured against
    the WEEK's end, not today. Klock was last paid 2026-10-01 — four weeks
    before week 44 closed — so at that week her absence was worth a question.
    Judging against today's date would quiet her too and would make a past
    week's questions change as the calendar moves."""
    kept, summary = quiet_long_unpaid(
        _missing("8", "10", "34", "33", "5", "19"),
        last_paid=LAST_PAID, as_of=WEEK_44_END)

    assert [f.file_number for f in kept] == ["19"]
    assert summary["held_back"] == 5
    assert summary["file_numbers"] == ["10", "33", "34", "5", "8"]
    assert summary["cutoff"] == "2026-09-05"
    # The newest among those held back — a real date, not a season word.
    assert summary["newest_last_paid"] == "2026-06-25"
    assert summary["weeks"] == LONG_UNPAID_WEEKS == 8


def test_nothing_is_held_back_when_nobody_qualifies():
    """⚠️ And the summary is None, so a screen renders no line at all rather
    than "0 people not asked about" — a sentence somebody must read before
    ignoring it, every week."""
    kept, summary = quiet_long_unpaid(
        _missing("19"), last_paid=LAST_PAID, as_of=WEEK_44_END)
    assert [f.file_number for f in kept] == ["19"]
    assert summary is None


def test_a_person_the_register_has_NEVER_paid_keeps_their_question():
    """⚠️ **NO CHECK IS NOT AN OLD CHECK.** Defaulting an unknown last-paid to
    "long gone" would quiet a genuine new hire — the exact person whose first
    missing week matters most. Stevenson is this shape."""
    kept, summary = quiet_long_unpaid(
        _missing("12008"), last_paid={}, as_of=WEEK_44_END)
    assert [f.file_number for f in kept] == ["12008"]
    assert summary is None


def test_other_findings_are_never_touched():
    """⚠️ The control. This filter names one code; a filter that dropped
    anything else would be quieting findings nobody asked it to."""
    others = [
        ValidationFlag.of("in_export_not_configured", file_number="8"),
        # ⚠️ Codes READ from the registry, not typed: `no_effective_pay_rate`
        # was invented here and did not exist. The real ones are
        # `missing_rate`, `zero_hours_with_pay`, `in_export_not_configured`,
        # `ot_rate_not_one_and_a_half`, `unmapped_export_columns`.
        ValidationFlag.of("missing_rate", file_number="10"),
        ValidationFlag.of("zero_hours_with_pay", file_number="11"),
    ]
    kept, summary = quiet_long_unpaid(
        others + _missing("8"), last_paid=LAST_PAID, as_of=WEEK_44_END)
    codes = sorted(f.code for f in kept)
    assert codes == ["in_export_not_configured", "missing_rate",
                     "zero_hours_with_pay"]
    assert summary["held_back"] == 1


def test_the_boundary_is_inclusive_of_the_cutoff_day():
    """Paid exactly on the cutoff is NOT long gone — the rule is `< cutoff`,
    and a boundary nobody states is a boundary somebody later guesses."""
    cutoff_day = date(2026, 9, 5)
    kept, summary = quiet_long_unpaid(
        _missing("1"), last_paid={"1": cutoff_day}, as_of=WEEK_44_END)
    assert [f.file_number for f in kept] == ["1"]
    assert summary is None

    kept, summary = quiet_long_unpaid(
        _missing("1"), last_paid={"1": date(2026, 9, 4)}, as_of=WEEK_44_END)
    assert kept == []
    assert summary["held_back"] == 1


def test_it_reads_no_clock():
    """⚠️ **THE RULE THAT MAKES THIS TESTABLE AT ALL.** Two calls with
    different `as_of` must disagree; if the function read `date.today()` they
    would agree, and every test here would be a test of the day it ran."""
    args = dict(last_paid=LAST_PAID)
    _, early = quiet_long_unpaid(_missing("19"), as_of=WEEK_44_END, **args)
    _, late = quiet_long_unpaid(_missing("19"), as_of=date(2026, 12, 21), **args)
    assert early is None                      # at week 44, Klock is asked about
    assert late["held_back"] == 1             # ten weeks later, she is not
