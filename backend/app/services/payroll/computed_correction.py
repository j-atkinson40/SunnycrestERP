"""The arithmetic behind "pay to the end of the shift", proposed not applied.

James, 2026-12-10: *"when an answer implies arithmetic ('pay to shift end'),
compute the proposed correction from the punches and the shift rule and offer
Susan a one-press 'Enter these hours' with the arithmetic shown."*

### What this closes

`hours_questions.AnswerOption.settles` is FALSE for every answer that implies
arithmetic, and its note says why: *"'Pay to the end of the shift' means
somebody has to enter hours, and a decision recorded without that correction
would say the week was settled when it was not."* So Tom's answer came back,
Susan read it, and then re-derived the hours by hand from a timecard pane. This
module does that derivation and shows its working; `apply` writes it.

⚠️ **STILL NOT AUTOMATIC, AND THE DIFFERENCE IS THE PRESS.** Nothing here runs
on an answer arriving. A proposal is computed when Susan's Focus is read and
applied only when she presses — the same shape as every other write in this
arc. `hours_questions` saying "nothing in this module changes hours" stays
true of that module; the change is that the arithmetic is no longer hers to do.

### Which answers, and why the set is derived rather than listed

Membership is read off the OPTION'S OWN `effect` string — every option whose
effect is exactly "Pay to the end of the shift." A listed set here would be a
second copy of a judgement `ANSWER_OPTIONS` already carries, and the two would
part company the first time an option was added.

What is NOT derived is HOW to compute it: that depends on the finding's kind,
because the punch the arithmetic runs from is a different punch for each.
`_GAP_FROM` is a declared map and an unknown kind yields NO proposal with a
stated reason, rather than a guess at which punch to measure from.

### One question, several people

⚠️ **A CLUSTERED EARLY DEPARTURE IS ONE QUESTION ABOUT SEVERAL PEOPLE.** Susan
asks once, Tom answers once — "they were let go early" — and the correction is
one per person, each off their own punch with its own arithmetic. So a proposal
is a LIST and one press enters all of it. A single figure would have meant
either asking Tom the same question four times or quietly correcting one man's
hours out of four.

The people come from re-running `punch_findings.all_findings`, never from the
question: the question carries one sentence about all of them, and the detector
is the only thing that knows who was in the cluster.

⚠️ **AND THE QUESTION CARRIES NO `emp_id` FOR THESE FINDINGS**, which is why the
names are resolved against the punch rows here. `week_focus` keys a punch
finding as `kind::date` with no employee number — a deliberate shape for a
finding about several people — so `ask()` opens no grant and the question's
`emp_id` is NULL. The employee numbers a correction needs are on the punches.

### The arithmetic

For both kinds the target is the same sentence — *the day, worked to the shift
end*:

    target  = hours already worked in complete pairs
            + (shift end − the punch the day was left open at)
    delta   = target − what the week already has for that day

⚠️ **THE DELTA IS AGAINST PARSED PLUS LIVE CORRECTIONS, NOT PARSED ALONE.**
Corrections accumulate (`PayrollHourCorrection` supersedes only on withdrawal),
so measuring against the import alone would propose the same hours again every
time the Focus was opened, and a second press would pay the man twice. Measured
against the total, an applied proposal computes a delta of zero and stops being
offered — which is what makes one press safe to offer at all.

⚠️ **THE SHIFT END IS `default_unconfirmed` AND THAT TRAVELS WITH THE FIGURE.**
6:30–15:30 for departments 101 and 103 is what James said the shift is and
nobody has agreed it. Every proposal carries `shift_status`, and the sentence
Susan reads names the time it used, so a figure derived from a guessed shift
cannot be mistaken for one derived from an agreed one.

⚠️ **HOURS ARE ROUNDED TO 1/100 AND THE MINUTES ARE SHOWN ANYWAY.** Punches are
minute-resolution, so a gap is an exact multiple of a sixtieth of an hour and
almost never exact in hundredths — 50 minutes is 0.83 h, not 0.8333…. Payroll
hours are entered and printed in hundredths, so that is what is stored; the
arithmetic line carries the hours AND the minutes so the reader can check the
rounding rather than take it.

### What it refuses, and loudly

A proposal is withheld — never approximated — when the day carries more than
one pay type, when the department has no shift rule, when the person's punches
cannot be tied to one employee number, when the gap is not positive, or when
the delta rounds to nothing. Each refusal says which, because "no button" and
"the button failed to render" are indistinguishable otherwise.

⚠️ **THE OVERTIME SPLIT IS NOT TAKEN, AND THAT IS A QUESTION FOR JAMES.** For
departments 101 and 103 overtime starts after 8 hours in a DAY
(`overtime_rules`, status `from_registers`), so a corrected day over 8 hours is
partly overtime. `overtime_rules`' own ruling is that *"Bridgeable doesn't
recalculate overtime — Payentry already splits REG and OT1"*, and splitting a
correction would be Bridgeable making that split rather than checking it. So
the whole delta goes on one pay type and `overtime_note` says how much of it
falls past the daily threshold. Splitting it is a ruling, not a refactor.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import PayrollPunch, PayrollWeek
from app.services.payroll import punch_findings, punch_import, week_focus
from app.services.payroll.overtime_rules import (
    DAILY_OT_DEPTS, DAILY_OT_THRESHOLD,
)

#: Hundredths of an hour — see the module docstring on rounding.
_HUNDREDTH = Decimal("0.01")
ZERO = Decimal("0.00")

#: The effect string that means "this answer implies the shift-end arithmetic".
#: ⚠️ Matched exactly against `AnswerOption.effect`; a test pins the two
#: together so a reworded effect fails rather than silently offering nothing.
PAY_TO_SHIFT_END_EFFECT = "Pay to the end of the shift."

#: The pay type a correction lands on when the day has no hours at all.
#: ⚠️ Not a split — see the docstring's note on overtime.
DEFAULT_PAY_TYPE = "REG"


def pay_to_shift_end_options() -> frozenset[tuple[str, str]]:
    """Every `(finding_code, option_id)` whose effect is the shift-end one.

    Derived from `ANSWER_OPTIONS` rather than listed, so there is one place
    that decides what an option means.
    """
    from app.services.payroll.hours_questions import ANSWER_OPTIONS

    return frozenset(
        (code, option.option_id)
        for code, options in ANSWER_OPTIONS.items()
        for option in options
        if option.effect == PAY_TO_SHIFT_END_EFFECT
    )


def _gap_from_clustered(day) -> tuple[object | None, str | None]:
    """A clustered early departure: measure from the punch they left on."""
    if day.last_out is None:
        return None, ("that day has no completed punch pair, so there is no "
                      "clock-out to measure the shift end from")
    return day.last_out, None


def _gap_from_unpaired(day) -> tuple[object | None, str | None]:
    """A missed punch: measure from the punch that was never closed.

    ⚠️ **TREATED AS A CLOCK-IN, AS `pair_punches` ALREADY TREATS IT.** Pairing
    takes punches in time order two at a time, so the leftover one sits at an
    even position and is an "in" by construction. A day where somebody forgot
    to clock IN is mis-paired upstream of here, and inventing a different
    reading in this module would put two answers to "which punch is this" in
    the codebase.
    """
    if not day.unpaired:
        return None, ("that day has no unmatched punch any more — somebody may "
                      "have corrected it since the question was answered")
    return day.unpaired[-1], None


#: How to find the punch the day was left open at, per finding kind.
#: ⚠️ **DECLARED, AND AN UNKNOWN KIND GETS NOTHING.** A kind this module has
#: not been taught would otherwise borrow whichever branch was written last.
_GAP_FROM = {
    "clustered_early_departure": _gap_from_clustered,
    "unpaired_punch": _gap_from_unpaired,
}


def _hours(delta) -> Decimal:
    """A timedelta as hours, rounded to hundredths."""
    return (Decimal(delta.total_seconds()) / Decimal(3600)).quantize(
        _HUNDREDTH, rounding=ROUND_HALF_UP)


def _minutes(delta) -> int:
    return int(delta.total_seconds() // 60)


@dataclass(frozen=True)
class PersonCorrection:
    """One person's share of a proposal: the figure and its working."""

    emp_id: str
    person_name: str
    work_date: date
    pay_type: str
    #: Signed, like every `PayrollHourCorrection` — a delta against the week.
    hours: Decimal
    #: The working, one sentence per line, in the order a reader checks it.
    arithmetic: tuple[str, ...]
    #: What goes in the correction's `reason` column. Required, and bounded by
    #: that column's 500 characters.
    reason: str
    #: `default_unconfirmed` while nobody has agreed the shift times.
    shift_status: str
    #: Set when the corrected day crosses the daily overtime threshold.
    overtime_note: str | None = None

    def as_dict(self) -> dict:
        return {
            "emp_id": self.emp_id,
            "person": self.person_name,
            "work_date": self.work_date.isoformat(),
            "pay_type": self.pay_type,
            "hours": str(self.hours),
            "arithmetic": list(self.arithmetic),
            "reason": self.reason,
            "shift_status": self.shift_status,
            "overtime_note": self.overtime_note,
        }


