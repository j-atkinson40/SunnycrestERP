"""Payroll 5a — the weekly payroll Focus and its three panes.

What Susan opens on a Tuesday: the week's union dues, what Opas flagged, and
the detail behind any one member. Read-only except for two writes the Focus
owns — a hand correction to someone's hours, and a decision about a finding.

⚠️ **THE FIGURES ARE NOT RECOMPUTED HERE.** Dues come from
`payroll_week_results` through `service.build_report`, which is the same source
the deduction register and the monthly remittance read. A second computation in
a presentation layer is a second answer, free to disagree with the one that was
approved — and the one on screen is the one Susan would trust.

⚠️ **A DECISION IS KEYED ON THE FINDING, NOT ON A ROW.** Findings are recomputed
from the imports every time the week is opened, so anything derived from the run
would lose the decision the moment the week was recalculated. `finding_key`
builds the key from what the finding is ABOUT.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.payroll_report import (
    PayrollCheck,
    PayrollHourCorrection,
    PayrollHoursLine,
    PayrollPunch,
    PayrollReportEmployee,
    PayrollWeek,
    PayrollWeekDecision,
    PayrollWeekLine,
)
from app.services.payroll import service as payroll_service
from app.services.payroll import question_person
from app.services.payroll import week_files
from app.services.payroll.validation import quiet_long_unpaid, reconcile_roster

logger = logging.getLogger(__name__)

ZERO = Decimal("0.0000")

#: The payroll week runs Sunday to Saturday; `week_end_date` is the Saturday.
_WEEK_SPAN = timedelta(days=6)

#: One week. Mirrors `ck_payroll_hour_correction_plausible`; see the model.
_MAX_CORRECTION_HOURS = Decimal("168")


def _now() -> datetime:
    return datetime.now(timezone.utc)

#: ⚠️ A DECLARED SET, VALIDATED AT THE EDGE. An unrecognised outcome renders as
#: nothing at all, so it is refused rather than stored. Kept here next to the
#: words they mean so the two cannot drift.
DECISION_OUTCOMES: dict[str, str] = {
    "settled": "Looked at and correct as it stands.",
    "corrected": "Hours were corrected; see the correction.",
    "asked": "Asked someone and waiting on an answer.",
    "not_an_issue": "Looked at and not a problem.",
    # ⚠️ **THE 5a BRIEF'S THREE ANSWERS TO A DUES DIFFERENCE**, added
    # 2026-12-15 when `register_match` gave them something to attach to. They
    # are HERE, not in `register_match`, because this is the set the edge
    # validates against and an outcome that does not appear here is refused.
    # `register_match.ANSWERS` carries the labels and a test asserts its ids
    # are a subset of this map — two places know these names and neither may
    # drift from the other silently.
    #
    # ⚠️ They add no buttons to any other finding: the per-finding answers are
    # chosen by the frontend's own code-keyed map, and this set is read only to
    # validate a posted outcome and to label a recorded one.
    "catch_up": "The difference is added to next week's deduction.",
    "payentry_is_right": "Our figure is wrong; the deduction stands.",
    "ask_hr_one": "Asked HR One before the month is filed.",
}


def finding_key(kind: str, *, emp_id: str | None = None,
                on_date: date | None = None) -> str:
    """Stable identity for a finding: `kind:emp_id:date`, empty parts kept.

    ⚠️ The separator positions are FIXED even when a part is absent, so
    `("missed_punch", emp_id="12008")` can never collide with a different kind
    that happens to have a date where this one has none.
    """
    return ":".join((kind, emp_id or "", on_date.isoformat() if on_date else ""))


def parse_finding_key(key: str) -> tuple[str, str | None, date | None]:
    """`finding_key` read back: `(kind, emp_id, on_date)`, absent parts None.

    ⚠️ **HERE RATHER THAN IN THE CALLER, BESIDE THE FUNCTION THAT WRITES THE
    KEY.** The format is "the separator positions are FIXED even when a part is
    absent" — a reader of `finding_key` can see that, and a reader of a `split`
    somewhere else cannot. Two places that know the format would disagree the
    first time either changed, on a key that identifies which finding a decision
    and a correction are about.

    ⚠️ Anything that is not three colon-separated parts yields `(key, None,
    None)` rather than raising. A malformed key is a finding this cannot
    identify, which is a reason to propose nothing — not a 500 on a Focus read.
    """
    parts = key.split(":")
    if len(parts) != 3:
        return key, None, None
    kind, emp_id, iso = parts
    try:
        on_date = date.fromisoformat(iso) if iso else None
    except ValueError:
        on_date = None
    return kind, emp_id or None, on_date


# ───────────────────────────────────────────────────── corrections as overlay


def live_corrections(db: Session, *, tenant_id: str, week_end_date: date,
                     emp_id: str | None = None) -> list[PayrollHourCorrection]:
    """Corrections not superseded by a later one, oldest first."""
    q = (
        select(PayrollHourCorrection)
        .where(PayrollHourCorrection.tenant_id == tenant_id)
        .where(PayrollHourCorrection.week_end_date == week_end_date)
        .where(PayrollHourCorrection.superseded_at.is_(None))
        .order_by(PayrollHourCorrection.entered_at)
    )
    if emp_id is not None:
        q = q.where(PayrollHourCorrection.emp_id == emp_id)
    return list(db.execute(q).scalars().all())


@dataclass(frozen=True)
class DayHours:
    """One day of one person's hours, parsed and corrected shown separately.

    ⚠️ **BOTH, NOT A MERGED TOTAL.** "Payentry said 6.5 and Susan added 1.5" is
    the fact a reviewer needs; a single 8.0 hides who decided it. The template
    shows the total and the correction as a note, which it can only do if the
    two arrive apart.
    """

    work_date: date
    pay_type: str
    parsed: Decimal
    corrected: Decimal

    @property
    def total(self) -> Decimal:
        return self.parsed + self.corrected


def day_hours(db: Session, *, tenant_id: str, week_end_date: date,
              emp_id: str) -> list[DayHours]:
    """Per (day, pay type) hours for one person: parsed plus any correction.

    A correction may stand alone. A punch that never reached Payentry's export
    is the commonest real case, and there is then no parsed line for that day —
    so the keys are the UNION of both sides, not the parsed side's.

    ⚠️ **SCOPED TO THE WEEK'S CURRENT IMPORT, AND THAT IS THE FIX FOR A REAL
    BUG.** `import_hours` ADDS rows for a re-imported week and never removes the
    old ones, so this summed both files: measured 2026-12-14, a week emailed as
    8.00 and re-uploaded as 9.00 read back here as **17.00**. James, 2026-12-14:
    *"It would happen exactly when a week comes in twice: emailed Monday, then
    uploaded again after a correction."*

    ⚠️ **NO CURRENT IMPORT MEANS NO PARSED LINES, NOT ALL OF THEM.** A week with
    no Employee Hours file has no hours; dropping the filter in that case would
    select every file the week ever had, which is the same defect in the other
    direction. Live CORRECTIONS still stand alone — a correction is attached to
    the week, not to a file, which is why it survives a re-import.

    ⚠️ **THE `if current else []` IS DEFENSIVE, NOT LOAD-BEARING, AND THE
    DIFFERENCE IS MEASURED.** Break-tested 2026-12-14: removing it leaves the
    no-import test green, because SQLAlchemy compiles `import_id == None` to
    `import_id IS NULL` and no line has a null import. So the emptiness comes
    from the ORM's coercion rather than from this branch. It is kept — that is
    independence from a coercion this module did not choose, and it survives a
    rewrite into raw SQL where `= NULL` matches nothing silently — but a reader
    must not take it as the thing doing the work. Same shape as the
    `is_not_distinct_from` entry CLAUDE.md §11 records.
    """
    from app.services.payroll.hours_import import current_import_id

    current = current_import_id(db, tenant_id=tenant_id,
                                week_end_date=week_end_date)
    parsed: dict[tuple[date, str], Decimal] = {}
    rows = db.execute(
        select(PayrollHoursLine)
        .where(PayrollHoursLine.tenant_id == tenant_id)
        .where(PayrollHoursLine.week_end_date == week_end_date)
        .where(PayrollHoursLine.emp_id == emp_id)
        .where(PayrollHoursLine.import_id == current)
    ).scalars().all() if current else []
    for r in rows:
        k = (r.work_date, r.pay_type)
        parsed[k] = parsed.get(k, ZERO) + r.hours

    corrected: dict[tuple[date, str], Decimal] = {}
    for c in live_corrections(db, tenant_id=tenant_id,
                              week_end_date=week_end_date, emp_id=emp_id):
        k = (c.work_date, c.pay_type)
        corrected[k] = corrected.get(k, ZERO) + c.hours

    out = [
        DayHours(work_date=d, pay_type=p,
                 parsed=parsed.get((d, p), ZERO),
                 corrected=corrected.get((d, p), ZERO))
        for (d, p) in sorted(set(parsed) | set(corrected))
    ]
    return out


#: Raised when a week was re-imported and a day somebody had hand-corrected
#: changed in the new file. ⚠️ James, 2026-12-14: *"re-check they still make
#: sense against the new import and raise a finding if a corrected day changed
#: underneath."*
CORRECTION_DAY_CHANGED = "correction_day_changed_in_reimport"


def _import_hours_for(db: Session, *, tenant_id: str, import_id: str,
                      week_end_date: date) -> dict[tuple[str, date, str], Decimal]:
    """One import's hours, keyed by `(emp_id, work_date, pay_type)`."""
    out: dict[tuple[str, date, str], Decimal] = {}
    rows = db.execute(
        select(PayrollHoursLine)
        .where(PayrollHoursLine.tenant_id == tenant_id)
        .where(PayrollHoursLine.week_end_date == week_end_date)
        .where(PayrollHoursLine.import_id == import_id)
    ).scalars().all()
    for r in rows:
        k = (r.emp_id, r.work_date, r.pay_type)
        out[k] = out.get(k, ZERO) + r.hours
    return out


