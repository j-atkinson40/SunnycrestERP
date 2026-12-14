"""The computed correction: the clock-out Susan changes, and what to expect after.

James, 2026-12-10: *"when an answer implies arithmetic ('pay to shift end'),
compute the proposed correction from the punches and the shift rule and offer
Susan a one-press 'Enter these hours' with the arithmetic shown."*

James, 2026-12-14, **overruling the output shape of the first build**: *"when
you let people go early, Susan changes their clock-out times in Payentry to the
shift end, and Payentry works out regular and overtime itself. So the useful
result is the punch change, not an hours figure on a pay type Bridgeable
picks."*

    the ruling      "Staring: change Tue 01 Dec clock-out 13:42 -> 15:30"
    alongside it    "expect 8.00 REG + 1.00 OT that day"   <- LABELLED EXPECTED
    afterwards      check Payentry's actual split against that expectation,
                    and raise a finding ONLY if they differ

### What the first build got wrong, recorded because it reads as reasonable

It computed a signed hours delta and put it on a pay type. Everything about the
arithmetic was right and the OUTPUT was a thing Susan does not do: she has never
entered an hours figure against REG or OT1 for an early release. She changes the
clock-out and lets Payentry split it. So the first build asked Bridgeable to
choose between REG and OT1 on a day crossing the daily threshold — which
`overtime_rules` already forbids in terms (*"Bridgeable doesn't recalculate
overtime — Payentry already splits REG and OT1"*) — and the first build's answer
was to refuse such days outright. **The refusal was a symptom of the wrong
output, not a conservative choice.** Days carrying two pay types are no longer
refused: the expectation covers them, because an expectation is a check on
Payentry rather than an instruction to it.

### Still not automatic, and the difference is the press

Nothing here runs when an answer arrives. A proposal is computed when Susan's
Focus is read and written only when she presses — the same shape as every other
write in this arc. What changed is that the arithmetic, and the instruction it
produces, are no longer hers to work out.

### Which answers, and why the set is derived rather than listed

Membership is read off the OPTION'S OWN `effect` string — every option whose
effect is exactly "Pay to the end of the shift." A listed set would be a second
copy of a judgement `ANSWER_OPTIONS` already carries, and the two would part
company the first time an option was added.

What is NOT derived is HOW to compute it: that depends on the finding's kind,
because the punch the arithmetic runs from is a different punch for each.
`_GAP_FROM` is a declared map and an unknown kind yields NO proposal with a
stated reason, rather than a guess at which punch to measure from.

### One question, several people

⚠️ **A CLUSTERED EARLY DEPARTURE IS ONE QUESTION ABOUT SEVERAL PEOPLE.** Susan
asks once, Tom answers once — "they were let go early" — and the change is one
clock-out per person. So a proposal is a LIST and one press puts all of them on
the Payentry list. A single instruction would have meant either asking Tom the
same question four times or quietly changing one man's punch out of four.

The people come from re-running `punch_findings.all_findings`, never from the
question: the question carries one sentence about all of them, and the detector
is the only thing that knows who was in the cluster.

⚠️ **AND THE QUESTION CARRIES NO `emp_id` FOR THESE FINDINGS**, which is why the
names are resolved against the punch rows here. `week_focus` keys a punch
finding as `kind::date` with no employee number — a deliberate shape for a
finding about several people — so `ask()` opens no grant and the question's
`emp_id` is NULL. The employee numbers a punch change needs are on the punches.

### The arithmetic, and the expectation

For both kinds the target is the same sentence — *the day, worked to the shift
end*:

    target = hours already worked in complete pairs
           + (shift end - the punch the day was left open at)

and the expectation splits that target under the department's overtime rule:

    expected_reg = min(target, 8)        depts 101 and 103, over 8 in a DAY
    expected_ot  = target - expected_reg  (`overtime_rules`, from_registers)

⚠️ **THE DAILY RULE IS THE ONLY ONE REACHABLE HERE, AND THAT IS STRUCTURAL.** A
shift rule exists only for departments 101 and 103, which are exactly
`DAILY_OT_DEPTS`; a department with no shift end has no "pay to the shift end"
to compute. The weekly-over-40 branch is therefore unreachable rather than
unimplemented, and a test pins the two sets together so adding a shift rule for
an office department fails rather than quietly expecting the wrong split.
Saturday is unreachable for the same reason — `SHIFT_WEEKDAYS` is Monday to
Friday, so "every Saturday hour is overtime" never applies to a punch change.

⚠️ **THE SHIFT END IS `default_unconfirmed` AND THAT TRAVELS WITH THE FIGURE.**
6:30-15:30 for departments 101 and 103 is what James said the shift is and
nobody has agreed it. Every proposal carries `shift_status`, and the sentence
Susan reads names the time it used, so an instruction derived from a guessed
shift cannot be mistaken for one derived from an agreed one.

⚠️ **HOURS ARE ROUNDED TO 1/100 AND THE MINUTES ARE SHOWN ANYWAY.** Punches are
minute-resolution, so a gap is an exact multiple of a sixtieth of an hour and
almost never exact in hundredths — 50 minutes is 0.83 h, not 0.8333…. Payroll
hours are printed in hundredths, so that is what the expectation carries; the
arithmetic line gives the hours AND the minutes so a reader can check the
rounding rather than take it.

### What it refuses, and loudly

A proposal is withheld — never approximated — when the department has no shift
rule, when the punch-file name cannot be tied to exactly one employee number,
when the gap is not positive, or when a live punch change for that person and
day already exists. Each refusal says which, because "no button" and "the button
failed to render" are indistinguishable otherwise.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_punch_change import OT_RULE_DAILY, PayrollPunchChange
from app.models.payroll_report import PayrollPunch, PayrollWeek
from app.services.payroll import punch_findings, punch_import, week_focus
from app.services.payroll.overtime_rules import (
    DAILY_OT_DEPTS, DAILY_OT_THRESHOLD, RULE_STATUS as OT_RULE_STATUS,
)

#: Hundredths of an hour — see the module docstring on rounding.
_HUNDREDTH = Decimal("0.01")
ZERO = Decimal("0.00")

#: The effect string that means "this answer implies the shift-end arithmetic".
#: ⚠️ Matched exactly against `AnswerOption.effect`; a test pins the two together
#: so a reworded effect fails rather than silently offering nothing.
PAY_TO_SHIFT_END_EFFECT = "Pay to the end of the shift."


def pay_to_shift_end_options() -> frozenset[tuple[str, str]]:
    """Every `(finding_code, option_id)` whose effect is the shift-end one.

    Derived from `ANSWER_OPTIONS` rather than listed, so one place decides what
    an option means.
    """
    from app.services.payroll.hours_questions import ANSWER_OPTIONS

    return frozenset(
        (code, option.option_id)
        for code, options in ANSWER_OPTIONS.items()
        for option in options
        if option.effect == PAY_TO_SHIFT_END_EFFECT
    )


def _gap_from_clustered(day):
    """A clustered early departure: measure from the punch they left on."""
    if day.last_out is None:
        return None, ("that day has no completed punch pair, so there is no "
                      "clock-out to change")
    return day.last_out, None


def _gap_from_unpaired(day):
    """A missed punch: measure from the punch that was never closed.

    ⚠️ **TREATED AS A CLOCK-IN, AS `pair_punches` ALREADY TREATS IT.** Pairing
    takes punches in time order two at a time, so the leftover one sits at an
    even position and is an "in" by construction. A day where somebody forgot to
    clock IN is mis-paired upstream of here, and inventing a different reading in
    this module would put two answers to "which punch is this" in the codebase.

    ⚠️ **AND THE INSTRUCTION FOR THIS KIND IS AN ADDED CLOCK-OUT, NOT A MOVED
    ONE.** There is no clock-out to change: Susan enters one at the shift end.
    `is_new_punch` carries that distinction, because "change 13:42 to 15:30" and
    "add a 15:30 clock-out" are different things to do in Payentry and a list
    that said the first when it meant the second would send her looking for a
    punch that is not there.
    """
    if not day.unpaired:
        return None, ("that day has no unmatched punch any more — somebody may "
                      "have corrected it since the question was answered")
    return day.unpaired[-1], None


#: How to find the punch the day was left open at, per finding kind.
#: ⚠️ **DECLARED, AND AN UNKNOWN KIND GETS NOTHING.** A kind this module has not
#: been taught would otherwise borrow whichever branch was written last.
_GAP_FROM = {
    "clustered_early_departure": _gap_from_clustered,
    "unpaired_punch": _gap_from_unpaired,
}

#: Kinds whose instruction ADDS a clock-out rather than moving one.
_ADDS_A_PUNCH = frozenset({"unpaired_punch"})


def _hours(delta) -> Decimal:
    """A timedelta as hours, rounded to hundredths."""
    return (Decimal(delta.total_seconds()) / Decimal(3600)).quantize(
        _HUNDREDTH, rounding=ROUND_HALF_UP)


def _minutes(delta) -> int:
    return int(delta.total_seconds() // 60)


@dataclass(frozen=True)
class PersonPunchChange:
    """One person's clock-out change, and the split expected after it."""

    emp_id: str
    person_name: str
    work_date: date
    from_punch_at: datetime
    to_punch_at: datetime
    #: ⚠️ True when there is no clock-out to move and Susan adds one.
    is_new_punch: bool
    #: ⚠️ **EXPECTED, NOT ENTERED.** What the department's rule says Payentry
    #: should print once the punch is changed. Compared against what it
    #: actually prints; never read as hours owed.
    expected_reg: Decimal
    expected_ot: Decimal
    ot_rule: str
    ot_rule_status: str
    dept_code: str | None
    #: The sentence for Susan's Payentry list.
    instruction: str
    #: The working, one line per step, in the order a reader checks it.
    arithmetic: tuple[str, ...]
    #: `default_unconfirmed` while nobody has agreed the shift times.
    shift_status: str

    @property
    def expected_total(self) -> Decimal:
        return self.expected_reg + self.expected_ot

    def as_dict(self) -> dict:
        return {
            "emp_id": self.emp_id,
            "person": self.person_name,
            "work_date": self.work_date.isoformat(),
            "from_punch_at": self.from_punch_at.isoformat(),
            "to_punch_at": self.to_punch_at.isoformat(),
            "is_new_punch": self.is_new_punch,
            "instruction": self.instruction,
            "expected_reg": str(self.expected_reg),
            "expected_ot": str(self.expected_ot),
            "expected_total": str(self.expected_total),
            "ot_rule": self.ot_rule,
            "ot_rule_status": self.ot_rule_status,
            "dept_code": self.dept_code,
            "arithmetic": list(self.arithmetic),
            "shift_status": self.shift_status,
        }


