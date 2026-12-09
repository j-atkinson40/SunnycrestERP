"""The answer comes back, the note says who we are waiting on, and the clock
takes the question away.

PR C. Four claims:

  (a) Tom's answer reaches Susan's Focus, and an answer that plainly means
      "nothing to change" offers her a one-press decision labelled with his
      words — while one that implies arithmetic does not;
  (b) her note says who she is waiting on, grouped by person and naming the
      week;
  (c) Tuesday 12:00 puts a line on HIS note, and Wednesday 09:00 takes the
      question back to her — both on a frozen clock, never on today's date;
  (d) the two deadlines are rules with status `assumed`, carrying no column.

⚠️ **EVERY CLOCK IN THIS FILE IS FROZEN OR INJECTED.** The six calendar-
dependent failures fixed in #56, and the union-form walk fixed in PR B, were
both the same defect: a check that reads today's date passes or fails on which
day somebody runs it. Nothing here calls `date.today()`.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.models.payroll_report import (
    PayrollHoursImport, PayrollHoursLine, PayrollRate, PayrollReportEmployee,
    PayrollRuleSet, PayrollWeek, PayrollWeekLine,
)
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User
from app.services.payroll import hours_answer, hours_questions
from app.services.payroll.rules import DEFAULT_RULE_PROVENANCE, DEFAULT_RULES, RULE_FIELDS
from tests._payroll_switch import payroll_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture
from tests._two_step import tenant_token

_canonical_tenant = make_canonical_tenant_fixture()

HEADERS = {"X-Company-Slug": "testco"}
BASE = "/api/v1/payroll-reports"

#: A Saturday. Its Tuesday is the 8th and its Wednesday the 9th.
WEEK_END = date(2026, 12, 5)
CHECK_DATE = date(2026, 12, 10)

BEFORE_REMINDER = datetime(2026, 12, 8, 11, 59)   # Tue 11:59
AT_REMINDER = datetime(2026, 12, 8, 12, 0)        # Tue 12:00
BEFORE_RETURN = datetime(2026, 12, 9, 8, 59)      # Wed 08:59
AT_RETURN = datetime(2026, 12, 9, 9, 0)           # Wed 09:00

SUSAN, SUSAN_ROLE = "pc-susan", "pc-susan-role"
TOM, TOM_ROLE = "pc-tom", "pc-tom-role"
IDS = ((SUSAN, SUSAN_ROLE), (TOM, TOM_ROLE))


@pytest.fixture(scope="module")
def seeded():
    from app.database import SessionLocal
    from app.services.payroll import service as payroll_service

    db = SessionLocal()

    def wipe():
        db.execute(text("DELETE FROM payroll_hours_questions WHERE tenant_id=:t"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_week_decisions WHERE tenant_id=:t"), {"t": TESTCO_ID})
        for tbl, col in (("payroll_week_results", "week_id"), ("payroll_week_lines", "week_id")):
            db.execute(text(f"DELETE FROM {tbl} WHERE {col} IN "
                            "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"), {"t": TESTCO_ID})
        for tbl in ("payroll_weeks", "payroll_hours_lines", "payroll_hours_imports",
                    "payroll_rule_sets"):
            db.execute(text(f"DELETE FROM {tbl} WHERE tenant_id=:t"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_rates WHERE employee_id IN "
                        "(SELECT id FROM payroll_report_employees WHERE tenant_id=:t)"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t"), {"t": TESTCO_ID})
        for uid, rid in IDS:
            db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": uid})
            db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})
            db.execute(text("DELETE FROM role_permissions WHERE role_id=:r"), {"r": rid})
            db.execute(text("DELETE FROM roles WHERE id=:r"), {"r": rid})
        db.commit()

    try:
        wipe()
        db.add(PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                              effective_date=date(2026, 1, 1)))
        e = PayrollReportEmployee(
            id=str(uuid.uuid4()), tenant_id=TESTCO_ID, payentry_file_number="6001",
            display_name="Staring", dept="PRECAST", is_union_member=True,
            active=True, initiation_fee_due=False)
        db.add(e); db.flush()
        db.add(PayrollRate(id=str(uuid.uuid4()), employee_id=e.id,
                           reg_rate=D("30.00"), ot_rate=D("45.00"),
                           effective_date=date(2026, 1, 1)))
        imp = PayrollHoursImport(
            id=str(uuid.uuid4()), tenant_id=TESTCO_ID, source_kind="employee_hours",
            file_sha256="c" * 64, filename="pc.pdf", week_end_date=WEEK_END,
            rows_parsed=1, report={})
        db.add(imp); db.flush()
        wk = PayrollWeek(id=str(uuid.uuid4()), tenant_id=TESTCO_ID, week_number=49,
                         week_end_date=WEEK_END, check_date=CHECK_DATE,
                         status="imported")
        db.add(wk); db.flush()
        db.add(PayrollWeekLine(id=str(uuid.uuid4()), week_id=wk.id,
                               employee_id=e.id, reg_hrs=D("40.00"), ot_hrs=D("0.00")))
        db.add(PayrollHoursLine(
            id=str(uuid.uuid4()), tenant_id=TESTCO_ID, import_id=imp.id,
            week_end_date=WEEK_END, emp_id="6001", name="Staring",
            work_date=WEEK_END, pay_type="REG", hours=D("8.00")))
        db.commit()
        payroll_service.calculate_week(db, wk)
        db.commit()

        for uid, rid, perms in (
            (SUSAN, SUSAN_ROLE, ("payroll.view", "payroll.approve")),
            (TOM, TOM_ROLE, (hours_answer.HOURS_ANSWER,)),
        ):
            db.add(Role(id=rid, company_id=TESTCO_ID, name=f"PC {uid}", slug=rid,
                        is_system=False, is_active=True, limited_to_areas=None))
            db.flush()
            for key in perms:
                db.add(RolePermission(role_id=rid, permission_key=key))
            db.add(User(id=uid, email=f"{uid}@testco.example.com",
                        hashed_password="not-a-credential",
                        first_name=uid.split("-")[-1].title(), last_name="Payroll",
                        role_id=rid, company_id=TESTCO_ID))
        db.commit()

        yield {"week_id": wk.id,
               "tokens": {k: tenant_token(k, TESTCO_ID) for k in (SUSAN, TOM)}}
    finally:
        wipe()
        db.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def switch_on():
    with payroll_switch(TESTCO_ID, True):
        yield


@pytest.fixture(autouse=True)
def clean(seeded):
    from app.database import SessionLocal
    db = SessionLocal()
    for i in range(2):
        db.execute(text("DELETE FROM payroll_hours_questions WHERE tenant_id=:t"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_week_decisions WHERE tenant_id=:t"), {"t": TESTCO_ID})
        db.commit()
        if i == 0:
            yield
    db.close()


def _auth(seeded, who):
    return {**HEADERS, "Authorization": f"Bearer {seeded['tokens'][who]}"}


def _ask(client, seeded, code="clustered_early_departure"):
    r = client.post(
        f"{BASE}/weeks/{seeded['week_id']}/questions",
        data={"finding_key": f"{code}::6001", "finding_code": code,
              "question_text": "Were they let go early?",
              "why": "Three of nine left within four minutes.",
              "emp_id": "6001", "asked_of_user_id": TOM},
        headers=_auth(seeded, SUSAN))
    assert r.status_code == 201, r.text[:200]
    return r.json()["id"]


# ── (a) the answer reaches Susan ────────────────────────────────────────────


def test_an_answer_that_needs_nothing_doing_offers_a_one_press_decision(
    client, seeded, switch_on
):
    qid = _ask(client, seeded)
    client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                data={"option_id": "left_on_their_own"}, headers=_auth(seeded, TOM))

    focus = client.get(f"{BASE}/weeks/{seeded['week_id']}/focus",
                       headers=_auth(seeded, SUSAN)).json()
    q = next(x for x in focus["questions"] if x["id"] == qid)
    assert q["status"] == "answered"
    assert q["answer_settles"] is True
    # ⚠️ Labelled with HIS NAME and HIS WORDS — James's "Tom: they were let go
    # early". A decision labelled with the outcome code would make Susan
    # reconstruct who said it.
    # ⚠️ The FULL display name. James wrote "Tom: they were let go early" as
    # shorthand; everything else on this surface (`asked_of`, `answered_by`)
    # uses the full name, and two conventions on one card would read as a bug.
    assert q["decision_label"] == "Tom Payroll: they left on their own"
    assert q["answer_effect"] == "Pay as punched."


def test_an_answer_that_implies_arithmetic_does_NOT_offer_one(
    client, seeded, switch_on
):
    """⚠️ **THE RESTRAINT IS THE POINT.** "Pay to the end of the shift" means
    somebody has to enter hours. A one-press `settled` there would record the
    week as dealt with while the correction had not been made — and nothing
    downstream would ever contradict it."""
    qid = _ask(client, seeded)
    client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                data={"option_id": "let_go_early"}, headers=_auth(seeded, TOM))

    focus = client.get(f"{BASE}/weeks/{seeded['week_id']}/focus",
                       headers=_auth(seeded, SUSAN)).json()
    q = next(x for x in focus["questions"] if x["id"] == qid)
    # His answer is STILL THERE — it is shown, it just gets no button.
    assert q["answer_label"] == "They were let go early"
    assert q["answer_effect"] == "Pay to the end of the shift."
    assert q["answer_settles"] is False
    assert q["decision_label"] is None


def test_a_free_text_answer_comes_back_in_his_words_for_her_to_decide(
    client, seeded, switch_on
):
    qid = _ask(client, seeded)
    client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                data={"option_id": "", "text": "Compressor went, I sent them home."},
                headers=_auth(seeded, TOM))

    focus = client.get(f"{BASE}/weeks/{seeded['week_id']}/focus",
                       headers=_auth(seeded, SUSAN)).json()
    q = next(x for x in focus["questions"] if x["id"] == qid)
    assert q["answer_text"] == "Compressor went, I sent them home."
    assert q["answer_option_id"] is None
    assert q["answer_settles"] is False      # she decides
    assert q["answered_by"] == "Tom Payroll"


def test_the_answer_survives_the_finding_ceasing_to_fire(client, seeded, switch_on):
    """⚠️ Findings recompute on every Focus open; a question outlives them.

    A question keyed only into the live findings list would VANISH the moment
    somebody entered the correction that stopped the finding — taking Tom's
    answer with it, silently.
    """
    qid = _ask(client, seeded, code="a_finding_that_will_not_recur")
    client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                data={"option_id": "", "text": "it was me"},
                headers=_auth(seeded, TOM))
    focus = client.get(f"{BASE}/weeks/{seeded['week_id']}/focus",
                       headers=_auth(seeded, SUSAN)).json()
    live = {f["code"] for f in focus["findings"]}
    assert "a_finding_that_will_not_recur" not in live, "the fixture is not testing this"
    assert any(x["id"] == qid for x in focus["questions"])


# ── (b) the note says who we are waiting on ─────────────────────────────────


def test_waiting_on_groups_by_person_and_names_the_week(client, seeded, switch_on):
    from app.database import SessionLocal

    _ask(client, seeded, code="clustered_early_departure")
    _ask(client, seeded, code="early_clock_in")

    db = SessionLocal()
    try:
        waiting = hours_questions.waiting_on(db, tenant_id=TESTCO_ID)
    finally:
        db.close()
    # ⚠️ ONE entry, not two. "Waiting on Tom" twice is not the sentence.
    assert len(waiting) == 1
    assert waiting[0]["name"] == "Tom Payroll"
    assert waiting[0]["count"] == 2
    assert waiting[0]["weeks"] == [WEEK_END.isoformat()]


def test_an_answered_question_stops_being_waited_on(client, seeded, switch_on):
    from app.database import SessionLocal

    qid = _ask(client, seeded)
    client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                data={"option_id": "left_on_their_own"}, headers=_auth(seeded, TOM))
    db = SessionLocal()
    try:
        assert hours_questions.waiting_on(db, tenant_id=TESTCO_ID) == []
    finally:
        db.close()


# ── (c) the two deadlines, on a frozen clock ────────────────────────────────


def test_the_reminder_appears_at_tuesday_noon_and_not_a_minute_before(
    client, seeded, switch_on
):
    from app.database import SessionLocal

    _ask(client, seeded)
    db = SessionLocal()
    try:
        before = hours_questions.needs_reminder(
            db, tenant_id=TESTCO_ID, user_id=TOM, now_local=BEFORE_REMINDER)
        at = hours_questions.needs_reminder(
            db, tenant_id=TESTCO_ID, user_id=TOM, now_local=AT_REMINDER)
    finally:
        db.close()
    assert before == [], "the nudge fired before Tuesday noon"
    assert len(at) == 1, "the nudge did not fire at Tuesday noon"


def test_the_reminder_stops_once_the_question_has_gone_back(
    client, seeded, switch_on
):
    """⚠️ The window is [reminder, return). A nudge about a question that has
    returned would send him to a page where it is gone."""
    from app.database import SessionLocal

    _ask(client, seeded)
    db = SessionLocal()
    try:
        assert len(hours_questions.needs_reminder(
            db, tenant_id=TESTCO_ID, user_id=TOM, now_local=BEFORE_RETURN)) == 1
        assert hours_questions.needs_reminder(
            db, tenant_id=TESTCO_ID, user_id=TOM, now_local=AT_RETURN) == []
    finally:
        db.close()


def test_wednesday_nine_returns_it_and_shuts_his_view_of_the_week(
    client, seeded, switch_on
):
    from app.database import SessionLocal

    qid = _ask(client, seeded)
    db = SessionLocal()
    try:
        # ⚠️ NOT YET at 08:59 — the control that makes the 09:00 result mean
        # something. Without it, a sweep that returned everything always would
        # pass the assertion below.
        assert hours_questions.return_unanswered(
            db, tenant_id=TESTCO_ID, now_local=BEFORE_RETURN) == []
        db.commit()

        returned = hours_questions.return_unanswered(
            db, tenant_id=TESTCO_ID, now_local=AT_RETURN)
        db.commit()
        assert [r.id for r in returned] == [qid]
        assert db.execute(text(
            "SELECT status FROM payroll_hours_questions WHERE id=:q"),
            {"q": qid}).scalar() == "returned"
        # ⚠️ `returned`, NOT `withdrawn` — nobody took it back, a deadline did.
        assert db.execute(text(
            "SELECT count(*) FROM payroll_question_grants "
            "WHERE question_id=:q AND revoked_at IS NULL"),
            {"q": qid}).scalar() == 0, "his view of the week stayed open"
    finally:
        db.close()

    # And he is refused the timecard he could read ten minutes earlier.
    r = client.get(f"{BASE}/hours-answer/weeks/{seeded['week_id']}/timecard/6001",
                   headers=_auth(seeded, TOM))
    assert r.status_code == 403, r.text[:200]


def test_an_answered_question_is_never_returned(client, seeded, switch_on):
    from app.database import SessionLocal

    qid = _ask(client, seeded)
    client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                data={"option_id": "left_on_their_own"}, headers=_auth(seeded, TOM))
    db = SessionLocal()
    try:
        assert hours_questions.return_unanswered(
            db, tenant_id=TESTCO_ID, now_local=AT_RETURN) == []
        assert db.execute(text(
            "SELECT status FROM payroll_hours_questions WHERE id=:q"),
            {"q": qid}).scalar() == "answered"
    finally:
        db.close()


def test_the_sweep_is_idempotent(client, seeded, switch_on):
    """A second pass in the same quarter hour finds nothing to do."""
    from app.database import SessionLocal

    _ask(client, seeded)
    db = SessionLocal()
    try:
        first = hours_questions.return_unanswered(
            db, tenant_id=TESTCO_ID, now_local=AT_RETURN)
        db.commit()
        second = hours_questions.return_unanswered(
            db, tenant_id=TESTCO_ID, now_local=AT_RETURN)
        db.commit()
        assert len(first) == 1 and second == []
    finally:
        db.close()


def test_the_deadlines_are_derived_from_the_week_not_from_today():
    """⚠️ **THE #56 CLASS, PINNED.** Three different weeks, three different
    deadlines, computed without reading the clock at all."""
    from app.services.payroll.hours_questions import reminder_due_at, return_due_at

    for week_end, tue, wed in (
        (date(2026, 12, 5), date(2026, 12, 8), date(2026, 12, 9)),
        (date(2026, 11, 28), date(2026, 12, 1), date(2026, 12, 2)),
        (date(2027, 1, 2), date(2027, 1, 5), date(2027, 1, 6)),
    ):
        r, t = reminder_due_at(week_end), return_due_at(week_end)
        assert r.date() == tue and r.time() == time(12, 0), (week_end, r)
        assert t.date() == wed and t.time() == time(9, 0), (week_end, t)
        assert r < t


# ── (d) the rules ───────────────────────────────────────────────────────────


def test_both_deadlines_are_rules_with_status_assumed_and_no_column():
    for key in ("question_reminder", "question_return"):
        prov = DEFAULT_RULE_PROVENANCE[key]
        assert prov["status"] == "assumed", (key, prov)
        # ⚠️ The key is `source`, not `note` — `rule_provenance`'s own shape.
        assert "James, 2026-12-09" in prov["source"]
    # ⚠️ NO COLUMN, so no migration and no per-tenant variation pretended.
    assert not any(f.startswith("question_") for f in RULE_FIELDS)
    # Positive control: the catalogue CAN see a field, so the absence above is
    # a finding rather than an empty list.
    assert len(RULE_FIELDS) > 5
    assert DEFAULT_RULES.question_reminder_weekday == 1      # Tuesday
    assert DEFAULT_RULES.question_reminder_time == time(12, 0)
    assert DEFAULT_RULES.question_return_weekday == 2        # Wednesday
    assert DEFAULT_RULES.question_return_time == time(9, 0)


def test_the_current_week_carries_both_deadlines_and_who_said_so(client, seeded):
    """⚠️ **NOT `GET /rules` — AND MY FIRST VERSION ASSERTED THAT AND WAS
    WRONG.** That endpoint serves provenance per STORED COLUMN, and these two
    deliberately have none, so they would never appear there however correct
    the provenance entry was. A rule stated on a screen with nobody able to
    say who decided it is the condition `rule_provenance` exists to prevent,
    so they travel on the week payload beside the cutoff's."""
    r = client.get(f"{BASE}/weeks/current", headers=_auth(seeded, SUSAN))
    assert r.status_code == 200, r.text[:300]
    d = r.json()["question_deadlines"]
    assert d["reminder_provenance"]["status"] == "assumed"
    assert d["return_provenance"]["status"] == "assumed"
    assert "James, 2026-12-09" in d["reminder_provenance"]["source"]
    # Tuesday noon, Wednesday nine — derived from the week, whichever week it is.
    assert d["reminder_at"].endswith("T12:00:00")
    assert d["return_at"].endswith("T09:00:00")
    assert d["reminder_at"] < d["return_at"]