def correction_drift_findings(db: Session, week: PayrollWeek) -> list[dict]:
    """A finding per hand correction whose day changed in a re-import.

    A correction is attached to the WEEK, not to a file — `PayrollHourCorrection`
    carries no `import_id` — so it survives a re-import by construction, which is
    what the ruling asks for. But surviving is not the same as still being right:
    *"Payentry shows 6.5, it was 8"* entered as +1.5 says nothing useful once the
    new file shows 8.0 for that day.

    ⚠️ **AGAINST THE PREDECESSOR, NOT AGAINST THE CORRECTION'S OWN BASELINE.**
    The correction does not record which import was current when it was entered,
    and inventing that from `entered_at` would be a derivation nobody could
    check. What IS recorded is which import this one superseded, so the question
    becomes "did this day change between the file that was current and the file
    that is" — answerable exactly, and the one Susan needs.

    ⚠️ **NO PREDECESSOR MEANS NO FINDINGS, NOT ALL OF THEM.** A week imported
    once has nothing to have changed underneath it.
    """
    from app.models.payroll_report import PayrollHoursImport

    current = db.execute(
        select(PayrollHoursImport)
        .where(PayrollHoursImport.tenant_id == week.tenant_id)
        .where(PayrollHoursImport.week_end_date == week.week_end_date)
        .where(PayrollHoursImport.source_kind == "employee_hours")
        .where(PayrollHoursImport.superseded_at.is_(None))
        .limit(1)
    ).scalars().first()
    if current is None:
        return []

    previous = db.execute(
        select(PayrollHoursImport)
        .where(PayrollHoursImport.tenant_id == week.tenant_id)
        .where(PayrollHoursImport.superseded_by == current.id)
        .limit(1)
    ).scalars().first()
    if previous is None:
        return []

    now_hours = _import_hours_for(db, tenant_id=week.tenant_id,
                                 import_id=current.id,
                                 week_end_date=week.week_end_date)
    was_hours = _import_hours_for(db, tenant_id=week.tenant_id,
                                  import_id=previous.id,
                                  week_end_date=week.week_end_date)

    out: list[dict] = []
    for c in live_corrections(db, tenant_id=week.tenant_id,
                              week_end_date=week.week_end_date):
        key = (c.emp_id, c.work_date, c.pay_type)
        was, now = was_hours.get(key, ZERO), now_hours.get(key, ZERO)
        if was == now:
            continue
        out.append({
            "key": finding_key(CORRECTION_DAY_CHANGED, emp_id=c.emp_id,
                               on_date=c.work_date),
            "code": CORRECTION_DAY_CHANGED,
            "severity": "warning",
            "message": (
                f"{c.emp_id} on {c.work_date}: the new Employee Hours file "
                f"shows {now} {c.pay_type} for that day where the previous one "
                f"showed {was}, and a hand correction of {c.hours:+} is still "
                f"attached to it. Check the correction still says what you "
                f"meant — the reason given was: {c.reason}"),
            "file_number": c.emp_id,
            "employee_id": None,
            "detail": {
                "on_date": c.work_date.isoformat(),
                "pay_type": c.pay_type,
                "correction_hours": str(c.hours),
                "was": str(was),
                "now": str(now),
                "previous_import": previous.filename,
                "current_import": current.filename,
            },
        })
    return out


