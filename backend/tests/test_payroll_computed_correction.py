"""The arithmetic behind "pay to the end of the shift", and Susan's one press.

James, 2026-12-10: *"when an answer implies arithmetic ('pay to shift end'),
compute the proposed correction from the punches and the shift rule and offer
Susan a one-press 'Enter these hours' with the arithmetic shown."*

Six claims:

  (a) the set of answers that imply the arithmetic is DERIVED from the options'
      own `effect`, and holds in both directions;
  (b) `finding_key` round-trips through the parser that reads it back, and a
      key the parser cannot read proposes nothing rather than raising;
  (c) the hours are right — hand-proven from the punch times below, for a
      cluster of two and for a missed punch;
  (d) one press writes a correction PER PERSON and one `corrected` decision,
      and a second press proposes nothing because the day now totals the shift
      end;
  (e) every refusal says which refusal it was — no shift rule, two pay types,
      an answer implying no arithmetic, free text, an unanswered question, an
      approved week, a name carrying two employee numbers;
  (f) the proposal reaches the endpoint the card actually reads.

⚠️ **THE HOURS ARE HAND-PROVEN, NOT COMPUTED BY THE CODE UNDER TEST.** Every
expected figure below is a literal with its arithmetic written beside it, from
the punch times this file seeds. The shift is 06:30–15:30 for departments 101
and 103 (`punch_findings.DEFAULT_SHIFT_RULES`, status `default_unconfirmed`).

    Staring  Tue  in 06:30  out 13:42   worked 7h12m = 7.20 h
                                        13:42 -> 15:30 = 1h48m = 1.80 h
                                        target 7.20 + 1.80 = 9.00 h
    Leopardi Tue  in 06:30  out 13:50   worked 7h20m = 7.3333 -> 7.33 h
                                        13:50 -> 15:30 = 1h40m = 1.6667 -> 1.67 h
                                        target 7.33 + 1.67 = 9.00 h
    Hunt     Wed  in 06:30  out 11:00   worked 4h30m = 4.50 h
                  in 11:30  (unpaired)  11:30 -> 15:30 = 4h00m = 4.00 h
                                        target 4.50 + 4.00 = 8.50 h

⚠️ **EVERY DATE IS A LITERAL.** Nothing here reads `date.today()`: 2026-12-05 is
a Saturday, so 12-01 is the Tuesday, 12-02 the Wednesday, 12-03 the Thursday and
12-04 the Friday. A detector that runs Monday-to-Friday only would otherwise
pass or fail on which day somebody ran the suite.

⚠️ **THE TENANT IS THIS FILE'S OWN.** Hours are money's input and
`_payroll_tenant` exists for exactly that reason — see its module docstring.
Nothing here reads `testco`.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.models.payroll_report import (
    PayrollHoursImport, PayrollHoursLine, PayrollPunch, PayrollWeek,
)
from app.services.payroll import (
    computed_correction, hours_questions, punch_findings, punch_import,
    week_focus,
)
from tests._payroll_switch import payroll_switch
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants
from tests._two_step import tenant_token

BASE = "/api/v1/payroll-reports"

WEEK_END = date(2026, 12, 5)        # a Saturday
CHECK_DATE = date(2026, 12, 10)
TUE = date(2026, 12, 1)
WED = date(2026, 12, 2)
THU = date(2026, 12, 3)
FRI = date(2026, 12, 4)

PRODUCTION = "[103] Production"     # has a shift rule
OFFICE = "[107] Office"             # deliberately has none

MEMBERS = {
    "7001": "Staring",
    "7002": "Leopardi",
    "7003": "Hunt",
    "7004": "Bell",
    "7005": "Twin",
    "7006": "Twin",                 # ⚠️ the same punch-file name, on purpose
}

#: Every punch this file seeds: (emp_id, name, dept, day, "HH:MM").
PUNCHES = (
    # Tuesday — a cluster of two, both more than an hour early, 8 min apart.
    ("7001", "Staring", PRODUCTION, TUE, "06:30"),
    ("7001", "Staring", PRODUCTION, TUE, "13:42"),
    ("7002", "Leopardi", PRODUCTION, TUE, "06:30"),
    ("7002", "Leopardi", PRODUCTION, TUE, "13:50"),
    # Wednesday — one missed punch, in a department that HAS a shift rule.
    ("7003", "Hunt", PRODUCTION, WED, "06:30"),
    ("7003", "Hunt", PRODUCTION, WED, "11:00"),
    ("7003", "Hunt", PRODUCTION, WED, "11:30"),
    # Thursday — one missed punch, in a department that has NO shift rule.
    ("7004", "Bell", OFFICE, THU, "08:00"),
    ("7004", "Bell", OFFICE, THU, "12:00"),
    ("7004", "Bell", OFFICE, THU, "12:30"),
    # Friday — a cluster of two where one name carries two employee numbers.
    ("7001", "Staring", PRODUCTION, FRI, "06:30"),
    ("7001", "Staring", PRODUCTION, FRI, "13:42"),
    ("7005", "Twin", PRODUCTION, FRI, "06:30"),
    ("7006", "Twin", PRODUCTION, FRI, "13:50"),
)


@pytest.fixture(scope="module")
def seeded():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        tenant = create_payroll_tenant(db, members=MEMBERS)

        hours_import = PayrollHoursImport(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id,
            source_kind="employee_hours", file_sha256="e" * 64,
            filename="hours.pdf", week_end_date=WEEK_END, rows_parsed=0,
            report={})
        punch_import_row = PayrollHoursImport(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id,
            source_kind="punch_location", file_sha256="p" * 64,
            filename="punches.xlsx", week_end_date=WEEK_END,
            rows_parsed=len(PUNCHES), report={})
        db.add_all([hours_import, punch_import_row])
        db.flush()

        week = PayrollWeek(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id, week_number=49,
            week_end_date=WEEK_END, check_date=CHECK_DATE, status="imported")
        db.add(week)
        db.flush()

        for emp_id, name, dept, day, hhmm in PUNCHES:
            hour, minute = (int(x) for x in hhmm.split(":"))
            db.add(PayrollPunch(
                id=str(uuid.uuid4()), tenant_id=tenant.company_id,
                import_id=punch_import_row.id, week_end_date=WEEK_END,
                emp_id=emp_id, person_name=name, dept=dept,
                punch_at=datetime(day.year, day.month, day.day, hour, minute),
                has_location=False, origin="kiosk"))
        db.commit()

        # ── Controls. Each is a precondition every assertion below assumes,
        # and an absent one would make a refusal pass for the wrong reason.
        days = {d.name: d for d in punch_import.stored_days(
            db, tenant_id=tenant.company_id, week_end_date=WEEK_END)
            if d.on_date == TUE}
        assert set(days) == {"Staring", "Leopardi"}, days
        assert punch_findings.shift_for(PRODUCTION) is not None
        assert punch_findings.shift_for(OFFICE) is None, (
            "the no-shift-rule refusal needs a department with no rule")

        yield {
            "tenant": tenant,
            "week": week,
            "week_id": week.id,
            "hours_import_id": hours_import.id,
            "token": tenant_token(tenant.payroll_user_id, tenant.company_id),
            "headers": {"X-Company-Slug": tenant.slug,
                        "Authorization": f"Bearer "
                                         f"{tenant_token(tenant.payroll_user_id, tenant.company_id)}"},
        }
    finally:
        purge_payroll_tenants(db)
        db.close()


@pytest.fixture(autouse=True)
def clean(seeded):
    """Hours lines, questions, corrections and decisions are PER TEST.

    ⚠️ The punches are the stable world and stay; everything a test writes
    about them goes. A correction left behind would make the next test's delta
    zero, which is a real refusal and would read as one.
    """
    from app.database import SessionLocal

    tenant_id = seeded["tenant"].company_id
    db = SessionLocal()
    tables = ("payroll_hour_corrections", "payroll_week_decisions",
              "payroll_question_grants", "payroll_hours_questions",
              "payroll_hours_lines")

    def wipe():
        for table in tables:
            db.execute(text(f"DELETE FROM {table} WHERE tenant_id=:t"),
                       {"t": tenant_id})
        db.commit()

    wipe()
    try:
        yield db
    finally:
        wipe()
        db.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def switch_on(seeded):
    with payroll_switch(seeded["tenant"].company_id, True):
        yield


# ── helpers ────────────────────────────────────────────────────────────────


def _line(db, seeded, *, emp_id: str, name: str, work_date: date,
          pay_type: str, hours: str) -> None:
    """One parsed hours line — what Payentry printed for that day."""
    db.add(PayrollHoursLine(
        id=str(uuid.uuid4()), tenant_id=seeded["tenant"].company_id,
        import_id=seeded["hours_import_id"], week_end_date=WEEK_END,
        emp_id=emp_id, name=name, work_date=work_date, pay_type=pay_type,
        hours=D(hours)))
    db.commit()


def _asked_and_answered(db, seeded, *, kind: str, on_date: date,
                        option_id: str) -> dict:
    """Ask one finding and answer it, through the real services."""
    tenant = seeded["tenant"]
    key = week_focus.finding_key(kind, on_date=on_date)
    row = hours_questions.ask(
        db, tenant_id=tenant.company_id, week_end_date=WEEK_END,
        finding_key=key, finding_code=kind,
        question_text="Were they let go early?",
        why_lines=["Two left within eight minutes of each other."],
        emp_id=None, asked_by_user_id=tenant.payroll_user_id,
        asked_of_user_id=tenant.answerer_user_id)
    db.commit()
    hours_questions.answer(
        db, tenant_id=tenant.company_id, question_id=row.id,
        user_id=tenant.answerer_user_id, option_id=option_id, text=None)
    db.commit()
    return hours_questions.one(db, tenant_id=tenant.company_id,
                               question_id=row.id)


def _answered_free_text(db, seeded, *, kind: str, on_date: date) -> dict:
    tenant = seeded["tenant"]
    row = hours_questions.ask(
        db, tenant_id=tenant.company_id, week_end_date=WEEK_END,
        finding_key=week_focus.finding_key(kind, on_date=on_date),
        finding_code=kind, question_text="Were they let go early?",
        why_lines=[], emp_id=None,
        asked_by_user_id=tenant.payroll_user_id,
        asked_of_user_id=tenant.answerer_user_id)
    db.commit()
    hours_questions.answer(
        db, tenant_id=tenant.company_id, question_id=row.id,
        user_id=tenant.answerer_user_id, option_id=None,
        text="The loader broke and I sent them home, ask Dave.")
    db.commit()
    return hours_questions.one(db, tenant_id=tenant.company_id,
                               question_id=row.id)


def _by_person(proposal) -> dict:
    return {c.person_name: c for c in proposal.corrections}


# ── (a) the set is derived, and holds both ways ────────────────────────────


def test_the_shift_end_option_set_is_derived_from_the_answers_both_ways():
    """Every pair in the set has that effect, and every such option is in it.

    ⚠️ **BOTH ARMS ASSERTED NON-ZERO.** A set derived from a reworded effect
    string would be EMPTY, and an empty set satisfies "every member has the
    effect" trivially — so the forward arm alone is evidence only if the set
    has members, and the reverse arm alone is evidence only if some option
    carries the effect.
    """
    derived = computed_correction.pay_to_shift_end_options()
    assert len(derived) == 3, sorted(derived)

    for code, option_id in derived:
        option = next(o for o in hours_questions.ANSWER_OPTIONS[code]
                      if o.option_id == option_id)
        assert option.effect == computed_correction.PAY_TO_SHIFT_END_EFFECT
        # ⚠️ An option that settles must never also imply arithmetic: the Focus
        # would offer Accept and Enter-these-hours at once.
        assert option.settles is False, (code, option_id)

    carrying = {
        (code, o.option_id)
        for code, options in hours_questions.ANSWER_OPTIONS.items()
        for o in options
        if o.effect == computed_correction.PAY_TO_SHIFT_END_EFFECT
    }
    assert carrying, "no option carries the effect — the reverse arm is vacuous"
    assert carrying == derived


# ── (b) the key round-trips, and an unreadable one proposes nothing ────────


@pytest.mark.parametrize("kind,emp_id,on_date", [
    ("clustered_early_departure", None, TUE),
    ("unpaired_punch", "7001", WED),
    ("missing_rate", "7001", None),
    ("findings_unavailable", None, None),
])
def test_a_finding_key_round_trips_through_its_own_parser(kind, emp_id, on_date):
    key = week_focus.finding_key(kind, emp_id=emp_id, on_date=on_date)
    assert week_focus.parse_finding_key(key) == (kind, emp_id, on_date)


@pytest.mark.parametrize("key", ["nonsense", "", "a:b", "a:b:c:d",
                                 "clustered_early_departure::not-a-date"])
def test_a_key_the_parser_cannot_read_yields_no_day(key):
    """⚠️ No raise. A malformed key is a reason to propose nothing, not a 500
    on a Focus read."""
    _kind, _emp_id, on_date = week_focus.parse_finding_key(key)
    assert on_date is None


# ── (c) the arithmetic ─────────────────────────────────────────────────────


def test_a_cluster_of_two_proposes_one_correction_each_with_the_arithmetic(
    clean, seeded
):
    """One question, two people, two corrections — hand-proven.

        Staring  7.20 worked + 1.80 to 15:30 = 9.00; Payentry has 7.20 -> +1.80
        Leopardi 7.33 worked + 1.67 to 15:30 = 9.00; Payentry has 7.33 -> +1.67
        total                                                          +3.47
    """
    db = clean
    _line(db, seeded, emp_id="7001", name="Staring", work_date=TUE,
          pay_type="REG", hours="7.20")
    _line(db, seeded, emp_id="7002", name="Leopardi", work_date=TUE,
          pay_type="REG", hours="7.33")

    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert proposal.why_not is None, proposal.why_not
    assert proposal.skipped == ()
    people = _by_person(proposal)
    assert set(people) == {"Staring", "Leopardi"}, sorted(people)

    assert people["Staring"].hours == D("1.80")
    assert people["Leopardi"].hours == D("1.67")
    assert proposal.total_hours == D("3.47")

    for correction in proposal.corrections:
        assert correction.work_date == TUE
        assert correction.pay_type == "REG"
        # ⚠️ The provenance travels with the figure — the shift end is a
        # default nobody has agreed, and the sentence Susan reads says so.
        assert correction.shift_status == "default_unconfirmed"
        assert "15:30 shift end" in " ".join(correction.arithmetic)
        assert "default unconfirmed" in " ".join(correction.arithmetic)
        assert "they were let go early" in correction.reason
        assert len(correction.reason) <= 500

    staring = people["Staring"]
    assert staring.emp_id == "7001"
    assert "13:42" in staring.arithmetic[0]
    assert "1.80 h (108 min) later" in staring.arithmetic[1]
    assert "7.20 h in completed pairs + 1.80 h" in staring.arithmetic[2]
    assert "9.00 h for the day" in staring.arithmetic[2]
    assert "has 7.20 h REG" in staring.arithmetic[3]


def test_the_corrected_day_past_eight_hours_says_so_and_does_not_split_it(
    clean, seeded
):
    """9.00 h is 1.00 h past the daily threshold for department 103.

    ⚠️ The whole 1.80 h still lands on REG. Splitting REG and OT1 is Payentry's
    job (`overtime_rules`: *"Bridgeable doesn't recalculate overtime"*), so the
    proposal SAYS the day crosses the threshold rather than acting on it.
    """
    db = clean
    _line(db, seeded, emp_id="7001", name="Staring", work_date=TUE,
          pay_type="REG", hours="7.20")
    _line(db, seeded, emp_id="7002", name="Leopardi", work_date=TUE,
          pay_type="REG", hours="7.33")

    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="sent_home")
    proposal = computed_correction.propose(db, seeded["week"], question)
    staring = _by_person(proposal)["Staring"]

    assert staring.pay_type == "REG"
    assert staring.overtime_note is not None
    assert "1.00 h of the corrected 9.00 h" in staring.overtime_note
    assert "department 103" in staring.overtime_note
    assert "all 1.80 h are entered as REG" in staring.overtime_note


def test_a_missed_punch_proposes_from_the_punch_that_was_never_closed(
    clean, seeded
):
    """Hunt: 4.50 worked in one pair + 4.00 from the open 11:30 punch = 8.50.

    Payentry has 4.50 for the day, so the correction is +4.00.
    """
    db = clean
    _line(db, seeded, emp_id="7003", name="Hunt", work_date=WED,
          pay_type="REG", hours="4.50")

    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="worked_full_shift")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert proposal.why_not is None, proposal.why_not
    assert len(proposal.corrections) == 1
    hunt = proposal.corrections[0]
    assert hunt.person_name == "Hunt"
    assert hunt.emp_id == "7003"
    assert hunt.work_date == WED
    assert hunt.hours == D("4.00")
    assert "11:30" in hunt.arithmetic[0]
    assert "4.00 h (240 min) later" in hunt.arithmetic[1]
    assert "4.50 h in completed pairs + 4.00 h" in hunt.arithmetic[2]
    assert "8.50 h for the day" in hunt.arithmetic[2]


def test_the_shown_figure_and_the_delta_reconcile_to_the_target_exactly(
    clean, seeded
):
    """⚠️ **A SUB-HUNDREDTH PARSED FIGURE, WHICH IS THE ONLY CASE THAT BITES.**

    `payroll_hours_lines.hours` is `Numeric(10, 4)`, so a day can arrive as
    7.2050. Rounding only the DISPLAY would show "the week has 7.21 h" beside a
    delta taken from 7.2050 — and 7.21 + 1.80 is 9.01, not the 9.00 target the
    line above it states. Susan would be reading arithmetic that does not add
    up, under a button that enters it.

        worked 7.20 + 1.80 to 15:30 = 9.00 target
        Payentry has 7.2050, shown as 7.21
        delta 9.00 - 7.21 = 1.79          <- taken from the SHOWN figure
        7.21 + 1.79 = 9.00                <- reconciles exactly

    ⚠️ The other arithmetic tests seed exactly 7.20, which quantizes to itself —
    so they pass under either rule and are no evidence about this one. Found by
    break-testing them: the break "round the display only" left both green.
    """
    db = clean
    _line(db, seeded, emp_id="7001", name="Staring", work_date=TUE,
          pay_type="REG", hours="7.2050")
    _line(db, seeded, emp_id="7002", name="Leopardi", work_date=TUE,
          pay_type="REG", hours="7.33")

    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    staring = _by_person(computed_correction.propose(
        db, seeded["week"], question))["Staring"]

    assert staring.hours == D("1.79")
    assert "has 7.21 h REG" in staring.arithmetic[3]
    assert "9.00 h for the day" in staring.arithmetic[2]
    # The claim in one line: what is shown, plus what is entered, is the target.
    assert D("7.21") + staring.hours == D("9.00")


def test_a_day_with_no_parsed_hours_at_all_enters_the_whole_target(
    clean, seeded
):
    """⚠️ The commonest real case: a day that never reached Payentry's export.

    Nothing is seeded for Wednesday, so the delta is the whole 8.50 h rather
    than a difference against a line that does not exist.
    """
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="worked_full_shift")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert len(proposal.corrections) == 1
    hunt = proposal.corrections[0]
    assert hunt.hours == D("8.50")
    assert "no hours for that day" in hunt.arithmetic[3]
    assert "enters 8.50 h as REG" in hunt.arithmetic[3]


# ── (d) one press, and the second press ────────────────────────────────────


def test_one_press_writes_a_correction_per_person_and_one_corrected_decision(
    client, clean, seeded, switch_on
):
    """The endpoint Susan's button posts to, end to end.

    ⚠️ **THE REQUEST CARRIES NO FIGURES.** The body is empty; the hours below
    are what the server re-derived from the punches.
    """
    db = clean
    _line(db, seeded, emp_id="7001", name="Staring", work_date=TUE,
          pay_type="REG", hours="7.20")
    _line(db, seeded, emp_id="7002", name="Leopardi", work_date=TUE,
          pay_type="REG", hours="7.33")
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")

    r = client.post(
        f"{BASE}/weeks/{seeded['week_id']}/questions/{question['id']}"
        f"/enter-hours", headers=seeded["headers"])
    assert r.status_code == 201, r.text[:400]
    body = r.json()

    assert body["decision"]["outcome"] == "corrected"
    assert "Staring +1.80" in body["decision"]["note"]
    assert "Leopardi +1.67" in body["decision"]["note"]

    entered = {c["emp_id"]: c for c in body["corrections"]}
    assert set(entered) == {"7001", "7002"}
    assert entered["7001"]["hours"] == "1.8000"
    assert entered["7002"]["hours"] == "1.6700"
    assert all(c["work_date"] == TUE.isoformat() for c in body["corrections"])
    assert all(c["pay_type"] == "REG" for c in body["corrections"])

    # The rows are really there, and the decision is keyed on the finding.
    stored = db.execute(text(
        "SELECT emp_id, hours FROM payroll_hour_corrections "
        "WHERE tenant_id=:t AND superseded_at IS NULL ORDER BY emp_id"),
        {"t": seeded["tenant"].company_id}).all()
    assert [(e, D(str(h))) for e, h in stored] == [
        ("7001", D("1.8000")), ("7002", D("1.6700"))]

    decisions = db.execute(text(
        "SELECT finding_key, outcome FROM payroll_week_decisions "
        "WHERE tenant_id=:t AND superseded_at IS NULL"),
        {"t": seeded["tenant"].company_id}).all()
    assert decisions == [(week_focus.finding_key(
        "clustered_early_departure", on_date=TUE), "corrected")]


def test_a_second_press_proposes_nothing_because_the_day_now_totals_the_shift_end(
    client, clean, seeded, switch_on
):
    """⚠️ What makes one press safe to offer at all.

    The delta is measured against parsed PLUS live corrections, so once the
    hours are in, the same question computes zero and the button goes away. A
    delta against the import alone would re-offer the same 1.80 h for ever.
    """
    db = clean
    _line(db, seeded, emp_id="7001", name="Staring", work_date=TUE,
          pay_type="REG", hours="7.20")
    _line(db, seeded, emp_id="7002", name="Leopardi", work_date=TUE,
          pay_type="REG", hours="7.33")
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    url = (f"{BASE}/weeks/{seeded['week_id']}/questions/{question['id']}"
           f"/enter-hours")

    assert client.post(url, headers=seeded["headers"]).status_code == 201

    db.expire_all()
    again = computed_correction.propose(
        db, seeded["week"],
        hours_questions.one(db, tenant_id=seeded["tenant"].company_id,
                            question_id=question["id"]))
    assert again.corrections == ()
    assert "already totals 9.00 h" in (again.why_not or "")
    assert "nothing to add" in (again.why_not or "")

    second = client.post(url, headers=seeded["headers"])
    assert second.status_code == 422, second.text[:300]
    assert "nothing to add" in second.json()["detail"]

    # ⚠️ And the refused press wrote nothing — two rows, not four.
    count = db.execute(text(
        "SELECT count(*) FROM payroll_hour_corrections WHERE tenant_id=:t"),
        {"t": seeded["tenant"].company_id}).scalar_one()
    assert count == 2


# ── (e) the refusals, each saying which ────────────────────────────────────


def test_an_answer_that_implies_no_arithmetic_proposes_nothing_and_says_why(
    clean, seeded
):
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="never_worked")
    proposal = computed_correction.propose(db, seeded["week"], question)
    assert proposal.corrections == ()
    assert proposal.why_not == (
        "that answer does not imply any arithmetic, so there is nothing to "
        "compute")


def test_a_free_text_answer_proposes_nothing_and_says_why(clean, seeded):
    db = clean
    question = _answered_free_text(
        db, seeded, kind="clustered_early_departure", on_date=TUE)
    proposal = computed_correction.propose(db, seeded["week"], question)
    assert proposal.corrections == ()
    assert "his own words" in (proposal.why_not or "")


def test_an_unanswered_question_proposes_nothing_and_says_why(clean, seeded):
    db = clean
    tenant = seeded["tenant"]
    row = hours_questions.ask(
        db, tenant_id=tenant.company_id, week_end_date=WEEK_END,
        finding_key=week_focus.finding_key("clustered_early_departure",
                                           on_date=TUE),
        finding_code="clustered_early_departure", question_text="Well?",
        why_lines=[], emp_id=None,
        asked_by_user_id=tenant.payroll_user_id,
        asked_of_user_id=tenant.answerer_user_id)
    db.commit()
    question = hours_questions.one(db, tenant_id=tenant.company_id,
                                   question_id=row.id)
    proposal = computed_correction.propose(db, seeded["week"], question)
    assert proposal.corrections == ()
    assert proposal.why_not == "that question has not been answered"


def test_a_department_with_no_shift_rule_proposes_nothing_and_names_it(
    clean, seeded
):
    """Bell is in [107] Office, which has no shift rule and gets no findings.

    ⚠️ The missed-punch detector fires for EVERY department — hours worked are
    a fact and need no rule — so the finding exists and the arithmetic is what
    has to refuse. Measured on the real week 44: 10 of 17 people in the punch
    file are outside every shift rule.
    """
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=THU,
        option_id="worked_full_shift")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert proposal.corrections == ()
    assert len(proposal.skipped) == 1
    who, why = proposal.skipped[0]
    assert who == "Bell"
    assert "[107] Office has no shift rule" in why
    assert "Bell — " in (proposal.why_not or "")


def test_a_day_with_two_pay_types_refuses_rather_than_choosing_one(
    clean, seeded
):
    """⚠️ Which of REG and OT1 an added hour belongs to is the overtime split.

    Putting it on one of two would be answering that question by accident, so
    the proposal is withheld and names both types.
    """
    db = clean
    _line(db, seeded, emp_id="7003", name="Hunt", work_date=WED,
          pay_type="REG", hours="4.00")
    _line(db, seeded, emp_id="7003", name="Hunt", work_date=WED,
          pay_type="OT1", hours="0.50")

    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="worked_full_shift")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert proposal.corrections == ()
    who, why = proposal.skipped[0]
    assert who == "Hunt"
    assert "already has OT1 and REG hours" in why
    assert "enter it by hand" in why


def test_a_name_carrying_two_employee_numbers_is_skipped_and_others_compute(
    clean, seeded
):
    """⚠️ Refused rather than resolved, and the rest of the cluster still runs.

    "Twin" has punches under 7005 and 7006. Attributing a man's hours to one of
    two numbers is the silent fuzzy match the punch ruling forbids — so Twin is
    skipped WITH A REASON, and Staring's 9.00 h is still proposed. A cluster of
    two where one is skipped must not render as a cluster of one.
    """
    db = clean
    question = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=FRI,
        option_id="let_go_early")
    proposal = computed_correction.propose(db, seeded["week"], question)

    assert [c.person_name for c in proposal.corrections] == ["Staring"]
    # 7.20 worked + 1.80 to the shift end, against a day with no parsed hours.
    assert proposal.corrections[0].hours == D("9.00")

    assert len(proposal.skipped) == 1
    who, why = proposal.skipped[0]
    assert who == "Twin"
    assert "carries 2 employee numbers" in why
    assert "7005, 7006" in why


def test_the_press_is_refused_on_an_approved_week_and_writes_nothing(
    client, clean, seeded, switch_on
):
    """⚠️ `record_correction` already refuses an approved week; this proves the
    one-press path goes THROUGH it rather than around it.

    ⚠️ **THE `decisions == 0` ASSERTION IS DEFENSIVE, NOT LOAD-BEARING, AND THE
    DIFFERENCE IS MEASURED.** Break-tested 2026-12-14: recording the decision
    BEFORE the corrections leaves this test green, because the route never
    commits and the session is rolled back on the exception — the transaction
    supplies the atomicity, not `apply`'s ordering. Kept anyway: it is
    independence from a rollback this module did not choose, and it would fire
    the day something commits mid-path. But a reader must not take it as
    watching the ordering, because it is not.
    """
    db = clean
    _line(db, seeded, emp_id="7003", name="Hunt", work_date=WED,
          pay_type="REG", hours="4.50")
    question = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="worked_full_shift")

    db.execute(text("UPDATE payroll_weeks SET status='approved' WHERE id=:i"),
               {"i": seeded["week_id"]})
    db.commit()
    try:
        r = client.post(
            f"{BASE}/weeks/{seeded['week_id']}/questions/{question['id']}"
            f"/enter-hours", headers=seeded["headers"])
        assert r.status_code == 422, r.text[:300]
        assert "approved" in r.json()["detail"]
        count = db.execute(text(
            "SELECT count(*) FROM payroll_hour_corrections WHERE tenant_id=:t"),
            {"t": seeded["tenant"].company_id}).scalar_one()
        assert count == 0, "a refused press must write nothing"
        decisions = db.execute(text(
            "SELECT count(*) FROM payroll_week_decisions WHERE tenant_id=:t"),
            {"t": seeded["tenant"].company_id}).scalar_one()
        assert decisions == 0, (
            "the decision must not land without its corrections")
    finally:
        db.execute(text("UPDATE payroll_weeks SET status='imported' "
                        "WHERE id=:i"), {"i": seeded["week_id"]})
        db.commit()


# ── (f) what the card reads ────────────────────────────────────────────────


def test_the_questions_endpoint_carries_the_proposal_and_its_absence_reason(
    client, clean, seeded, switch_on
):
    """⚠️ **THE CARD READS THIS ENDPOINT, NOT THE FOCUS PAYLOAD.** Asserting
    `propose` alone would leave the button's actual source unexercised — the
    shape this codebase calls complete machinery behind an unprovisioned
    entrance."""
    db = clean
    _line(db, seeded, emp_id="7001", name="Staring", work_date=TUE,
          pay_type="REG", hours="7.20")
    _line(db, seeded, emp_id="7002", name="Leopardi", work_date=TUE,
          pay_type="REG", hours="7.33")
    answered = _asked_and_answered(
        db, seeded, kind="clustered_early_departure", on_date=TUE,
        option_id="let_go_early")
    no_arithmetic = _asked_and_answered(
        db, seeded, kind="unpaired_punch", on_date=WED,
        option_id="never_worked")

    r = client.get(f"{BASE}/weeks/{seeded['week_id']}/questions",
                   headers=seeded["headers"])
    assert r.status_code == 200, r.text[:300]
    by_id = {q["id"]: q for q in r.json()["questions"]}

    offered = by_id[answered["id"]]
    assert offered["computed_correction_absent"] is None
    assert offered["computed_correction"]["total_hours"] == "3.47"
    assert len(offered["computed_correction"]["corrections"]) == 2
    people = {c["person"]: c
              for c in offered["computed_correction"]["corrections"]}
    assert people["Staring"]["hours"] == "1.80"
    assert people["Staring"]["arithmetic"], "the working is what Susan reads"
    assert people["Staring"]["shift_status"] == "default_unconfirmed"

    # ⚠️ Said, not left absent. "No proposal" and "the key never arrived" are
    # the same screen otherwise.
    declined = by_id[no_arithmetic["id"]]
    assert declined["computed_correction"] is None
    assert "does not imply any arithmetic" in declined[
        "computed_correction_absent"]
