"""Payroll dues rule set — the versioned constants the engine reads.

One rule set is in force per tenant per `effective_date`. Every computed result
records which rule set produced it (`payroll_week_result.rule_set_id`), so a
number can always be traced back to the rules that made it.

⚠️ THREE OF THESE FIELDS ARE FLAGS BECAUSE THE WORKBOOK'S BEHAVIOUR IS UNDER
REVIEW, NOT BECAUSE THE BEHAVIOUR IS OPTIONAL. The defaults reproduce the
workbook exactly. Do not change a default to make a test pass; the defaults are
the specification until the accountant rules otherwise. See
docs/specs/payroll-reports.md §7.2, §7.3.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal

from app.services.payroll.money import to_decimal


@dataclass(frozen=True)
class PayrollRules:
    """Immutable rule set. Frozen so a calculation cannot mutate its own rules."""

    dues_pct: Decimal = Decimal("0.0145")
    dues_cap_multiplier: Decimal = Decimal("0.6461")
    dues_per_hour: Decimal = Decimal("0.02")
    initiation_fee: Decimal = Decimal("10.00")
    vacation_increment: Decimal = Decimal("0.65")
    #: ⚠️ **SUPERSEDED BY `vacation_bonus_day_tiers`, AND KEPT ONLY SO OLD RULE
    #: SETS STILL REPRODUCE THEIR OWN FIGURES.** It was a flat per-entitlement
    #: amount; the register shows the bonus is a YEARLY total built from the
    #: entitlement in days. 75.00 happens to be what the tiers give for a
    #: five-day entitlement, which is why a flat 75.00 looked right for a year.
    #: New computation reads the tiers; a rule set with no tiers falls back to
    #: this, because a week already calculated under it must still re-derive.
    vacation_bonus: Decimal = Decimal("75.00")
    #: Per-day bonus rates by entitlement day, cumulative. `through_day` is
    #: inclusive and the list must be in ascending order; days beyond the last
    #: tier earn nothing, which is what makes 155.00 a ceiling rather than a
    #: separate rule. Settled from a year of registers (James, 2026-11-09);
    #: the contract is still to confirm.
    vacation_bonus_day_tiers: tuple = (
        {"through_day": 5, "per_day": Decimal("15.00")},
        {"through_day": 10, "per_day": Decimal("10.00")},
        {"through_day": 15, "per_day": Decimal("6.00")},
    )
    #: ⚠️ **MADE A KEY ON 2026-11-23, BECAUSE §11.13 ASKED FOR IT AND JAMES
    #: SAID SO.** `engine.vacation_rate` truncates the hourly rate to four
    #: decimals, and that truncation is the whole of the 975.47 -> 975.46
    #: correction. It lived as a constant in the engine, which meant it was NOT
    #: effective-dated: changing it would have silently reached backwards
    #: through every recomputed vacation figure, with nothing to say which rule
    #: produced the old ones. As a key it is per-tenant and per-date like every
    #: other money rule.
    #:
    #: PROVENANCE: `from_registers` — "Hunt Vac line 2026 + workbook Vac Calc".
    #: The register's behaviour adopted as the rule; the contract is still to
    #: be read. See spec §11.13.
    vacation_rate_truncate_dp: int = 4
    #: Vacation ENTITLEMENT in hours by completed years of service, ascending
    #: and inclusive on `through_years`; service beyond the last tier earns the
    #: last tier's hours.
    #:
    #: ⚠️ **THESE ARE PLACEHOLDERS AND THE STATUS SAYS SO — `assumed`.** James,
    #: 2026-11-23: "the example tiers until I supply Sunnycrest's real list."
    #: They are NOT read off any register and nobody has checked them against
    #: the contract. A per-person override exists precisely because some
    #: allowances are set by agreement rather than by service.
    vacation_entitlement_tiers: tuple = (
        {"through_years": 1, "hours": Decimal("40")},
        {"through_years": 5, "hours": Decimal("80")},
        {"through_years": 15, "hours": Decimal("120")},
        {"through_years": 99, "hours": Decimal("160")},
    )
    stonebucks_per_ton: Decimal = Decimal("11.00")

    #: ⚠️ **WHEN PAYENTRY MUST HAVE THE WEEK. Wednesday 17:00, and NOBODY HAS
    #: CONFIRMED IT** — James, 2026-11-17, who asked for it as a
    #: "default_unconfirmed" rule. There is no such status: `RULE_STATUSES`
    #: offers `assumed`, defined as "reproduces the accountant's workbook and
    #: nobody has confirmed it", which is the same thing under the name this
    #: codebase already validates against. Widening a validated enum for one
    #: key would have been the worse trade.
    #:
    #: ⚠️ **DELIBERATELY NOT IN `RULE_FIELDS`, SO NOT A COLUMN AND NO
    #: MIGRATION.** `rules_from_row` builds only from `RULE_FIELDS`, so these
    #: two take their dataclass default for every rule set that exists. That is
    #: the honest shape for a value nobody has confirmed: it is a code default,
    #: it says so, and it earns a column on the day somebody settles it — at
    #: which point per-tenant and per-date variation becomes expressible, which
    #: it is not today and should not pretend to be.
    #:
    #: Weekday is Python's: Monday=0, so 2 is Wednesday.
    payentry_cutoff_weekday: int = 2
    payentry_cutoff_time: time = time(17, 0)

    #: ⚠️ **WHEN PAYENTRY'S EMAIL SHOULD HAVE ARRIVED — A DIFFERENT FACT FROM
    #: THE CUTOFF ABOVE, AND THE TWO WERE ONCE READ AS ONE.** James,
    #: 2026-12-07, correcting a Phase 0 report that treated them as one rule
    #: stated twice:
    #:
    #:     hours_expected_by   Monday 09:00 — when Payentry's email for the
    #:                         week that ended Saturday should have arrived
    #:     payentry_cutoff     Wednesday 17:00 — when payroll has to be
    #:                         ENTERED in Payentry
    #:
    #: Missing the first is "chase Payentry"; missing the second is "payroll
    #: is late". A note that conflated them would tell Susan the wrong thing
    #: on Monday morning and again on Wednesday afternoon.
    #:
    #: ⚠️ Status `assumed`, like the cutoff, and for the same reason — stated
    #: and not yet checked against a real send. Weekday is Python's: Monday=0.
    #: ⚠️ **DELIBERATELY NOT IN `RULE_FIELDS`**, so no column and no
    #: migration. It earns one the day somebody settles it, which is when
    #: per-tenant variation becomes expressible rather than pretended.
    hours_expected_weekday: int = 0
    hours_expected_time: time = time(9, 0)

    #: ⚠️ **WHEN AN UNANSWERED QUESTION IS CHASED, AND WHEN IT IS TAKEN BACK —
    #: TWO FACTS AGAIN, NOT ONE.** James, 2026-12-09:
    #:
    #:     question_reminder   Tuesday 12:00 — a line appears on the answerer's
    #:                         note: somebody is waiting on you
    #:     question_return     Wednesday 09:00 — the question is RETURNED to
    #:                         Susan and she decides herself
    #:
    #: The gap between them is deliberate and it is the whole design: the
    #: reminder is a nudge with a day of room left before the Wednesday 17:00
    #: cutoff, and the return is the admission that the nudge did not work
    #: while there are still eight hours to do something about it. Collapsing
    #: them would either chase too late to help or give up too early.
    #:
    #: ⚠️ Status `assumed`, like the two above, and for the same reason: stated
    #: by James and not yet checked against a week where somebody actually
    #: failed to answer in time. ⚠️ **NOT IN `RULE_FIELDS`** — no column, no
    #: migration, no per-tenant variation pretended. Weekday is Python's:
    #: Monday=0, so 1 is Tuesday and 2 is Wednesday.
    question_reminder_weekday: int = 1
    question_reminder_time: time = time(12, 0)
    question_return_weekday: int = 2
    question_return_time: time = time(9, 0)

    # Under review — see module docstring. Defaults reproduce the workbook.
    sick_in_dues_wage: bool = False
    sick_in_dues_hours: bool = True

    # week_end_date | check_date — see spec §7.3
    remittance_group_by: str = "week_end_date"

    effective_date: date | None = None

    def __post_init__(self) -> None:
        # Coerce-and-reject at the boundary so a float rate cannot reach the
        # arithmetic. A float here would silently poison every downstream
        # Decimal operation it touched.
        for field in (
            "dues_pct",
            "dues_cap_multiplier",
            "dues_per_hour",
            "initiation_fee",
            "vacation_increment",
            "vacation_bonus",
            "stonebucks_per_ton",
        ):
            object.__setattr__(self, field, to_decimal(getattr(self, field), field))

        # ⚠️ Coerced like the money fields: a float per-day rate would poison
        # every bonus it touched, and these arrive from a JSON column.
        if self.vacation_bonus_day_tiers:
            tiers = tuple(
                {"through_day": int(t["through_day"]),
                 "per_day": to_decimal(t["per_day"], "per_day")}
                for t in self.vacation_bonus_day_tiers
            )
            days = [t["through_day"] for t in tiers]
            if days != sorted(days) or len(set(days)) != len(days):
                raise ValueError(
                    f"vacation_bonus_day_tiers must be in ascending order of "
                    f"through_day with no repeats, got {days}"
                )
            if days and days[0] < 1:
                raise ValueError(
                    f"through_day counts days and starts at 1, got {days[0]}"
                )
            object.__setattr__(self, "vacation_bonus_day_tiers", tiers)

        # ⚠️ Same coercion and ordering discipline as the bonus tiers, and for
        # the same reason: these arrive from a JSON column, so a float would
        # poison the hours it produced.
        if self.vacation_entitlement_tiers:
            tiers = tuple(
                {"through_years": int(t["through_years"]),
                 "hours": to_decimal(t["hours"], "hours")}
                for t in self.vacation_entitlement_tiers
            )
            years = [t["through_years"] for t in tiers]
            if years != sorted(years) or len(set(years)) != len(years):
                raise ValueError(
                    f"vacation_entitlement_tiers must be in ascending order of "
                    f"through_years with no repeats, got {years}"
                )
            if years and years[0] < 0:
                raise ValueError(
                    f"through_years counts completed years and starts at 0, "
                    f"got {years[0]}"
                )
            object.__setattr__(self, "vacation_entitlement_tiers", tiers)

        # ⚠️ A SANE BOUND, NOT A FREE INT. `quantize` raises on an exponent
        # outside the Decimal context, and a rule set carrying 50 would turn
        # every vacation rate into an InvalidOperation at calculate time rather
        # than at the moment somebody typed it.
        dp = int(self.vacation_rate_truncate_dp)
        if not 0 <= dp <= 8:
            raise ValueError(
                f"vacation_rate_truncate_dp must be between 0 and 8, got {dp}"
            )
        object.__setattr__(self, "vacation_rate_truncate_dp", dp)

        if self.remittance_group_by not in ("week_end_date", "check_date"):
            raise ValueError(
                f"remittance_group_by must be 'week_end_date' or 'check_date', "
                f"got {self.remittance_group_by!r}"
            )


DEFAULT_RULES = PayrollRules()

#: The field names that a `payroll_rule_set` row carries. Single producer of this
#: list — the model, the migration default and the seed all read it from here
#: rather than each spelling it out.
RULE_FIELDS: tuple[str, ...] = (
    "vacation_bonus_day_tiers",
    "vacation_entitlement_tiers",
    "vacation_rate_truncate_dp",
    "dues_pct",
    "dues_cap_multiplier",
    "dues_per_hour",
    "initiation_fee",
    "vacation_increment",
    "vacation_bonus",
    "stonebucks_per_ton",
    "sick_in_dues_wage",
    "sick_in_dues_hours",
    "remittance_group_by",
)


# ─────────────────────────────────────────────────────────────────────────────
# Payroll 4 Phase 3 — provenance, per key.
#
# ⚠️ **THE VALUE IS NOT STORED HERE.** Every rule's value stays in its own typed
# column on `payroll_rule_sets`, which is the only place it lives. What this
# adds is the answer to "who said so, and how sure are we" — a thing the
# rulebook has needed since Payroll 1, where seven values were the accountant's
# workbook reproduced faithfully and three were open questions, and nothing in
# the data could tell them apart. A reader looking at `sick_in_dues_hours =
# True` could not know whether that was a decision or a placeholder.
#
# James's ruling, 2026-11-09: extend `payroll_rule_sets`; do not add a
# `payroll_rules` table. So this is one JSON column of metadata beside the
# typed value columns, and no second copy of any value.
# ─────────────────────────────────────────────────────────────────────────────

#: `confirmed` — a person with the authority to decide said so, and `source`
#:               names them and when.
#: `measured`  — derived from real data, with `source` naming the measurement.
#:               Strong, but it is evidence rather than a decision.
#: `from_registers`
#:             — read off the registers and ADOPTED as the rule, with the
#:               authoritative document still to confirm. Stronger than
#:               `measured` (it is in force, not merely observed) and weaker
#:               than `confirmed` (the contract has not been checked). It
#:               exists because the vacation bonus is exactly this: the
#:               register's behaviour beat the dispatch's figures, and the
#:               union contract is still to be read.
#: `assumed`   — reproduces the accountant's workbook and nobody has confirmed
#:               it. The Payroll 1 default state.
#: `disputed`  — two sources disagree and it is NOT settled. A `disputed` key
#:               must never be quietly seeded with one side's figure.
RULE_STATUSES = ("confirmed", "from_registers", "measured", "assumed", "disputed")


def rule_provenance(status: str, source: str) -> dict[str, str]:
    """One key's provenance, validated.

    ⚠️ Both fields are required and `source` must be substantive. "confirmed"
    with an empty source is indistinguishable from an assumption that someone
    felt confident about, which is the exact confusion this column exists to
    remove.
    """
    if status not in RULE_STATUSES:
        raise ValueError(f"status must be one of {RULE_STATUSES}, got {status!r}")
    if len(source.strip()) < 8:
        raise ValueError(
            f"source must say who or what settled this key, got {source!r}. "
            "A status without a source is not provenance."
        )
    return {"status": status, "source": source.strip()}


#: Hours in a vacation DAY. The bonus tiers are per day and the register
#: records vacation in hours, so one of the two has to be converted — and this
#: is the conversion, named once rather than written as `/ 8` in three places.
#: Measured: every vacation entitlement in the year is a whole number of
#: 8-hour days (40, 48, 80, 120, 160 hours -> 5, 6, 10, 15, 20 days).
VACATION_HOURS_PER_DAY = Decimal("8")


#: Provenance for rules that live as CODE DEFAULTS rather than columns.
#:
#: ⚠️ `rule_provenance` on a `PayrollRuleSet` row answers "who said so" for the
#: stored values. A value with no column has no row to carry its provenance, and
#: an unconfirmed default with no provenance at all is exactly the confusion
#: that column exists to remove — so it is declared here and merged into what
#: `GET /rules` serves.
DEFAULT_RULE_PROVENANCE: dict[str, dict[str, str]] = {
    "hours_expected_by": rule_provenance(
        "assumed",
        "James, 2026-12-07: Payentry mails Employee Hours and Punch Location "
        "every Monday morning for the week that ended Saturday, so 09:00 "
        "Monday is when they should have arrived. Stated, not yet checked "
        "against a real send — the first real email settles it.",
    ),
    "question_reminder": rule_provenance(
        "assumed",
        "James, 2026-12-09: an unanswered hours question puts a line on the "
        "answerer's note at Tuesday 12:00. Stated, not yet checked against a "
        "week where somebody actually left one unanswered — the first one "
        "settles whether a day and a half is the right amount of room.",
    ),
    "question_return": rule_provenance(
        "assumed",
        "James, 2026-12-09: at Wednesday 09:00 an unanswered question returns "
        "to Susan and she decides herself. Stated, not yet checked. Eight "
        "hours before the Wednesday 17:00 Payentry cutoff, deliberately — "
        "enough to act on, late enough that the Tuesday nudge has had its "
        "chance.",
    ),
    "payentry_cutoff": rule_provenance(
        "assumed",
        "James, 2026-11-17: Payentry cutoff is Wednesday 17:00. Stated, not "
        "yet checked against Payentry's own schedule or a missed deadline.",
    ),
}
