"""The Thursday register check: our dues against what Payentry deducted.

James, 2026-12-15, after the first run against the real register:

    *"We already know why they differ. Payentry deducted the figures Sue typed
    from her workbook, not Bridgeable's. That's true for every week until Susan
    starts entering Bridgeable's deduction list. After that, the register
    should match to the cent, and any difference is real."*

### The two shapes, and what decides which

`payroll_weeks.dues_source` (r248), answered once when Susan approves:

    workbook         Payentry deducted figures typed from Sue's workbook. A
                     difference against ours is EXPECTED, carries a DECLARED
                     cause, and is information. No decisions.
    bridgeable_list  Payentry deducted what Susan approved here. The register
                     should match to the cent, so every difference is REAL and
                     becomes ONE decision for the week, with a per-member
                     override.

⚠️ **NULL READS AS `workbook` AND IS NOT THE SAME FACT.** NULL means nobody was
asked — true of every week approved before the question existed. The reading
happens here, where it is visible, rather than being written into the rows by
r248. `dues_source_answered` says which it was, so the screen can tell an
answer from a default.

⚠️ **THE SWITCH-OVER IS THE POINT.** The first week Susan enters Bridgeable's
list, a register that matches to the cent is the proof that Bridgeable is
right. That is why the mode is recorded per week rather than configured per
tenant: the evidence is the pair of weeks either side of the change.

### What was removed, and why that is not a retraction

⚠️ **THE STALE-OT ATTRIBUTION IS GONE** — `explain_dues_difference`,
`DuesCause`, `TYPED_FROM_WORKBOOK` and `dues_cause_findings` with it. The
mechanism was true: the workbook pays overtime at a rate that was not updated
when twelve people were raised, and that accounts for all eight of week 44's
differences. The INPUT does not exist in Bridgeable. Measured over the real
year register, 2026-12-15:

    checks in the register                              1274
    checks printing both a Reg and an OT rate            773
    of those, OT rate != exactly 1.5 x the Reg rate        0

The register always prints 1.5x, which is what we already derive. So the
attribution declined on every call and always would have. The cause survives
as a DECLARED fact about the week — `FROM_THE_WORKBOOK` below — produced by
Susan's own answer rather than inferred from a rate the system cannot see.

### Where each figure comes from

    ours        the APPROVED figure, read from `payroll_week_results` through
                `build_report`, which reads stored results and never
                recomputes. A comparison that recalculated our side would be
                comparing Payentry against a number Susan never approved.
    payentry    the `deduction`/`Union` line on that member's check for the
                week's check date, SUMMED — a correcting run can put two Union
                lines on one check, and reading the first would halve it.

### What it will not do

⚠️ **MATCHING MEMBERS ARE COUNTED, NOT LISTED** (James's wording). A screen
listing eleven agreeing rows above two disagreeing ones buries the two.

⚠️ **A MEMBER WHO CANNOT BE COMPARED IS SAID, WITH WHY.** Three reasons, and
they are different facts — see `GAP_REASONS`. On week 44's real data six of
the seven were not union members at all, which the first version of this
module reported as "we calculate dues and the register shows no deduction": a
true sentence that hid the finding underneath it.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import (
    PayrollCheck,
    PayrollCheckLine,
    PayrollReportEmployee,
    PayrollWeek,
)
from app.services.payroll import service as payroll_service
from app.services.payroll.week_findings import WeekFinding
from app.services.payroll.week_focus import finding_key

ZERO = Decimal("0.00")

#: The register's deduction code for union dues.
UNION_CODE = "Union"

#: ⚠️ **A DECLARED CAUSE, NOT AN INFERRED ONE.** Produced by the week's own
#: `dues_source`, which Susan answered. This is what "keep the cause text only
#: if something real can produce it" leaves standing.
FROM_THE_WORKBOOK = "Payentry deducted the figures typed from the workbook"

#: One member's difference — the override key on a Bridgeable week.
FINDING_KIND = "dues_difference"
#: The week's differences taken together — the ONE decision James asked for.
#: ⚠️ A separate kind, not a reused one: a decision recorded against the group
#: and a decision recorded against a member are different answers, and keying
#: them alike would let one silently supersede the other.
GROUP_FINDING_KIND = "dues_differences"

#: Why a member could not be compared. ⚠️ **CODES, BECAUSE THE SCREEN GROUPS ON
#: THEM AND A READER SORTS BY THEM.** The text is here so one place words it.
#:
#: ⚠️ **WORDED TO READ AFTER ONE NAME OR AFTER SIX.** The screen groups by
#: reason and prints the text once, so a singular clause follows a list: read
#: on the walk's screenshot, six names came back followed by "not a union
#: member". Number-neutral phrasing fixes that without a second plural field
#: and without the screen doing any of the wording.
GAP_REASONS: dict[str, str] = {
    # ⚠️ **REACHABLE ONLY ON A WEEK CALCULATED BEFORE 2026-12-15.** Since the
    # dues-eligibility fix a non-member gets no dues row at all, so they
    # cannot enter this comparison's population — except on a week whose
    # stored results predate the fix, and an APPROVED week is locked against
    # recalculation, so those results stay as they are. The branch is kept for
    # exactly that, and says so, rather than being removed as dead.
    "not_a_union_member":
        "not on the roster as a union member, so Payentry correctly deducted "
        "nothing — this week's figures were calculated before dues were "
        "limited to members, and still include them",
    "member_without_deduction":
        "on the roster as a union member and charged dues by us, with no "
        "Union deduction on the register",
    "deducted_without_a_week_line":
        "charged union dues by the register, with no dues figure of ours this "
        "week",
}

#: ⚠️ **THE 5a BRIEF'S THREE ANSWERS, AND THEY APPEAR ONLY ON A BRIDGEABLE
#: WEEK.** On a workbook week the differences are expected and there is nothing
#: to decide; offering three buttons would be asking Susan to rule on arithmetic
#: nobody disputes. Each `id` is a declared outcome in
#: `week_focus.DECISION_OUTCOMES` — an id missing from there is a button that
#: 422s when pressed, which `test_payroll_register_match.py` holds.
ANSWERS: tuple[dict[str, str], ...] = (
    {"id": "catch_up", "label": "Catch up next week",
     "effect": "The difference is added to next week's deduction."},
    {"id": "payentry_is_right", "label": "Payentry is right",
     "effect": "Our figure is wrong; leave the deduction as it stands."},
    {"id": "ask_hr_one", "label": "Ask HR One",
     "effect": "Neither figure is trusted yet; ask before the month is filed."},
)


def _union_deductions(db: Session, *, tenant_id: str,
                      check_date: date) -> dict[str, Decimal]:
    """`emp_id` -> the Union dues deducted on that check date.

    ⚠️ **SUMMED, NOT FIRST.** A correcting run can put two Union lines on one
    check, and reading whichever row came back would quietly halve the
    comparison.
    """
    out: dict[str, Decimal] = {}
    for emp_id, amount in db.execute(
        select(PayrollCheck.emp_id, PayrollCheckLine.amount)
        .join(PayrollCheckLine, PayrollCheckLine.check_id == PayrollCheck.id)
        .where(PayrollCheck.tenant_id == tenant_id)
        .where(PayrollCheck.check_date == check_date)
        .where(PayrollCheckLine.kind == "deduction")
        .where(PayrollCheckLine.code == UNION_CODE)
    ).all():
        out[emp_id] = out.get(emp_id, ZERO) + (amount or ZERO)
    return out


def _union_members(db: Session, *, tenant_id: str) -> set[str]:
    """File numbers the roster marks as union members."""
    return {
        fn for (fn,) in db.execute(
            select(PayrollReportEmployee.payentry_file_number)
            .where(PayrollReportEmployee.tenant_id == tenant_id)
            .where(PayrollReportEmployee.is_union_member.is_(True))
        ).all() if fn
    }


def _sort_key(emp_id: str) -> tuple[int, str]:
    """File numbers are strings; sort them so 9 precedes 10."""
    return (len(emp_id), emp_id)


def resolved_dues_source(week: PayrollWeek) -> str:
    """`workbook` unless the week says otherwise. ⚠️ The ONE place NULL is read
    as the workbook, so the reading is visible rather than assumed."""
    return week.dues_source or "workbook"


def build(db: Session, week: PayrollWeek) -> dict:
    """Our approved dues against the register, for one week."""
    source = resolved_dues_source(week)
    answered = week.dues_source is not None
    # ⚠️ The mode is derived HERE and carried in the payload, so the screen
    # renders what the server decided rather than deciding again from the
    # source string. Two places branching on `dues_source` is two places to
    # disagree about what an unanswered week means.
    mode = "decisions" if source == "bridgeable_list" else "information"

    base = {
        "week_number": week.week_number,
        "week_end_date": week.week_end_date.isoformat(),
        "check_date": week.check_date.isoformat(),
        "dues_source": source,
        "dues_source_answered": answered,
        "mode": mode,
    }

    has_check = db.execute(
        select(PayrollCheck.id)
        .where(PayrollCheck.tenant_id == week.tenant_id)
        .where(PayrollCheck.check_date == week.check_date)
        .limit(1)
    ).first()
    if has_check is None:
        return {
            **base,
            "imported": False,
            "matched": 0, "compared": 0,
            "differing": [], "incomparable": [], "findings": [],
            "group": None, "answers": [],
            "sentence": (
                f"No register check dated {week.check_date.isoformat()} has "
                f"been imported, so there is nothing to check our figures "
                f"against yet."),
        }

    report = payroll_service.build_report(db, week, "weekly_dues_detail")
    ours_by_emp = {r["file_number"]: r for r in (report.rows or ())}
    deducted = _union_deductions(db, tenant_id=week.tenant_id,
                                 check_date=week.check_date)
    members = _union_members(db, tenant_id=week.tenant_id)

    matched = 0
    differing: list[dict] = []
    incomparable: list[dict] = []
    names: dict[str, str] = {}

    for emp_id in sorted(ours_by_emp, key=_sort_key):
        row = ours_by_emp[emp_id]
        name = row.get("display_name") or emp_id
        names[emp_id] = name
        ours = Decimal(row.get("dues") or "0.00")

        if emp_id not in deducted:
            if ours == ZERO:
                # ⚠️ **ABSENT AND ZERO AGREE WHEN NOTHING IS OWED.** Somebody
                # who did not work has no dues and no Union line, every week;
                # reporting that as "cannot be compared" would put a line on
                # Susan's screen for each of them and bury the real ones.
                # ⚠️ What it RELIES ON: dues of zero for somebody who should
                # have had hours is caught upstream, by `zero_hours_with_pay`
                # and `configured_member_missing_from_export`.
                matched += 1
                continue
            incomparable.append({
                "emp_id": emp_id, "person": name, "ours": str(ours),
                "payentry": None,
                # ⚠️ The distinction the first version of this module missed.
                # Six of week 44's seven gaps were non-members, reported as if
                # the register had failed to deduct from somebody who owed.
                "reason": ("not_a_union_member" if emp_id not in members
                           else "member_without_deduction"),
            })
            continue

        payentry = deducted[emp_id]
        if ours == payentry:
            matched += 1
            continue

        differing.append({
            "emp_id": emp_id,
            "person": name,
            "finding_key": finding_key(FINDING_KIND, emp_id=emp_id),
            "ours": str(ours),
            "payentry": str(payentry),
            "difference": str(ours - payentry),
            # ⚠️ DECLARED on a workbook week, absent on a Bridgeable one. Not
            # inferred either way: the week says where its deductions came
            # from, and that is the whole derivation.
            "cause": FROM_THE_WORKBOOK if mode == "information" else None,
        })

    for emp_id in sorted(deducted, key=_sort_key):
        if emp_id in ours_by_emp:
            continue
        incomparable.append({
            "emp_id": emp_id, "person": emp_id, "ours": None,
            "payentry": str(deducted[emp_id]),
            "reason": "deducted_without_a_week_line",
        })

    for gap in incomparable:
        gap["why"] = GAP_REASONS[gap["reason"]]

    compared = matched + len(differing)
    group = None
    answers: list[dict] = []
    if mode == "decisions" and differing:
        # ⚠️ **ONE DECISION FOR THE WEEK**, with per-member override. James:
        # eight decisions a week about pennies is the wrong shape.
        group = {
            "finding_key": finding_key(GROUP_FINDING_KIND),
            "label": (f"{len(differing)} "
                      f"{'deduction' if len(differing) == 1 else 'deductions'} "
                      f"don't match what you approved"),
        }
        answers = [dict(a) for a in ANSWERS]

    return {
        **base,
        "imported": True,
        "matched": matched,
        "compared": compared,
        "differing": differing,
        "incomparable": incomparable,
        "findings": [
            {"kind": f.kind, "line": f.line, "emp_ids": list(f.emp_ids),
             "cause": f.cause,
             "finding_key": finding_key(
                 f.kind, emp_id=f.emp_ids[0] if f.emp_ids else None)}
            for f in _findings(differing, names, mode)
        ],
        "group": group,
        "answers": answers,
        "sentence": _sentence(mode, matched, compared, differing, incomparable),
    }


def _findings(differing: list[dict], names: dict[str, str],
              mode: str) -> list[WeekFinding]:
    """The per-member lines, from the one function that words them.

    ⚠️ On a workbook week the cause is `FROM_THE_WORKBOOK`; on a Bridgeable
    week there is none and the line says the figures and stops.
    """
    from app.services.payroll.week_findings import dues_difference_findings

    rows = [(d["emp_id"], Decimal(d["ours"]), Decimal(d["payentry"]),
             FROM_THE_WORKBOOK if mode == "information" else None)
            for d in differing]
    return dues_difference_findings(
        rows, names=names,
        # ⚠️ On a Bridgeable week the absence of a cause IS the finding: the
        # deduction was supposed to be the figure Susan approved.
        no_cause_tail=("Payentry deducted what you approved, so this is a "
                       "real difference."))


def _spread(differing: list[dict]) -> str:
    """"1-16¢" or "2¢" or "$1.40-$3.02" — the SIZE of the differences.

    ⚠️ **CENTS WHEN THEY ARE CENTS.** "$0.01-$0.16" reads as money worth
    looking at; "1-16¢" reads as rounding, which is what it is. The unit flips
    at a dollar so a real difference is never dressed down.
    """
    sizes = sorted(abs(Decimal(d["difference"])) for d in differing)
    lo, hi = sizes[0], sizes[-1]
    if hi < Decimal("1.00"):
        lo_c, hi_c = int(lo * 100), int(hi * 100)
        return f"{lo_c}¢" if lo_c == hi_c else f"{lo_c}–{hi_c}¢"
    return f"${lo}" if lo == hi else f"${lo}–${hi}"


def _gap_clause(incomparable: list[dict]) -> str:
    """"6 are not union members, 1 paid dues and is not in the hours file".

    ⚠️ **THE SENTENCE SAYS WHICH.** "7 cannot be compared" is a count with no
    finding in it; the reasons are different facts and one of them — Bridgeable
    charging dues to people who are not members — is the largest thing the
    comparison has surfaced.
    """
    # (singular, plural) — ⚠️ both spelled out. "1 are not in the hours file"
    # is the kind of sentence that makes a reader doubt the number next to it.
    short = {
        "not_a_union_member":
            ("is not a union member", "are not union members"),
        "member_without_deduction":
            ("is a union member with no deduction taken",
             "are union members with no deduction taken"),
        "deducted_without_a_week_line":
            ("paid dues and is not in the hours file",
             "paid dues and are not in the hours file"),
    }
    counts: dict[str, int] = {}
    for g in incomparable:
        counts[g["reason"]] = counts.get(g["reason"], 0) + 1
    # ⚠️ **BIGGEST GROUP FIRST, THEN THE DECLARED ORDER — not alphabetical by
    # code.** With one of each, sorting on the key put
    # `deducted_without_a_week_line` first because "d" precedes "m" and "n",
    # which is a reading order chosen by the spelling of an identifier.
    order = list(GAP_REASONS)
    parts = [f"{n} {short[r][0 if n == 1 else 1]}" for r, n in
             sorted(counts.items(), key=lambda kv: (-kv[1], order.index(kv[0])))]
    return ", ".join(parts)


def _sentence(mode: str, matched: int, compared: int,
              differing: list[dict], incomparable: list[dict]) -> str:
    """What the card says in one line, in the voice its mode calls for."""
    if mode == "information":
        if not differing:
            head = (f"Payentry deducted the workbook's figures, and all "
                    f"{matched} of {compared} match.")
        else:
            n = len(differing)
            head = (f"Payentry deducted the workbook's figures. {n} "
                    f"{'member' if n == 1 else 'members'} differ by "
                    f"{_spread(differing)} (${_total(differing)} total).")
    else:
        if not differing:
            head = (f"Every deduction matches what you approved: {matched} of "
                    f"{compared}.")
        else:
            n = len(differing)
            head = (f"{n} {'deduction' if n == 1 else 'deductions'} "
                    f"don't match what you approved. {matched} of {compared} "
                    f"do.")
    if incomparable:
        head += (f" {len(incomparable)} cannot be compared: "
                 f"{_gap_clause(incomparable)}.")
    return head


def _total(differing: list[dict]) -> Decimal:
    return sum((abs(Decimal(d["difference"])) for d in differing), ZERO)


__all__ = ["ANSWERS", "FINDING_KIND", "FROM_THE_WORKBOOK", "GAP_REASONS",
           "GROUP_FINDING_KIND", "UNION_CODE", "build", "resolved_dues_source"]
