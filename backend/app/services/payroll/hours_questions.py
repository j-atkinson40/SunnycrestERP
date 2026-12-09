"""Susan asks about a finding; somebody in the yard answers it.

James, 2026-12-08. The weekly Focus already shows what Opas flagged and lets
Susan decide; what it could not do was ASK the one person who knows. Tom is in
the yard and saw who left early. The question carries Opas's plain sentence, the
"why Opas thinks so" lines, and that person's day — hours and punches, never
pay.

### Asking is what opens the door

    ask()      writes the question AND the grant   (PR A's declared caller)
    answer()   records the answer AND revokes it
    pass_to()  re-points the question, moves the grant with it

⚠️ **THE GRANT NEVER OUTLIVES THE QUESTION.** Every path that closes a question
revokes in the same transaction. A question closed with a grant left open would
leave somebody able to read a man's week for no stated reason — which is the
whole thing `payroll.hours_answer` was split into capability-and-scope to
prevent.

### The numbered answers are per finding, and some findings have none

⚠️ **NOT EVERY FINDING IS ANSWERABLE BY A YARD FOREMAN, AND PRETENDING
OTHERWISE WOULD BE WORSE THAN OFFERING NOTHING.** "The OT rate is not 1.5x" and
"the export has columns the mapping does not name" are Susan's problems and an
admin's; numbered options for them would invite Tom to answer a question he
cannot know the answer to, and his answer would carry his authority.

James's sentence was *"every finding gets an 'Ask' answer"*, and it does — the
button is on every finding. What varies is the OPTIONS: a finding with nothing
a foreman can usefully pick offers "Something else…" alone. Read the other way
the feature would collect confident wrong answers about payroll arithmetic.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_hours_question import OPEN, PayrollHoursQuestion
from app.services.payroll import hours_answer


@dataclass(frozen=True)
class AnswerOption:
    """One numbered answer, and what it means for the week.

    `effect` is the sentence Susan reads in her Focus when the answer comes
    back — not a code the system acts on. ⚠️ **NOTHING IN THIS MODULE CHANGES
    HOURS.** An answer is testimony; the correction is Susan's to enter, with
    `payroll.approve`, through the path that already audits it. Tom saying "pay
    to shift end" must not silently write hours.
    """

    option_id: str
    label: str
    effect: str


#: Keyed by finding code. ⚠️ **A DECLARED SET, AND AN UNKNOWN CODE GETS FREE
#: TEXT RATHER THAN A GUESS.** A finding this module has not been taught still
#: gets asked — it just gets no numbered options, which is honest about what we
#: know how to offer.
ANSWER_OPTIONS: dict[str, tuple[AnswerOption, ...]] = {
    # The brief's own worked example.
    "clustered_early_departure": (
        AnswerOption("let_go_early", "They were let go early",
                     "Pay to the end of the shift."),
        AnswerOption("left_on_their_own", "They left on their own",
                     "Pay as punched."),
        AnswerOption("sent_home", "Weather or a breakdown sent everyone home",
                     "Pay to the end of the shift."),
    ),
    "early_clock_in": (
        AnswerOption("started_early", "They started early, with my say-so",
                     "Pay from the punch."),
        AnswerOption("clocked_early_started_on_time",
                     "They clocked in early but started on time",
                     "Pay from the shift start."),
    ),
    "unpaired_punch": (
        AnswerOption("worked_full_shift", "They worked the full shift",
                     "Pay to the end of the shift."),
        AnswerOption("left_early", "They left early — I'll say when below",
                     "Susan enters the time as a correction."),
        AnswerOption("never_worked", "They did not work that day",
                     "No hours for that day."),
    ),
    "saturday_overtime_worked": (
        AnswerOption("yes_worked_saturday", "Yes, they worked Saturday",
                     "The Saturday hours stand."),
        AnswerOption("not_right", "No — that is not right",
                     "Susan checks the punch file."),
    ),
    "configured_member_missing_from_export": (
        AnswerOption("did_not_work", "They did not work this week",
                     "No hours are owed."),
        AnswerOption("off_sick", "They were off sick", "Susan records sick time."),
        AnswerOption("on_vacation", "They were on vacation",
                     "Susan records vacation."),
        AnswerOption("should_have_hours", "They worked — something is wrong",
                     "Susan chases the missing hours."),
    ),
}

#: ⚠️ **THESE FINDINGS DELIBERATELY HAVE NO NUMBERED OPTIONS**, and the set is
#: written down rather than left as "whatever is not in the dict above" so the
#: omission reads as a decision. Each is about payroll arithmetic or the import
#: itself; none is answerable from the yard.
NO_OPTIONS_BY_DESIGN = frozenset({
    "zero_hours_with_pay",
    "missing_rate",
    "ot_rate_not_one_and_a_half",
    "in_export_not_configured",
    "unmapped_export_columns",
})

#: Free text is always available, whatever the finding.
SOMETHING_ELSE = "something_else"


def options_for(finding_code: str) -> list[dict]:
    """The numbered answers for a finding, as the item renders them."""
    return [
        {"option_id": o.option_id, "label": o.label, "effect": o.effect}
        for o in ANSWER_OPTIONS.get(finding_code, ())
    ]


class QuestionError(ValueError):
    """A question this module refuses to create, answer or hand on."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ───────────────────────────────────────────────────────────── asking


