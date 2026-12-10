"""Every payroll note line, rendered through `emit_for_user` and the note.

James, 2026-12-10 (two rulings, both landed here):

  *"Render weekly_dues and payroll_question_returned through emit_for_user in
  tests."* — and then *"Also render the hours-arrival, register-match and
  vacation-pay lines through the note (ceiling 6 → 3)."*

  *"tests that assert money create their own company (or own a dedicated
  tenant) with only their rows, never shared testco."*

⚠️ **WHY RENDERING IS A SEPARATE CLAIM FROM THE CONDITION BEING RIGHT.**
`payroll_question_for_you` shipped in #67 with a correct, well-tested condition
and `predicate={}`, which `_validate_instance` refuses — so every instance was
rejected and the Tuesday reminder reached NOBODY'S NOTE for a week. Four gates
sit between a condition and a person: validation, audience, area, and the
composition gate. A test that calls the condition clears none of them.

⚠️ **AND A LINE CAN RENDER WITH NO WORDS IN IT.** `NotePage` draws
`<Spans spans={f.spans} />`. `_weekly_dues_condition`'s own comment records a
version that set `synthesized_text`, left `spans` empty, returned the sentence
over the API, and drew a paragraph of ZERO HEIGHT — present in the DOM,
invisible on the one screen it exists for, found by a walk-through rather than
by any assertion. So every line here is asserted on its SPANS.

⚠️ **THIS FILE OWNS ITS TENANT.** It asserts a dues total, and the first draft
asserted it against shared `testco` — where `seed_week44_walkthrough` commits
register checks. See `tests/_payroll_tenant.py` for what that cost the three
tests in `test_payroll_note_lines.py`.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time
from sqlalchemy import text

from app.main import app
from app.models.payroll_report import (
    PayrollHoursImport, PayrollHoursLine, PayrollWeek, PayrollWeekLine,
)
from app.models.user import User
from app.services.fragments.emission import emit_for_user
from app.services.fragments.platform_defaults import (
    PAYROLL_HOURS_ARRIVED,
    PAYROLL_QUESTION_RETURNED,
    PAYROLL_REGISTER_MATCHED,
    PAYROLL_VACATION_PAY,
    WEEKLY_DUES,
)
from app.services.payroll import hours_questions
from tests._payroll_switch import payroll_switch
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants
from tests._two_step import tenant_token

TODAY = "/api/v1/note/today"

#: The money file's calendar, reused so the two agree about which week is
#: "the week being worked" at a given frozen instant.
WEEK_END = date(2026, 11, 21)          # a Saturday
WEEK_NO = 47
CHECK_DATE = date(2026, 11, 26)        # the Thursday its cheques land
#: Friday, after the cheques. `_payroll_register_matched_condition` is silent
#: before the check date, by design.
AFTER_CHEQUES = "2026-11-27 09:00:00"
#: Monday of the following week, when the hours for WEEK_END are expected.
HOURS_EXPECTED = "2026-11-23 10:00:00"

MEMBERS = {"7101": "Staring", "7102": "Leopardi"}

#: ⚠️ **INSIDE THE VACATION LINE'S HORIZON, AND THE NUMBER IS THE FRAGMENT'S.**
#: `_payroll_vacation_pay_condition` uses `LEAD_DAYS = 7` — one pay cycle,
#: because the hours have to reach Payentry before the week is run. Frozen at
#: 2026-11-27 the horizon is 2026-12-04, so a vacation starting 2026-12-07 is
#: OUTSIDE it. The first draft used the 7th and read the resulting silence as
#: the line being broken.
VACATION_SOON = date(2026, 12, 1)
#: Next summer. The control that the horizon is a horizon.
VACATION_FAR = date(2027, 8, 2)


@pytest.fixture(scope="module")
def tenant():
    """One company, its own rule set, its own members. Purged either side."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        purge_payroll_tenants(db)
        t = create_payroll_tenant(db, members=MEMBERS)
        yield t
    finally:
        purge_payroll_tenants(db)
        db.close()


