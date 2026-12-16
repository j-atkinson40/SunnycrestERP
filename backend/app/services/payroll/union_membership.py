"""Recording what the roster knows about somebody's union membership.

James, 2026-12-15, about Patrick Davis (#37):

    *"He's one of the seven excluded, which is correct today: he's a union hire
    still on probation. But Bridgeable only knows that because he's never paid
    dues. Once you set the remaining statuses, open his union member pane and
    set his probation end date. Then dues and the $10 initiation start on their
    own the week after it ends, instead of someone having to remember."*

⚠️ **THERE WAS NO SUCH PANE, AND NO ROUTE BEHIND ONE.** Enumerated 2026-12-15,
one hour after `r249` added `probation_end_date` and `dues_card_signed_date`:
the only routes that write a `PayrollReportEmployee` are `new-people` (which
admits somebody and needs held hours for them in a specific week),
`employees/{id}/status` (payroll status only) and the vacation routes.
**Nothing could set a probation end date, a dues card, an initiation fee, or
change `is_union_member` on a person already on the roster.** The column
shipped with no way to fill it — CLAUDE.md §11's complete-machinery-behind-an-
unprovisioned-entrance, in a migration an hour old.

⚠️ **AND CARD 3 CANNOT DO IT EITHER, FOR A REASON THAT IS CIRCULAR.**
`register_people` fills `is_union_member` UPWARD ONLY, from the register's own
`Union` deductions — so it can mark a member who has paid dues and can never
mark one who has not. Davis has not, because he is on probation. The one fact
that would let the rule start his dues is the one fact the register cannot
supply until the dues have started.

### What this records, and what each absence means

    is_union_member        required; a recorded False, not an absence
    union_join_date        NULL = not established, and does not block dues
    probation_end_date     NULL = not established, and does not block dues
    dues_card_signed_date  NULL = not established, and does not block dues
    initiation_fee_due     required; whether the $10 is owed on the first
                           week that produces dues

⚠️ **CLEARING A DATE IS A REAL EDIT AND IS DISTINGUISHED FROM NOT MENTIONING
IT.** A caller that omits a field leaves it alone; a caller that sends an empty
value sets it back to NULL. Collapsing the two would make "I did not touch the
dues card" and "there is no dues card" the same request, and only one of them
is ever what somebody meant.

⚠️ **EVERY CHANGE IS AUDITED WITH ITS BEFORE AND AFTER**, because this is the
record that decides whether a person is charged union dues. The route does the
logging; this module returns both halves so it can.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.models.payroll_report import PayrollReportEmployee

#: ⚠️ The fields this may write, named once. A field absent from here cannot be
#: set through this path at all, which is the point: `payroll_status` has its
#: own route and its own history, and two ways to write one column is how the
#: two disagree.
FIELDS = ("is_union_member", "union_join_date", "probation_end_date",
          "dues_card_signed_date", "initiation_fee_due")

#: The subset that is a date, and may be cleared back to NULL.
DATE_FIELDS = ("union_join_date", "probation_end_date", "dues_card_signed_date")


class UnionMembershipError(ValueError):
    """A refusal with a sentence in it."""


@dataclass(frozen=True)
class Change:
    """What moved. Empty `changes` is a real answer: nothing was different."""

    employee_id: str
    changes: dict[str, dict]      # field -> {"before": ..., "after": ...}

    @property
    def moved(self) -> tuple[str, ...]:
        return tuple(self.changes)


def _as_value(v):
    return v.isoformat() if isinstance(v, date) else v


def set_membership(db: Session, *, employee: PayrollReportEmployee,
                   updates: dict) -> Change:
    """Apply `updates` to one roster row and report what moved.

    `updates` holds only the fields the caller MEANT to set — an absent key is
    left alone, and a key whose value is None clears that date.
    """
    unknown = sorted(set(updates) - set(FIELDS))
    if unknown:
        raise UnionMembershipError(
            f"this route does not set {unknown}; it writes {list(FIELDS)}. "
            f"`payroll_status` has its own route and its own history — two "
            f"ways to write one column is how the two come to disagree."
        )

    changes: dict[str, dict] = {}
    for field, after in updates.items():
        if field not in DATE_FIELDS and after is None:
            raise UnionMembershipError(
                f"{field} cannot be cleared: it is a recorded true or false, "
                f"not a date that may be unknown."
            )
        before = getattr(employee, field)
        if before == after:
            continue
        setattr(employee, field, after)
        changes[field] = {"before": _as_value(before), "after": _as_value(after)}

    # ⚠️ **A PROBATION END WITH NO MEMBERSHIP IS ACCEPTED AND REPORTED, NOT
    # REFUSED.** It is how a union hire is recorded before the register has
    # ever seen a dues deduction for them — Davis's exact case — and refusing
    # it would leave the only ordering that works being membership first. The
    # reading is `dues_eligibility`'s: not a member, so no dues, whatever the
    # probation date says.
    db.flush()
    return Change(employee_id=employee.id, changes=changes)


def shape(employee: PayrollReportEmployee) -> dict:
    """What the pane reads back. ⚠️ NULLs are served as null, not as blanks or
    as "none recorded" — the screen says what an absence means, and a value
    that arrives pre-worded cannot be told apart from a recorded one."""
    return {
        "employee_id": employee.id,
        "file_number": employee.payentry_file_number,
        "display_name": employee.display_name,
        "is_union_member": bool(employee.is_union_member),
        "union_join_date": _as_value(employee.union_join_date),
        "probation_end_date": _as_value(employee.probation_end_date),
        "dues_card_signed_date": _as_value(employee.dues_card_signed_date),
        "initiation_fee_due": bool(employee.initiation_fee_due),
        "initiation_fee_paid_date": _as_value(employee.initiation_fee_paid_date),
    }


__all__ = ["Change", "DATE_FIELDS", "FIELDS", "UnionMembershipError",
           "set_membership", "shape"]