# ───────────────────────────────────────────────────────────────── the panes


def union_dues_pane(db: Session, week: PayrollWeek) -> dict:
    """Pane: every member's hours and dues for the week, and the total.

    Straight from the stored results. `members_paying` counts rows with dues
    above zero and is reported ALONGSIDE the row count rather than instead of
    it — "11 of 13" is the sentence Susan reads, and one number cannot say it.
    """
    report = payroll_service.build_report(db, week, "weekly_dues_detail")
    rows = list(report.rows or ())
    paying = sum(1 for r in rows if Decimal(r.get("dues") or "0.00") > 0)
    return {
        "week_number": week.week_number,
        "week_end_date": week.week_end_date.isoformat(),
        "check_date": week.check_date.isoformat(),
        "status": week.status,
        "members": rows,
        "members_total": len(rows),
        "members_paying": paying,
        "total_dues": report.totals.get("dues"),
        "total_dues_hours": report.totals.get("dues_hours"),
        # ⚠️ The formula in words, served with the numbers rather than written
        # into the template. The rule set is effective-dated, so a pane that
        # hard-coded "1.45%" would keep saying it after the rate changed.
        "basis": _dues_basis(db, week),
    }


def _dues_basis(db: Session, week: PayrollWeek) -> dict:
    """The rule set in force for this week's check date, in words."""
    rs = payroll_service.resolve_rule_set(db, week.tenant_id, week.check_date)
    rules = payroll_service.rules_from_row(rs)
    # ⚠️ DIRECT ATTRIBUTE ACCESS, NOT `getattr(..., default)`. A first draft
    # used `getattr(rules, "dues_percent", "")` and every one of those names
    # was wrong — the fields are `dues_pct` and `dues_cap_multiplier`. The
    # defaults turned three wrong names into three empty strings and the pane
    # would have rendered a blank formula with nothing failing anywhere.
    return {
        "percent": str(rules.dues_pct),
        "cap_multiplier": str(rules.dues_cap_multiplier),
        "per_hour": str(rules.dues_per_hour),
        "rule_set_effective": rs.effective_date.isoformat(),
        "sentence": (
            "Each member's dues: the lower of the percentage of dues wage and "
            "the cap, plus the per-hour amount."
        ),
    }