@pytest.fixture(scope="module")
def week(tenant):
    """A CALCULATED week for this tenant.

    ⚠️ **CALCULATED, NOT IMPORTED, AND THE DISTINCTION IS THE FRAGMENT'S OWN.**
    `_weekly_dues_condition` filters `status IN ("calculated", "approved")` and
    says why: an imported week has hours and no numbers, so a dues total read
    off it would be zero — and a zero total on a note is a claim that this
    week's dues are nothing. A fixture that stopped at `imported` would make
    every dues assertion here pass vacuously on an absent line.
    """
    from app.database import SessionLocal
    from app.services.payroll import service as payroll_service

    db = SessionLocal()
    try:
        imp = PayrollHoursImport(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id,
            source_kind="employee_hours", file_sha256=uuid.uuid4().hex * 2,
            filename="ttn.pdf", week_end_date=WEEK_END,
            rows_parsed=len(MEMBERS), report={})
        db.add(imp); db.flush()
        wk = PayrollWeek(id=str(uuid.uuid4()), tenant_id=tenant.company_id,
                         week_number=WEEK_NO, week_end_date=WEEK_END,
                         check_date=CHECK_DATE, status="imported")
        db.add(wk); db.flush()
        for fn in MEMBERS:
            db.add(PayrollWeekLine(id=str(uuid.uuid4()), week_id=wk.id,
                                   employee_id=tenant.employee_ids[fn],
                                   reg_hrs=D("40.00"), ot_hrs=D("0.00")))
            db.add(PayrollHoursLine(
                id=str(uuid.uuid4()), tenant_id=tenant.company_id,
                import_id=imp.id, week_end_date=WEEK_END, emp_id=fn,
                name=MEMBERS[fn], work_date=WEEK_END, pay_type="REG",
                hours=D("8.00")))
        db.commit()
        payroll_service.calculate_week(db, wk)
        db.commit()
        status = db.execute(text("SELECT status FROM payroll_weeks WHERE id=:i"),
                            {"i": wk.id}).scalar()
        assert status == "calculated", (
            f"the week is {status!r}; the dues line only reports "
            "calculated/approved weeks, so nothing would render")
        yield wk.id
    finally:
        db.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def switch(tenant):
    with payroll_switch(tenant.company_id, True):
        yield


@pytest.fixture(autouse=True)
def clean_per_test(tenant):
    """Rows a single test adds, removed either side. Unconditional.

    The tenant and its calculated week are module-scoped; questions,
    vacations and register rows are per-test, so one test's returned question
    cannot put a line on another test's note.
    """
    from app.database import SessionLocal
    db = SessionLocal()
    cid = tenant.company_id
    for i in range(2):
        for stmt in (
            "DELETE FROM payroll_hours_questions WHERE tenant_id=:t",
            "DELETE FROM payroll_question_grants WHERE tenant_id=:t",
            "DELETE FROM payroll_vacation_payments WHERE tenant_id=:t",
            "DELETE FROM payroll_vacations WHERE tenant_id=:t",
            "DELETE FROM payroll_check_lines WHERE tenant_id=:t",
            "DELETE FROM payroll_checks WHERE tenant_id=:t",
            "DELETE FROM payroll_register_imports WHERE tenant_id=:t",
        ):
            db.execute(text(stmt), {"t": cid})
        db.commit()
        if i == 0:
            yield
    db.close()


# ── helpers ────────────────────────────────────────────────────────────────


def _emit(tenant, who="payroll", fragment_id=None):
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        uid = (tenant.payroll_user_id if who == "payroll"
               else tenant.answerer_user_id)
        u = db.query(User).filter(User.id == uid).one()
        ids = [fragment_id] if fragment_id else None
        return emit_for_user(db, user=u, fragment_ids=ids)
    finally:
        db.close()


def _prose(client, tenant, who="payroll"):
    uid = (tenant.payroll_user_id if who == "payroll"
           else tenant.answerer_user_id)
    r = client.get(TODAY, headers={
        "Authorization": f"Bearer {tenant_token(uid, tenant.company_id)}",
        "X-Company-Slug": tenant.slug})
    assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
    return r.json()["prose"]