@dataclass(frozen=True)
class Proposal:
    """What one press would enter, or why there is nothing to press.

    ⚠️ **BOTH ARMS CARRY A SENTENCE.** `corrections` empty with `why_not` None
    would render as a missing button and read as a bug; every path that
    declines to propose says which path it was.
    """

    corrections: tuple[PersonCorrection, ...] = ()
    why_not: str | None = None
    #: People the finding named that this could not compute, one reason each.
    skipped: tuple[tuple[str, str], ...] = ()

    @property
    def total_hours(self) -> Decimal:
        return sum((c.hours for c in self.corrections), ZERO)

    def as_dict(self) -> dict | None:
        """The shape the question carries, or None when there is nothing."""
        if not self.corrections:
            return None
        return {
            "total_hours": str(self.total_hours),
            "corrections": [c.as_dict() for c in self.corrections],
            "skipped": [{"person": who, "why": why} for who, why in self.skipped],
        }


# ──────────────────────────────────────────── the week's punches, read once


@dataclass(frozen=True)
class WeekContext:
    """Everything a proposal reads that is the same for every question.

    ⚠️ **BUILT ONCE PER WEEK, NOT ONCE PER QUESTION.** `stored_days` and
    `all_findings` are the expensive halves and neither varies by question.
    Susan's Focus carries every question for the week, so computing a proposal
    per answered question from scratch would re-pair the whole punch file once
    per row. `propose` builds a context for one question; `attach_proposals`
    builds one and reuses it — with **the same per-person arithmetic underneath
    both**, because two implementations of "pay to the shift end" would be two
    answers to what a man is owed.
    """

    days: tuple
    findings: tuple
    #: Punch-file name -> every employee number its punches carry this week.
    emp_ids: dict[str, set[str]]