def member_pane(db: Session, week: PayrollWeek, emp_id: str) -> dict | None:
    """Pane: the working behind one member's dues for the week.

    Returns None when the member has no result on this week, which is a real
    answer rather than an error — somebody with no hours has no dues row.
    """
    report = payroll_service.build_report(db, week, "weekly_dues_detail")
    row = next((r for r in (report.rows or ())
                if r.get("employee_id") == emp_id), None)
    if row is None:
        return None

    line = db.execute(
        select(PayrollWeekLine)
        .where(PayrollWeekLine.week_id == week.id)
        .where(PayrollWeekLine.employee_id == emp_id)
    ).scalars().first()

    emp = db.get(PayrollReportEmployee, emp_id)
    return {
        "employee_id": emp_id,
        "display_name": row.get("display_name"),
        "file_number": row.get("file_number"),
        "dept": row.get("dept"),
        "week_number": week.week_number,
        "hours": {
            "reg": str(line.reg_hrs) if line else None,
            "ot": str(line.ot_hrs) if line else None,
            "personal": str(line.personal_hrs) if line else None,
            "sick": str(line.sick_hrs) if line else None,
            "vacation": str(line.vac_hrs) if line else None,
            "dues_hours": row.get("dues_hours"),
        },
        "dues_wage": row.get("dues_wage"),
        # ⚠️ WHICH OT RATE WAS USED, AND WHETHER IT WAS DERIVED. The week-44
        # investigation turned entirely on this: the workbook's typed OT rates
        # were stale, and the difference was invisible until the rate used was
        # shown next to the figure it produced.
        "ot_rate_used": row.get("ot_rate_used"),
        "ot_rate_derived": row.get("ot_rate_derived"),
        "working": {
            "component_a": row.get("component_a"),
            "component_b": row.get("component_b"),
            "component_c": row.get("component_c"),
            "binds": row.get("binds"),
            "initiation_fee": row.get("initiation_fee"),
        },
        "dues": row.get("dues"),
        "union_member": bool(emp.is_union_member) if emp else None,
    }


def timecard_pane(db: Session, week: PayrollWeek, emp_id: str) -> dict:
    """Pane: the week's days for one person, with corrections and punch flags.

    ⚠️ `has_location` only. GPS coordinates are never stored — James's ruling
    of 2026-11-10 — so this reports WHETHER a punch carried a location and
    never where.
    """
    days = day_hours(db, tenant_id=week.tenant_id,
                     week_end_date=week.week_end_date, emp_id=emp_id)

    punches = db.execute(
        select(PayrollPunch)
        .where(PayrollPunch.tenant_id == week.tenant_id)
        .where(PayrollPunch.week_end_date == week.week_end_date)
        .where(PayrollPunch.emp_id == emp_id)
        .order_by(PayrollPunch.punch_at)
    ).scalars().all()

    by_day: dict[date, list] = {}
    for p in punches:
        by_day.setdefault(p.punch_at.date(), []).append(p)

    return {
        "employee_id": emp_id,
        "week_number": week.week_number,
        "week_end_date": week.week_end_date.isoformat(),
        "days": [
            {
                "work_date": d.work_date.isoformat(),
                "pay_type": d.pay_type,
                "parsed_hours": str(d.parsed),
                "corrected_hours": str(d.corrected),
                "total_hours": str(d.total),
                # An odd number of punches is an unpaired punch — someone
                # clocked in and never out. Stated as a count rather than a
                # verdict; the finding is `punch_findings`' job, not a pane's.
                "punch_count": len(by_day.get(d.work_date, ())),
                "any_punch_has_location": any(
                    p.has_location for p in by_day.get(d.work_date, ())
                ),
            }
            for d in days
        ],
        "total_parsed": str(sum((d.parsed for d in days), ZERO)),
        "total_corrected": str(sum((d.corrected for d in days), ZERO)),
        # ⚠️ Said plainly rather than implied by an empty list: no punch file
        # for the week and a person who never punched look identical from
        # outside, and only one of them is worth asking about.
        "punch_data_present": bool(punches),
        "source": "Payentry Employee Hours; punches from Punch Location",
    }


# ───────────────────────────────────────────────────────────── the Focus itself


def _questions_for(db: Session, week: PayrollWeek) -> list[dict]:
    """Every question about this week, for the Focus to render beside findings.

    Imported inside the function rather than at module scope: `hours_questions`
    imports `hours_answer`, which imports the grant model, and a top-level
    import here would make the Focus's module graph depend on the answerer's.
    `computed_correction` imports THIS module, so its import has to be in here
    for the same reason twice over.

    ⚠️ **THE PROPOSALS PAIR THE PUNCH FILE A SECOND TIME, DELIBERATELY.**
    `week_focus` has already paired it to recompute findings, and threading that
    through would be cheaper — but that pairing lives inside the try block whose
    except arm reports `findings_unavailable`, and a proposal computed from a
    half-failed recompute is worse than one computed cleanly. A proposal needs
    only the punches, the shift rule and the day's hours; it does not need the
    week to have recalculated, so it is derived independently and stays correct
    on a week whose findings could not be re-run.
    """
    from app.services.payroll import computed_correction, hours_questions

    questions = hours_questions.for_week(
        db, tenant_id=week.tenant_id, week_end_date=week.week_end_date)
    return computed_correction.attach_proposals(db, week, questions)