def _line(prose, fragment_id):
    return next((p for p in prose if p.get("fragment_id") == fragment_id), None)


def _rendered(line) -> str:
    """The words a person actually sees, joined from the SPANS."""
    return "".join(s.get("text", "") for s in (line.get("spans") or []))


def _assert_has_words(line, fragment_id):
    assert line is not None, f"{fragment_id} is not on the note"
    spans = line.get("spans") or []
    assert spans, f"{fragment_id} rendered with NO spans: {line}"
    words = _rendered(line)
    assert words.strip(), f"{fragment_id} has spans but no text: {spans}"
    # `compose` DERIVES `text` from the spans, so the two cannot drift. A
    # client that ignores spans reads this field.
    assert line.get("text", "").strip() == words.strip(), (
        f"text={line.get('text')!r} spans={words!r}")
    return words


def _seed_register(db, tenant, *, matching: bool):
    """One union check on the check date, charged either the computed dues or not."""
    from app.models.payroll_report import (
        PayrollCheck, PayrollCheckLine, PayrollRegisterImport,
    )
    from app.services.payroll.register_dues import dues_for_check
    from app.services.payroll.rules import DEFAULT_RULES

    db.add(PayrollRegisterImport(
        tenant_id=tenant.company_id, filename="register.pdf", pages=1,
        checks_parsed=1, checks_inserted=1, report={}))
    chk = PayrollCheck(
        tenant_id=tenant.company_id, emp_id="7101", person="Staring",
        check_number="9900", check_date=CHECK_DATE, source_page=0)
    db.add(chk); db.flush()
    db.add(PayrollCheckLine(
        tenant_id=tenant.company_id, check_id=chk.id, kind="earning",
        code="Reg", hours=D("40.00"), amount=D("1200.00")))
    line = PayrollCheckLine(
        tenant_id=tenant.company_id, check_id=chk.id, kind="deduction",
        code="Union", amount=D("0"))
    db.add(line); db.flush()
    computed = dues_for_check(chk, DEFAULT_RULES).computed.dues
    # ⚠️ The charged figure is derived from the computed one so "matching"
    # means matching, rather than from a literal that would drift the day a
    # rule changes and silently turn this into a mismatch test.
    line.amount = computed if matching else (computed + D("5.00"))
    db.commit()
    return chk, computed


def _seed_vacation(db, tenant, *, start: date):
    from app.models.payroll_report import PayrollVacation

    v = PayrollVacation(
        id=str(uuid.uuid4()), tenant_id=tenant.company_id,
        employee_id=tenant.employee_ids["7101"],
        start_date=start, end_date=start + timedelta(days=4),
        status="scheduled", hours=D("40.00"),
        # ⚠️ `source` is NOT NULL on the model and carries where the
        # entitlement came from. Omitting it raised NotNullViolation — which
        # the clean database surfaced immediately.
        source="test fixture")
    db.add(v); db.commit()
    return v.id


# ═════════════════════════════ weekly_dues ════════════════════════════════


def test_weekly_dues_renders_through_the_composer(tenant, week, switch):
    """⚠️ The claim `test_note_composed_by_area.py` has been leaning on while
    asserting this fragment from the REGISTRY rather than from a note."""
    got = [e for e in _emit(tenant, fragment_id=WEEKLY_DUES)]
    assert len(got) == 1, f"the dues line did not emit exactly once: {got}"
    assert got[0].instance.subject_id == week, "(5) IDENTITY: keyed on the WEEK"


def test_weekly_dues_reaches_her_note_with_a_hand_proven_total(
    client, tenant, week, switch
):
    """⚠️ **THE FIGURE IS HAND-COMPUTED**, because a money total on a note is
    read as a fact. Two members, 40 regular hours each at $30.00, against this
    tenant's OWN rule set at its column defaults:

        wages          2 x 40 x 30.00      = 2,400.00
        dues_pct       2,400.00 x 0.0145   =    34.80
        dues_per_hour  80 x 0.02           =     1.60
                                             --------
                                               36.40

    Never computed with the code under test. ⚠️ And the tenant is this file's
    own, so the rule set cannot be changed underneath the arithmetic by a seed
    or another suite.
    """
    words = _assert_has_words(_line(_prose(client, tenant), WEEKLY_DUES),
                              WEEKLY_DUES)
    assert f"Week {WEEK_NO}" in words, words
    assert "$36.40" in words, (
        f"the dues total is not 36.40: {words!r} — if this tenant's rule-set "
        "defaults changed, re-derive the arithmetic above rather than editing "
        "the literal")