def week_context(db: Session, week: PayrollWeek) -> WeekContext:
    """Read the week's punches, pair them, and re-run the detectors."""
    days = tuple(punch_import.stored_days(
        db, tenant_id=week.tenant_id, week_end_date=week.week_end_date))
    findings = tuple(punch_findings.all_findings(list(days))) if days else ()
    return WeekContext(
        days=days, findings=findings,
        emp_ids=_emp_ids_by_name(db, tenant_id=week.tenant_id,
                                 week_end_date=week.week_end_date))


def _emp_ids_by_name(db: Session, *, tenant_id: str,
                     week_end_date: date) -> dict[str, set[str]]:
    """Punch-file name -> every employee number its punches carry this week.

    A SET per name, because a name resolving to two numbers is a thing that
    must be refused rather than resolved by picking one. `stored_days` pairs
    attached punches only, so every punch a finding was built from has a
    number here.
    """
    rows = db.execute(
        select(PayrollPunch.person_name, PayrollPunch.emp_id)
        .where(PayrollPunch.tenant_id == tenant_id)
        .where(PayrollPunch.week_end_date == week_end_date)
        .where(PayrollPunch.emp_id.isnot(None))
    ).all()
    out: dict[str, set[str]] = {}
    for name, emp_id in rows:
        out.setdefault(name, set()).add(emp_id)
    return out