def _payentry_checklist(db: Session, week: PayrollWeek) -> list[dict]:
    """The punch changes on Susan's list, and the state of each.

    ⚠️ Its own try/except, because a stored instruction is not worth losing a
    whole Focus over — and reported as a row rather than as an empty list, so
    "no changes" and "the list could not be read" do not render the same.
    """
    from app.services.payroll import computed_correction

    try:
        items = computed_correction.checklist(db, week)
        # ⚠️ **THE WEEKLY-OVERTIME MOVES GO ON THE SAME LIST**, because it is
        # the list of things Susan changes BY HAND IN PAYENTRY and this is one
        # of them — James: *"the fix worked out… as a one-press correction on
        # the Payentry checklist."* Appended after the clock-out changes and
        # marked with its own `kind`, so a reader can tell a punch change from
        # a REG→OT move without reading the sentence.
        from app.services.payroll import weekly_overtime

        # ⚠️ The NAME, not the file number. The line reads "Move 2 hours from
        # REG to OT for Sanchez"; "for 14" is a number Susan would have to
        # look up to know whose hours she is about to move.
        names = {
            e.payentry_file_number: e.display_name
            for e in db.execute(
                select(PayrollReportEmployee)
                .where(PayrollReportEmployee.tenant_id == week.tenant_id)
            ).scalars().all() if e.payentry_file_number
        }
        for f in weekly_overtime.short_overtime(db, week):
            p = weekly_overtime.proposal(f)
            items.append({
                "ids": [],
                "kind": weekly_overtime.FINDING_KIND,
                "title": (f"Move {p['move_hours'].rstrip('0').rstrip('.')} "
                          f"hours from REG to OT for "
                          f"{names.get(f.emp_id, f.emp_id)}"),
                "where": "Payentry · hours",
                "ticked": False,
                "ticked_at": None,
                "work_date": p["on_date"],
                "state": "proposed",
                "sentence": p["working"],
                "people": [f.emp_id],
                "proposal": p,
            })
        return items
    except Exception:
        logger.exception("payentry checklist failed for week %s", week.id)
        return [{
            "ids": [],
            "title": "The Payentry list could not be read",
            "where": "",
            "ticked": False,
            "ticked_at": None,
            "work_date": None,
            "state": "cannot_tell",
            "sentence": ("Any clock-out changes already recorded are still "
                         "stored; this is a read failure, not an empty list."),
            "people": [],
        }]


