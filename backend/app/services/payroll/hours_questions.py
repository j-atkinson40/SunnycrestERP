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

from sqlalchemy import func, select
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
    #: ⚠️ **TRUE ONLY WHERE THE ANSWER PLAINLY MEANS "NOTHING TO CHANGE".**
    #: When it is, Susan's Focus offers a one-press decision labelled with
    #: Tom's words — "Tom: they left on their own" — and records `settled`
    #: with his sentence as the note.
    #:
    #: When it is FALSE the answer still comes back and is still shown; it just
    #: does not get a button. "Pay to the end of the shift" means somebody has
    #: to enter hours, and a decision recorded without that correction would
    #: say the week was settled when it was not.
    #:
    #: ⚠️ **THE FALSE CASES ARE FALSE BECAUSE I WOULD BE INVENTING PAYROLL
    #: SEMANTICS, NOT BECAUSE THEY ARE UNIMPORTANT.** Whether "clocked in early
    #: but started on time" needs a correction depends on what Payentry's
    #: export already contains, which nobody has told me. Leaving those to
    #: Susan is the honest default; narrowing it later is a ruling, not a
    #: refactor.
    settles: bool = False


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
                     "Pay as punched.", settles=True),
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
                     "The Saturday hours stand.", settles=True),
        AnswerOption("not_right", "No — that is not right",
                     "Susan checks the punch file."),
    ),
    "configured_member_missing_from_export": (
        AnswerOption("did_not_work", "They did not work this week",
                     "No hours are owed.", settles=True),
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
    # ⚠️ Payentry's split disagreeing with the department's rule is Susan's
    # problem and an accountant's. A foreman cannot know which of the two is
    # right, and a numbered answer would collect his authority for a guess.
    "correction_day_changed_in_reimport",
    "payentry_split_differs",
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
        {"option_id": o.option_id, "label": o.label, "effect": o.effect,
         "settles": o.settles}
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


def open_count_for_user(db: Session, *, tenant_id: str, user_id: str) -> int:
    """How many questions are waiting on this person. A COUNT, not a list.

    Opas's "Questions for me" entry shows this number in its hint, and it is a
    hint — it must not pay for `_shape`, which reads an employee name per row
    to build a sentence nobody is going to read here.

    ⚠️ **A SECOND QUERY WITH THE SAME THREE PREDICATES IS A SECOND THING TO
    KEEP IN STEP**, which is how a count and a list come to disagree about the
    same question. `test_the_count_and_the_list_agree` pins them together, so
    a predicate added to one and not the other fails rather than drifts.
    """
    return db.execute(
        select(func.count())
        .select_from(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.asked_of_user_id == user_id)
        .where(PayrollHoursQuestion.status == OPEN)
    ).scalar_one()


def one(db: Session, *, tenant_id: str, question_id: str) -> dict | None:
    """One question, shaped as the Focus renders it, or None.

    ⚠️ **THROUGH `_shape`, NOT A SECOND SHAPING.** The computed correction is
    derived from the question's shape — `finding_key`, `answer_option_id`,
    `answer_label`, `answered_by` — so the press has to read exactly what Susan
    read. A hand-built dict at the call site would be a second answer to "what
    is a question" and would drift from this one.
    """
    row = db.execute(
        select(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.id == question_id)
        .limit(1)
    ).scalars().first()
    return None if row is None else _shape(db, row, tenant_id=tenant_id)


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
        # ⚠️ **WHAT SUSAN'S FOCUS OFFERS, DECIDED HERE AND NOT IN THE PAGE.**
        # `settles` true -> a one-press decision labelled with his words.
        # False, or a free-text answer -> his words are shown and she picks
        # from the ordinary list. The page must not re-derive this from the
        # option id; two copies of "which answers settle" would disagree.
        "answer_settles": bool(chosen and chosen.settles),
        "decision_label": (
            f"{_display_name(db, row.answered_by_user_id)}: {chosen.label.lower()}"
            if chosen and chosen.settles and row.answered_by_user_id else None
        ),
        "answer_text": row.answer_text,
        "answered_by": _display_name(db, row.answered_by_user_id),
        "answered_at": row.answered_at.isoformat() if row.answered_at else None,
    }


# ──────────────────────────── the two deadlines (PR C)


def reminder_due_at(week_end_date: date, rules=None) -> datetime:
    """Tuesday 12:00 after the week ended — when the answerer gets a nudge."""
    from app.services.payroll.rules import DEFAULT_RULES
    from app.services.payroll.week_calendar import question_deadline_at

    r = rules or DEFAULT_RULES
    return question_deadline_at(week_end_date, weekday=r.question_reminder_weekday,
                                at=r.question_reminder_time)