def ask(db: Session, *, tenant_id: str, week_end_date: date, finding_key: str,
        finding_code: str, question_text: str, why_lines: list[str],
        emp_id: str | None, asked_by_user_id: str,
        asked_of_user_id: str) -> PayrollHoursQuestion:
    """Put one finding to one person, and open their view of that week.

    ⚠️ **THIS IS THE CALLER PR A DECLARED AND DID NOT HAVE.**
    `test_NOTHING_IN_PRODUCTION_GRANTS_A_QUESTION_YET` is deleted in the same
    commit — the marker has done its job rather than being quietly outlived.

    Does not commit: the question and the grant land together or not at all.
    """
    if not question_text.strip():
        raise QuestionError("A question needs Opas's sentence to carry.")

    existing = db.execute(
        select(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.week_end_date == week_end_date)
        .where(PayrollHoursQuestion.finding_key == finding_key)
        .where(PayrollHoursQuestion.status == OPEN)
        .limit(1)
    ).scalars().first()
    if existing is not None:
        # ⚠️ REFUSED, NOT SILENTLY REUSED. "It is already with Tom" is
        # something Susan needs told; returning the existing row would look
        # like her second Ask went to the person she just picked.
        raise QuestionError(
            "That question is already open with somebody. Withdraw it first "
            "to ask a different person.")

    row = PayrollHoursQuestion(
        tenant_id=tenant_id, week_end_date=week_end_date,
        emp_id=emp_id, finding_key=finding_key, finding_code=finding_code,
        question_text=question_text.strip(), why_lines=list(why_lines or ()),
        asked_by_user_id=asked_by_user_id, asked_of_user_id=asked_of_user_id,
        status=OPEN,
    )
    db.add(row)
    db.flush()

    # ⚠️ Only when the question names a person. A week-level finding opens
    # nobody's week — there is no "their hours" to show.
    if emp_id:
        hours_answer.grant(
            db, tenant_id=tenant_id, user_id=asked_of_user_id, emp_id=emp_id,
            week_end_date=week_end_date, question_id=row.id,
            granted_by_user_id=asked_by_user_id,
        )
    return row


# ──────────────────────────────────────────────────────────── answering