def week_focus(db: Session, week: PayrollWeek) -> dict:
    """The weekly payroll Focus: the dues summary and what is outstanding."""
    from app.services.payroll import new_person

    dues = union_dues_pane(db, week)
    decisions = {
        d.finding_key: d
        for d in db.execute(
            select(PayrollWeekDecision)
            .where(PayrollWeekDecision.tenant_id == week.tenant_id)
            .where(PayrollWeekDecision.week_end_date == week.week_end_date)
            .where(PayrollWeekDecision.superseded_at.is_(None))
        ).scalars().all()
    }
    corrections = live_corrections(db, tenant_id=week.tenant_id,
                                   week_end_date=week.week_end_date)

    # ⚠️ **FINDINGS ARE RECOMPUTED READ-ONLY, THROUGH THE ONE IMPLEMENTATION.**
    #
    # `calculate_week(..., persist=False)` is what the calculate endpoint runs,
    # minus the writing. Reusing it means the findings Susan answers in the
    # Focus are the same findings the import reported — a second set computed
    # here for display would be a second opinion, and the two would diverge the
    # first time either changed.
    #
    # It costs the calculation on every open. Accepted deliberately: the
    # alternative is storing flags, and a stored flag outlives the condition
    # that produced it — an answered finding would keep reappearing, or a new
    # one would never show until somebody re-imported.
    findings: list[dict] = []
    #: ⚠️ **PEOPLE ON THE WEEK WHO OWE NO DUES, COUNTED AND SAID.** NOT a
    #: finding — being outside the union is normal and asking about it every
    #: week would be noise. It is reported because the opposite silence is
    #: what let the defect live: until 2026-12-15 the dues total covered six
    #: non-members and $85.70, and nothing on any screen stated the population
    #: it was over. A total whose set can shrink or grow unseen is the §11
    #: missing-denominator shape, and this is the denominator.
    # ⚠️ **THE WEEK'S OWN FILES, IN THE WEEK'S OWN FOCUS.** Before this, an
    # imported week had no upload control and the only door was the setup
    # page, which takes the year REGISTER. On 2026-12-21 a 262-page register
    # went in there, reported success, and touched week 44 not at all.
    week_file_block = week_files.files_for_week(db, week)
    no_dues: list[dict] = []
    # ⚠️ **BOUND BEFORE THE `try`, BECAUSE THE `except` BELOW RECOVERS AND THE
    # PAYLOAD STILL READS IT.** Assigned only inside the try, an approved week
    # — where `calculate_week` raises `WeekLocked` — reached the except, built
    # its findings, and then died on a `NameError` in the return dict. The
    # Focus rendered NOTHING for every approved week. `no_dues` directly above
    # had the right shape all along.
    long_unpaid: dict | None = None
    try:
        recomputed = payroll_service.calculate_week(db, week, persist=False)
        flags = list(recomputed.flags or ())
        no_dues = [
            # ⚠️ `employee_id` TOO, because the name is an ENTRANCE: these
            # people are not in the week table (they have no dues row), so
            # this is the only place their union member pane can be reached
            # from — and recording a union hire's probation end is exactly
            # what somebody needs to do to one of them.
            {"emp_id": e.file_number, "employee_id": e.employee_id,
             "person": e.display_name, "reason": e.reason, "why": e.why}
            for e in sorted(recomputed.excluded,
                            key=lambda e: (len(e.file_number), e.file_number))
        ]

        # ⚠️ **THE ROSTER MISMATCH IS NOT IN `calculate_week`, AND IT IS THE
        # FINDING THAT MATTERS MOST.**
        #
        # `calculate_week` flags things about LINES it can see — zero hours with
        # pay, an odd OT rate, a missing rate. A union member who is absent from
        # the hours export has no line, so nothing in that pass can notice them.
        # The flag is raised at IMPORT, by comparing the export's file numbers
        # against the configured roster, and then it is gone: the week Susan
        # opens on Tuesday would have shown her nothing about Stevenson.
        #
        # That is exactly how he went unpaid. So the comparison is re-run here
        # from stored rows — the file numbers WITH a line this week against the
        # active union members — through `reconcile_roster`, the same function
        # the import uses, rather than a second implementation of "who is
        # missing".
        configured = {
            e.payentry_file_number: e
            for e in db.execute(
                select(PayrollReportEmployee)
                .where(PayrollReportEmployee.tenant_id == week.tenant_id)
            ).scalars().all()
            if e.payentry_file_number
        }
        with_lines = {
            configured_fn
            for configured_fn, emp in configured.items()
            if db.execute(
                select(PayrollWeekLine.id)
                .where(PayrollWeekLine.week_id == week.id)
                .where(PayrollWeekLine.employee_id == emp.id)
                .limit(1)
            ).first() is not None
        }
        flags.extend(reconcile_roster(with_lines, configured))

        # ⚠️ **SIX QUESTIONS NOBODY CAN ANSWER COST THE ONE THAT MATTERS.**
        # The rule behind `configured_member_missing_from_export` is
        # `is_union_member AND active`, and on production all 30 roster rows
        # carry `payroll_status = NULL` — so six people not paid since spring
        # were all still "active" and each produced a question asking why an
        # active member was missing from a week they had no business being in.
        # A list somebody learns to skip is how Stevenson went unpaid.
        #
        # ⚠️ **HELD BACK, COUNTED, AND SAID OUT LOUD** — never silently
        # dropped. The summary rides in the payload so the screen states what
        # it is not asking about.
        #
        # ⚠️ **AS OF THE WEEK'S END, NEVER `date.today()`.** James,
        # 2026-12-21: *"a week should always show the same questions, whenever
        # someone opens it."* Measured on week 44 this quiets five and leaves
        # Klock — last paid four weeks before that week closed — still asked,
        # which is correct for that week and is the whole reason the rule
        # reads the week rather than the calendar.
        last_paid_by_file_number = dict(
            db.execute(
                select(PayrollCheck.emp_id, func.max(PayrollCheck.check_date))
                .where(PayrollCheck.tenant_id == week.tenant_id)
                .group_by(PayrollCheck.emp_id)
            ).all()
        )
        flags, long_unpaid = quiet_long_unpaid(
            flags,
            last_paid=last_paid_by_file_number,
            as_of=week.week_end_date,
        )

        # ⚠️ **THE CLOCK-TIME QUESTIONS, TURNED ON 2026-11-23.** `punch_findings`
        # has had all four since Payroll 3 — unpaired punches, early clock-ins,
        # clustered early departures and the Saturday rule — and **nothing had
        # ever called `all_findings`**, because `PayrollPunch` had no writer.
        # Complete machinery behind an unprovisioned entrance; the writer
        # landed with the punch import and this is the entrance.
        #
        # ⚠️ **SILENT WHEN NO PUNCH FILE WAS LOADED, WHICH IS NOT THE SAME AS
        # NOTHING TO REPORT.** A week with no punches yields no clock findings
        # — correctly — and the timecard pane already says a punch file was
        # not loaded, so the absence is stated somewhere a reader will see it
        # rather than read as "all clear".
        from app.services.payroll import punch_findings, punch_import

        punch_days = punch_import.stored_days(
            db, tenant_id=week.tenant_id, week_end_date=week.week_end_date)
        clock_findings = (punch_findings.all_findings(punch_days)
                          if punch_days else [])

        findings = [
            {
                "key": finding_key(f.code, emp_id=f.file_number or None),
                "code": f.code,
                "severity": f.severity,
                "message": f.message,
                "file_number": f.file_number,
                "employee_id": f.employee_id,
                "detail": f.detail,
            }
            for f in flags
        ]
        findings.extend({
            # ⚠️ KEYED ON THE DATE AS WELL AS THE KIND. A missed punch on
            # Tuesday and one on Thursday are two decisions; `finding_key`
            # keeps the separators so a kind with no date cannot collide with
            # the same kind that has one.
            "key": finding_key(f.kind, on_date=f.on_date),
            "code": f.kind,
            "severity": "warning",
            "message": f.detail,
            "file_number": None,
            "employee_id": None,
            # ⚠️ `shift_status` TRAVELS WITH IT so a reader can tell a
            # conclusion from a guess without looking up the rule — and the
            # Saturday rule is exactly where that matters, since Saturday has
            # no regular shift to be early or late against.
            "detail": {"on_date": f.on_date.isoformat(),
                       "people": list(f.people),
                       "shift_status": f.shift_status},
        } for f in clock_findings)

        # ⚠️ **RAISED ONLY WHERE PAYENTRY'S SPLIT DISAGREES WITH THE
        # EXPECTATION**, never while a punch change is merely outstanding —
        # see `computed_correction.split_findings`. Imported inside the
        # function for the same reason `_questions_for` does it: that module
        # imports THIS one.
        from app.services.payroll import computed_correction

        findings.extend(computed_correction.split_findings(db, week))

        # ⚠️ **THE WEEKLY FORTY, WITH PAID TIME COUNTING TOWARD IT** — James,
        # 2026-12-16. `overtime_rules.check_overtime_split` had NO production
        # caller: the rule was written on 2026-11-10, is correct, and had
        # never been run against a real week, so the one disagreement on week
        # 44 went to the accountant's hand instead of to this list.
        from app.services.payroll import weekly_overtime

        names = {
            e.payentry_file_number: e.display_name
            for e in db.execute(
                select(PayrollReportEmployee)
                .where(PayrollReportEmployee.tenant_id == week.tenant_id)
            ).scalars().all() if e.payentry_file_number
        }
        for f in weekly_overtime.short_overtime(db, week):
            findings.append({
                "key": finding_key(weekly_overtime.FINDING_KIND,
                                   emp_id=f.emp_id),
                "code": weekly_overtime.FINDING_KIND,
                "severity": "warning",
                "message": weekly_overtime.sentence(
                    f, who=names.get(f.emp_id, f"employee {f.emp_id}")),
                "file_number": f.emp_id,
                "employee_id": None,
                # ⚠️ The arithmetic travels with the finding, so the proposed
                # correction on the checklist and the sentence here cannot
                # disagree about the figure.
                "detail": weekly_overtime.proposal(f),
            })

        # ⚠️ A correction survives a re-import by construction; whether it
        # still SAYS what Susan meant is the question this answers.
        findings.extend(correction_drift_findings(db, week))
    except Exception:
        # A week that cannot be recalculated still has a Focus: its dues and
        # decisions are stored and readable. Reported as a flag of its own
        # rather than as an empty list, because "no findings" and "the findings
        # could not be computed" must not render identically.
        logger.exception("findings recompute failed for week %s", week.id)
        findings = [{
            "key": finding_key("findings_unavailable"),
            "code": "findings_unavailable",
            "severity": "error",
            "message": ("This week's checks could not be re-run, so what Opas "
                        "flagged is not shown. The dues below are the stored "
                        "figures and are unaffected."),
            "file_number": None, "employee_id": None, "detail": {},
        }]

    # ⚠️ **EVERY QUESTION NAMES ITS PERSON, OUTSIDE THE `try`.** James,
    # 2026-12-22: *"'Open 25's timecard' / 'He didn't work' shows an id and
    # assumes a 'he'."* Outside, so the `findings_unavailable` branch passes
    # through it too — that finding names nobody and `attach` leaves it alone,
    # which is the behaviour, not an accident of placement. And a failure to
    # describe somebody must not take the whole Focus down the way the
    # `long_unpaid` NameError did: see the note above the `try`.
    try:
        question_person.attach(db, tenant_id=week.tenant_id, findings=findings)
    except Exception:  # noqa: BLE001
        logger.exception("could not attach person context for week %s", week.id)

    return {
        "week_id": week.id,
        "week_number": week.week_number,
        "week_end_date": week.week_end_date.isoformat(),
        "check_date": week.check_date.isoformat(),
        "status": week.status,
        "approved_at": week.approved_at.isoformat() if week.approved_at else None,
        # ⚠️ **THE FACT, RATHER THAN A CONSEQUENCE OF IT.** The header chip
        # used to decide "calculated" from whether there were dues ROWS, so a
        # calculated week where nobody happened to owe anything read "not
        # calculated". A week with no union members is a real week.
        "calculated_at": (week.calculated_at.isoformat()
                          if week.calculated_at else None),
        "dues": {
            "total": dues["total_dues"],
            "members_paying": dues["members_paying"],
            "members_total": dues["members_total"],
            # ⚠️ The denominator. `members_total` counts rows that EXIST; this
            # counts the people the week has that deliberately produced none,
            # so "11 of 17 on the week owe dues" is sayable.
            "no_dues": no_dues,
            "on_the_week": dues["members_total"] + len(no_dues),
        },
        # ⚠️ **THE NEW-PERSON QUESTION, DERIVED LIVE RATHER THAN READ FROM THE
        # IMPORT'S FINDING.** A finding is a sentence written once at import
        # time; this is the current answer, so somebody added by any route
        # simply stops appearing. Reading the finding would leave the question
        # on screen after it had been answered.
        "new_people": new_person.pending_for_week(
            db, tenant_id=week.tenant_id, week_end_date=week.week_end_date),
        "decisions": [
            {
                "finding_key": k,
                "outcome": d.outcome,
                "note": d.note,
                "decided_at": d.decided_at.isoformat() if d.decided_at else None,
            }
            for k, d in sorted(decisions.items())
        ],
        "corrections": [
            {
                "emp_id": c.emp_id,
                "work_date": c.work_date.isoformat(),
                "pay_type": c.pay_type,
                "hours": str(c.hours),
                "reason": c.reason,
                "entered_at": c.entered_at.isoformat() if c.entered_at else None,
            }
            for c in corrections
        ],
        "findings": findings,
        # ⚠️ **COMPUTED OUTSIDE THE RECOMPUTE'S `try`, AND THAT IS THE POINT.**
        # Which files a week was built from is knowable even when the figures
        # cannot be worked out — and a week whose recompute fails is exactly
        # when somebody needs to see what went in and replace it.
        "week_files": week_file_block,
        # ⚠️ `None` when nobody was held back, so the screen renders NO line
        # rather than "0 people not asked about" — a sentence somebody must
        # read before ignoring it, every week.
        "long_unpaid": long_unpaid,
        # ⚠️ **THE ANSWERS, KEYED BY FINDING, SO THE CARD CAN FIND ITS OWN.**
        # Not merged INTO each finding: findings are recomputed live on every
        # open and a question outlives the recompute — a question about a
        # finding that stopped firing (because somebody entered the correction)
        # must still be visible, or Tom's answer vanishes silently.
        "questions": _questions_for(db, week),
        # ⚠️ **SUSAN'S PAYENTRY LIST — WHAT SHE CHANGES BY HAND, AND HOW IT
        # CAME OUT.** James, 2026-12-14: *"Susan's Payentry list was always
        # meant to say 'change these clock-outs', because that's what she does
        # by hand today."* Outside the findings recompute on purpose: these are
        # STORED instructions, so they must still render on a week whose
        # findings could not be re-run — that is exactly the week somebody
        # needs to know what they were told to do.
        "payentry_checklist": _payentry_checklist(db, week),
        "decision_outcomes": DECISION_OUTCOMES,
    }


