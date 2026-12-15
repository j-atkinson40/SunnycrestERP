"""Who owes union dues on a given week, and who owes none at all.

James, 2026-12-15, after the register comparison surfaced it:

    *"Bridgeable has been charging union dues to people who aren't in the
    union. In week 44, six non-members were charged $85.70, which would have
    put about a third too much on the sheet Susan types into Payentry."*

    *"Dues only for someone who is a union member that week, past probation
    and with a signed dues card. Everyone else gets no dues line at all."*

### What went wrong, measured

`calculate_week` computed dues for EVERY week line with a rate and never
consulted `is_union_member`. On week 44's real data:

    the dues report                     17 rows   $264.13
    of which not union members           6 rows   $ 85.70
    members only                        11 rows   $178.43
    plus one member whose hours are missing       $ 16.05
    less the eight penny differences              $  0.55
    what Payentry actually deducted               $193.93

⚠️ **NOTHING FAILED, AND NOTHING WOULD HAVE.** Every dues figure was correctly
calculated; the population was wrong. A total over the wrong set is the shape
CLAUDE.md §11 calls a gate reporting no denominator — it reads identically
whether it covered the right people or a third too many, and the only reason
it surfaced is that somebody compared it against a real register.

### The rule

A person owes dues on a week when ALL of these hold:

    is_union_member             TRUE                       (required, recorded)
    union_join_date             <= the week's end date     (where recorded)
    probation_end_date          < the week's START date    (where recorded)
    dues_card_signed_date       <= the week's end date     (where recorded)

⚠️ **"WHERE RECORDED" IS JAMES'S OWN QUALIFIER AND IT DECIDES WHAT NULL DOES
HERE: NULL DOES NOT BLOCK.** NULL means nobody established the fact — it is
not "has not joined", "still on probation" or "never signed". Blocking on NULL
would strip dues from every member on the roster today, because none of the
three dates has ever been recorded for anyone. §5: a column that cannot
distinguish "not established" from a measured value is the defect; treating an
unestablished value AS a measurement is the same defect read backwards.

⚠️ `is_union_member` IS DIFFERENT and genuinely required, because it is NOT
NULL with a default of False and is set from the register's own Union
deductions by `register_people`. Its False is a recorded False.

⚠️ **PROBATION USES THE WEEK'S START, THE OTHERS ITS END.** *"No dues until the
week AFTER probation ends"* — so a probation ending anywhere inside a week
leaves that whole week unowed, and the next week owes. Writing `<=` on the end
date instead would start dues mid-probation-week for anyone whose probation
ended on a Monday.

### What it deliberately does not do

⚠️ **AN INELIGIBLE PERSON GETS NO ROW, NOT A ZERO ROW.** A `$0.00` line on the
sheet Susan types from is a line she reads and skips every week, and a zero in
a total that should not have contained the person at all.

⚠️ **AND THE EXCLUSION IS COUNTED AND SAID, NOT SILENT.** `calculate_week`
returns the excluded people with their reasons, and the pane reports both
numbers. A report whose population quietly shrank by a third is the same
failure as one that quietly grew by a third, and this module is the fix for
the second kind.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

#: A payroll week is Sunday to Saturday: seven days, so the start is six days
#: before the end. ⚠️ Mirrors `week_focus._WEEK_SPAN`; stated again here rather
#: than imported, because importing `week_focus` from the calculation path
#: would make the Focus a dependency of the arithmetic.
WEEK_SPAN = timedelta(days=6)

#: Why somebody owes no dues this week. ⚠️ Codes, so a screen can group on
#: them, with the wording in one place so two surfaces cannot disagree.
NOT_ELIGIBLE: dict[str, str] = {
    "not_a_union_member":
        "not on the roster as a union member",
    "joins_the_union_later":
        "joins the union after this week",
    "still_on_probation":
        "still on probation this week — dues start the week after it ends",
    "dues_card_not_signed_yet":
        "no signed dues card on or before this week",
}


@dataclass(frozen=True)
class Eligibility:
    """Whether a person owes dues on one week, and what was actually checked."""

    eligible: bool
    #: The code from `NOT_ELIGIBLE`, or None when they owe dues.
    reason: str | None
    #: ⚠️ **WHICH CONDITIONS HAD DATA TO TEST.** A reader seeing `eligible=True`
    #: cannot otherwise tell a person who passed four checks from one who
    #: passed one and had three NULLs — and today everybody is the second.
    #: Reported so "eligible" never reads as more assurance than it is.
    checked: tuple[str, ...] = ()

    @property
    def why(self) -> str | None:
        return NOT_ELIGIBLE[self.reason] if self.reason else None


def dues_eligibility(emp, week_end_date: date) -> Eligibility:
    """Does `emp` owe union dues on the week ending `week_end_date`?

    `emp` is a `PayrollReportEmployee`, or None when the roster has no row —
    which is not a member, because membership is a fact about a person and
    there is no person here.
    """
    if emp is None:
        return Eligibility(False, "not_a_union_member")
    if not getattr(emp, "is_union_member", False):
        return Eligibility(False, "not_a_union_member", ("is_union_member",))

    checked = ["is_union_member"]
    week_start = week_end_date - WEEK_SPAN

    joined = getattr(emp, "union_join_date", None)
    if joined is not None:
        checked.append("union_join_date")
        if joined > week_end_date:
            return Eligibility(False, "joins_the_union_later", tuple(checked))

    probation_end = getattr(emp, "probation_end_date", None)
    if probation_end is not None:
        checked.append("probation_end_date")
        # ⚠️ The WEEK'S START. "No dues until the week after probation ends."
        if probation_end >= week_start:
            return Eligibility(False, "still_on_probation", tuple(checked))

    signed = getattr(emp, "dues_card_signed_date", None)
    if signed is not None:
        checked.append("dues_card_signed_date")
        if signed > week_end_date:
            return Eligibility(False, "dues_card_not_signed_yet", tuple(checked))

    return Eligibility(True, None, tuple(checked))


__all__ = ["Eligibility", "NOT_ELIGIBLE", "WEEK_SPAN", "dues_eligibility"]