def test_weekly_dues_carries_its_provenance(client, tenant, week, switch):
    """§1a: every factual claim carries its provenance, and inference is
    typographically distinct from measurement. The total is MEASURED and points
    at the week; the rest is connective tissue and is plain."""
    line = _line(_prose(client, tenant), WEEKLY_DUES)
    spans = line.get("spans") or []
    measured = [s for s in spans if s.get("state") == "measured"]
    assert measured, f"no measured span: {spans}"
    assert any(s.get("entity_id") == week for s in measured), measured
    assert any(s.get("state") == "plain" for s in spans), (
        "everything is marked measured, so the distinction says nothing")


def test_weekly_dues_is_silent_with_the_data_switch_off(tenant, week):
    """⚠️ The control that the assertions above are about a LINE rather than a
    fragment that always emits."""
    with payroll_switch(tenant.company_id, False):
        assert _emit(tenant, fragment_id=WEEKLY_DUES) == []


def test_the_answerer_never_gets_a_dues_total(tenant, week, switch):
    """Tom holds `payroll.hours_answer` and must never see pay. The audience
    gate, asserted on the surface rather than trusted in a comment."""
    assert _emit(tenant, who="answerer", fragment_id=WEEKLY_DUES) == []


# ═══════════════════════ payroll_question_returned ════════════════════════


def _ask_then_return(tenant):
    """Ask the answerer, then let Wednesday 09:00 hand it back. Clock INJECTED."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        row = hours_questions.ask(
            db, tenant_id=tenant.company_id, week_end_date=WEEK_END,
            finding_key=f"clustered_early_departure::{WEEK_END.isoformat()}",
            finding_code="clustered_early_departure",
            question_text="Were they let go early?",
            why_lines=["Three of nine left within four minutes."],
            emp_id="7101", asked_by_user_id=tenant.payroll_user_id,
            asked_of_user_id=tenant.answerer_user_id)
        db.commit()
        qid = row.id
        # ⚠️ THE CONTROL FIRST: nothing returns at 08:59. Without it, a sweep
        # that returned everything unconditionally would satisfy the next line.
        assert hours_questions.return_unanswered(
            db, tenant_id=tenant.company_id,
            now_local=datetime(2026, 11, 25, 8, 59)) == []
        db.commit()
        returned = hours_questions.return_unanswered(
            db, tenant_id=tenant.company_id,
            now_local=datetime(2026, 11, 25, 9, 0))
        db.commit()
        assert [r.id for r in returned] == [qid], returned
        return qid
    finally:
        db.close()


def test_a_returned_question_renders_through_the_composer(tenant, week, switch):
    """⚠️ The fragment that shipped in the same commit as the broken one, and
    was believed sound because somebody read its predicate."""
    qid = _ask_then_return(tenant)
    got = [e for e in _emit(tenant, fragment_id=PAYROLL_QUESTION_RETURNED)]
    assert len(got) == 1, f"the returned line did not emit once: {got}"
    assert got[0].instance.subject_id == qid, (
        "(5) IDENTITY: keyed on the QUESTION — two returned questions about "
        "one week are two decisions")
    assert got[0].instance.predicate.get("week_end") == WEEK_END.isoformat()


def test_the_returned_line_names_the_person_on_her_note(client, tenant, week, switch):
    """The sentence James specified: *"Tom hasn't answered about Staring;
    decide yourself."*"""
    _ask_then_return(tenant)
    words = _assert_has_words(
        _line(_prose(client, tenant), PAYROLL_QUESTION_RETURNED),
        PAYROLL_QUESTION_RETURNED)
    assert "Staring" in words, f"it does not name the person: {words!r}"
    assert "decide yourself" in words.lower(), words


