"""DB orchestration for weekly payroll reports.

The arithmetic lives in `engine` (pure) and the shaping in `reports` (pure).
This module does the parts that need a session: resolving which rules and rates
were in force, persisting lines and results, and enforcing the approval lock.

⚠️ **APPROVAL IS A LOCK, ENFORCED HERE.** Recalculating an approved week raises
`WeekLocked`. The route maps it to 409. A UI-only restriction is not a
restriction — the service is the boundary (the precedent and the reasoning are
`completeness.py::_require_accounting_role`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_report import (
    PayrollRate,
    PayrollReportEmployee,
    PayrollRuleSet,
    PayrollWeek,
    PayrollWeekLine,
    PayrollWeekResult,
)
from app.services.payroll import reports as report_builders
from app.services.payroll.dues_eligibility import dues_eligibility
from app.services.payroll.column_mapping import load_mapping
from app.services.payroll.engine import LineInputs, compute_dues
from app.services.payroll.parsers import ExportPayload, get_parser
from app.services.payroll.reports import MemberDuesRow
from app.services.payroll.rules import RULE_FIELDS, PayrollRules
from app.services.payroll.validation import (
    ValidationFlag,
    flag_ot_rate,
    flag_unmapped_columns,
    flag_zero_hours_with_pay,
    reconcile_roster,
    summarize,
)

#: check_date = week_end_date + CHECK_DATE_OFFSET. Named once; the model, the
#: importer and the tests all read it here rather than each spelling "5 days".
CHECK_DATE_OFFSET = timedelta(days=5)

DETAIL_REPORT_KEY = "weekly_dues_detail"

LINE_FIELDS = tuple(LineInputs.__dataclass_fields__)


class PayrollError(RuntimeError):
    pass


class WeekLocked(PayrollError):
    """An approved week cannot be recalculated or re-imported."""


class WeekNotCalculated(PayrollError):
    pass


class MissingRate(PayrollError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------- rule / rate


def resolve_rule_set(db: Session, tenant_id: str, as_of: date) -> PayrollRuleSet:
    """The newest rule set effective on or before `as_of`."""
    row = db.execute(
        select(PayrollRuleSet)
        .where(PayrollRuleSet.tenant_id == tenant_id)
        .where(PayrollRuleSet.effective_date <= as_of)
        .order_by(PayrollRuleSet.effective_date.desc())
        .limit(1)
    ).scalars().first()
    if row is None:
        raise PayrollError(
            f"no payroll rule set effective on or before {as_of} for tenant "
            f"{tenant_id}. Dues cannot be computed without the rules that "
            f"define them — seed a rule set rather than falling back to "
            f"defaults, so the result records which rules produced it."
        )
    return row


def rules_from_row(row: PayrollRuleSet) -> PayrollRules:
    """Build the frozen engine rule set from a stored row.

    Reads `RULE_FIELDS` rather than listing the names again — two producers of
    one field list is two things waiting to drift apart.

    ⚠️ **A NULL `vacation_entitlement_tiers` MEANS "USE THE CODE DEFAULT", AND
    THAT IS THE OPPOSITE OF WHAT A NULL MEANS FOR THE BONUS TIERS.** The
    difference is real and worth the exception:

      `vacation_bonus_day_tiers`    NULL means the rule set PREDATES the
          tiers, and the engine must fall back to the flat `vacation_bonus` so
          a week already calculated under it still re-derives its own figure.
          Preserving that is the whole point of the NULL.

      `vacation_entitlement_tiers`  NULL means the rule set predates `r239`
          and **nothing has ever computed an entitlement under it** — there is
          no older behaviour to preserve. Treating it as "no tiers" would make
          every existing rule set unable to work out an allowance, which is
          not a decision anybody made.

    So the entitlement tiers fall through to the dataclass default. ⚠️ No value
    is WRITTEN to any existing row — §5: a migration that cannot measure has no
    business claiming. The default is the placeholder set James supplied,
    status `assumed`.
    """
    kwargs = {f: getattr(row, f) for f in RULE_FIELDS}
    if kwargs.get("vacation_entitlement_tiers") is None:
        kwargs.pop("vacation_entitlement_tiers")
    return PayrollRules(effective_date=row.effective_date, **kwargs)


def resolve_rate(db: Session, employee_id: str, as_of: date) -> PayrollRate | None:
    return db.execute(
        select(PayrollRate)
        .where(PayrollRate.employee_id == employee_id)
        .where(PayrollRate.effective_date <= as_of)
        .order_by(PayrollRate.effective_date.desc())
        .limit(1)
    ).scalars().first()


# ----------------------------------------------------------------- import


@dataclass
class ImportResult:
    week: PayrollWeek
    rows_parsed: int
    rows_persisted: int
    flags: list[ValidationFlag]

    @property
    def summary(self) -> dict:
        return {
            "rows_parsed": self.rows_parsed,
            "rows_persisted": self.rows_persisted,
            "rows_skipped": self.rows_parsed - self.rows_persisted,
            "flags": summarize(self.flags),
        }


def import_week(
    db: Session,
    *,
    tenant_id: str,
    payload: ExportPayload,
    week_number: int,
    week_end_date: date,
    format_key: str = "payentry",
    allow_unverified_mapping: bool = False,
) -> ImportResult:
    """Parse an export into a week of lines.

    Idempotent on `(tenant_id, week_end_date)`: re-importing replaces the lines
    of a non-approved week. An APPROVED week refuses.
    """
    mapping = load_mapping(format_key)
    mapping.require_verified(allow_unverified=allow_unverified_mapping)
    parsed = get_parser(format_key).parse(payload, mapping)

    week = db.execute(
        select(PayrollWeek)
        .where(PayrollWeek.tenant_id == tenant_id)
        .where(PayrollWeek.week_end_date == week_end_date)
    ).scalars().first()

    if week is not None and week.status == "approved":
        raise WeekLocked(
            f"week ending {week_end_date} is approved (by {week.approved_by} at "
            f"{week.approved_at}); it cannot be re-imported. Reopening an "
            f"approved week is a deliberate act, not a side effect of an upload."
        )

    if week is None:
        week = PayrollWeek(
            tenant_id=tenant_id,
            week_number=week_number,
            week_end_date=week_end_date,
            check_date=week_end_date + CHECK_DATE_OFFSET,
            source_file_hash=parsed.source_file_hash,
            status="imported",
        )
        db.add(week)
        db.flush()
    else:
        week.week_number = week_number
        week.check_date = week_end_date + CHECK_DATE_OFFSET
        week.source_file_hash = parsed.source_file_hash
        week.status = "imported"
        week.calculated_at = None
        # Replacing the lines, so the previous calculation's results are stale.
        for stale in list(week.results):
            db.delete(stale)
        for stale in list(week.lines):
            db.delete(stale)
        db.flush()

    configured = {
        e.payentry_file_number: e
        for e in db.execute(
            select(PayrollReportEmployee)
            .where(PayrollReportEmployee.tenant_id == tenant_id)
        ).scalars().all()
    }

    flags: list[ValidationFlag] = []
    unmapped = flag_unmapped_columns(parsed.unmapped_columns)
    if unmapped:
        flags.append(unmapped)

    persisted = 0
    for row in parsed.rows:
        emp = configured.get(row.payentry_file_number)
        if emp is None:
            # Flagged by reconcile_roster below; the line cannot be stored
            # because it has no employee to attach to.
            continue

        values = {f: row.hours_and_amounts.get(f, Decimal("0")) for f in LINE_FIELDS}
        zero_pay = flag_zero_hours_with_pay(
            values, file_number=row.payentry_file_number, employee_id=emp.id
        )
        if zero_pay:
            flags.append(zero_pay)

        db.add(PayrollWeekLine(week_id=week.id, employee_id=emp.id, raw=row.raw, **values))
        persisted += 1

    flags.extend(reconcile_roster({r.payentry_file_number for r in parsed.rows}, configured))
    db.flush()

    return ImportResult(week=week, rows_parsed=len(parsed.rows),
                        rows_persisted=persisted, flags=flags)


# -------------------------------------------------------------- calculate


@dataclass(frozen=True)
class ExcludedFromDues:
    """Somebody on the week who owes no dues, and why.

    ⚠️ **COUNTED AND SAID, NEVER SILENTLY DROPPED.** Six of week 44's
    seventeen people are not union members; a dues report that quietly went
    from 17 rows to 11 is the same failure as one that quietly included six
    people who owed nothing — a population nobody can see. See
    `dues_eligibility`.
    """

    employee_id: str
    file_number: str
    display_name: str
    reason: str
    why: str


@dataclass
class CalculationResult:
    week: PayrollWeek
    rows: list[MemberDuesRow]
    flags: list[ValidationFlag]
    rule_set_id: str
    #: People with a week line who owe no dues. Empty is a real answer.
    excluded: list[ExcludedFromDues] = field(default_factory=list)


def calculate_week(db: Session, week: PayrollWeek, *, persist: bool = True) -> CalculationResult:
    """Compute dues for every line on the week.

    ⚠️ **`persist=False` HAS NO SIDE EFFECTS AT ALL — NO DELETE, NO INSERT,
    NO UPDATE.** `week_focus` calls it on EVERY open of the weekly-payroll
    Focus, to recompute the findings read-only.

    Until 2026-12-10 it did not. The `DELETE FROM payroll_week_results` below
    sat OUTSIDE the `if persist:` guard that controls the re-insert, so
    *reading* the Focus destroyed the week's stored results and wrote nothing
    back. Measured: 3 rows after a persisting calculate, **0** immediately
    after `week_focus`, 0 after commit, 0 in a fresh session. Reports read
    STORED results by design (`_rows_from_stored` says so in terms), so the
    dues line vanished from Susan's note the first time she opened her week.
    James, 2026-12-10: *"anything that only displays must not change stored
    data."*

    ⚠️ **THE INITIATION-FEE DECISIONS ARE ALL MADE BEFORE ANY RESULT IS
    WRITTEN.** "The employee's first dues week" is an aggregate over PRIOR
    results, and SQLAlchemy autoflush would insert this week's pending result
    rows before such a query runs — so a per-employee check interleaved with
    writes would see the row it is in the middle of creating and conclude this
    was not the first week. The failure is silent and costs exactly one
    initiation fee per member (CLAUDE.md §11 "Money math is hand-proven —
    including aggregates").

    ⚠️ **AND THE DELETE WAS NEVER WHAT PROTECTED THAT, WHICH IS WHY REMOVING
    IT FROM THE READ PATH IS SAFE.** The old comment claimed it was: *"Clear
    this week's prior results BEFORE the first-week queries run, so a
    recalculation cannot see its own previous output as prior history."*
    `_resolve_initiation_fees` has always filtered
    `PayrollWeek.week_end_date < week.week_end_date` — strictly EARLIER weeks —
    so this week's own rows could never be read as its history whether they
    existed or not. A guard whose protection is supplied by a layer beneath it
    (CLAUDE.md §11). The real protections are that filter, stated explicitly
    there, and `no_autoflush` plus in-memory accumulation here.

    Writes now happen in ONE place, at the end, under `if persist:`:
    delete-then-insert, so a persisting recalculation still replaces the
    week's rows exactly as before.
    """
    if week.status == "approved":
        raise WeekLocked(
            f"week ending {week.week_end_date} is approved and cannot be "
            f"recalculated. Approval is the point at which the numbers stop "
            f"moving; that is what makes them citable."
        )

    rule_row = resolve_rule_set(db, week.tenant_id, week.week_end_date)
    rules = rules_from_row(rule_row)

    lines = db.execute(
        select(PayrollWeekLine).where(PayrollWeekLine.week_id == week.id)
    ).scalars().all()

    # ⚠️ NO WRITE HERE. The delete that used to sit on this line is now in the
    # `if persist:` block at the end — see the docstring for what it cost.
    with db.no_autoflush:
        fee_due = _resolve_initiation_fees(db, week, lines)

    flags: list[ValidationFlag] = []
    rows: list[MemberDuesRow] = []
    #: Built for every line, written only if `persist`. Unattached to the
    #: session until `add_all` below, so autoflush cannot reach them.
    pending_results: list[PayrollWeekResult] = []

    excluded: list[ExcludedFromDues] = []

    for line in lines:
        emp = db.get(PayrollReportEmployee, line.employee_id)

        # ⚠️ **DUES ONLY FOR SOMEBODY WHO OWES THEM, AND THIS GATE IS THE
        # WHOLE FIX.** Until 2026-12-15 this loop computed dues for every week
        # line with a rate and never asked whether the person was in the
        # union. Measured on week 44's real data: 17 rows totalling $264.13,
        # of which SIX people totalling $85.70 are not union members — about a
        # third of the figure Susan types into Payentry, charged to people who
        # owe nothing. Nothing failed; the population was wrong, and a total
        # over the wrong set reads exactly like a total over the right one.
        #
        # ⚠️ NO ROW AT ALL, NOT A $0.00 ROW (James). A zero line on the sheet
        # she retypes is a line she reads and skips every week.
        verdict = dues_eligibility(emp, week.week_end_date)
        if not verdict.eligible:
            excluded.append(ExcludedFromDues(
                employee_id=line.employee_id,
                file_number=getattr(emp, "payentry_file_number", "?"),
                display_name=getattr(emp, "display_name", "?"),
                reason=verdict.reason,
                why=verdict.why,
            ))
            continue

        rate = resolve_rate(db, line.employee_id, week.week_end_date)
        if rate is None:
            flags.append(ValidationFlag.of(
                "missing_rate",
                file_number=getattr(emp, "payentry_file_number", None),
                employee_id=line.employee_id,
                detail={"week_end_date": week.week_end_date.isoformat()},
            ))
            continue

        ot_flag = flag_ot_rate(
            rate.reg_rate, rate.ot_rate,
            file_number=getattr(emp, "payentry_file_number", None),
            employee_id=line.employee_id,
        )
        if ot_flag:
            flags.append(ot_flag)

        result = compute_dues(
            LineInputs(**{f: getattr(line, f) for f in LINE_FIELDS}),
            rate.reg_rate,
            rate.ot_rate,
            rules,
            apply_initiation_fee=fee_due.get(line.employee_id, False),
        )

        rows.append(MemberDuesRow(
            employee_id=line.employee_id,
            file_number=getattr(emp, "payentry_file_number", "?"),
            display_name=getattr(emp, "display_name", "?"),
            dept=getattr(emp, "dept", None),
            result=result,
            week_end_date=week.week_end_date,
            check_date=week.check_date,
        ))

        # ⚠️ **COLLECTED, NOT ADDED.** `db.add` inside this loop made the
        # pending rows visible to autoflush, which is the hazard the docstring
        # describes; building them in memory means a `persist=False` call
        # cannot touch the session at all, rather than merely choosing not to.
        pending_results.append(
            PayrollWeekResult(
                week_id=week.id,
                employee_id=line.employee_id,
                report_key=DETAIL_REPORT_KEY,
                values_json={
                    "dues_wage": str(result.dues_wage),
                    "dues_hours": str(result.dues_hours),
                    "component_a": None if result.component_a is None else str(result.component_a),
                    "component_b": None if result.component_b is None else str(result.component_b),
                    "component_c": None if result.component_c is None else str(result.component_c),
                    "capped": None if result.capped is None else str(result.capped),
                    "initiation_fee": str(result.initiation_fee),
                    "dues": str(result.dues),
                    "binds": result.binds,
                    "ot_rate_used": str(result.ot_rate_used),
                    "ot_rate_derived": result.ot_rate_derived,
                },
                rule_set_id=rule_row.id,
                rate_ids=[rate.id],
            ))

    # ⚠️ **EVERY WRITE IN THIS FUNCTION HAPPENS HERE, AND ONLY HERE.**
    # Delete-then-insert, so a persisting recalculation replaces the week's
    # rows exactly as it always did. A `persist=False` call reaches none of it
    # — the point of the whole restructure.
    if persist:
        db.execute(
            PayrollWeekResult.__table__.delete()
            .where(PayrollWeekResult.week_id == week.id)
        )
        db.flush()
        db.add_all(pending_results)
        week.status = "calculated"
        week.calculated_at = _now()
        db.flush()

    return CalculationResult(week=week, rows=rows, flags=flags,
                             rule_set_id=rule_row.id, excluded=excluded)


def _resolve_initiation_fees(db: Session, week: PayrollWeek, lines) -> dict:
    """Which employees owe the initiation fee on THIS week.

    An employee owes it when `initiation_fee_due` is set AND they have no
    earlier week (strictly before this `week_end_date`) that produced non-zero
    dues. Computed for the whole set in one pass, before any write.

    ⚠️ **NO ELIGIBILITY GATE HERE, AND THERE WAS ONE FOR AN HOUR.** It read
    well — "somebody who owes no dues owes no fee either" — and a break test
    showed it changed nothing: the caller skips an ineligible line before it
    ever reads this dict. Worse, its comment claimed to be what makes "the $10
    initiation on the first check after probation" work, and that is not what
    makes it work.

    ⚠️ **WHAT ACTUALLY MAKES IT WORK:** somebody on probation produces NO
    result row at all, so their first eligible week is their first result, and
    the `prior is None` test below charges the fee then. The rule falls out of
    two existing parts meeting. A guard whose stated reason is not its real
    mechanism is the §11 shape that gets believed instead of checked, so it is
    gone rather than kept and re-documented.
    """
    out: dict[str, bool] = {}
    for line in lines:
        emp = db.get(PayrollReportEmployee, line.employee_id)
        if emp is None or not emp.initiation_fee_due:
            out[line.employee_id] = False
            continue

        prior = db.execute(
            select(PayrollWeekResult.id)
            .join(PayrollWeek, PayrollWeek.id == PayrollWeekResult.week_id)
            .where(PayrollWeekResult.employee_id == line.employee_id)
            .where(PayrollWeekResult.report_key == DETAIL_REPORT_KEY)
            .where(PayrollWeek.tenant_id == week.tenant_id)
            .where(PayrollWeek.week_end_date < week.week_end_date)
            .limit(1)
        ).first()
        out[line.employee_id] = prior is None
    return out


# ----------------------------------------------------------------- approve


#: The two answers to "where did this week's deductions come from".
#: ⚠️ Mirrors `ck_payroll_week_dues_source`. Validated HERE as well as in the
#: database because an unrecognised value would fall through the reader's
#: branch to the workbook side in silence, which is the wrong half to fail to.
DUES_SOURCES = ("workbook", "bridgeable_list")


def approve_week(db: Session, week: PayrollWeek, *, user_id: str,
                 dues_source: str | None = None) -> PayrollWeek:
    """Approve the week, and record where its deductions came from.

    ⚠️ **`dues_source=None` LEAVES THE COLUMN NULL — it does not default to the
    workbook.** NULL means nobody was asked, which is a different fact from
    "Susan said the workbook", and only the reader may treat the two alike.
    Callers that ASK the question pass the answer; callers that do not (an API
    client predating the question, a seed, a test about something else) leave
    an honest NULL behind.
    """
    if week.status == "approved":
        raise WeekLocked(f"week ending {week.week_end_date} is already approved")
    if week.status != "calculated":
        raise WeekNotCalculated(
            f"week ending {week.week_end_date} is {week.status!r}; it must be "
            f"calculated before it can be approved. Approving an uncalculated "
            f"week would lock a week that has no numbers in it."
        )
    if dues_source is not None and dues_source not in DUES_SOURCES:
        raise PayrollError(
            f"unknown dues source {dues_source!r}; one of {list(DUES_SOURCES)}. "
            f"It decides whether a register difference is information or a "
            f"decision, so an unrecognised value is refused rather than read "
            f"as the default."
        )
    week.status = "approved"
    week.approved_by = user_id
    week.approved_at = _now()
    if dues_source is not None:
        week.dues_source = dues_source
        week.dues_source_set_at = _now()
    db.flush()
    return week


# ----------------------------------------------------------------- reports


def build_report(db: Session, week: PayrollWeek, report_key: str):
    """Build one of the week-scoped reports from stored results."""
    rows = _rows_from_stored_results(db, week)
    if report_key == "weekly_dues_detail":
        return report_builders.weekly_dues_detail(rows)
    if report_key == "employee_dues_deduction":
        return report_builders.employee_dues_deduction(rows)
    raise PayrollError(
        f"unknown week-scoped report {report_key!r}; available: "
        f"weekly_dues_detail, employee_dues_deduction"
    )


def monthly_remittance(db: Session, *, tenant_id: str, year: int, month: int):
    """Per-member dues for a calendar month, grouped per the rule set in force.

    The grouping key comes from the rule set, not from a parameter default, so a
    tenant that switches to `check_date` gets it everywhere at once.
    """
    as_of = date(year, month, 1)
    rules = rules_from_row(resolve_rule_set(db, tenant_id, as_of))

    weeks = db.execute(
        select(PayrollWeek).where(PayrollWeek.tenant_id == tenant_id)
    ).scalars().all()

    rows: list[MemberDuesRow] = []
    for week in weeks:
        rows.extend(_rows_from_stored_results(db, week))

    return report_builders.monthly_dues_remittance(
        rows, year=year, month=month, group_by=rules.remittance_group_by
    )


def _rows_from_stored_results(db: Session, week: PayrollWeek) -> list[MemberDuesRow]:
    """Rebuild report rows from persisted results.

    Reports read STORED results, never recompute. A report that recalculated on
    read would silently change after an approved week if a rate or rule moved —
    which is the opposite of what approval is for.
    """
    from app.services.payroll.engine import DuesResult

    stored = db.execute(
        select(PayrollWeekResult)
        .where(PayrollWeekResult.week_id == week.id)
        .where(PayrollWeekResult.report_key == DETAIL_REPORT_KEY)
    ).scalars().all()

    rows: list[MemberDuesRow] = []
    for r in stored:
        v = r.values_json
        emp = db.get(PayrollReportEmployee, r.employee_id)
        rows.append(MemberDuesRow(
            employee_id=r.employee_id,
            file_number=getattr(emp, "payentry_file_number", "?"),
            display_name=getattr(emp, "display_name", "?"),
            dept=getattr(emp, "dept", None),
            week_end_date=week.week_end_date,
            check_date=week.check_date,
            result=DuesResult(
                dues_wage=Decimal(v["dues_wage"]),
                dues_hours=Decimal(v["dues_hours"]),
                component_a=None if v["component_a"] is None else Decimal(v["component_a"]),
                component_b=None if v["component_b"] is None else Decimal(v["component_b"]),
                component_c=None if v["component_c"] is None else Decimal(v["component_c"]),
                capped=None if v["capped"] is None else Decimal(v["capped"]),
                initiation_fee=Decimal(v["initiation_fee"]),
                dues=Decimal(v["dues"]),
                ot_rate_used=Decimal(v["ot_rate_used"]),
                ot_rate_derived=bool(v["ot_rate_derived"]),
            ),
        ))
    return sorted(rows, key=lambda r: r.file_number)