def _day_totals(db: Session, *, tenant_id: str, week_end_date: date,
                emp_id: str, work_date: date) -> dict[str, Decimal]:
    """Pay type -> hours the week already has for that person and day.

    Parsed PLUS live corrections — see the docstring on why the delta is
    measured against the total.
    """
    out: dict[str, Decimal] = {}
    for d in week_focus.day_hours(db, tenant_id=tenant_id,
                                  week_end_date=week_end_date, emp_id=emp_id):
        if d.work_date != work_date or d.total == 0:
            continue
        out[d.pay_type] = out.get(d.pay_type, ZERO) + d.total
    return out


def _for_person(db: Session, *, week: PayrollWeek, day, kind: str,
                emp_id: str, answer_label: str,
                answered_by: str) -> tuple[PersonCorrection | None, str | None]:
    """One person's proposal, or the reason there is not one."""
    gap_from, why = _GAP_FROM[kind](day)
    if gap_from is None:
        return None, why

    rule = punch_findings.shift_for(gap_from.dept)
    if rule is None:
        # ⚠️ The same refusal `shift_for` makes for the finding itself: office
        # and sales keep different hours and the plant's are not theirs.
        return None, (f"department {gap_from.dept or 'unknown'} has no shift "
                      f"rule, so there is no agreed shift end to pay to")

    shift_end = datetime.combine(day.on_date, rule.end)
    gap = shift_end - gap_from.punch_at
    if gap.total_seconds() <= 0:
        return None, (f"the punch at {gap_from.punch_at.strftime('%H:%M')} is "
                      f"not before the {rule.end.strftime('%H:%M')} shift end, "
                      f"so there is nothing to pay to")

    worked = _hours(day.worked)
    gap_hours = _hours(gap)
    target = worked + gap_hours

    totals = _day_totals(db, tenant_id=week.tenant_id,
                         week_end_date=week.week_end_date, emp_id=emp_id,
                         work_date=day.on_date)
    if len(totals) > 1:
        # ⚠️ Refused rather than split across them. Which of REG and OT1 an
        # added hour belongs to is the overtime question this module does not
        # answer; putting it on one of two would be answering it by accident.
        return None, (f"that day already has {' and '.join(sorted(totals))} "
                      f"hours, and which of them these belong to is the "
                      f"overtime split — enter it by hand")

    pay_type = next(iter(totals), DEFAULT_PAY_TYPE)
    # ⚠️ **QUANTIZED ONCE, AND THE DELTA IS COMPUTED FROM THE QUANTIZED
    # FIGURE.** `payroll_hours_lines.hours` is `Numeric(10, 4)`, so a summed
    # day arrives as `7.2000` — which rendered "The week has 7.2000 h REG" in
    # the sentence Susan reads, against a target and a delta printed in
    # hundredths. Rounding only the DISPLAY would be worse than ugly: a stored
    # line of 7.2050 would show as 7.21 beside a delta derived from 7.2050, and
    # the two would not add up to the target by a hundredth. Taking the delta
    # from the same rounded figure makes the correction exactly re-derivable
    # from the arithmetic that justifies it, which is the whole claim the one
    # press rests on. The cost is at most half a hundredth of an hour — 18
    # seconds — on an import whose hours Payentry prints in hundredths anyway.
    have = totals.get(pay_type, ZERO).quantize(
        _HUNDREDTH, rounding=ROUND_HALF_UP)
    delta = (target - have).quantize(_HUNDREDTH, rounding=ROUND_HALF_UP)
    if delta == 0:
        return None, (f"that day already totals {target} h, which is the shift "
                      f"end — there is nothing to add")

    dept = punch_findings.dept_code(gap_from.dept)
    overtime_note = None
    if dept in DAILY_OT_DEPTS and target > DAILY_OT_THRESHOLD:
        over = (target - DAILY_OT_THRESHOLD).quantize(_HUNDREDTH)
        overtime_note = (
            f"{over} h of the corrected {target} h fall past the {DAILY_OT_THRESHOLD}-hour "
            f"daily overtime threshold for department {dept}. Bridgeable does "
            f"not split REG and OT1 — Payentry does — so all {delta} h are "
            f"entered as {pay_type}.")

    arithmetic = (
        f"{day.name} was left on a punch at "
        f"{gap_from.punch_at.strftime('%H:%M')} on "
        f"{day.on_date.strftime('%a %d %b')}.",
        f"The {rule.end.strftime('%H:%M')} shift end is {gap_hours} h "
        f"({_minutes(gap)} min) later. "
        f"That shift time is {rule.status.replace('_', ' ')}.",
        f"{worked} h in completed pairs + {gap_hours} h to the shift end "
        f"= {target} h for the day.",
        (f"The week has {have} h {pay_type} for that day, so this adds "
         f"{delta} h.") if have else
        (f"The week has no hours for that day, so this enters {delta} h "
         f"as {pay_type}."),
    )

    reason = (
        f"{answered_by}: {answer_label.lower()} — pay to the end of the shift. "
        f"Punch {gap_from.punch_at.strftime('%H:%M')} to "
        f"{rule.end.strftime('%H:%M')} shift end ({rule.status}); "
        f"{worked} + {gap_hours} = {target} h, week has {have}, so {delta:+}."
    )
    # ⚠️ The column is 500 characters and a reason is required; a truncated
    # sentence is still readable, a 500-error on a press is not.
    reason = reason[:500]

    return PersonCorrection(
        emp_id=emp_id, person_name=day.name, work_date=day.on_date,
        pay_type=pay_type, hours=delta, arithmetic=arithmetic, reason=reason,
        shift_status=rule.status, overtime_note=overtime_note,
    ), None