# ─────────────────────────────────────────────────────────────── the two writes


class FocusWriteError(ValueError):
    """A correction or decision the Focus refuses to store."""


def record_correction(db: Session, week: PayrollWeek, *, emp_id: str,
                      work_date: date, pay_type: str, hours: Decimal,
                      reason: str, user_id: str) -> PayrollHourCorrection:
    """Store a hand correction, superseding any live one for the same slot.

    ⚠️ Refuses a work date outside the week. A correction filed against the
    wrong week is invisible on both — it would not show on the week it was
    entered from and would silently alter a week nobody was looking at.
    """
    if not reason or not reason.strip():
        raise FocusWriteError(
            "a correction needs a reason — an unexplained correction is "
            "unreviewable six weeks later, which is when anybody asks"
        )
    span_start = week.week_end_date - _WEEK_SPAN
    if not (span_start <= work_date <= week.week_end_date):
        raise FocusWriteError(
            f"{work_date} is outside the week ending {week.week_end_date} "
            f"({span_start} to {week.week_end_date})"
        )
    # ⚠️ VALIDATED HERE SO THE DATABASE IS A BACKSTOP, NOT THE ERROR SURFACE.
    # The CHECK constraint is the same bound; reaching it produces an
    # IntegrityError and a 500, which tells the person at the screen nothing.
    # This produces a 422 that names the number and the bound.
    if not (-_MAX_CORRECTION_HOURS <= hours <= _MAX_CORRECTION_HOURS):
        raise FocusWriteError(
            f"{hours} hours is outside what a week's correction can describe "
            f"(±{_MAX_CORRECTION_HOURS}). If that is really the figure, it "
            "belongs on more than one week."
        )
    if week.status == "approved":
        raise FocusWriteError(
            f"week ending {week.week_end_date} is approved; correcting it now "
            "would change a week whose checks are already dated. Enter the "
            "adjustment on the next week, as the dues catch-up was."
        )

    row = PayrollHourCorrection(
        tenant_id=week.tenant_id, week_end_date=week.week_end_date,
        emp_id=emp_id, work_date=work_date, pay_type=pay_type,
        hours=hours, reason=reason.strip(), entered_by=user_id,
    )
    db.add(row)
    db.flush()
    return row


