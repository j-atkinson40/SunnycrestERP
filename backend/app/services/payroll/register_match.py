"""The Thursday register check: our dues against what Payentry deducted.

James, 2026-12-15: *"Serve the register match in the weekly Focus… each union
member's approved dues vs the Union deduction on the register, the difference,
and `explain_dues_difference`'s cause when the recompute lands exactly,
otherwise 'doesn't match' with no guessed cause."*

### What this closes

⚠️ **`explain_dues_difference` HAS BEEN CORRECT, TESTED AND UNREACHABLE.**
Enumerated 2026-12-15: ten callers, **every one of them in
`test_payroll_hours_followup.py`**, and no endpoint served it. `FindingCard`
said so in terms — *"the line-by-line comparison is not shown on this screen
yet: no endpoint serves it"* — which is the complete-machinery-behind-an-
unprovisioned-entrance shape CLAUDE.md §11 names: every read site right, the
transformation right, and nothing producing the input. This module is the
caller it did not have.

### Where each figure comes from

    ours        the APPROVED figure, read from `payroll_week_results` through
                `build_report`, which reads stored results and never
                recomputes. A comparison that recalculated our side would be
                comparing Payentry against a number Susan never approved.
    payentry    the `deduction`/`Union` line on that member's check for the
                week's check date. 629 such lines in the year's register,
                measured on production 2026-12-14.
    stale_ot    the OT rate PRINTED ON THAT CHECK.
    current_ot  `ot_rate_used`, the rate the approved calculation actually
                used. Taken from the report row rather than re-resolved, for
                the same reason `ours` is: it is what the approval was made on.

⚠️ **`stale_ot` DOES NOT CARRY THE WORKBOOK'S RATE, AND THIS IS THE CORRECTION
OF THIS DOCSTRING'S OWN FIRST DRAFT.** It read: *"This is the whole mechanism:
Payentry pays what the workbook says, so the register's own OT rate IS the
workbook's typed one."* Measured against the real year register (2025-11-09 to
2026-11-09) while walking this module on 2026-12-15:

    checks in the register                              1274
    checks printing both a Reg and an OT rate            773
    of those, OT rate != exactly 1.5 x the Reg rate        0

**Not one.** The register always prints 1.5x. Bridgeable's own stored rates
carry `ot_rate` NULL, which also means 1.5x — so `stale_ot_rate ==
current_ot_rate` on every real check and `explain_dues_difference` returns no
cause by its own second branch. On week 44's real register it declined on all
eight differences, correctly.

⚠️ **SO THE CAUSE IS SERVED AND ITS INPUT IS STILL UNPROVISIONED — the same
shape, one level down, as the one this module was written to close.** The
workbook's typed OT rate (9 of 13 week-44 members carry one that is not 1.5x,
per `test_payroll_dues_golden`) lives in **Sue's workbook and nowhere in
Bridgeable**. The printed rate is the right SHAPE of input and is not that
number. Until some surface carries the workbook's own rate this attribution
fires on nothing, and the honest reading of a null cause is "this cannot say",
not "nothing is wrong".

⚠️ What DOES account for the eight differences has not been measured and is not
guessed here. `register_dues.dues_for_check` and `classify_difference` compute
dues from a check's own pay lines, which is a different and probably better
question: the week line comes from the Employee Hours export and cannot see the
`Sal`, `Sick`, `Comm` and `PTO` lines the register prints on the same date.
That is separate work, not a line to add to this docstring.

### What it will not do

⚠️ **NO CAUSE IS GUESSED.** `explain_dues_difference` claims the stale-OT-rate
cause only when recomputing with that rate lands on Payentry's figure
**exactly** — "close enough would let a wrong explanation stand and send Susan
to update a rate that was not the problem". Everything else is reported with
`cause: null`, and the card says "doesn't match".

⚠️ **MATCHING MEMBERS ARE COUNTED, NOT LISTED** (James's wording). A screen
listing eleven agreeing rows above two disagreeing ones buries the two. The
count is still served, because "11 of 13 match" is the sentence and one number
cannot say it.

⚠️ **A MEMBER WITH A FIGURE ON ONLY ONE SIDE IS SAID, NOT SKIPPED.** Dues
calculated with nothing deducted, or dues deducted for somebody we have no week
line for, are different facts from "matches" and from "differs" — and dropping
either silently would make the counts add up to a reassuring lie.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import (
    PayrollCheck,
    PayrollCheckLine,
    PayrollWeek,
    PayrollWeekLine,
)
from app.services.payroll import service as payroll_service
from app.services.payroll.engine import LineInputs, compute_dues
from app.services.payroll.week_focus import finding_key
from app.services.payroll.week_findings import (
    TYPED_FROM_WORKBOOK,
    dues_cause_findings,
    explain_dues_difference,
)

ZERO = Decimal("0.00")

#: The scale `payroll_rates.ot_rate` and `payroll_check_lines.rate` are stored
#: at. ⚠️ **BOTH RATES IN A SENTENCE ARE QUANTIZED TO IT.** `ot_rate_used` is
#: carried through a JSON result blob and comes back as `36.81000` while the
#: register's own column gives `35.8350` — so the finding read "their overtime
#: at $35.8350 … instead of $36.81000", two scales in one comparison. The
#: figures were right; the sentence invited a reader to wonder which.
RATE_SCALE = Decimal("0.0001")

#: The register's deduction code for union dues.
UNION_CODE = "Union"
#: The earning code whose printed rate is the workbook's typed OT rate.
OT_CODE = "OT"

#: The finding kind a dues difference is recorded against. ⚠️ Matches the kind
#: `week_findings.dues_cause_findings` emits, because a decision is keyed on the
#: finding and the two must name the same thing.
FINDING_KIND = "dues_difference"

#: ⚠️ **THE THREE ANSWERS ARE THE 5a BRIEF'S, UNCHANGED.** James restated them
#: on 2026-12-15. Served rather than written into the page so the wording
#: cannot drift between the screen and whatever records the decision.
#: ⚠️ **EACH `id` IS A DECLARED DECISION OUTCOME.** They are posted verbatim to
#: `POST /weeks/{id}/decisions`, which validates against
#: `week_focus.DECISION_OUTCOMES` — so an id added here without an outcome
#: there is an answer that 400s when pressed.
#: `test_register_match.py::test_every_answer_id_is_a_declared_outcome` holds
#: the two together.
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


def _printed_ot_rates(db: Session, *, tenant_id: str,
                      check_date: date) -> dict[str, Decimal]:
    """`emp_id` -> the OT rate printed on that check, where one is printed.

    Highest rather than first: a split check prints the same rate on each OT
    line, so a max is stable where "whichever row came back" is not.

    ⚠️ **MEASURED 2026-12-15: THIS IS ALWAYS 1.5x THE PRINTED REG RATE** — 0 of
    773 checks in the real year register print anything else. It therefore
    equals the rate our own calculation derives, and the explainer declines. See
    the module docstring; the wiring is kept because the shape is right and the
    cost is one query, not because it currently explains anything.
    """
    out: dict[str, Decimal] = {}
    for emp_id, rate in db.execute(
        select(PayrollCheck.emp_id, PayrollCheckLine.rate)
        .join(PayrollCheckLine, PayrollCheckLine.check_id == PayrollCheck.id)
        .where(PayrollCheck.tenant_id == tenant_id)
        .where(PayrollCheck.check_date == check_date)
        .where(PayrollCheckLine.kind == "earning")
        .where(PayrollCheckLine.code == OT_CODE)
        .where(PayrollCheckLine.rate.isnot(None))
    ).all():
        out[emp_id] = max(out.get(emp_id, rate), rate)
    return out


def _sort_key(emp_id: str) -> tuple[int, str]:
    """File numbers are strings; sort them so 9 precedes 10."""
    return (len(emp_id), emp_id)


def build(db: Session, week: PayrollWeek) -> dict:
    """Our approved dues against the register, for one week.

    `imported` is False when no check carries this week's check date — which is
    the state every week is in until the register arrives, and is reported as
    itself rather than as an empty comparison that would read as agreement.
    """
    has_check = db.execute(
        select(PayrollCheck.id)
        .where(PayrollCheck.tenant_id == week.tenant_id)
        .where(PayrollCheck.check_date == week.check_date)
        .limit(1)
    ).first()
    if has_check is None:
        return {
            "week_number": week.week_number,
            "week_end_date": week.week_end_date.isoformat(),
            "check_date": week.check_date.isoformat(),
            "imported": False,
            "matched": 0,
            "compared": 0,
            "explained": 0,
            "differing": [],
            "incomparable": [],
            "findings": [],
            "sentence": (
                f"No register check dated {week.check_date.isoformat()} has "
                f"been imported, so there is nothing to check our figures "
                f"against yet."),
            "answers": [dict(a) for a in ANSWERS],
        }

    report = payroll_service.build_report(db, week, "weekly_dues_detail")
    ours_by_emp = {r["file_number"]: r for r in (report.rows or ())}

    deducted = _union_deductions(db, tenant_id=week.tenant_id,
                                 check_date=week.check_date)
    printed_ot = _printed_ot_rates(db, tenant_id=week.tenant_id,
                                   check_date=week.check_date)

    lines = {
        line.employee_id: line
        for line in db.execute(
            select(PayrollWeekLine).where(PayrollWeekLine.week_id == week.id)
        ).scalars().all()
    }
    rules = payroll_service.rules_from_row(
        payroll_service.resolve_rule_set(db, week.tenant_id, week.check_date))

    matched = 0
    causes = []
    names: dict[str, str] = {}
    differing: list[dict] = []
    incomparable: list[dict] = []

    for emp_id in sorted(ours_by_emp, key=_sort_key):
        row = ours_by_emp[emp_id]
        name = row.get("display_name") or emp_id
        names[emp_id] = name
        ours = Decimal(row.get("dues") or "0.00")

        if emp_id not in deducted:
            if ours == ZERO:
                # ⚠️ **ABSENT AND ZERO AGREE WHEN NOTHING IS OWED**, and this
                # is a ruling rather than an obvious simplification. Somebody
                # who did not work has no dues and no Union line, every week;
                # reporting that as "cannot be compared" would put a line on
                # Susan's screen for each of them and bury the real ones.
                #
                # ⚠️ What it RELIES ON: that dues of zero for somebody who
                # should have had hours is caught upstream, by
                # `zero_hours_with_pay` and
                # `configured_member_missing_from_export`. Those findings are
                # what make this safe; without them a week whose hours never
                # landed would read here as agreement.
                matched += 1
                continue
            # ⚠️ Said, not skipped. Dues we calculated with nothing deducted is
            # a real disagreement, and a larger one than a few cents.
            incomparable.append({
                "emp_id": emp_id, "person": name, "ours": str(ours),
                "payentry": None,
                "why": ("we calculate dues for this week and the register "
                        "shows no Union deduction on their check"),
            })
            continue

        payentry = deducted[emp_id]
        if ours == payentry:
            matched += 1
            continue

        cause = _explain(db, week=week, rules=rules, row=row, line=lines.get(
            row.get("employee_id")), emp_id=emp_id, ours=ours,
            payentry=payentry, stale_ot_rate=printed_ot.get(emp_id))
        causes.append(cause)
        differing.append({
            "emp_id": emp_id,
            "person": name,
            # The identity an answer is recorded against. Built by
            # `finding_key`, never assembled here — see its docstring on why
            # the separator positions are fixed.
            "finding_key": finding_key(FINDING_KIND, emp_id=emp_id),
            "ours": str(ours),
            "payentry": str(payentry),
            "difference": str(ours - payentry),
            # ⚠️ NULL unless the recompute landed exactly. The card says
            # "doesn't match" on null and must not invent a reason.
            "cause": cause.cause,
            "workbook_ot_rate": (str(cause.workbook_ot_rate)
                                 if cause.workbook_ot_rate is not None else None),
            "current_ot_rate": (str(cause.current_ot_rate)
                                if cause.current_ot_rate is not None else None),
        })

    for emp_id in sorted(deducted, key=_sort_key):
        if emp_id in ours_by_emp:
            continue
        incomparable.append({
            "emp_id": emp_id, "person": emp_id, "ours": None,
            "payentry": str(deducted[emp_id]),
            "why": ("the register deducted union dues from this person and we "
                    "have no dues figure for them this week"),
        })

    compared = matched + len(differing)
    explained = sum(1 for c in causes if c.explained)
    return {
        "week_number": week.week_number,
        "week_end_date": week.week_end_date.isoformat(),
        "check_date": week.check_date.isoformat(),
        "imported": True,
        "matched": matched,
        "compared": compared,
        "explained": explained,
        "differing": differing,
        "incomparable": incomparable,
        # The established wording, from the one function that owns it, so the
        # screen and the week's findings cannot drift apart.
        "findings": [
            {"kind": f.kind, "line": f.line, "emp_ids": list(f.emp_ids),
             "cause": f.cause,
             "finding_key": finding_key(
                 f.kind, emp_id=f.emp_ids[0] if f.emp_ids else None)}
            for f in dues_cause_findings(causes, names=names)
        ],
        "sentence": _sentence(matched, compared, differing, explained,
                              incomparable),
        "answers": [dict(a) for a in ANSWERS],
    }


def _explain(db: Session, *, week: PayrollWeek, rules, row: dict,
             line: PayrollWeekLine | None, emp_id: str, ours: Decimal,
             payentry: Decimal, stale_ot_rate: Decimal | None):
    """One member's difference, run through `explain_dues_difference`.

    ⚠️ **WHEN THE RECOMPUTE CANNOT BE BUILT, THE CAUSE IS NULL — never a
    guess.** No week line or no stored rate means there is nothing to
    recompute with, which is a reason to say "doesn't match", not a reason to
    attribute the difference to the workbook.
    """
    current_ot = Decimal(row.get("ot_rate_used") or "0").quantize(RATE_SCALE)
    if stale_ot_rate is not None:
        stale_ot_rate = stale_ot_rate.quantize(RATE_SCALE)
    rate = payroll_service.resolve_rate(
        db, row.get("employee_id"), week.week_end_date)
    if line is None or rate is None:
        return explain_dues_difference(
            emp_id=emp_id, ours=ours, payentry=payentry,
            recompute=lambda _ot: None, current_ot_rate=current_ot,
            stale_ot_rate=None)

    inputs = LineInputs(**{
        f: getattr(line, f) for f in LineInputs.__dataclass_fields__
    })
    fee = Decimal(row.get("initiation_fee") or "0.00") > ZERO

    def recompute(ot_rate: Decimal) -> Decimal:
        return compute_dues(inputs, rate.reg_rate, ot_rate, rules,
                            apply_initiation_fee=fee).dues

    return explain_dues_difference(
        emp_id=emp_id, ours=ours, payentry=payentry, recompute=recompute,
        current_ot_rate=current_ot, stale_ot_rate=stale_ot_rate)


def _sentence(matched: int, compared: int, differing: list[dict],
              explained: int, incomparable: list[dict]) -> str:
    """What the card says in one line.

    ⚠️ The matched COUNT appears even when everything matches, because "13 of
    13" is the evidence the check ran — an empty card and a card over a week
    nobody compared read identically otherwise.
    """
    if not differing and not incomparable:
        return (f"Every line matches: {matched} of {compared} members' dues "
                f"agree with the register.")
    bits = [f"{matched} of {compared} match"]
    if differing:
        tail = (f", {explained} of them explained by the workbook's stale "
                f"overtime rate" if explained
                else ", none with a cause this can identify")
        bits.append(f"{len(differing)} differ{tail}")
    if incomparable:
        bits.append(f"{len(incomparable)} cannot be compared")
    return "; ".join(bits) + "."


__all__ = ["ANSWERS", "FINDING_KIND", "OT_CODE", "TYPED_FROM_WORKBOOK",
           "UNION_CODE", "build"]