def test_an_OPEN_question_puts_no_returned_line_on_her_note(tenant, week, switch):
    """⚠️ **THE DISCRIMINATING TEST, AND THE FRAGMENT'S REASON FOR EXISTING.**
    It reads the `returned` STATUS, not the clock. A line computed from "is it
    past Wednesday 09:00" would appear while the question was still open and
    the answerer could still answer it — two surfaces disagreeing about whose
    question it is."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        hours_questions.ask(
            db, tenant_id=tenant.company_id, week_end_date=WEEK_END,
            finding_key="k", finding_code="clustered_early_departure",
            question_text="Were they let go early?", why_lines=["x"],
            emp_id="7101", asked_by_user_id=tenant.payroll_user_id,
            asked_of_user_id=tenant.answerer_user_id)
        db.commit()
    finally:
        db.close()
    assert _emit(tenant, fragment_id=PAYROLL_QUESTION_RETURNED) == []


# ═══════════════════════ payroll_hours_arrived ════════════════════════════


def test_the_hours_arrival_line_reaches_her_note(client, tenant, week, switch):
    """⚠️ Added 2026-12-10 per ruling 2. The week's hours are imported, so the
    line's job is to say they arrived — and the condition's own comment records
    a walk where this line and the open-week line BOTH rendered, one above the
    other, contradicting each other on the surface a person reads first."""
    with freeze_time(HOURS_EXPECTED, tick=True):
        words = _assert_has_words(
            _line(_prose(client, tenant), PAYROLL_HOURS_ARRIVED),
            PAYROLL_HOURS_ARRIVED)
    assert "arrived" in words.lower(), words


def test_the_arrival_line_and_the_open_week_line_never_both_render(
    client, tenant, week, switch
):
    """⚠️ **THE CONTRADICTION THE WALK FOUND, PINNED ON THE SURFACE.** Each
    line was correct about what it consulted; together they told a person the
    hours had and had not arrived."""
    from app.services.fragments.platform_defaults import PAYROLL_WEEK_OPEN

    with freeze_time(HOURS_EXPECTED, tick=True):
        ids = {p.get("fragment_id") for p in _prose(client, tenant)}
    assert PAYROLL_HOURS_ARRIVED in ids, sorted(i for i in ids if i)
    assert PAYROLL_WEEK_OPEN not in ids, (
        "the note says the hours have not arrived AND that they arrived")


def test_the_arrival_line_is_silent_with_the_switch_off(tenant, week):
    with payroll_switch(tenant.company_id, False):
        with freeze_time(HOURS_EXPECTED, tick=True):
            assert _emit(tenant, fragment_id=PAYROLL_HOURS_ARRIVED) == []


# ══════════════════════ payroll_register_matched ══════════════════════════


def test_the_register_line_reaches_her_note_when_everything_matches(
    client, tenant, week, switch
):
    """⚠️ Added 2026-12-10 per ruling 2. A matching register is the quiet
    outcome and still says so — "every deduction matches" is a claim worth
    making, because its absence is what a disagreement looks like."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        _seed_register(db, tenant, matching=True)
    finally:
        db.close()
    with freeze_time(AFTER_CHEQUES, tick=True):
        words = _assert_has_words(
            _line(_prose(client, tenant), PAYROLL_REGISTER_MATCHED),
            PAYROLL_REGISTER_MATCHED)
    assert "every deduction matches" in words, words