def record_decision(db: Session, week: PayrollWeek, *, key: str, outcome: str,
                    note: str, user_id: str) -> PayrollWeekDecision:
    """Store a decision about a finding, superseding the live one if any."""
    if outcome not in DECISION_OUTCOMES:
        raise FocusWriteError(
            f"unknown outcome {outcome!r}; one of {sorted(DECISION_OUTCOMES)}. "
            "An unrecognised outcome renders as nothing, so it is refused "
            "rather than stored."
        )
    if not key or not key.strip():
        raise FocusWriteError("a decision needs the finding it is about")

    prior = db.execute(
        select(PayrollWeekDecision)
        .where(PayrollWeekDecision.tenant_id == week.tenant_id)
        .where(PayrollWeekDecision.week_end_date == week.week_end_date)
        .where(PayrollWeekDecision.finding_key == key.strip())
        .where(PayrollWeekDecision.superseded_at.is_(None))
    ).scalars().first()

    # ⚠️ **ORDER: RETIRE THE OLD ROW, INSERT THE NEW, THEN POINT BACK.**
    #
    # My first version inserted first and it failed with a unique violation on
    # `uq_payroll_week_decision_live` — correctly. The index allows one LIVE
    # decision per finding, so the old one must stop being live before the new
    # one exists. `superseded_by` cannot do that job: it is a foreign key to
    # this table and has nothing to point at yet. So `superseded_at` carries
    # liveness and the pointer is filled in last, once there is a real id.
    if prior is not None:
        prior.superseded_at = _now()
        db.flush()

    row = PayrollWeekDecision(
        tenant_id=week.tenant_id, week_end_date=week.week_end_date,
        finding_key=key.strip(), outcome=outcome, note=(note or "").strip(),
        decided_by=user_id,
    )
    db.add(row)
    db.flush()

    if prior is not None:
        prior.superseded_by = row.id
        db.flush()
    return row