def propose(db: Session, week: PayrollWeek, question: dict,
            context: WeekContext | None = None) -> Proposal:
    """What Susan's one press would enter for one answered question.

    `question` is a `hours_questions._shape` dict — the same shape her Focus
    already renders, so the proposal is computed from what she is looking at
    rather than from a second read of the row.

    `context` is the week's punches read once. Omitted, it is read here.
    """
    code = question.get("finding_code") or ""
    option_id = question.get("answer_option_id")
    if question.get("status") != "answered":
        return Proposal(why_not="that question has not been answered")
    if not option_id:
        return Proposal(why_not=(
            "that answer is in his own words, so the hours are not implied — "
            "read it and decide"))
    if (code, option_id) not in pay_to_shift_end_options():
        return Proposal(why_not=(
            "that answer does not imply any arithmetic, so there is nothing "
            "to compute"))
    if code not in _GAP_FROM:
        return Proposal(why_not=(
            f"nothing here knows which punch to measure a {code} finding "
            f"from, so no hours are proposed"))

    kind, _key_emp_id, on_date = week_focus.parse_finding_key(
        question.get("finding_key") or "")
    if on_date is None:
        return Proposal(why_not=(
            "that finding names no day, and a correction is entered against "
            "one"))

    ctx = context if context is not None else week_context(db, week)
    if not ctx.days:
        return Proposal(why_not=(
            "there are no attached punches for this week, so there is nothing "
            "to compute the shift end from"))

    # ⚠️ **THE PEOPLE COME FROM RE-RUNNING THE DETECTOR, NOT FROM THE
    # QUESTION.** A clustered departure is about several people and the
    # question carries one sentence about all of them; re-running
    # `all_findings` is how "who was in that cluster" gets one answer rather
    # than a second implementation here.
    live = [f for f in ctx.findings
            if f.kind == kind and f.on_date == on_date]
    if not live:
        return Proposal(why_not=(
            "that finding no longer fires on this week's punches, so the "
            "hours it implied may already be entered"))

    named: list[str] = []
    for f in live:
        for person in f.people:
            if person not in named:
                named.append(person)

    by_name = {d.name: d for d in ctx.days if d.on_date == on_date}
    answer_label = question.get("answer_label") or "they were let go early"
    answered_by = question.get("answered_by") or "the answerer"

    out: list[PersonCorrection] = []
    skipped: list[tuple[str, str]] = []
    for person in named:
        day = by_name.get(person)
        if day is None:
            skipped.append((person, "no punches for that day any more"))
            continue
        ids = ctx.emp_ids.get(person, set())
        if len(ids) != 1:
            # ⚠️ Refused rather than resolved. Attributing a man's hours to one
            # of two employee numbers is the silent fuzzy match the punch
            # ruling forbids.
            skipped.append((person, (
                "that punch-file name has no employee number" if not ids else
                f"that punch-file name carries {len(ids)} employee numbers "
                f"({', '.join(sorted(ids))})")))
            continue
        correction, why = _for_person(
            db, week=week, day=day, kind=kind, emp_id=next(iter(ids)),
            answer_label=answer_label, answered_by=answered_by)
        if correction is None:
            skipped.append((person, why or "no hours could be computed"))
        else:
            out.append(correction)

    if not out:
        joined = "; ".join(f"{who} — {why}" for who, why in skipped)
        return Proposal(
            why_not=(f"no hours could be computed: {joined}" if joined
                     else "the finding named nobody"),
            skipped=tuple(skipped))
    return Proposal(corrections=tuple(out), skipped=tuple(skipped))


