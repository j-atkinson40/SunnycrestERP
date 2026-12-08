"""Answering payroll questions: who may be asked, and what they are shown.

James, 2026-12-08: *"New permission `payroll.hours_answer`: answer payroll
questions and see hours and punches for the people in questions put to you.
Never rates, wages, dues, deductions or totals. The server leaves pay out of
every response it sends to this permission; hiding fields in the UI isn't
enough."*

### The shape, and why it is two things rather than one

    payroll.hours_answer   the CAPABILITY — may be asked at all
    payroll_question_grants the SCOPE      — whose hours, which week

Separating them is what makes the permission safe to hand out. `payroll.view`
is one key that opens the whole week; this one opens nothing until somebody is
asked, and then opens one person's week. A holder with no open grant is refused
every person, which is the state the tenant is in the moment the permission is
granted and until a question exists.

### Pay is left out BY CONSTRUCTION, and then checked

Two mechanisms, deliberately both:

  1. **The answerer reaches a different endpoint.** `/hours-answer/...` serves
     `week_focus.timecard_pane`, which has never carried a rate or a dues
     figure — days, hours, punch counts and a location boolean. The rich panes
     (`member`, `union-dues`) and the Focus stay on `payroll.view` and an
     `hours_answer` holder is refused them outright. So "leaves pay out of every
     response it sends to this permission" is satisfied by WHICH responses it
     can send, not by editing a rich one on the way past.

  2. **`assert_pay_free` re-derives it from the bytes.** A payload about to go
     to an answerer is scanned for pay-bearing key names and the request is
     REFUSED rather than trimmed if one appears. Trimming would make a future
     leak invisible; refusing makes it loud. This is the guard against the thing
     mechanism 1 cannot see — somebody adding `dues` to `timecard_pane` for a
     good reason in six months.

⚠️ **THE SCAN IS A DENY-LIST AND A DENY-LIST CANNOT BE COMPLETE.** It is here as
a second opinion on an allow-listed surface, not as the surface's safety. A key
called `the_number` would pass it. The thing that actually holds is (1): the
answerer can only reach a pane built to be pay-free. If a future change gives an
answerer a richer endpoint, (2) will not save it.

⚠️ **"TOTALS" MEANS PAY TOTALS.** James's wording was "Never rates, wages, dues,
deductions or totals", and `timecard_pane` carries `total_hours`,
`total_parsed` and `total_corrected` — which are hours, and are the whole reason
Tom is being shown the pane. So `total` is NOT a banned token; `wage`, `dues`,
`rate`, `amount` and the rest are. Read the other way the permission would show
a man nothing.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_question_grant import PayrollQuestionGrant

#: The permission key. Single producer: the registry, the route and the tests
#: all import this rather than spelling the string again.
HOURS_ANSWER = "payroll.hours_answer"

#: Where the default person lives. `Company.settings_json` via
#: `get_setting`/`set_setting` — that column is **text, not JSONB** (CLAUDE.md
#: §4); do not write JSONB operators against it.
#:
#: Absent or empty means NOBODY IS SET, which is a real configuration rather
#: than a gap: James, 2026-12-08 — *"Empty means Susan has to pick each time."*
HOURS_QUESTIONS_TO = "payroll_hours_questions_to"


# ─────────────────────────────────────────────────── the default person


def default_answerer_id(company) -> str | None:
    """The user id questions go to by default, or None when nobody is set."""
    raw = company.get_setting(HOURS_QUESTIONS_TO, None)
    if not isinstance(raw, str) or not raw.strip():
        return None
    return raw.strip()


def set_default_answerer(company, user_id: str | None) -> None:
    """Set or clear the default person.

    ⚠️ Clearing writes the empty string rather than removing the key, so "an
    admin decided nobody" and "this tenant has never been configured" read the
    same to `default_answerer_id` — which is correct here, because both mean
    Susan picks each time, and there is no third behaviour to distinguish. This
    is deliberately NOT the payroll data switch's three-state treatment, where
    absent and false differ.
    """
    company.set_setting(HOURS_QUESTIONS_TO, (user_id or "").strip())


# ─────────────────────────────────────────────────────────── the scope


def open_grants(db: Session, *, tenant_id: str, user_id: str) -> list[PayrollQuestionGrant]:
    """Every live grant this user holds. Ordered oldest first."""
    return list(db.execute(
        select(PayrollQuestionGrant)
        .where(PayrollQuestionGrant.tenant_id == tenant_id)
        .where(PayrollQuestionGrant.user_id == user_id)
        .where(PayrollQuestionGrant.revoked_at.is_(None))
        .order_by(PayrollQuestionGrant.granted_at)
    ).scalars().all())


def may_see(db: Session, *, tenant_id: str, user_id: str, emp_id: str,
            week_end_date: date) -> bool:
    """Is there an OPEN grant for exactly this user, person and week?

    ⚠️ **ALL FOUR, AND THE WEEK IS THE ONE THAT GETS DROPPED.** A grant about
    Staring's week 49 must not open Staring's week 48: the question Susan asked
    was about one week's hours, and last week's are a separate fact she did not
    ask about. The partial index is on all four for the same reason.
    """
    return db.execute(
        select(PayrollQuestionGrant.id)
        .where(PayrollQuestionGrant.tenant_id == tenant_id)
        .where(PayrollQuestionGrant.user_id == user_id)
        .where(PayrollQuestionGrant.emp_id == emp_id)
        .where(PayrollQuestionGrant.week_end_date == week_end_date)
        .where(PayrollQuestionGrant.revoked_at.is_(None))
        .limit(1)
    ).first() is not None


def grant(db: Session, *, tenant_id: str, user_id: str, emp_id: str,
          week_end_date: date, question_id: str | None = None,
          granted_by_user_id: str | None = None) -> PayrollQuestionGrant:
    """Open a grant. Does not commit.

    ⚠️ **NO PRODUCTION CALLER IN PR A. PR B's ask endpoint is the caller**, one
    row per question — see `app/models/payroll_question_grant.py`. The
    declaration is the only thing separating this from a function that quietly
    does nothing, so it is written here as well as there.

    Idempotent on the open row: asking the same person about the same person's
    same week twice reuses the grant rather than stacking two, so revoking once
    really closes it. ⚠️ That matters more than it looks — two open rows and one
    revocation would leave access open with the question closed.
    """
    existing = db.execute(
        select(PayrollQuestionGrant)
        .where(PayrollQuestionGrant.tenant_id == tenant_id)
        .where(PayrollQuestionGrant.user_id == user_id)
        .where(PayrollQuestionGrant.emp_id == emp_id)
        .where(PayrollQuestionGrant.week_end_date == week_end_date)
        .where(PayrollQuestionGrant.revoked_at.is_(None))
        .limit(1)
    ).scalars().first()
    if existing is not None:
        if question_id and not existing.question_id:
            existing.question_id = question_id
        return existing

    row = PayrollQuestionGrant(
        tenant_id=tenant_id, user_id=user_id, emp_id=emp_id,
        week_end_date=week_end_date, question_id=question_id,
        granted_by_user_id=granted_by_user_id,
    )
    db.add(row)
    db.flush()
    return row


def revoke(db: Session, *, tenant_id: str, question_id: str) -> int:
    """Close every open grant belonging to one question. Does not commit.

    Returns how many rows it closed — a NUMBER rather than a boolean, because
    "closed 0" and "closed 1" are the difference between a question that had no
    grant and one that did, and a status cannot say which (CLAUDE.md §11).
    """
    rows = db.execute(
        select(PayrollQuestionGrant)
        .where(PayrollQuestionGrant.tenant_id == tenant_id)
        .where(PayrollQuestionGrant.question_id == question_id)
        .where(PayrollQuestionGrant.revoked_at.is_(None))
    ).scalars().all()
    now = datetime.now(timezone.utc)
    for r in rows:
        r.revoked_at = now
    return len(rows)


# ──────────────────────────────────────────────── pay out of the payload


#: Key-name fragments that mean money. Matched case-insensitively anywhere in a
#: key, so `ot_rate_used`, `dues_wage` and `total_dues` are all caught.
#:
#: ⚠️ `total` IS ABSENT ON PURPOSE — see the module docstring. `pay` is absent
#: too: `pay_type` is the hours category (REG / OT / VAC / SICK), which is the
#: label on the hours Tom is being shown.
PAY_BEARING_FRAGMENTS: tuple[str, ...] = (
    "rate",
    "amount",
    "wage",
    "dues",
    "deduction",
    "gross",
    "earnings",
    "salary",
    "fee",
    "dollar",
    "remittance",
)


class PayLeak(AssertionError):
    """A payload bound for an answerer carried a pay-bearing key."""


def pay_bearing_keys(payload) -> list[str]:
    """Every pay-bearing key in `payload`, at any depth, as dotted paths.

    Walks dicts and lists. A list index is rendered as `[]` rather than its
    position, so one offending key in a 25-row list reports once instead of 25
    times — the reader needs the field, not the row.
    """
    found: list[str] = []
    seen: set[str] = set()

    def walk(node, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                here = f"{path}.{key}" if path else str(key)
                low = str(key).lower()
                if any(f in low for f in PAY_BEARING_FRAGMENTS):
                    if here not in seen:
                        seen.add(here)
                        found.append(here)
                walk(value, here)
        elif isinstance(node, (list, tuple)):
            for item in node:
                walk(item, f"{path}[]")

    walk(payload, "")
    return found


def assert_pay_free(payload, *, where: str):
    """Return `payload` if it carries no pay, raise `PayLeak` if it does.

    ⚠️ **REFUSES, DOES NOT TRIM.** Stripping the offending keys would serve a
    correct-looking response and leave nothing to notice; raising turns a
    future leak into a 500 on the answerer's screen and a line in the log. A
    loud failure is the one that gets fixed (CLAUDE.md §11, "a fix that converts
    a loud failure into a quiet one is a regression").
    """
    leaks = pay_bearing_keys(payload)
    if leaks:
        raise PayLeak(
            f"{where} would have sent pay to a payroll.hours_answer holder: "
            f"{', '.join(leaks)}. This permission sees hours and punches only."
        )
    return payload


# ──────────────────────────────────────────── who could be asked at all


def answerable_users(db: Session, tenant_id: str) -> list[dict]:
    """Every ACTIVE user of the tenant, and whether they hold the permission.

    James, 2026-12-08: *"A one-off 'ask someone else' may pick any active
    user."* So the list is not filtered to permission-holders — Susan may pick
    anyone, and asking is what grants the scope. `can_answer` is reported
    alongside each name so the setup card can say "Tom cannot answer yet" rather
    than silently routing questions into a hole.

    ⚠️ **ONE `user_has_permission` CALL PER USER, NOT A SECOND RESOLVER.**
    Reimplementing role-permissions + overrides here to do it in one query would
    be a second implementation of the thing that decides access, and the two
    would disagree the first time either changed. The cost is a few queries per
    user against a tenant with tens of users, paid on an admin settings read.
    """
    from app.models.user import User
    from app.services.permission_service import user_has_permission

    users = list(db.execute(
        select(User)
        .where(User.company_id == tenant_id)
        .where(User.is_active.is_(True))
        .order_by(User.first_name, User.last_name)
    ).scalars().all())
    return [
        {
            "user_id": u.id,
            "name": f"{u.first_name} {u.last_name}".strip() or u.email,
            "email": u.email,
            "can_answer": user_has_permission(u, db, HOURS_ANSWER),
        }
        for u in users
    ]