def return_due_at(week_end_date: date, rules=None) -> datetime:
    """Wednesday 09:00 after the week ended — when it goes back to Susan."""
    from app.services.payroll.rules import DEFAULT_RULES
    from app.services.payroll.week_calendar import question_deadline_at

    r = rules or DEFAULT_RULES
    return question_deadline_at(week_end_date, weekday=r.question_return_weekday,
                                at=r.question_return_time)


def _as_naive_local(when: datetime) -> datetime:
    """Strip tzinfo for comparison against the rules' naive wall-clock times.

    ⚠️ **THE DEADLINES ARE WALL-CLOCK, NOT INSTANTS.** "Wednesday 09:00" means
    nine in the morning where the plant is, and `question_deadline_at` returns
    a naive datetime because the rule has no timezone in it. Comparing an
    aware `now` against it raises; comparing a UTC `now` against it is worse —
    it would silently fire four or five hours early depending on the season.
    The caller converts to tenant-local first and this only drops the marker.
    """
    return when.replace(tzinfo=None) if when.tzinfo is not None else when


def overdue_for_return(db: Session, *, tenant_id: str,
                       now_local: datetime) -> list[PayrollHoursQuestion]:
    """Open questions whose Wednesday 09:00 has passed, oldest week first.

    ⚠️ **BOUNDED BY THE DEADLINE, NOT BY AGE.** A question asked about an old
    week is overdue the moment that week's Wednesday passes, however recently
    it was asked — the deadline belongs to the WEEK, not to the asking.
    """
    naive = _as_naive_local(now_local)
    rows = db.execute(
        select(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.status == OPEN)
        .order_by(PayrollHoursQuestion.week_end_date,
                  PayrollHoursQuestion.asked_at)
    ).scalars().all()
    return [r for r in rows if return_due_at(r.week_end_date) <= naive]


def needs_reminder(db: Session, *, tenant_id: str, user_id: str,
                   now_local: datetime) -> list[PayrollHoursQuestion]:
    """This person's open questions past Tuesday 12:00 and not yet returned.

    ⚠️ **AND NOT YET PAST WEDNESDAY EITHER.** Once a question has returned to
    Susan it is no longer the answerer's to do anything about, and a nudge
    about it would send him to a page where it is gone. The window is
    [reminder, return).
    """
    naive = _as_naive_local(now_local)
    rows = db.execute(
        select(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.asked_of_user_id == user_id)
        .where(PayrollHoursQuestion.status == OPEN)
        .order_by(PayrollHoursQuestion.week_end_date)
    ).scalars().all()
    return [
        r for r in rows
        if reminder_due_at(r.week_end_date) <= naive < return_due_at(r.week_end_date)
    ]


def return_unanswered(db: Session, *, tenant_id: str,
                      now_local: datetime) -> list[PayrollHoursQuestion]:
    """Hand every overdue question back to Susan. Does not commit.

    ⚠️ **`returned`, NOT `withdrawn`.** Both close a question and revoke its
    grant; they answer different questions afterwards. "Nobody answered in
    time" and "Susan took it back" are different facts about the same row, and
    the note says a different sentence for each.
    """
    out = []
    for row in overdue_for_return(db, tenant_id=tenant_id, now_local=now_local):
        row.status = "returned"
        _close_grants(db, tenant_id=tenant_id, question_id=row.id)
        out.append(row)
    return out


def waiting_on(db: Session, *, tenant_id: str) -> list[dict]:
    """Who is being waited on, and for how many questions — Susan's line.

    Grouped by person, because "Waiting on Tom: 2 questions about week 49" is
    the sentence, and two lines naming Tom twice is not.
    """
    rows = db.execute(
        select(PayrollHoursQuestion)
        .where(PayrollHoursQuestion.tenant_id == tenant_id)
        .where(PayrollHoursQuestion.status == OPEN)
        .order_by(PayrollHoursQuestion.asked_at)
    ).scalars().all()

    by_person: dict[str, dict] = {}
    for r in rows:
        who = by_person.setdefault(r.asked_of_user_id, {
            "user_id": r.asked_of_user_id,
            "name": _display_name(db, r.asked_of_user_id),
            "count": 0,
            "weeks": [],
            "people": [],
        })
        who["count"] += 1
        wk = r.week_end_date.isoformat()
        if wk not in who["weeks"]:
            who["weeks"].append(wk)
        person = _person_name(db, tenant_id, r.emp_id)
        if person and person not in who["people"]:
            who["people"].append(person)
    return list(by_person.values())
