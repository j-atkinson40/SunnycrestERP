"""The week's findings, one line each, as Opas would ask them — Payroll 3.

James, 2026-11-10: the first real list for the weekly Focus. **One line each,
no UI.** These are questions for Susan, not conclusions, and each one names the
figures so she can answer without opening anything.

⚠️ **A CAUSE IS ONLY NAMED WHEN IT HAS BEEN TESTED.** Where a difference is
unexplained the line says `unexplained` rather than offering the most
plausible-sounding story. Two causes were tested against week 44 and
DISPROVED, and they are recorded here so nobody re-runs them:

  * the pre-raise rate — gives dues 0.29 to 0.46 BELOW Payentry's, further off
    than the post-raise figures, not closer;
  * the register's own wage and hours — gives an identical figure to ours in
    all eleven cases, so the 0.01-hour differences do not account for it.

⚠️ **AND A FINDING IS A QUESTION, NOT AN ACCUSATION.** Two of these are about
people's time. The wording states what the records show and asks; it does not
characterise anybody.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class WeekFinding:
    """One line for the Focus, with the handful of facts behind it."""

    kind: str
    line: str
    #: Employee ids the line is about, so the Focus can scope it.
    emp_ids: tuple[str, ...] = ()
    #: Set only when a cause has been established. `None` means unexplained
    #: and the line says so.
    cause: str | None = None


def lunch_deduction_findings(lunch, *, names=None) -> list[WeekFinding]:
    """Days in an auto-lunch department with no deduction recorded."""
    names = names or {}
    by_date: dict = {}
    for f in lunch:
        by_date.setdefault(f.on_date, []).append(f)
    out = []
    for on_date, group in sorted(by_date.items()):
        who = ", ".join(f"{names.get(f.emp_id, 'employee')} ({f.emp_id})"
                        for f in group)
        day = on_date.strftime("%a %-d %b")
        hours = group[0].day_hours
        out.append(WeekFinding(
            kind="missing_lunch_deduction",
            line=(f"{who} recorded {hours} hours on {day} with no half-hour "
                  f"lunch deduction, which is automatic in their department. "
                  f"Their overtime is 0.50 higher than the register for the "
                  f"same week — should the deduction have been taken?"),
            emp_ids=tuple(f.emp_id for f in group),
            cause="the register applied the deduction and the hours file did not"))
    return out


def dues_without_earnings_findings(checks, *, week_check_date, hours_emp_ids,
                                   names=None) -> list[WeekFinding]:
    """Members charged dues on a check that paid them nothing.

    ⚠️ The shape that found Stevenson: no hours in the week, no earnings on
    the check, and a union deduction taken anyway.
    """
    names = names or {}
    out = []
    for chk in sorted((c for c in checks if c.check_date == week_check_date),
                      key=lambda c: (len(c.emp_id or ""), c.emp_id or "")):
        dues = sum((l.amount for l in chk.lines
                    if l.kind == "deduction" and l.code == "Union"), Decimal("0"))
        earned = sum((l.amount for l in chk.lines if l.kind == "earning"),
                     Decimal("0"))
        if dues and earned == 0:
            who = names.get(chk.emp_id, "employee")
            out.append(WeekFinding(
                kind="dues_without_earnings",
                line=(f"{who} ({chk.emp_id}) has no hours in Payentry this "
                      f"week and no earnings at all on the "
                      f"{week_check_date.isoformat()} check, but ${dues} of "
                      f"union dues was deducted. What is his status?"),
                emp_ids=(chk.emp_id,)))
    return out


#: What a difference line says when no cause is established. ⚠️ A DEFAULT, not
#: a claim: the caller that knows better passes its own.
NO_CAUSE_TAIL = "No cause has been established for this one."


def dues_difference_findings(rows, *, names=None,
                             no_cause_tail: str = NO_CAUSE_TAIL
                             ) -> list[WeekFinding]:
    """Per-member dues differences against the week's register check.

    `rows` is an iterable of `(emp_id, ours, payentry, cause_or_None)`, and a
    `cause` is a COMPLETE CLAUSE rendered verbatim — not a noun phrase this
    function dresses up.

    ⚠️ **THE "MOST LIKELY" / "UNEXPLAINED" TEMPLATE IS GONE, AND IT HAD GONE
    STALE WITHOUT ANYTHING SAYING SO.** It read *"Unexplained — the pre-raise
    rate and the register's own wage and hours were both tested and ruled
    out"*, naming two hypotheses from an investigation that closed on
    2026-11-10; the third, the workbook's stale overtime rate, was removed on
    2026-12-15 when its input turned out not to exist in Bridgeable. A line
    reciting which hypotheses were ruled out is a line that must be edited
    every time the set moves, and nothing in the tree would have failed if it
    never was. The caller that knows what this week is now supplies the words.

    ⚠️ Every line still carries BOTH figures. A line that said only "differs"
    would send Susan to find the numbers herself.
    """
    names = names or {}
    out = []
    for emp_id, ours, payentry, cause in rows:
        who = names.get(emp_id, "employee")
        diff = Decimal(str(ours)) - Decimal(str(payentry))
        out.append(WeekFinding(
            kind="dues_difference",
            line=(f"{who} ({emp_id}): we calculate ${ours} of dues, Payentry "
                  f"deducted ${payentry}, a difference of ${diff}. "
                  f"{cause + '.' if cause else no_cause_tail}"),
            emp_ids=(emp_id,), cause=cause))
    return out


def summarise(findings: list[WeekFinding]) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in findings:
        out[f.kind] = out.get(f.kind, 0) + 1
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Why a dues figure differs — Payroll 3 follow-up, settled 2026-11-10, and the
# machinery removed 2026-12-15.
#
# ⚠️ **THE MECHANISM BELOW IS TRUE AND ITS INPUT DOES NOT EXIST IN BRIDGEABLE,
# SO THE CODE THAT APPLIED IT IS GONE.** `explain_dues_difference`,
# `DuesCause`, `TYPED_FROM_WORKBOOK` and `dues_cause_findings` were deleted on
# James's ruling: *"Remove the stale-OT attribution path — its input will never
# exist in Bridgeable (removing beats guarding). Keep the cause text only if
# something real can produce it."*
#
# What made it unreachable was measured against the real year register on
# 2026-12-15, serving it for the first time: of 1,274 checks, **773 print both
# a Reg and an OT rate and 0 print an OT rate that is not exactly 1.5x the Reg
# rate.** The workbook's typed rate is in Sue's workbook; the register prints
# 1.5x, which is what Bridgeable already derives. There is no surface in this
# system that carries the number the attribution needs, so every call declined
# and always would have.
#
# ⚠️ **THE REMOVAL IS NOT A RETRACTION — the account below is what we know, and
# it is now carried by the WEEK rather than recomputed per member.**
# `payroll_weeks.dues_source` (r248) records whether Payentry deducted the
# workbook's figures or Bridgeable's. On a workbook week the cause is
# DECLARED, not inferred, and `register_match.FROM_THE_WORKBOOK` is its text.
# CLAUDE.md's removal criterion: a cause that cannot be expressed wrongly beats
# a cause guarded against being expressed wrongly.
#
# ⚠️ **PAYENTRY DOES NOT CALCULATE DUES. IT DEDUCTS WHAT THE ACCOUNTANT TYPES
# IN FROM HER WORKBOOK.** James, 2026-11-10. That single fact explains every
# difference, and it is the reason the first two hypotheses failed: both
# assumed Payentry was computing something.
#
# Proved on week 44, three ways:
#
#   1. The sum of Payentry's 2026-11-05 `Union` deductions is 193.93 — exactly
#      the workbook's week-44 golden total in spec §6, to the cent.
#   2. Per member, Payentry's deduction equals the workbook's golden dues for
#      11 of the 12 (the twelfth is Stevenson, who has no hours in Payentry at
#      all; his golden row is 42 hours and 16.05, which is what was deducted).
#   3. Re-running our own formula with the workbook's TYPED OT rate instead of
#      1.5x the current rate reproduces Payentry's figure for all 8 that
#      differed.
#
# ⚠️ **AND THE WORKBOOK'S OT RATES ARE STALE FOR SOME PEOPLE AND NOT OTHERS.**
# Twelve employees were raised on the 2026-10-29 check. Three of them had their
# workbook OT rate updated to 1.5x the new rate — employee 1 at 45.00, and 4
# and 6 at 36.585 — and those three agree with us exactly. The other eight
# still carry 1.5x their PRE-raise rate, and those eight are precisely the
# eight differences. Skutt's workbook OT is 35.835, which is 1.5 x 23.89, his
# rate before the raise; 1.5 x his current 24.54 would be 36.81.
#
# ⚠️ **SO THESE ARE NOT ERRORS IN EITHER SYSTEM — THEY ARE THE THING THE
# WEEKLY FOCUS EXISTS TO CATCH.** Every one is a member charged slightly too
# little because a rate in a spreadsheet was not updated. Once Bridgeable
# supplies the dues figures they disappear, which is the point.
# ─────────────────────────────────────────────────────────────────────────────