def answer(db: Session, *, tenant_id: str, question_id: str, user_id: str,
           option_id: str | None, text: str | None) -> PayrollHoursQuestion:
    """Record the answer and close the door behind it. Does not commit."""
    row = _open_question_of(db, tenant_id=tenant_id, question_id=question_id,
                            user_id=user_id)

    chosen = None
    if option_id and option_id != SOMETHING_ELSE:
        chosen = next((o for o in ANSWER_OPTIONS.get(row.finding_code, ())
                       if o.option_id == option_id), None)
        if chosen is None:
            # ⚠️ Refused rather than stored. An option id that is not one of
            # this finding's renders as nothing on Susan's side, which is a
            # silent loss of somebody's answer.
            raise QuestionError(
                "That is not one of the answers offered for this question.")

    free = (text or "").strip()
    if chosen is None and not free:
        raise QuestionError(
            "Pick one of the answers, or say what happened in your own words.")

    row.answer_option_id = chosen.option_id if chosen else None
    row.answer_text = free or None
    row.answered_by_user_id = user_id
    row.answered_at = _now()
    row.status = "answered"

    _close_grants(db, tenant_id=tenant_id, question_id=row.id)
    return row


def pass_to(db: Session, *, tenant_id: str, question_id: str, user_id: str,
            to_user_id: str) -> PayrollHoursQuestion:
    """Hand the question on. The grant follows it. Does not commit.

    ⚠️ **THE OLD GRANT IS REVOKED BEFORE THE NEW ONE IS OPENED.** Passing a
    question must not leave the previous person able to read that week — they
    were asked and are no longer being asked. Order matters only for
    readability here (the two touch different rows), and it is written in the
    order a reader would check.
    """
    row = _open_question_of(db, tenant_id=tenant_id, question_id=question_id,
                            user_id=user_id)
    if to_user_id == row.asked_of_user_id:
        raise QuestionError("That question is already with that person.")

    _close_grants(db, tenant_id=tenant_id, question_id=row.id)
    row.passed_from_user_id = row.asked_of_user_id
    row.asked_of_user_id = to_user_id
    row.asked_at = _now()
    if row.emp_id:
        hours_answer.grant(
            db, tenant_id=tenant_id, user_id=to_user_id, emp_id=row.emp_id,
            week_end_date=row.week_end_date, question_id=row.id,
            granted_by_user_id=user_id,
        )
    return row


def withdraw(db: Session, *, tenant_id: str, question_id: str,
             status: str = "withdrawn") -> PayrollHoursQuestion:
    """Take a question back, or return it unanswered. Does not commit.

    `status` distinguishes Susan withdrawing it from PR C's Wednesday deadline
    returning it to her — the same close, two different reasons, and a reader
    asking *why is this unanswered* needs them apart.
    """
    if status not in ("withdrawn", "returned"):
        raise QuestionError(f"Not a way to close a question: {status!r}")
    row = db.execute(
        select(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.id == question_id)
        .limit(1)
    ).scalars().first()
    if row is None:
        raise QuestionError("No such question.")
    if row.status != OPEN:
        raise QuestionError("That question is already closed.")
    row.status = status
    _close_grants(db, tenant_id=tenant_id, question_id=row.id)
    return row


def _open_question_of(db: Session, *, tenant_id: str, question_id: str,
                      user_id: str) -> PayrollHoursQuestion:
    """The open question with this id that is WITH this user, or refuse.

    ⚠️ **ALL THREE IN THE QUERY, NOT CHECKED AFTERWARDS.** Tenant, id and
    whose question it is. Answering somebody else's question is the shape this
    forbids, and a post-hoc check is one `return` away from being skipped.
    """
    row = db.execute(
        select(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.id == question_id)
        .where(PayrollHoursQuestion.asked_of_user_id == user_id)
        .where(PayrollHoursQuestion.status == OPEN)
        .limit(1)
    ).scalars().first()
    if row is None:
        raise QuestionError(
            "That question is not open with you. It may have been answered, "
            "withdrawn, or passed to somebody else.")
    return row


def _close_grants(db: Session, *, tenant_id: str, question_id: str) -> int:
    return hours_answer.revoke(db, tenant_id=tenant_id, question_id=question_id)


# ────────────────────────────────────────────────────────────── reading


def open_for_user(db: Session, *, tenant_id: str, user_id: str) -> list[dict]:
    """Everything waiting on this person, oldest first.

    Oldest first on purpose: a list that put the newest at the top would bury
    the question that has been waiting longest, which is the one Susan is about
    to chase.
    """
    rows = db.execute(
        select(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.asked_of_user_id == user_id)
        .where(PayrollHoursQuestion.status == OPEN)
        .order_by(PayrollHoursQuestion.asked_at)
    ).scalars().all()
    return [_shape(db, r, tenant_id=tenant_id) for r in rows]


