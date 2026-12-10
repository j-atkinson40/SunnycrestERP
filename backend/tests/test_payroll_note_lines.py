"""What the note says about a payroll week, across the week's states.

⚠️ **TWO RULES, NOT ONE STATED TWICE — the correction this phase is built on.**
A Phase 0 report read `hours_expected_by` and `payentry_cutoff` as the same
rule with two values. James, 2026-12-07:

    hours_expected_by   Monday 09:00 — when Payentry's email for the week that
                        ended Saturday should have ARRIVED
    payentry_cutoff     Wednesday 17:00 — when payroll must be ENTERED

Missing the first is "chase Payentry"; missing the second is "payroll is
late". Both `assumed`.

⚠️ **EVERY CLOCK HERE IS FROZEN, `tick=True`.** These lines are about WHEN, so
a test reading the real date would exercise whichever state the day supplied —
which is the defect that put six tests red on 2026-12-07. The states are the
test's input.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal as D

import pytest
from freezegun import freeze_time

from app.services.fragments import platform_defaults as pd
from app.services.payroll.arrival import Arrival, arrival_words
from app.services.payroll.rules import DEFAULT_RULE_PROVENANCE, DEFAULT_RULES
from app.services.payroll.week_calendar import (
    current_payroll_week,
    hours_expected_at,
)
from tests._payroll_switch import payroll_switch
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants

#: ⚠️ **THIS FILE OWNS ITS TENANT. IT USED TO BORROW `testco`.**
#:
#: James, 2026-12-10: *"tests that assert money create their own company (or
#: own a dedicated tenant) with only their rows, never shared testco."*
#:
#: Three tests here asserted the register line's sentence — "every deduction
#: matches", "1 of 1 deductions disagree" — against `testco`, where
#: `seed_week44_walkthrough` commits its own register checks including a
#: one-cent disagreement on `#9003`. The line reported "2 of 4 deductions
#: disagree", truthfully, and the tests failed on every correctly-seeded
#: database. They were green in CI only because CI runs no seeds.
#:
#: ⚠️ Rolling back the session did not save them: rollback protects the
#: database from the test, not the test from rows that were committed before
#: it started.
_TENANT: list = []


def _TENANT_ID() -> str:
    """The isolated tenant's company id.

    A function rather than a module constant because the tenant is created by
    a fixture at run time; a constant would have to be resolved at import,
    before any database session exists.
    """
    assert _TENANT, "the `tenant` fixture has not run"
    return _TENANT[0].company_id


@pytest.fixture(scope="module", autouse=True)
def tenant():
    """One company, its own rule set, its own members, nobody else's rows.

    ⚠️ Purges BEFORE as well as after, unconditionally — a teardown that only
    ran on the way out can be stopped by the very leak it should clean
    (CLAUDE.md §11, shape 1).
    """
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        purge_payroll_tenants(db)
        t = create_payroll_tenant(db, members={"77": "Test, Person"})
        _TENANT.append(t)
        yield t
    finally:
        _TENANT.clear()
        purge_payroll_tenants(db)
        db.close()

WEEK_END = date(2026, 11, 21)          # a Saturday
EXPECTED = "2026-11-23 09:00:00"       # Monday 09:00 — when the email is due
CHECK_DATE = date(2026, 11, 26)        # Thursday


# ═══════════════════════════════ the two rules ═══════════════════════════

def test_they_are_two_rules_with_two_provenances():
    """⚠️ The correction, pinned. One rule with two values would have one
    entry here, and the note would have one sentence for two situations."""
    assert DEFAULT_RULES.hours_expected_weekday == 0      # Monday
    assert DEFAULT_RULES.hours_expected_time == time(9, 0)
    assert DEFAULT_RULES.payentry_cutoff_weekday == 2     # Wednesday
    assert DEFAULT_RULES.payentry_cutoff_time == time(17, 0)

    for key in ("hours_expected_by", "payentry_cutoff"):
        assert DEFAULT_RULE_PROVENANCE[key]["status"] == "assumed", key
    assert (DEFAULT_RULE_PROVENANCE["hours_expected_by"]
            != DEFAULT_RULE_PROVENANCE["payentry_cutoff"])


def test_the_expected_time_runs_FORWARD_from_the_week_end():
    """⚠️ The cutoff is derived BACKWARD from the check date; this is derived
    FORWARD from the week's end. Opposite ends of the same week, which is why
    they are different facts rather than one."""
    got = hours_expected_at(WEEK_END, expected_weekday=0,
                            expected_time=time(9, 0))
    assert got == datetime(2026, 11, 23, 9, 0)
    assert got.date() > WEEK_END


def test_a_week_ending_on_the_expected_weekday_moves_to_the_NEXT_one():
    """⚠️ `% 7` on a zero difference returns the same day, which would make a
    week 'expected' before it had finished. `or 7` is the guard."""
    monday_end = date(2026, 11, 23)
    got = hours_expected_at(monday_end, expected_weekday=0,
                            expected_time=time(9, 0))
    assert got.date() == date(2026, 11, 30)


def test_the_two_dates_are_never_the_same_day():
    for end in (date(2026, 10, 31), date(2026, 11, 21), date(2026, 12, 5)):
        w = current_payroll_week(
            end, cutoff_weekday=2, cutoff_time=time(17, 0),
            expected_weekday=0, expected_time=time(9, 0))
        assert w.hours_expected_at.date() != w.cutoff_at.date()
        assert w.hours_expected_at < w.cutoff_at


# ═══════════════════════════════ the open-week line ══════════════════════

@pytest.fixture
def switch():
    with payroll_switch(_TENANT_ID(), True):
        yield


@pytest.fixture
def payroll_user(db):
    from app.models.user import User

    # ⚠️ BY ID, not "the first user of this company". The tenant has two —
    # a payroll user and an answerer — and `.first()` would be whichever the
    # database happened to return, so a test asserting a payroll line could
    # silently be asking the answerer, who must never see pay.
    return db.query(User).filter(User.id == _TENANT[0].payroll_user_id).one()


@pytest.fixture
def db():
    from app.database import SessionLocal

    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def _one(instances):
    assert len(instances) == 1, instances
    return instances[0].payload


def _text(payload) -> str:
    return " ".join(s.text for s in payload.spans)


@pytest.mark.parametrize("frozen,shape,phrase,absent", [
    ("2026-11-22 12:00:00", "Sunday — the email is not due until Monday 9",
     "has no hours yet", "haven't arrived"),
    ("2026-11-23 08:59:00", "Monday 08:59 — one minute before it is due",
     "has no hours yet", "haven't arrived"),
    ("2026-11-23 09:00:00", "⚠️ Monday 09:00 exactly — the boundary is INCLUSIVE",
     "haven't arrived from Payentry yet", "has no hours yet"),
    ("2026-11-25 12:00:00", "Wednesday — overdue and the cutoff is today",
     "haven't arrived from Payentry yet", "has no hours yet"),
])
def test_the_open_week_line_changes_at_the_expected_time(
        db, payroll_user, switch, frozen, shape, phrase, absent):
    """⚠️ **BOTH SENTENCES, EVERY RUN.** Before the expected time the week is
    simply open; after it, the email is LATE — a different thing to do about
    it. A test asserting one string would pass on whichever day it ran."""
    with freeze_time(frozen, tick=True):
        payload = _one(pd._payroll_week_open_condition(db, user=payroll_user))
    text = _text(payload)
    assert phrase in text, f"{shape}: {text}"
    assert absent not in text, f"{shape}: {text}"


@pytest.mark.parametrize("frozen,expected,why", [
    ("2026-11-23 10:00:00", "Payentry needs it by Wednesday 5:00pm.",
     "Monday — overdue, and the cutoff is still two days away"),
    ("2026-11-24 10:00:00", "Payentry needs it by Wednesday 5:00pm.",
     "Tuesday — same"),
    ("2026-11-25 09:00:00", "Payentry needs it by 5:00pm today.",
     "⚠️ THE CUTOFF DAY — 'Wednesday 5:00pm' here reads as two days out"),
    ("2026-11-26 09:00:00", "Payentry's Wednesday 5:00pm cutoff has passed.",
     "⚠️ THURSDAY — a future-tense deadline here is simply false"),
    ("2026-11-27 09:00:00", "Payentry's Wednesday 5:00pm cutoff has passed.",
     "Friday — same"),
])
def test_the_overdue_line_carries_the_RELATIVE_deadline_not_a_fixed_one(
        db, payroll_user, switch, frozen, expected, why):
    """⚠️ **THE OVERDUE LINE INHERITS #40's THREE TENSES, AND NOTHING PINNED
    THAT UNTIL NOW.**

    The deadline phrasing was built in #40 precisely because a single "by
    {weekday} {clock}" form read, on a Friday, as a deadline four days out
    when it had passed two days earlier. The overdue sentence added in Phase 3
    is a NEW caller of it, and the Phase 3 tests only asserted that *some*
    deadline wording was present — so a future edit hard-coding "Wednesday
    5:00pm" into this branch would have stayed green.

    ⚠️ James asked for this check by name. It needed no fix; it needed a test,
    which is a different finding and is reported as one.

    The after-cutoff wording is #40's — "Payentry's Wednesday 5:00pm cutoff
    has passed" rather than "was due Wednesday 5:00pm". Same fact, existing
    sentence, left alone.
    """
    with freeze_time(frozen, tick=True):
        payload = _one(pd._payroll_week_open_condition(db, user=payroll_user))
    text = _text(payload)
    # It really is the overdue branch being exercised, not the open one.
    assert "haven't arrived from Payentry yet" in text, f"{why}: {text}"
    assert expected in text, f"{why}: {text}"


def test_the_fixed_form_never_appears_on_the_cutoff_day_or_after(
        db, payroll_user, switch):
    """⚠️ THE NEGATIVE, because the positives above would all pass against a
    line that ALSO carried the fixed form somewhere in it."""
    for frozen in ("2026-11-25 09:00:00", "2026-11-26 09:00:00"):
        with freeze_time(frozen, tick=True):
            payload = _one(
                pd._payroll_week_open_condition(db, user=payroll_user))
        text = _text(payload)
        assert "needs it by Wednesday 5:00pm" not in text, (frozen, text)


def test_both_sentences_carry_the_cutoff_and_the_week_range(db, payroll_user,
                                                            switch):
    """⚠️ The deadline travels with BOTH, because the cutoff still applies
    whether or not the email is late. And the date range stays in the overdue
    line — James's example sentence drops it, and a prior ruling put it there
    deliberately so 'Week 47' is unambiguous on a Wednesday."""
    for frozen in ("2026-11-22 12:00:00", "2026-11-25 12:00:00"):
        with freeze_time(frozen, tick=True):
            payload = _one(
                pd._payroll_week_open_condition(db, user=payroll_user))
        text = _text(payload)
        assert "Payentry needs it by" in text or "cutoff has passed" in text, text
        assert "Nov 15–21" in text or "Nov 22–28" in text, text
        # One label in both states — a link is also read detached.
        assert payload.action_label == "Upload hours"


# ═══════════════════════════════ the arrival line ════════════════════════

@pytest.mark.parametrize("arrival,expected", [
    (Arrival("email", datetime(2026, 11, 23, 6, 2)), "by email, Mon 6:02am"),
    (Arrival("email", datetime(2026, 11, 23, 13, 5)), "by email, Mon 1:05pm"),
    (Arrival("upload", datetime(2026, 11, 23, 14, 30), by_name="Susan Baran"),
     "uploaded by Susan Baran, Mon 2:30pm"),
    (Arrival("upload", datetime(2026, 11, 23, 12, 0)), "uploaded Mon 12:00pm"),
    (Arrival("upload", datetime(2026, 11, 23, 0, 30)), "uploaded Mon 12:30am"),
])
def test_the_arrival_words_name_the_source_and_the_time(arrival, expected):
    """⚠️ Midnight and noon are both `12`, in opposite halves — the one pair a
    12-hour clock gets wrong if `% 12` is used without the `or 12`."""
    assert arrival_words(arrival) == expected


def test_the_source_is_read_from_the_LINK_not_from_a_missing_uploader(db):
    """⚠️ **THE CONTROL ON THE WHOLE ARRIVAL LINE.** `uploaded_by_user_id IS
    NULL` also means a seed or a backfill. Inferring "email" from that would
    tell Susan a file arrived by email on a morning when none did.
    """
    from app.models.payroll_report import PayrollHoursImport
    from app.services.payroll.arrival import describe_hours_arrival

    imp = PayrollHoursImport(
        tenant_id=_TENANT_ID(), source_kind="employee_hours",
        file_sha256=uuid.uuid4().hex * 2, filename="seeded.pdf",
        week_end_date=WEEK_END, uploaded_by_user_id=None)
    db.add(imp)
    db.flush()
    try:
        got = describe_hours_arrival(db, tenant_id=_TENANT_ID(),
                                     week_end_date=WEEK_END)
        # No attachment row links to it, so it is NOT an email arrival —
        # even though nobody uploaded it either.
        assert got is not None
        assert got.source == "upload", got
    finally:
        db.rollback()


def test_an_email_arrival_is_dated_by_the_MESSAGE_not_the_import(db):
    """⚠️ "Arrived Mon 6:02am" is about when Payentry sent it. The import row's
    `created_at` is when we read it, and on a redelivery those differ."""
    from app.models.payroll_inbound import (
        InboundPayrollMessage,
        PayrollInboundAttachment,
    )
    from app.models.payroll_report import PayrollHoursImport
    from app.services.payroll.arrival import describe_hours_arrival

    sent_at = datetime(2026, 11, 23, 6, 2, tzinfo=None)
    imp = PayrollHoursImport(
        tenant_id=_TENANT_ID(), source_kind="employee_hours",
        file_sha256=uuid.uuid4().hex * 2, filename="hours.pdf",
        week_end_date=WEEK_END)
    db.add(imp)
    db.flush()
    msg = InboundPayrollMessage(
        tenant_id=_TENANT_ID(), outcome="accepted", reason="",
        from_address="reports@payentry.example.com", received_at=sent_at)
    db.add(msg)
    db.flush()
    db.add(PayrollInboundAttachment(
        tenant_id=_TENANT_ID(), message_id=msg.id, filename="hours.pdf",
        sha256="a" * 64, state="released", released_at=sent_at,
        release_reason="parsed", import_id=imp.id))
    db.flush()
    try:
        got = describe_hours_arrival(db, tenant_id=_TENANT_ID(),
                                     week_end_date=WEEK_END)
        assert got.source == "email"
        assert got.at.replace(tzinfo=None) == sent_at
        assert got.from_address == "reports@payentry.example.com"
        assert arrival_words(got) == "by email, Mon 6:02am"
    finally:
        db.rollback()


def test_the_open_line_and_the_arrival_line_are_never_BOTH_shown(
        db, payroll_user, switch):
    """⚠️ **FOUND BY THE WALK, NOT BY A TEST — and that is why it is here.**

    With an hours import present but no `payroll_weeks` row, the note rendered
    "Week 49 hours haven't arrived from Payentry yet" directly above "Week 49
    hours arrived by email, Mon 6:02am". Each line was correct about what it
    consulted — one read the week row's status, the other read the import —
    and together they contradicted each other on the first screen after
    sign-in.

    The open-week line's claim is about THE HOURS, so it now asks about the
    hours.
    """
    from app.models.payroll_inbound import (
        InboundPayrollMessage,
        PayrollInboundAttachment,
    )
    from app.models.payroll_report import PayrollHoursImport

    with freeze_time("2026-11-25 12:00:00", tick=True):
        week = current_payroll_week(
            date.today(), cutoff_weekday=2, cutoff_time=time(17, 0),
            expected_weekday=0, expected_time=time(9, 0))
        # Hours imported, and deliberately NO `payroll_weeks` row — the state
        # the walk produced.
        imp = PayrollHoursImport(
            tenant_id=_TENANT_ID(), source_kind="employee_hours",
            file_sha256=uuid.uuid4().hex * 2, filename="hours.pdf",
            week_end_date=week.week_end_date)
        db.add(imp)
        db.flush()
        msg = InboundPayrollMessage(
            tenant_id=_TENANT_ID(), outcome="accepted", reason="",
            from_address="reports@payentry.example.com",
            received_at=datetime(2026, 11, 23, 6, 2))
        db.add(msg)
        db.flush()
        db.add(PayrollInboundAttachment(
            tenant_id=_TENANT_ID(), message_id=msg.id, filename="hours.pdf",
            sha256="b" * 64, state="released",
            released_at=datetime(2026, 11, 23, 6, 2),
            release_reason="parsed", import_id=imp.id))
        db.flush()
        try:
            open_line = pd._payroll_week_open_condition(db, user=payroll_user)
            arrived = pd._payroll_hours_arrived_condition(
                db, user=payroll_user)
            assert open_line == [], (
                "the week says its hours have not arrived, while the arrival "
                "line says they have")
            assert len(arrived) == 1
            assert "arrived by email" in _text(arrived[0].payload)
        finally:
            db.rollback()


def test_no_hours_means_no_arrival_line_at_all(db, payroll_user, switch):
    """The control: a line that rendered with nothing imported would be
    claiming an arrival that did not happen."""
    with freeze_time("2026-11-23 10:00:00", tick=True):
        assert pd._payroll_hours_arrived_condition(db, user=payroll_user) == []


# ═══════════════════════════════ the register line ═══════════════════════

def test_nothing_is_said_before_the_cheques_land(db, payroll_user, switch):
    """⚠️ **[STRENGTHENED — THE FIRST VERSION PASSED FOR THE WRONG REASON.]**
    It froze to a Tuesday and asserted nothing rendered, WITHOUT seeding a
    register — so it returned empty because there was no data, and removing
    the date guard entirely left it green. A break test caught that.

    The register is now seeded, so the only thing keeping this line quiet on
    Tuesday is the check-date guard.
    """
    from app.services.payroll.register_dues import dues_for_check

    chk = _seed_register(db, dues_charged=D("0"))
    chk.lines[-1].amount = dues_for_check(chk, DEFAULT_RULES).computed.dues
    db.flush()
    try:
        # Friday, with the data in place: the line renders. The control.
        with freeze_time("2026-11-27 09:00:00", tick=True):
            assert pd._payroll_register_matched_condition(
                db, user=payroll_user) != []
        # Tuesday, same data: silent, because the cheques have not landed.
        with freeze_time("2026-11-24 10:00:00", tick=True):
            assert pd._payroll_register_matched_condition(
                db, user=payroll_user) == []
    finally:
        db.rollback()


def test_a_salaried_check_with_no_dues_is_not_counted_as_a_mismatch(
        db, payroll_user, switch):
    """⚠️ A check carrying no `Union` line makes no dues claim, so there is
    nothing for it to disagree with. Counting it would report a disagreement
    where none was asserted — and would say "1 of 2 deductions disagree" on a
    week where every deduction matched."""
    from app.models.payroll_report import PayrollCheck, PayrollCheckLine
    from app.services.payroll.register_dues import dues_for_check

    chk = _seed_register(db, dues_charged=D("0"))
    chk.lines[-1].amount = dues_for_check(chk, DEFAULT_RULES).computed.dues

    salaried = PayrollCheck(
        tenant_id=_TENANT_ID(), emp_id="88", person="Salary, Sam",
        check_number="9901", check_date=CHECK_DATE, source_page=0)
    db.add(salaried)
    db.flush()
    db.add(PayrollCheckLine(
        tenant_id=_TENANT_ID(), check_id=salaried.id, kind="earning",
        code="Sal", hours=None, amount=D("2000.00")))
    db.flush()
    try:
        with freeze_time("2026-11-27 09:00:00", tick=True):
            payload = _one(pd._payroll_register_matched_condition(
                db, user=payroll_user))
        text = _text(payload)
        assert "every deduction matches" in text, text
        assert "#88" not in text, text
    finally:
        db.rollback()


def test_the_denominator_counts_only_checks_that_claim_dues(db, payroll_user,
                                                            switch):
    """⚠️ **WHERE THE FILTER IS ACTUALLY LOAD-BEARING, AND MY FIRST TEST MISSED
    IT.** A salaried check computes 0 dues and is charged 0, so it MATCHES —
    including it changes no verdict and the "every deduction matches" sentence
    reads the same either way. A break that removed the filter left that test
    green.

    It bites on the DENOMINATOR: with a real mismatch present, counting the
    salaried check turns "1 of 1 deductions disagree" into "1 of 2", which
    tells Susan half the deductions were fine when there was only ever one.
    """
    from app.models.payroll_report import PayrollCheck, PayrollCheckLine
    from app.services.payroll.register_dues import dues_for_check

    chk = _seed_register(db, dues_charged=D("0"))
    chk.lines[-1].amount = (
        dues_for_check(chk, DEFAULT_RULES).computed.dues + D("5.00"))

    salaried = PayrollCheck(
        tenant_id=_TENANT_ID(), emp_id="88", person="Salary, Sam",
        check_number="9901", check_date=CHECK_DATE, source_page=0)
    db.add(salaried)
    db.flush()
    db.add(PayrollCheckLine(
        tenant_id=_TENANT_ID(), check_id=salaried.id, kind="earning",
        code="Sal", hours=None, amount=D("2000.00")))
    db.flush()
    try:
        with freeze_time("2026-11-27 09:00:00", tick=True):
            payload = _one(pd._payroll_register_matched_condition(
                db, user=payroll_user))
        text = _text(payload)
        assert "1 of 1 deductions disagree" in text, text
        assert "1 of 2" not in text, text
    finally:
        db.rollback()


def _seed_register(db, *, dues_charged):
    """One union check on the check date, with the dues it was charged."""
    from app.models.payroll_report import (
        PayrollCheck,
        PayrollCheckLine,
        PayrollRegisterImport,
    )

    db.add(PayrollRegisterImport(
        tenant_id=_TENANT_ID(), filename="register.pdf", pages=1,
        checks_parsed=1, checks_inserted=1, report={}))
    chk = PayrollCheck(
        tenant_id=_TENANT_ID(), emp_id="77", person="Test, Person",
        check_number="9900", check_date=CHECK_DATE, source_page=0)
    db.add(chk)
    db.flush()
    db.add(PayrollCheckLine(
        tenant_id=_TENANT_ID(), check_id=chk.id, kind="earning", code="Reg",
        hours=D("40.00"), amount=D("1000.00")))
    db.add(PayrollCheckLine(
        tenant_id=_TENANT_ID(), check_id=chk.id, kind="deduction", code="Union",
        amount=dues_charged))
    db.flush()
    return chk


def test_every_deduction_matching_says_so_in_one_line(db, payroll_user,
                                                      switch):
    from app.services.payroll.register_dues import dues_for_check

    chk = _seed_register(db, dues_charged=D("0"))
    # Charge exactly what the rules compute, so it matches by construction of
    # the DATA rather than by the test asserting the code against itself.
    computed = dues_for_check(chk, DEFAULT_RULES).computed.dues
    chk.lines[-1].amount = computed
    db.flush()
    try:
        with freeze_time("2026-11-27 09:00:00", tick=True):   # Friday
            payload = _one(pd._payroll_register_matched_condition(
                db, user=payroll_user))
        text = _text(payload)
        assert "every deduction matches" in text, text
        assert "Nov 26 register arrived" in text, text
    finally:
        db.rollback()


def test_a_mismatch_names_who_and_both_figures(db, payroll_user, switch):
    """⚠️ "Some deductions disagree" is a badge doing a sentence's work. The
    line names the person and both numbers, because that is what someone has
    to go and look at."""
    from app.services.payroll.register_dues import dues_for_check

    chk = _seed_register(db, dues_charged=D("0"))
    computed = dues_for_check(chk, DEFAULT_RULES).computed.dues
    chk.lines[-1].amount = computed + D("5.00")
    db.flush()
    try:
        with freeze_time("2026-11-27 09:00:00", tick=True):
            payload = _one(pd._payroll_register_matched_condition(
                db, user=payroll_user))
        text = _text(payload)
        assert "disagree" in text, text
        assert "#77" in text, text
        assert str(computed) in text and str(computed + D("5.00")) in text, text
        # ⚠️ A disagreement is more urgent than agreement, and the priority
        # says so rather than the wording shouting.
        assert payload.priority > 60
    finally:
        db.rollback()


# ═══════════════════════════════ the composed-surface rule ═══════════════

@pytest.mark.parametrize("fragment_id", [
    pd.PAYROLL_WEEK_OPEN, pd.PAYROLL_HOURS_ARRIVED,
    pd.PAYROLL_REGISTER_MATCHED])
def test_every_payroll_note_line_is_payroll_AREA_only(fragment_id):
    """⚠️ **THE COMPOSED-SURFACE RULE.** Anything shown outside the setup page
    is payroll-area only — so an area-limited payroll user sees it and nobody
    else's note acquires a payroll line."""
    from app.services.fragments import registry

    registry._ensure_seeded()
    decl = registry.get_fragment(fragment_id)
    assert decl.area == "payroll", fragment_id
    assert decl.audience.required_permission == "payroll.view", fragment_id


@pytest.mark.parametrize("fragment_id,kind", [
    (pd.PAYROLL_WEEK_OPEN, "prompt"),
    (pd.PAYROLL_HOURS_ARRIVED, "non_prompt"),
    (pd.PAYROLL_REGISTER_MATCHED, "non_prompt"),
])
def test_the_kind_matches_whether_there_is_a_decision(fragment_id, kind):
    """⚠️ A prompt renders whenever its condition holds; a non-prompt renders
    on CHANGE. The open week carries a decision and an end transition. The two
    new lines are observations — as prompts they would repeat every morning
    for a week already filed."""
    from app.services.fragments import registry

    registry._ensure_seeded()
    assert registry.get_fragment(fragment_id).kind == kind