@dataclass(frozen=True)
class Proposal:
    """What one press would put on the Payentry list, or why there is nothing.

    ⚠️ **BOTH ARMS CARRY A SENTENCE.** `changes` empty with `why_not` None would
    render as a missing button and read as a bug; every path that declines to
    propose says which path it was.
    """

    changes: tuple[PersonPunchChange, ...] = ()
    why_not: str | None = None
    #: People the finding named that this could not compute, one reason each.
    skipped: tuple[tuple[str, str], ...] = ()

    def as_dict(self) -> dict | None:
        """The shape a question carries, or None when there is nothing."""
        if not self.changes:
            return None
        return {
            "changes": [c.as_dict() for c in self.changes],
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
    #: `(emp_id, work_date)` -> the live punch change already on Susan's list.
    live_changes: dict[tuple[str, date], PayrollPunchChange]


def week_context(db: Session, week: PayrollWeek) -> WeekContext:
    """Read the week's punches, pair them, and re-run the detectors."""
    days = tuple(punch_import.stored_days(
        db, tenant_id=week.tenant_id, week_end_date=week.week_end_date))
    findings = tuple(punch_findings.all_findings(list(days))) if days else ()
    return WeekContext(
        days=days, findings=findings,
        emp_ids=_emp_ids_by_name(db, tenant_id=week.tenant_id,
                                 week_end_date=week.week_end_date),
        live_changes={(c.emp_id, c.work_date): c
                      for c in live_changes(db, tenant_id=week.tenant_id,
                                            week_end_date=week.week_end_date)})


def live_changes(db: Session, *, tenant_id: str,
                 week_end_date: date) -> list[PayrollPunchChange]:
    """Every punch change still on Susan's list for this week, oldest first."""
    return list(db.execute(
        select(PayrollPunchChange)
        .where(PayrollPunchChange.tenant_id == tenant_id)
        .where(PayrollPunchChange.week_end_date == week_end_date)
        .where(PayrollPunchChange.superseded_at.is_(None))
        .order_by(PayrollPunchChange.entered_at)
    ).scalars().all())


def _emp_ids_by_name(db: Session, *, tenant_id: str,
                     week_end_date: date) -> dict[str, set[str]]:
    """Punch-file name -> every employee number its punches carry this week.

    A SET per name, because a name resolving to two numbers must be refused
    rather than resolved by picking one. `stored_days` pairs attached punches
    only, so every punch a finding was built from has a number here.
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


def expected_split(target: Decimal, dept_code: str | None
                   ) -> tuple[Decimal, Decimal]:
    """The REG/OT split the department's rule says to expect for `target`.

    ⚠️ **A CHECK ON PAYENTRY, NOT AN INSTRUCTION TO IT.** Payentry splits REG
    and OT1 from the punches; this says what that split should come out as, so
    a difference can be noticed. Nothing writes these as hours.

    Only the daily rule is reachable — see the module docstring on why that is
    structural rather than a simplification.
    """
    if dept_code not in DAILY_OT_DEPTS:
        raise ValueError(
            f"department {dept_code!r} is not a daily-overtime department; "
            f"only {sorted(DAILY_OT_DEPTS)} have a shift end to pay to")
    reg = min(target, DAILY_OT_THRESHOLD).quantize(_HUNDREDTH)
    return reg, (target - reg).quantize(_HUNDREDTH)


def _for_person(*, day, kind: str, emp_id: str, answer_label: str,
                answered_by: str):
    """One person's punch change, or the reason there is not one."""
    gap_from, why = _GAP_FROM[kind](day)
    if gap_from is None:
        return None, why

    rule = punch_findings.shift_for(gap_from.dept)
    if rule is None:
        # ⚠️ The same refusal `shift_for` makes for the finding itself: office
        # and sales keep different hours and the plant's are not theirs.
        return None, (f"department {gap_from.dept or 'unknown'} has no shift "
                      f"rule, so there is no agreed shift end to pay to")

    dept = punch_findings.dept_code(gap_from.dept)
    if dept not in DAILY_OT_DEPTS:
        # ⚠️ Unreachable today and refused rather than assumed: a shift rule
        # added for a department on the WEEKLY overtime rule would otherwise
        # take the daily split silently. The paired test pins the two sets.
        return None, (f"department {dept} has a shift end but is not on the "
                      f"daily overtime rule, so the expected split is not "
                      f"this module's to state")

    shift_end = datetime.combine(day.on_date, rule.end)
    gap = shift_end - gap_from.punch_at
    if gap.total_seconds() <= 0:
        return None, (f"the punch at {gap_from.punch_at.strftime('%H:%M')} is "
                      f"not before the {rule.end.strftime('%H:%M')} shift end, "
                      f"so there is nothing to pay to")

    worked = _hours(day.worked)
    gap_hours = _hours(gap)
    target = worked + gap_hours
    expected_reg, expected_ot = expected_split(target, dept)

    adds = kind in _ADDS_A_PUNCH
    when = day.on_date.strftime("%a %d %b")
    instruction = (
        f"{day.name}: add a {rule.end.strftime('%H:%M')} clock-out on {when} "
        f"(the {gap_from.punch_at.strftime('%H:%M')} punch was never closed)"
        if adds else
        f"{day.name}: change {when} clock-out "
        f"{gap_from.punch_at.strftime('%H:%M')} → {rule.end.strftime('%H:%M')}"
    )

    arithmetic = (
        (f"{day.name} clocked in at {gap_from.punch_at.strftime('%H:%M')} on "
         f"{when} and never clocked out."
         if adds else
         f"{day.name} clocked out at {gap_from.punch_at.strftime('%H:%M')} on "
         f"{when}."),
        f"The {rule.end.strftime('%H:%M')} shift end is {gap_hours} h "
        f"({_minutes(gap)} min) later. That shift time is "
        f"{rule.status.replace('_', ' ')}.",
        f"{worked} h in completed pairs + {gap_hours} h to the shift end "
        f"= {target} h for the day.",
        # ⚠️ The word "expect" is in the sentence, not only in the field name.
        f"Expect {expected_reg} REG + {expected_ot} OT that day — department "
        f"{dept} goes to overtime after {DAILY_OT_THRESHOLD} hours in a day. "
        f"Payentry works the split out; this is what to check it against.",
    )

    return PersonPunchChange(
        emp_id=emp_id, person_name=day.name, work_date=day.on_date,
        from_punch_at=gap_from.punch_at, to_punch_at=shift_end,
        is_new_punch=adds, expected_reg=expected_reg, expected_ot=expected_ot,
        ot_rule=OT_RULE_DAILY, ot_rule_status=OT_RULE_STATUS, dept_code=dept,
        instruction=instruction, arithmetic=arithmetic,
        shift_status=rule.status,
    ), None


def propose(db: Session, week: PayrollWeek, question: dict,
            context: WeekContext | None = None) -> Proposal:
    """What Susan's one press would put on the Payentry list.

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
            "that answer does not imply any arithmetic, so there is nothing to "
            "compute"))
    if code not in _GAP_FROM:
        return Proposal(why_not=(
            f"nothing here knows which punch to measure a {code} finding from, "
            f"so no change is proposed"))

    kind, _key_emp_id, on_date = week_focus.parse_finding_key(
        question.get("finding_key") or "")
    if on_date is None:
        return Proposal(why_not=(
            "that finding names no day, and a punch change is about one"))

    ctx = context if context is not None else week_context(db, week)
    if not ctx.days:
        return Proposal(why_not=(
            "there are no attached punches for this week, so there is nothing "
            "to compute the shift end from"))

    # ⚠️ **THE PEOPLE COME FROM THE DETECTOR, NOT FROM THE QUESTION.** A
    # clustered departure is about several people and the question carries one
    # sentence about all of them; `all_findings` is how "who was in that
    # cluster" gets one answer rather than a second implementation here.
    live = [f for f in ctx.findings if f.kind == kind and f.on_date == on_date]
    if not live:
        return Proposal(why_not=(
            "that finding no longer fires on this week's punches, so the "
            "clock-out it pointed at may already have been changed"))

    named: list[str] = []
    for f in live:
        for person in f.people:
            if person not in named:
                named.append(person)

    by_name = {d.name: d for d in ctx.days if d.on_date == on_date}
    answer_label = question.get("answer_label") or "they were let go early"
    answered_by = question.get("answered_by") or "the answerer"

    out: list[PersonPunchChange] = []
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
        emp_id = next(iter(ids))
        already = ctx.live_changes.get((emp_id, on_date))
        if already is not None:
            # ⚠️ What makes one press safe to offer twice. The partial unique
            # index would refuse the second row anyway; this refuses it with a
            # sentence instead of an IntegrityError.
            skipped.append((person, (
                f"that clock-out is already on the Payentry list — "
                f"{already.from_punch_at.strftime('%H:%M')} → "
                f"{already.to_punch_at.strftime('%H:%M')}")))
            continue
        change, why = _for_person(
            day=day, kind=kind, emp_id=emp_id, answer_label=answer_label,
            answered_by=answered_by)
        if change is None:
            skipped.append((person, why or "no change could be computed"))
        else:
            out.append(change)

    if not out:
        joined = "; ".join(f"{who} — {why}" for who, why in skipped)
        return Proposal(
            why_not=(f"nothing to put on the list: {joined}" if joined
                     else "the finding named nobody"),
            skipped=tuple(skipped))
    return Proposal(changes=tuple(out), skipped=tuple(skipped))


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


def apply(db: Session, week: PayrollWeek, question: dict, *, user_id: str):
    """Put the punch changes on Susan's list AND decide the finding. No commit.

    ⚠️ **BOTH, IN ONE CALL, BECAUSE EITHER ALONE IS WRONG.** Changes with no
    decision leave the finding reading unanswered on a week Susan has already
    been given instructions for; a `corrected` decision with no changes is the
    exact lie `AnswerOption.settles` was kept false to avoid. They land together
    or the transaction carries neither.

    ⚠️ **RE-COMPUTED HERE RATHER THAN TAKEN FROM THE REQUEST.** The press sends
    a question id, never the times. A client that posted them would be trusted
    to have computed them, and the one thing an instruction must be is
    re-derivable from the punches and the rule that produced it.

    ⚠️ **AND THE WEEK'S APPROVAL IS CHECKED HERE**, because this path no longer
    goes through `record_correction` and that is where the check used to come
    from. An approved week's checks are already dated; a punch change against it
    would be an instruction to alter a week nobody can alter.
    """
    if week.status == "approved":
        raise week_focus.FocusWriteError(
            f"week ending {week.week_end_date} is approved; changing a punch "
            f"now would change a week whose checks are already dated. Enter "
            f"the adjustment on the next week, as the dues catch-up was.")

    proposal = propose(db, week, question)
    if not proposal.changes:
        raise week_focus.FocusWriteError(
            proposal.why_not or "there is nothing to put on the list")

    import_id = _current_hours_import_id(
        db, tenant_id=week.tenant_id, week_end_date=week.week_end_date)

    rows = []
    for change in proposal.changes:
        row = PayrollPunchChange(
            tenant_id=week.tenant_id, week_end_date=week.week_end_date,
            emp_id=change.emp_id, work_date=change.work_date,
            from_punch_at=change.from_punch_at,
            to_punch_at=change.to_punch_at,
            expected_reg=change.expected_reg, expected_ot=change.expected_ot,
            ot_rule=change.ot_rule, ot_rule_status=change.ot_rule_status,
            shift_status=change.shift_status, dept_code=change.dept_code,
            question_id=question.get("id"),
            finding_key=question.get("finding_key") or "",
            derived_from_import_id=import_id, entered_by=user_id,
        )
        db.add(row)
        rows.append(row)
    db.flush()

    who = "; ".join(c.instruction for c in proposal.changes)
    note = (f"{question.get('answered_by') or 'The answerer'}: "
            f"{(question.get('answer_label') or '').lower()} — on the Payentry "
            f"list: {who}.")
    decision = week_focus.record_decision(
        db, week, key=question.get("finding_key") or "", outcome="corrected",
        note=note[:500], user_id=user_id)
    return rows, decision


# ─────────────────────────────── the Payentry list, and the later check


#: Where in Payentry each kind of change is made. ⚠️ Read off the prototype's
#: own `payentryList` (`s:` on each row), because it is the thing a person
#: navigating Payentry actually needs and nobody would re-derive it correctly
#: from the data. A clock-out change is a timecard edit.
PAYENTRY_LOCATION = "Time Management → Timecard"

#: Small counts are spelled out, matching the prototype's "Six clock-outs".
_WORDS = {2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven",
          8: "Eight", 9: "Nine", 10: "Ten"}


def _count_word(n: int) -> str:
    return _WORDS.get(n, str(n))


def _clock(when: datetime) -> str:
    """`15:30` -> `3:30`, matching the prototype's times.

    ⚠️ **TWELVE-HOUR AND NO MERIDIEM, WHICH IS THE PROTOTYPE'S CHOICE AND NOT
    AN OVERSIGHT TO FIX.** Its own lines read "Tue Oct 27 → 3:30" and "clock-ins
    Mon, Wed, Thu → 6:30". The plant shift is 6:30 to 3:30, so a bare time is
    unambiguous to the person reading it, and "15:30" is not how anybody there
    says it. A punch that fell outside the shift would be ambiguous — worth
    knowing if one ever does, which is why this is written down rather than
    assumed harmless.
    """
    hour = when.hour % 12 or 12
    return f"{hour}:{when.minute:02d}"


def _day(on: date) -> str:
    """`Tue Oct 27`, matching the prototype. No leading zero on the day."""
    return f"{on.strftime('%a %b')} {on.day}"


#: The four states a punch change can be in. ⚠️ `cannot_tell` is a state rather
#: than a flavour of `outstanding`: "no newer import has arrived" and "there is
#: no way to tell" are different facts, and only the first is waiting on Susan.
CHANGE_STATES = ("outstanding", "matches", "differs", "cannot_tell")

#: The finding raised when Payentry's actual split disagrees with what the
#: department's rule said to expect. ⚠️ Raised ONLY on a difference — James,
#: 2026-12-14: *"check Payentry's actual split against the expectation and
#: raise a finding only if they differ."*
SPLIT_DIFFERS = "payentry_split_differs"

#: Pay types the expectation is stated in. `overtime_rules.WORKED_PAY_TYPES`
#: names the same two; PTO and Sick are paid but not worked and are no part of
#: a punch change.
_REG, _OT = "REG", "OT1"


def _actual_split(db: Session, *, tenant_id: str, import_id: str, emp_id: str,
                  work_date: date) -> tuple[Decimal, Decimal]:
    """What ONE import printed for that person and day, as (REG, OT1).

    ⚠️ **SCOPED TO ONE IMPORT, AND THAT IS LOAD-BEARING.** `hours_import` ADDS
    rows for a re-imported week rather than replacing them — measured
    2026-12-14, there is no delete on the `payroll_hours_lines` path — so a sum
    over the week's lines double-counts every day after a second import of the
    same week. The check would then read a doubled actual against a single
    expectation and report a difference that is an artefact of the query.
    """
    from app.models.payroll_report import PayrollHoursLine

    rows = db.execute(
        select(PayrollHoursLine.pay_type, PayrollHoursLine.hours)
        .where(PayrollHoursLine.tenant_id == tenant_id)
        .where(PayrollHoursLine.import_id == import_id)
        .where(PayrollHoursLine.emp_id == emp_id)
        .where(PayrollHoursLine.work_date == work_date)
    ).all()
    totals: dict[str, Decimal] = {}
    for pay_type, hours in rows:
        totals[pay_type] = totals.get(pay_type, ZERO) + hours
    return (totals.get(_REG, ZERO).quantize(_HUNDREDTH),
            totals.get(_OT, ZERO).quantize(_HUNDREDTH))


def _person_names(db: Session, *, tenant_id: str,
                  emp_ids: set[str]) -> dict[str, str]:
    """File number -> roster name, falling back to the number.

    The number rather than a blank when the roster has not been told about
    somebody: a blank reads as a bug, the number reads as a person nobody has
    entered yet. Same convention as `hours_questions._person_name`.
    """
    from app.models.payroll_report import PayrollReportEmployee

    if not emp_ids:
        return {}
    rows = db.execute(
        select(PayrollReportEmployee.payentry_file_number,
               PayrollReportEmployee.display_name)
        .where(PayrollReportEmployee.tenant_id == tenant_id)
        .where(PayrollReportEmployee.payentry_file_number.in_(emp_ids))
    ).all()
    found = {fn: (name or fn) for fn, name in rows}
    return {e: found.get(e, e) for e in emp_ids}


#: Worst-first, so a group of several takes the state worth acting on. A
#: difference is the only one anybody has to do something about today.
_STATE_RANK = {"differs": 0, "cannot_tell": 1, "outstanding": 2, "matches": 3}


def checklist(db: Session, week: PayrollWeek) -> list[dict]:
    """Susan's "Enter in Payentry" list: which clock-outs to change.

    James, 2026-12-14: *"Susan's Payentry list was always meant to say 'change
    these clock-outs', because that's what she does by hand today."* The shape
    is the prototype's `payentryList` — one tickable line per change, each
    naming where in Payentry it is made.

    ⚠️ **ONE LINE PER CHANGE, NOT PER PERSON — THE PROTOTYPE GROUPS A CLUSTER.**
    Its own example is *"Six clock-outs Tue Oct 27 → 3:30 (Ames, Price, Ruiz,
    Webb, Grant, Hale)"*: one tick for one visit to one timecard screen, because
    that is one piece of work. The ROWS stay per person — each carries its own
    expectation and gets its own check against what Payentry printed — but the
    LIST groups them by day and target time.

    ⚠️ **THE EXPECTATION IS NOT ON THIS CARD, AND THAT IS THE PROTOTYPE'S
    CHOICE.** Its closing line promises the check instead: *"after payroll runs
    Thursday, it pulls the payroll register and checks every line… You'll only
    hear about it if something doesn't match."* So an `outstanding` or `matches`
    line says nothing about figures; a `differs` line does, because that is the
    one somebody has to look at. The per-person expectation is on the finding
    card, where Susan reads it before she presses.

    ⚠️ **THE EXPECTATION IS CHECKED AGAINST THE NEWEST IMPORT, NOT AGAINST THE
    WEEK.** A change is `outstanding` until an Employee Hours import arrives
    that is newer than the one it was derived from — before Susan has made the
    change the week necessarily still holds the pre-change hours, and comparing
    against those would report a difference on every row the moment it was
    created.
    """
    from app.models.payroll_report import PayrollHoursImport

    rows = live_changes(db, tenant_id=week.tenant_id,
                        week_end_date=week.week_end_date)
    if not rows:
        return []

    imports = {
        i.id: i for i in db.execute(
            select(PayrollHoursImport)
            .where(PayrollHoursImport.tenant_id == week.tenant_id)
            .where(PayrollHoursImport.week_end_date == week.week_end_date)
            .where(PayrollHoursImport.source_kind == "employee_hours")
        ).scalars().all()
    }
    # ⚠️ **CURRENT, NOT NEWEST.** Until 2026-12-14 "which import counts" had to
    # be inferred from `created_at` because nothing recorded it; `r247` makes it
    # a stored fact, and a superseded file is no longer a candidate however
    # recently it arrived. The two agree today and the stored one is the answer.
    newest = next((i for i in imports.values() if i.superseded_at is None), None)
    names = _person_names(db, tenant_id=week.tenant_id,
                          emp_ids={r.emp_id for r in rows})

    # ── per person first: state, figures, sentence ────────────────────────
    per_row: dict[str, dict] = {}
    for row in rows:
        detail = {
            "id": row.id,
            "emp_id": row.emp_id,
            "person": names.get(row.emp_id, row.emp_id),
            "work_date": row.work_date.isoformat(),
            "from_punch_at": row.from_punch_at.isoformat(),
            "to_punch_at": row.to_punch_at.isoformat(),
            "expected_reg": str(row.expected_reg),
            "expected_ot": str(row.expected_ot),
            "actual_reg": None,
            "actual_ot": None,
            "shift_status": row.shift_status,
            "ot_rule_status": row.ot_rule_status,
            "finding_key": row.finding_key,
        }
        derived = imports.get(row.derived_from_import_id or "")
        if row.derived_from_import_id is None or derived is None:
            # ⚠️ NULL means CANNOT TELL, never "a newer import arrived". An
            # import deleted out from under a change leaves no baseline, and
            # treating its absence as "newer" would fire the split finding on
            # every orphaned row.
            detail["state"] = "cannot_tell"
            detail["sentence"] = (
                "The Employee Hours import this was derived from is no longer "
                "here, so there is no way to tell whether a newer one has "
                "arrived. Check the split by hand.")
        elif newest is None or newest.created_at <= derived.created_at:
            detail["state"] = "outstanding"
            detail["sentence"] = ""
        else:
            actual_reg, actual_ot = _actual_split(
                db, tenant_id=week.tenant_id, import_id=newest.id,
                emp_id=row.emp_id, work_date=row.work_date)
            detail["actual_reg"] = str(actual_reg)
            detail["actual_ot"] = str(actual_ot)
            if (actual_reg, actual_ot) == (row.expected_reg.quantize(_HUNDREDTH),
                                           row.expected_ot.quantize(_HUNDREDTH)):
                detail["state"] = "matches"
                detail["sentence"] = ""
            else:
                detail["state"] = "differs"
                detail["sentence"] = (
                    f"{detail['person']}: Payentry printed {actual_reg} REG + "
                    f"{actual_ot} OT; the rule expected {row.expected_reg} REG "
                    f"+ {row.expected_ot} OT.")
        per_row[row.id] = detail

    # ── then one line per (day, target time) ──────────────────────────────
    groups: dict[tuple, list] = {}
    for row in rows:
        groups.setdefault((row.work_date, row.to_punch_at), []).append(row)

    out: list[dict] = []
    for (work_date, to_punch_at), members in sorted(
            groups.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        members.sort(key=lambda r: per_row[r.id]["person"])
        people = [per_row[r.id] for r in members]
        target = _clock(to_punch_at)

        if len(members) == 1:
            row = members[0]
            # ⚠️ The prototype's single form names the TARGET only — "Leach ·
            # Wed Oct 28 clock-out 3:30" — and leaves the punch it replaces to
            # the detail. An added clock-out says so, because entering one and
            # changing one are different work.
            title = (f"{people[0]['person']} · {_day(work_date)} clock-out "
                     f"{target}")
            if row.to_punch_at and row.from_punch_at and _is_new(row):
                title += " (none recorded)"
            # ⚠️ **THE "WAS" TIME IS AN ADDITION TO THE PROTOTYPE, DELIBERATELY.**
            # Its examples each involve one clock-out on the day, so the person
            # and the date identify the punch. Somebody with two clock-outs that
            # day would have an ambiguous instruction, so the punch being
            # replaced is named in the subtitle — where it does not disturb the
            # line's wording.
            where = (PAYENTRY_LOCATION if _is_new(row)
                     else f"{PAYENTRY_LOCATION} · was {_clock(row.from_punch_at)}")
        else:
            named = ", ".join(p["person"] for p in people)
            title = (f"{_count_word(len(members))} clock-outs "
                     f"{_day(work_date)} → {target} ({named})")
            where = PAYENTRY_LOCATION

        ticked = [r for r in members if r.ticked_at is not None]
        state = min((p["state"] for p in people),
                    key=lambda s: _STATE_RANK.get(s, 9))
        out.append({
            "ids": [r.id for r in members],
            "title": title,
            "where": where,
            # ⚠️ A group is ticked only when EVERY change in it is. A partly
            # ticked line rendering as done would say a timecard screen had been
            # visited when one person on it was missed.
            "ticked": len(ticked) == len(members),
            "ticked_at": (max(r.ticked_at for r in ticked).isoformat()
                          if len(ticked) == len(members) else None),
            "work_date": work_date.isoformat(),
            "state": state,
            # Said only where something has to be looked at — see the docstring
            # on why `outstanding` and `matches` carry no figures here.
            "sentence": " ".join(p["sentence"] for p in people
                                 if p["sentence"]).strip(),
            "people": people,
        })
    return out


def _is_new(row) -> bool:
    """Whether this change ADDS a clock-out rather than moving one.

    ⚠️ **DERIVED, NOT STORED, AND THE DERIVATION IS THE FINDING KIND.** An
    `unpaired_punch` finding is the one with no clock-out to move. Storing a
    second copy of that on the row would be two answers to the same question;
    reading it back off `finding_key` keeps one.
    """
    kind, _emp, _on = week_focus.parse_finding_key(row.finding_key or "")
    return kind in _ADDS_A_PUNCH


def tick(db: Session, *, tenant_id: str, week_end_date: date,
         change_ids: list[str], ticked: bool, user_id: str) -> int:
    """Tick or untick changes. Returns how many rows moved. Does not commit.

    A COUNT rather than a boolean, because "ticked 0" and "ticked 3" are the
    difference between an id that matched nothing and a line that was entered,
    and a status cannot say which (CLAUDE.md §11).

    ⚠️ Scoped to the tenant AND the week in the query, not checked afterwards.
    """
    if not change_ids:
        return 0
    rows = db.execute(
        select(PayrollPunchChange)
        .where(PayrollPunchChange.tenant_id == tenant_id)
        .where(PayrollPunchChange.week_end_date == week_end_date)
        .where(PayrollPunchChange.id.in_(change_ids))
        .where(PayrollPunchChange.superseded_at.is_(None))
    ).scalars().all()
    now = datetime.now(timezone.utc)
    moved = 0
    for row in rows:
        was = row.ticked_at is not None
        if was == ticked:
            continue
        row.ticked_at = now if ticked else None
        row.ticked_by_user_id = user_id if ticked else None
        moved += 1
    return moved


def split_findings(db: Session, week: PayrollWeek) -> list[dict]:
    """A finding per punch change whose actual split differs. ONLY on differs.

    ⚠️ **NOT ON `outstanding`, AND THAT IS THE WHOLE DESIGN.** A finding for
    every change Susan has not made yet would put the Focus's own instruction
    back on the Focus as a problem, every week, for every row — a detector that
    cries wolf stops being read within a month (`punch_findings`' Saturday
    note, for the same reason).

    ⚠️ **NOR ON `cannot_tell`.** That one is said on the checklist, where it
    reads as "check this by hand"; as a finding it would be indistinguishable
    from a real disagreement.
    """
    out: list[dict] = []
    # ⚠️ **PER PERSON, NOT PER LINE.** The list groups a cluster into one tick,
    # but a disagreement is about one man's day — six people on one timecard
    # screen can come back with five right and one wrong, and a finding keyed
    # on the line could not say which.
    for item in checklist(db, week):
        for person in item["people"]:
            if person["state"] != "differs":
                continue
            out.append({
                "key": week_focus.finding_key(
                    SPLIT_DIFFERS, emp_id=person["emp_id"],
                    on_date=date.fromisoformat(person["work_date"])),
                "code": SPLIT_DIFFERS,
                "severity": "warning",
                "message": (
                    f"{person['person']} on {person['work_date']}: Payentry "
                    f"printed {person['actual_reg']} REG + "
                    f"{person['actual_ot']} OT after the clock-out change; the "
                    f"department's rule expected {person['expected_reg']} REG "
                    f"+ {person['expected_ot']} OT."),
                "file_number": person["emp_id"],
                "employee_id": None,
                "detail": {
                    "on_date": person["work_date"],
                    "expected_reg": person["expected_reg"],
                    "expected_ot": person["expected_ot"],
                    "actual_reg": person["actual_reg"],
                    "actual_ot": person["actual_ot"],
                    # ⚠️ Both provenances travel with it, so a reader can tell
                    # which half of the comparison is a guess: the shift end is
                    # unconfirmed, the overtime rule is read off the registers.
                    "shift_status": person["shift_status"],
                    "ot_rule_status": person["ot_rule_status"],
                },
            })
    return out


def _current_hours_import_id(db: Session, *, tenant_id: str,
                             week_end_date: date) -> str | None:
    """The newest Employee Hours import for this week, or None.

    ⚠️ **THE ONE FACT A PUNCH CHANGE CANNOT RE-DERIVE** — see the model's
    docstring. None when the week has no Employee Hours import at all, which is
    honest: there is then nothing for a later import to be newer than, and the
    split check says so rather than firing.
    """
    from app.models.payroll_report import PayrollHoursImport

    return db.execute(
        select(PayrollHoursImport.id)
        .where(PayrollHoursImport.tenant_id == tenant_id)
        .where(PayrollHoursImport.week_end_date == week_end_date)
        .where(PayrollHoursImport.source_kind == "employee_hours")
        .order_by(PayrollHoursImport.created_at.desc())
        .limit(1)
    ).scalar()


__all__ = [
    "CHANGE_STATES",
    "PAY_TO_SHIFT_END_EFFECT",
    "SPLIT_DIFFERS",
    "PersonPunchChange",
    "Proposal",
    "WeekContext",
    "apply",
    "attach_proposals",
    "PAYENTRY_LOCATION",
    "checklist",
    "expected_split",
    "live_changes",
    "pay_to_shift_end_options",
    "propose",
    "split_findings",
    "tick",
    "week_context",
]