def test_a_disagreeing_deduction_is_named_on_her_note(client, tenant, week, switch):
    """⚠️ The other branch, and the one with the money in it. The charged
    figure is the computed one plus five dollars, so the disagreement is
    constructed from the system's own arithmetic rather than from a literal."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        _, computed = _seed_register(db, tenant, matching=False)
    finally:
        db.close()
    with freeze_time(AFTER_CHEQUES, tick=True):
        words = _assert_has_words(
            _line(_prose(client, tenant), PAYROLL_REGISTER_MATCHED),
            PAYROLL_REGISTER_MATCHED)
    assert "disagree" in words, words
    assert "#7101" in words, f"the disagreeing check is not named: {words!r}"
    assert f"{computed}" in words, (
        f"the computed figure {computed} is not shown: {words!r}")


def test_the_register_line_says_nothing_before_the_cheques_land(
    tenant, week, switch
):
    """⚠️ Seeded FIRST, then frozen to Tuesday — so the only thing keeping the
    line quiet is the check-date guard. The money file records that an earlier
    version of this test asserted silence with NO register seeded, and removing
    the guard entirely left it green."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        _seed_register(db, tenant, matching=True)
    finally:
        db.close()
    with freeze_time(AFTER_CHEQUES, tick=True):
        assert _emit(tenant, fragment_id=PAYROLL_REGISTER_MATCHED) != [], (
            "the control: with the data in place and the cheques landed, it "
            "renders")
    with freeze_time("2026-11-24 10:00:00", tick=True):   # Tuesday
        assert _emit(tenant, fragment_id=PAYROLL_REGISTER_MATCHED) == []


# ════════════════════════ payroll_vacation_pay ════════════════════════════


def test_the_vacation_line_reaches_her_note(client, tenant, week, switch):
    """⚠️ Added 2026-12-10 per ruling 2."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        with freeze_time(AFTER_CHEQUES, tick=True):
            vid = _seed_vacation(db, tenant, start=VACATION_SOON)
    finally:
        db.close()
    with freeze_time(AFTER_CHEQUES, tick=True):
        line = _line(_prose(client, tenant), PAYROLL_VACATION_PAY)
        words = _assert_has_words(line, PAYROLL_VACATION_PAY)
    assert "Staring" in words, f"it does not name the person: {words!r}"
    # ⚠️ The id is asserted by `test_the_vacation_line_is_keyed_on_the_vacation`,
    # on the composer where the instance's `subject_id` is reachable. An
    # earlier draft of this line read `assert ... or True`, which cannot fail —
    # the no-op-control defect CLAUDE.md §11 names, written by hand.
    assert vid, "the fixture returned no vacation id"


def test_the_vacation_line_is_keyed_on_the_vacation(tenant, week, switch):
    """(5) IDENTITY. Two people on holiday the same week are two decisions."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        with freeze_time(AFTER_CHEQUES, tick=True):
            vid = _seed_vacation(db, tenant, start=VACATION_SOON)
    finally:
        db.close()
    with freeze_time(AFTER_CHEQUES, tick=True):
        got = [e for e in _emit(tenant, fragment_id=PAYROLL_VACATION_PAY)]
    assert len(got) == 1, got
    assert got[0].instance.subject_id == vid


def test_a_vacation_far_in_the_future_is_not_on_her_note_yet(tenant, week, switch):
    """⚠️ The control. The condition bounds itself by a horizon, so a line that
    rendered for any scheduled vacation would be announcing next summer."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        with freeze_time(AFTER_CHEQUES, tick=True):
            _seed_vacation(db, tenant, start=VACATION_FAR)
    finally:
        db.close()
    with freeze_time(AFTER_CHEQUES, tick=True):
        assert _emit(tenant, fragment_id=PAYROLL_VACATION_PAY) == []


def test_the_vacation_line_is_silent_with_the_switch_off(tenant, week, switch):
    """⚠️ **THIS TEST PASSED VACUOUSLY IN ITS FIRST DRAFT**, because its
    vacation started outside the 7-day horizon — so it returned `[]` with the
    switch ON too, and removing the data gate entirely would have left it
    green. The control runs FIRST now: the line renders with the switch on, and
    only then is the switch the reason for silence."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        _seed_vacation(db, tenant, start=VACATION_SOON)
    finally:
        db.close()
    with freeze_time(AFTER_CHEQUES, tick=True):
        assert _emit(tenant, fragment_id=PAYROLL_VACATION_PAY) != [], (
            "the control: with the switch ON and a vacation in horizon, it "
            "renders")
    with payroll_switch(tenant.company_id, False):
        with freeze_time(AFTER_CHEQUES, tick=True):
            assert _emit(tenant, fragment_id=PAYROLL_VACATION_PAY) == []