def attach_proposals(db: Session, week: PayrollWeek,
                     questions: list[dict]) -> list[dict]:
    """Add `computed_correction` to every question in a week's list, in place.

    ⚠️ **THE CONTEXT IS BUILT ONCE FOR THE WHOLE LIST**, and only when the list
    holds an answered question at all. See `WeekContext`.

    ⚠️ **AND `computed_correction_absent` CARRIES THE REASON ON EVERY ROW THAT
    HAS NO PROPOSAL**, the ordinary ones included — "that answer does not imply
    any arithmetic" is the commonest case and it is still said. A card that
    renders nothing because the key was absent and one that renders nothing
    because there is nothing to render are the same screen otherwise.
    """
    ctx = (week_context(db, week)
           if any(q.get("status") == "answered" for q in questions) else None)
    for q in questions:
        if q.get("status") != "answered":
            q["computed_correction"] = None
            q["computed_correction_absent"] = (
                "that question has not been answered")
            continue
        proposal = propose(db, week, q, context=ctx)
        q["computed_correction"] = proposal.as_dict()
        q["computed_correction_absent"] = proposal.why_not
    return questions


def apply(db: Session, week: PayrollWeek, question: dict, *,
          user_id: str) -> tuple[list, object]:
    """Enter the proposed hours AND record the decision. Does not commit.

    ⚠️ **BOTH, IN ONE CALL, BECAUSE EITHER ALONE IS WRONG.** Corrections with
    no decision leave the finding reading unanswered on a week whose hours have
    been changed; a `corrected` decision with no corrections is the exact lie
    `AnswerOption.settles` was kept false to avoid. They land together or the
    transaction carries neither.

    ⚠️ **RE-COMPUTED HERE RATHER THAN TAKEN FROM THE REQUEST.** The press sends
    a question id, never the hours. A client that posted the figures would be
    trusted to have computed them, and the one thing a correction must be is
    re-derivable from the punches and the rule that produced it.
    """
    proposal = propose(db, week, question)
    if not proposal.corrections:
        raise week_focus.FocusWriteError(
            proposal.why_not or "there are no hours to enter")

    rows = [
        week_focus.record_correction(
            db, week, emp_id=c.emp_id, work_date=c.work_date,
            pay_type=c.pay_type, hours=c.hours, reason=c.reason,
            user_id=user_id)
        for c in proposal.corrections
    ]

    who = ", ".join(f"{c.person_name} {c.hours:+}" for c in proposal.corrections)
    note = (f"{question.get('answered_by') or 'The answerer'}: "
            f"{(question.get('answer_label') or '').lower()} — hours entered to "
            f"the shift end from the punches: {who}.")
    decision = week_focus.record_decision(
        db, week, key=question.get("finding_key") or "", outcome="corrected",
        note=note[:500], user_id=user_id)
    return rows, decision


__all__ = [
    "DEFAULT_PAY_TYPE",
    "PAY_TO_SHIFT_END_EFFECT",
    "PersonCorrection",
    "Proposal",
    "WeekContext",
    "apply",
    "attach_proposals",
    "pay_to_shift_end_options",
    "propose",
    "week_context",
]