def for_week(db: Session, *, tenant_id: str, week_end_date: date) -> list[dict]:
    """Every question about this week, in any state — Susan's side."""
    rows = db.execute(
        select(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.week_end_date == week_end_date)
        .order_by(PayrollHoursQuestion.asked_at)
    ).scalars().all()
    return [_shape(db, r, tenant_id=tenant_id) for r in rows]


def _display_name(db: Session, user_id: str | None) -> str | None:
    if not user_id:
        return None
    from app.models.user import User
    u = db.get(User, user_id)
    if u is None:
        return None
    return f"{u.first_name} {u.last_name}".strip() or u.email


def _person_name(db: Session, tenant_id: str, emp_id: str | None) -> str | None:
    if not emp_id:
        return None
    from app.models.payroll_report import PayrollReportEmployee
    emp = db.execute(
        select(PayrollReportEmployee)
        .where(PayrollReportEmployee.tenant_id == tenant_id)
        .where(PayrollReportEmployee.payentry_file_number == emp_id)
        .limit(1)
    ).scalars().first()
    # The file number when the roster has no name: a blank reads as a bug, the
    # number reads as somebody the roster has not been told about.
    return (emp.display_name if emp else None) or emp_id


def _week_id(db: Session, tenant_id: str, week_end_date: date) -> str | None:
    """The week row for this end date, or None if it has been removed.

    None rather than an empty string: "there is no week" and "the week id is
    blank" must not render the same, and the page hides the timecard button on
    None rather than wiring it to nothing.
    """
    from app.models.payroll_report import PayrollWeek

    return db.execute(
        select(PayrollWeek.id)
        .where(PayrollWeek.tenant_id == tenant_id)
        .where(PayrollWeek.week_end_date == week_end_date)
        .limit(1)
    ).scalar()


def _shape(db: Session, row: PayrollHoursQuestion, *, tenant_id: str) -> dict:
    chosen = None
    if row.answer_option_id:
        chosen = next((o for o in ANSWER_OPTIONS.get(row.finding_code, ())
                       if o.option_id == row.answer_option_id), None)
    return {
        "id": row.id,
        # ⚠️ **THE WEEK ID AS WELL AS THE DATE.** The answerer's timecard route
        # is keyed on the week id; a question carries the week's END DATE
        # because that is what a grant is scoped by. Without this the page
        # would have to guess, and the first draft of it did — it cast the
        # shape and fell back to an empty string, which renders as a broken
        # button rather than an absent one.
        "week_id": _week_id(db, tenant_id, row.week_end_date),
        "week_end_date": row.week_end_date.isoformat(),
        "emp_id": row.emp_id,
        "person": _person_name(db, tenant_id, row.emp_id),
        "finding_key": row.finding_key,
        "finding_code": row.finding_code,
        "question": row.question_text,
        "why": list(row.why_lines or ()),
        "options": options_for(row.finding_code),
        # ⚠️ Said rather than implied by an empty list. "We have no numbered
        # answers for this kind" and "somebody forgot to add them" render the
        # same otherwise.
        "options_absent_by_design": row.finding_code in NO_OPTIONS_BY_DESIGN,
        "asked_by": _display_name(db, row.asked_by_user_id),
        "asked_at": row.asked_at.isoformat() if row.asked_at else None,
        "asked_of": _display_name(db, row.asked_of_user_id),
        "asked_of_user_id": row.asked_of_user_id,
        "passed_from": _display_name(db, row.passed_from_user_id),
        "status": row.status,
        "answer_option_id": row.answer_option_id,
        "answer_label": chosen.label if chosen else None,
        "answer_effect": chosen.effect if chosen else None,
        "answer_text": row.answer_text,
        "answered_by": _display_name(db, row.answered_by_user_id),
        "answered_at": row.answered_at.isoformat() if row.answered_at else None,
    }
