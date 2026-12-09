"""Susan asks, Tom answers — and the door opens and shuts with the question.

PR B. Four claims:

  (a) asking writes the question AND the grant, in one transaction, and the
      answerer's list and timecard open for exactly that person and week;
  (b) answering, passing and withdrawing each CLOSE the grant — a question that
      is no longer open must not leave somebody able to read a man's week;
  (c) ruling 3: an area-limited holder passes the guard on the answerer routes
      and sees exactly their granted person-week, nothing with no grant, and
      nothing of another week;
  (d) every question and every answer is recorded with who and when.

⚠️ **(b) IS THE ONE THAT WOULD FAIL QUIETLY.** A grant left open after its
question closes looks like nothing at all: no error, no symptom, and the holder
simply keeps a view nobody intended. So every closing path is asserted on the
GRANT ROW as well as on the question's status.
"""
from __future__ import annotations

import uuid
from datetime import date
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
from app.services.payroll.validation import FLAG_CATALOG
from tests._payroll_switch import payroll_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture
from tests._two_step import tenant_token

_canonical_tenant = make_canonical_tenant_fixture()

HEADERS = {"X-Company-Slug": "testco"}
BASE = "/api/v1/payroll-reports"

WEEK_END = date(2026, 12, 5)
OTHER_WEEK_END = date(2026, 11, 28)
CHECK_DATE = date(2026, 12, 10)

MEMBERS = {"8001": "Staring", "8002": "Leopardi"}

SUSAN, SUSAN_ROLE = "hq-susan", "hq-susan-role"
TOM, TOM_ROLE = "hq-tom", "hq-tom-role"
PAT, PAT_ROLE = "hq-pat", "hq-pat-role"          # a second answerer, for Pass
YARD, YARD_ROLE = "hq-yard", "hq-yard-role"      # area-limited answerer
#: ⚠️ An active user holding NO payroll permission, created rather than made by
#: stripping a shared role for one test. The first draft deleted Pat's
#: permission and put it back in a `finally` — which (a) left Pat broken for
#: every later test if the body raised, and (b) DID raise, because the restore
#: INSERT omitted `role_permissions.id`. A fixture that has to be repaired is a
#: fixture that can fail to be.
MUTE, MUTE_ROLE = "hq-mute", "hq-mute-role"
IDS = ((SUSAN, SUSAN_ROLE), (TOM, TOM_ROLE), (PAT, PAT_ROLE),
       (YARD, YARD_ROLE), (MUTE, MUTE_ROLE))

FINDING_KEY = "clustered_early_departure::2026-12-02"
FINDING_CODE = "clustered_early_departure"


@pytest.fixture(scope="module")
def seeded():
    """Two weeks, two members, and four people with four different jobs."""
    from app.database import SessionLocal
    from app.services.payroll import service as payroll_service

    db = SessionLocal()

    def wipe():
        db.execute(text("DELETE FROM payroll_hours_questions WHERE tenant_id=:t"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"), {"t": TESTCO_ID})
        for tbl, col in (("payroll_week_results", "week_id"), ("payroll_week_lines", "week_id")):
            db.execute(text(
                f"DELETE FROM {tbl} WHERE {col} IN "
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
            db.execute(text("DELETE FROM user_permission_overrides WHERE user_id=:u"), {"u": uid})
            db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})
            db.execute(text("DELETE FROM role_permissions WHERE role_id=:r"), {"r": rid})
            db.execute(text("DELETE FROM roles WHERE id=:r"), {"r": rid})
        db.commit()

    try:
        wipe()
        db.add(PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                              effective_date=date(2026, 1, 1)))
        emp_ids = {}
        for fn, name in MEMBERS.items():
            e = PayrollReportEmployee(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                payentry_file_number=fn, display_name=name, dept="PRECAST",
                is_union_member=True, active=True, initiation_fee_due=False)
            db.add(e); db.flush(); emp_ids[fn] = e.id
            db.add(PayrollRate(id=str(uuid.uuid4()), employee_id=e.id,
                               reg_rate=D("30.00"), ot_rate=D("45.00"),
                               effective_date=date(2026, 1, 1)))

        weeks = {}
        for n, end in ((49, WEEK_END), (48, OTHER_WEEK_END)):
            imp = PayrollHoursImport(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                source_kind="employee_hours", file_sha256=f"{n:064d}",
                filename=f"hq-{n}.pdf", week_end_date=end,
                rows_parsed=len(MEMBERS), report={})
            db.add(imp); db.flush()
            wk = PayrollWeek(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                             week_number=n, week_end_date=end,
                             check_date=CHECK_DATE, status="imported")
            db.add(wk); db.flush()
            for fn in MEMBERS:
                db.add(PayrollWeekLine(id=str(uuid.uuid4()), week_id=wk.id,
                                       employee_id=emp_ids[fn],
                                       reg_hrs=D("40.00"), ot_hrs=D("0.00")))
                db.add(PayrollHoursLine(
                    id=str(uuid.uuid4()), tenant_id=TESTCO_ID, import_id=imp.id,
                    week_end_date=end, emp_id=fn, name=MEMBERS[fn],
                    work_date=end, pay_type="REG", hours=D("8.00")))
            weeks[n] = wk
        db.commit()
        for wk in weeks.values():
            payroll_service.calculate_week(db, wk)
        db.commit()

        #: (user, role, limited_to_areas, permissions)
        PEOPLE = (
            (SUSAN, SUSAN_ROLE, None,
             ("payroll.view", "payroll.approve", "payroll.upload")),
            (TOM, TOM_ROLE, None, (hours_answer.HOURS_ANSWER,)),
            (PAT, PAT_ROLE, None, (hours_answer.HOURS_ANSWER,)),
            # ⚠️ Ruling 3's subject: a future yard lead, limited to production
            # and holding nothing of payroll but the one permission.
            (YARD, YARD_ROLE, ["production"], (hours_answer.HOURS_ANSWER,)),
            (MUTE, MUTE_ROLE, None, ()),
        )
        for uid, rid, areas, perms in PEOPLE:
            db.add(Role(id=rid, company_id=TESTCO_ID, name=f"HQ {uid}",
                        slug=rid, is_system=False, is_active=True,
                        limited_to_areas=areas))
            db.flush()
            for key in perms:
                db.add(RolePermission(role_id=rid, permission_key=key))
            db.add(User(id=uid, email=f"{uid}@testco.example.com",
                        hashed_password="not-a-credential",
                        first_name=uid.split("-")[-1].title(), last_name="Yard",
                        role_id=rid, company_id=TESTCO_ID))
        db.commit()

        # ── Controls: the fixture holds what every test assumes.
        assert db.execute(text(
            "SELECT limited_to_areas FROM roles WHERE id=:r"), {"r": YARD_ROLE}
        ).scalar() == ["production"], "the yard role must be area-limited"
        assert db.execute(text(
            "SELECT limited_to_areas FROM roles WHERE id=:r"), {"r": TOM_ROLE}
        ).scalar() is None, "Tom's role must be unlimited"
        assert db.execute(text(
            "SELECT count(*) FROM role_permissions WHERE role_id=:r "
            "AND permission_key LIKE 'payroll.%'"), {"r": YARD_ROLE}
        ).scalar() == 1, "the yard role must hold exactly one payroll key"
        assert db.execute(text(
            "SELECT count(*) FROM role_permissions WHERE role_id=:r"),
            {"r": MUTE_ROLE}).scalar() == 0, "the mute role must grant nothing"

        yield {
            "weeks": {n: w.id for n, w in weeks.items()},
            "tokens": {k: tenant_token(k, TESTCO_ID)
                       for k in (SUSAN, TOM, PAT, YARD, MUTE)},
        }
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
def clean_questions(seeded):
    """Each test starts with no questions and no grants, and leaves none.

    ⚠️ Not conditional. A teardown that skipped when rows already existed could
    be stopped by the very leak it should clean (CLAUDE.md §11, shape 1).
    """
    from app.database import SessionLocal
    db = SessionLocal()
    for _ in range(2):
        db.execute(text("DELETE FROM payroll_hours_questions WHERE tenant_id=:t"), {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"), {"t": TESTCO_ID})
        db.commit()
        if _ == 0:
            yield
    db.close()


def _auth(seeded, who):
    return {**HEADERS, "Authorization": f"Bearer {seeded['tokens'][who]}"}


def _ask(client, seeded, *, of=TOM, emp="8001", week=49,
         key=FINDING_KEY, code=FINDING_CODE):
    return client.post(
        f"{BASE}/weeks/{seeded['weeks'][week]}/questions",
        data={"finding_key": key, "finding_code": code,
              "question_text": "Three men clocked out together at 2:12pm on "
                               "Wednesday. Were they let go early?",
              "why": "Three of nine left within four minutes.\n"
                     "The shift runs to 3:30pm.",
              "emp_id": emp, "asked_of_user_id": of},
        headers=_auth(seeded, SUSAN))


def _open_grants(user_id=TOM):
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        return db.execute(text(
            "SELECT emp_id, week_end_date FROM payroll_question_grants "
            "WHERE tenant_id=:t AND user_id=:u AND revoked_at IS NULL "
            "ORDER BY emp_id"), {"t": TESTCO_ID, "u": user_id}).fetchall()
    finally:
        db.close()


# ── (a) asking opens the door ───────────────────────────────────────────────


def test_asking_writes_the_question_and_the_grant_together(
    client, seeded, switch_on
):
    assert _open_grants() == [], "the fixture did not start clean"

    r = _ask(client, seeded)
    assert r.status_code == 201, r.text[:300]
    body = r.json()
    assert body["status"] == "open"
    assert body["person"] == "Staring"
    assert body["asked_of"] == "Tom Yard"
    assert "let go early" in body["question"]
    # Opas's reasons travel with it, as lines.
    assert body["why"] == ["Three of nine left within four minutes.",
                           "The shift runs to 3:30pm."]

    # ⚠️ THE GRANT, asserted on the row rather than inferred from the 201.
    assert _open_grants() == [("8001", WEEK_END)]


def test_the_question_carries_the_numbered_answers_for_its_finding(
    client, seeded, switch_on
):
    _ask(client, seeded)
    r = client.get(f"{BASE}/hours-answer/questions", headers=_auth(seeded, TOM))
    assert r.status_code == 200, r.text[:300]
    item = r.json()["questions"][0]
    labels = [o["label"] for o in item["options"]]
    assert "They were let go early" in labels
    assert "They left on their own" in labels
    assert item["options_absent_by_design"] is False
    # ⚠️ And no pay anywhere in the answerer's list.
    assert hours_answer.pay_bearing_keys(r.json()) == []


def test_a_finding_a_foreman_cannot_answer_offers_free_text_and_says_so(
    client, seeded, switch_on
):
    """⚠️ Asked anyway — James: *"every finding gets an 'Ask' answer"* — but
    with no numbered options, because "is the OT rate right?" is not a question
    a yard foreman can answer and his answer would carry his authority."""
    _ask(client, seeded, key="ot_rate_not_one_and_a_half::8001",
         code="ot_rate_not_one_and_a_half")
    item = client.get(f"{BASE}/hours-answer/questions",
                      headers=_auth(seeded, TOM)).json()["questions"][0]
    assert item["options"] == []
    # The difference between "none offered" and "somebody forgot".
    assert item["options_absent_by_design"] is True


def test_every_finding_code_is_either_offered_options_or_declared_without(
    seeded
):
    """No finding falls through the gap between the two sets.

    ⚠️ **WITH A POSITIVE CONTROL ON THE CATALOGUE.** `set() - set() == set()`
    is also what an empty catalogue returns, and this test would pass against a
    build where `FLAG_CATALOG` failed to import.
    """
    import re, pathlib
    punch = set(re.findall(
        r'kind="([a-z_]+)"',
        pathlib.Path("app/services/payroll/punch_findings.py").read_text()))
    known = set(FLAG_CATALOG) | punch
    assert len(known) >= 10, f"the catalogue reads as {len(known)} codes"
    assert "clustered_early_departure" in known
    assert "missing_rate" in known

    covered = set(hours_questions.ANSWER_OPTIONS) | hours_questions.NO_OPTIONS_BY_DESIGN
    missing = sorted(known - covered)
    assert missing == [], (
        "These findings have neither numbered answers nor a declaration that "
        f"they deliberately have none: {missing}")


def test_the_timecard_opens_for_the_person_asked_about(client, seeded, switch_on):
    _ask(client, seeded)
    w = seeded["weeks"][49]
    r = client.get(f"{BASE}/hours-answer/weeks/{w}/timecard/8001",
                   headers=_auth(seeded, TOM))
    assert r.status_code == 200, r.text[:300]
    assert r.json()["days"], "no days — nothing was shown"
    assert hours_answer.pay_bearing_keys(r.json()) == []


def test_a_question_about_nobody_opens_no_grant(client, seeded, switch_on):
    """A week-level finding names no person, so there is no week to open."""
    r = _ask(client, seeded, emp="", key="unmapped_export_columns::",
             code="unmapped_export_columns")
    assert r.status_code == 201, r.text[:300]
    assert r.json()["person"] is None
    assert _open_grants() == [], "a grant was opened for nobody"


# ── (b) every closing path shuts the door ───────────────────────────────────


def test_answering_closes_the_question_and_revokes_the_grant(
    client, seeded, switch_on
):
    qid = _ask(client, seeded).json()["id"]
    assert _open_grants() == [("8001", WEEK_END)]

    r = client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                    data={"option_id": "let_go_early"},
                    headers=_auth(seeded, TOM))
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["status"] == "answered"
    assert body["answer_label"] == "They were let go early"
    assert body["answer_effect"] == "Pay to the end of the shift."
    assert body["answered_by"] == "Tom Yard"
    assert body["answered_at"] is not None

    # ⚠️ The door, asserted on the row.
    assert _open_grants() == [], "the grant outlived its question"

    # And the timecard is shut with it.
    w = seeded["weeks"][49]
    assert client.get(f"{BASE}/hours-answer/weeks/{w}/timecard/8001",
                      headers=_auth(seeded, TOM)).status_code == 403


def test_a_free_text_answer_is_accepted_and_carries_no_option(
    client, seeded, switch_on
):
    qid = _ask(client, seeded).json()["id"]
    r = client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                    data={"option_id": "something_else",
                          "text": "Compressor failed, I sent them home."},
                    headers=_auth(seeded, TOM))
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["answer_option_id"] is None
    assert body["answer_text"] == "Compressor failed, I sent them home."
    assert _open_grants() == []


def test_an_answer_that_is_neither_an_option_nor_words_is_refused(
    client, seeded, switch_on
):
    qid = _ask(client, seeded).json()["id"]
    r = client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                    data={"option_id": "", "text": "   "},
                    headers=_auth(seeded, TOM))
    assert r.status_code == 422, r.text[:200]
    # ⚠️ And the question is STILL OPEN — a refused answer must not close it.
    assert _open_grants() == [("8001", WEEK_END)]


def test_an_option_from_another_finding_is_refused(client, seeded, switch_on):
    """⚠️ Refused rather than stored: an option id that is not one of this
    finding's renders as nothing on Susan's side, which loses an answer."""
    qid = _ask(client, seeded).json()["id"]
    r = client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                    data={"option_id": "off_sick"},
                    headers=_auth(seeded, TOM))
    assert r.status_code == 422, r.text[:200]
    assert "not one of the answers" in r.json()["detail"]


def test_passing_moves_the_grant_and_leaves_nothing_behind(
    client, seeded, switch_on
):
    qid = _ask(client, seeded).json()["id"]
    r = client.post(f"{BASE}/hours-answer/questions/{qid}/pass",
                    data={"to_user_id": PAT}, headers=_auth(seeded, TOM))
    assert r.status_code == 200, r.text[:300]

    # ⚠️ BOTH SIDES. Pat can see it; Tom cannot. Asserting only Pat's grant
    # would pass against a build that opened a second door without shutting
    # the first.
    assert _open_grants(TOM) == [], "Tom kept the week after passing it on"
    assert _open_grants(PAT) == [("8001", WEEK_END)]

    assert client.get(f"{BASE}/hours-answer/questions",
                      headers=_auth(seeded, TOM)).json()["questions"] == []
    pats = client.get(f"{BASE}/hours-answer/questions",
                      headers=_auth(seeded, PAT)).json()["questions"]
    assert len(pats) == 1
    assert pats[0]["passed_from"] == "Tom Yard"


def test_susan_withdrawing_shuts_the_door(client, seeded, switch_on):
    qid = _ask(client, seeded).json()["id"]
    r = client.post(f"{BASE}/weeks/{seeded['weeks'][49]}/questions/{qid}/withdraw",
                    headers=_auth(seeded, SUSAN))
    assert r.status_code == 200, r.text[:300]
    assert r.json()["status"] == "withdrawn"
    assert _open_grants() == []


def test_somebody_elses_question_cannot_be_answered(client, seeded, switch_on):
    """Tenant, id and whose-question-it-is are all in the query."""
    qid = _ask(client, seeded, of=TOM).json()["id"]
    r = client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                    data={"option_id": "let_go_early"},
                    headers=_auth(seeded, PAT))
    assert r.status_code == 422, r.text[:200]
    assert _open_grants(TOM) == [("8001", WEEK_END)], "it was answered anyway"


def test_asking_the_same_finding_twice_is_refused(client, seeded, switch_on):
    """⚠️ Refused, not silently reused. "It is already with Tom" is something
    Susan needs told; returning the existing row would look like her second
    Ask went to the person she just picked."""
    assert _ask(client, seeded).status_code == 201
    second = _ask(client, seeded, of=PAT)
    assert second.status_code == 409, second.text[:200]
    assert _open_grants(PAT) == [], "a second grant was opened"


# ── (c) ruling 3: the area-limited holder ───────────────────────────────────


def test_an_area_limited_holder_with_a_grant_sees_exactly_that_person_week(
    client, seeded, switch_on
):
    """⚠️ **RULING 3, AND ALL THREE PARTS OF IT IN ONE PLACE.**

    James, 2026-12-09: *"an area-limited holder with a grant sees exactly that
    person-week and nothing else; with no grant, nothing; a grant for one week
    doesn't open another."*
    """
    w49, w48 = seeded["weeks"][49], seeded["weeks"][48]
    yard = _auth(seeded, YARD)

    # ── with no grant, nothing — and the ROUTE is reachable, which is the
    # part the old behaviour got wrong.
    assert client.get(f"{BASE}/hours-answer/scope", headers=yard).status_code == 200
    assert client.get(f"{BASE}/hours-answer/scope", headers=yard).json()["people"] == []
    assert client.get(f"{BASE}/hours-answer/weeks/{w49}/timecard/8001",
                      headers=yard).status_code == 403

    _ask(client, seeded, of=YARD, emp="8001", week=49)

    # ── exactly that person-week
    assert client.get(f"{BASE}/hours-answer/weeks/{w49}/timecard/8001",
                      headers=yard).status_code == 200
    # ── and nothing else: another person in the same week
    assert client.get(f"{BASE}/hours-answer/weeks/{w49}/timecard/8002",
                      headers=yard).status_code == 403
    # ── and a grant for one week does not open another
    assert client.get(f"{BASE}/hours-answer/weeks/{w48}/timecard/8001",
                      headers=yard).status_code == 403

    scope = client.get(f"{BASE}/hours-answer/scope", headers=yard).json()
    assert [p["emp_id"] for p in scope["people"]] == ["8001"]
    assert scope["people"][0]["week_end_date"] == WEEK_END.isoformat()


def test_the_area_limited_holder_is_refused_BY_THE_GUARD_everywhere_else(
    client, seeded, switch_on
):
    """The hatch is five exact routes, and the AREA GUARD is what refuses the rest.

    ⚠️ **ASSERTED ON THE REFUSAL CODE, NOT THE STATUS, AND THE FIRST VERSION
    WAS NOT.** It checked `status_code == 403` — which the area guard returns
    AND `require_permission` returns. A break test that turned the hatch into a
    prefix over `/payroll-reports/` left this test GREEN: the guard waved the
    yard user through and the permission gate refused him one layer down, same
    403, different reason. Found by running the break, not by reading the test.

    `area_restricted` is the guard's own code, so this now fails when the guard
    stops being the thing doing the refusing — which is the only way a widened
    hatch shows itself from out here.
    """
    w = seeded["weeks"][49]
    _ask(client, seeded, of=YARD)
    yard = _auth(seeded, YARD)
    for path in (f"{BASE}/weeks/{w}/focus",
                 f"{BASE}/weeks/{w}/panes/union-dues",
                 f"{BASE}/weeks/{w}/panes/timecard/8001",   # the payroll.view one
                 f"{BASE}/weeks",
                 f"{BASE}/weeks/{w}/questions"):
        r = client.get(path, headers=yard)
        assert r.status_code == 403, f"{path}: {r.status_code}"
        detail = r.json().get("detail")
        assert isinstance(detail, dict) and detail.get("code") == "area_restricted", (
            f"{path} was refused by something OTHER than the area guard — "
            f"detail={detail!r}. If the hatch has widened, the permission gate "
            "is now the only thing refusing this and the guard has stopped.")


def test_the_hatch_matcher_admits_its_five_and_refuses_their_siblings(seeded):
    """The prefix-versus-exact question, asked of the matcher directly.

    ⚠️ The route-level test above cannot see this on its own: a widened hatch
    and a working one produce the same 403 wherever a permission gate also
    stands. This asks the matcher, where there is nothing else to refuse.
    """
    from app.core.areas import GRANT_SCOPED_ROUTES, is_grant_scoped

    # Every declared route is admitted — the positive control, so a matcher
    # that admitted NOTHING could not pass the refusals below.
    assert len(GRANT_SCOPED_ROUTES) == 6
    for method, template, _why in GRANT_SCOPED_ROUTES:
        assert is_grant_scoped(method, template), f"{method} {template}"

    # And nothing else under the same prefix.
    for method, path in (
        ("GET", "/payroll-reports/weeks"),
        ("GET", "/payroll-reports/weeks/{week_id}/focus"),
        ("GET", "/payroll-reports/hours-answer"),
        ("POST", "/payroll-reports/hours-answer/scope"),      # wrong method
        ("GET", "/payroll-reports/settings/hours-questions"),
        ("POST", "/payroll-reports/weeks/{week_id}/questions"),
    ):
        assert not is_grant_scoped(method, path), f"{method} {path} admitted"


# ── (d) who and when ────────────────────────────────────────────────────────


def test_every_question_and_answer_is_recorded_with_who_and_when(
    client, seeded, switch_on
):
    from app.database import SessionLocal

    qid = _ask(client, seeded).json()["id"]
    client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                data={"option_id": "left_on_their_own"},
                headers=_auth(seeded, TOM))

    db = SessionLocal()
    try:
        rows = db.execute(text(
            "SELECT action, user_id, entity_id FROM audit_logs "
            "WHERE entity_type='payroll_hours_question' AND entity_id=:q "
            "ORDER BY created_at"), {"q": qid}).fetchall()
    finally:
        db.close()
    assert [r[0] for r in rows] == [
        "payroll_hours_question_asked", "payroll_hours_question_answered"]
    assert [r[1] for r in rows] == [SUSAN, TOM]


def test_susan_sees_the_answer_on_her_side_with_its_effect(
    client, seeded, switch_on
):
    qid = _ask(client, seeded).json()["id"]
    client.post(f"{BASE}/hours-answer/questions/{qid}/answer",
                data={"option_id": "let_go_early"}, headers=_auth(seeded, TOM))

    r = client.get(f"{BASE}/weeks/{seeded['weeks'][49]}/questions",
                   headers=_auth(seeded, SUSAN))
    assert r.status_code == 200, r.text[:300]
    q = r.json()["questions"][0]
    assert q["status"] == "answered"
    assert q["answer_label"] == "They were let go early"
    assert q["answer_effect"] == "Pay to the end of the shift."
    assert q["answered_by"] == "Tom Yard"


def test_asking_somebody_who_cannot_answer_is_refused_with_the_remedy(
    client, seeded, switch_on
):
    """⚠️ A question put to somebody who cannot open it is one Susan waits on
    forever. The remedy lives on another screen, so the sentence names it."""
    r = _ask(client, seeded, of=MUTE)
    assert r.status_code == 422, r.text[:200]
    assert "Answer hours questions" in r.json()["detail"]
    # ⚠️ And nothing was written: a refused ask must leave no question and no
    # grant behind it.
    assert _open_grants(MUTE) == []


def test_a_question_cannot_be_passed_to_somebody_who_cannot_answer(
    client, seeded, switch_on
):
    """Same rule on the Pass path, which is a second door to the same room."""
    qid = _ask(client, seeded).json()["id"]
    r = client.post(f"{BASE}/hours-answer/questions/{qid}/pass",
                    data={"to_user_id": MUTE}, headers=_auth(seeded, TOM))
    assert r.status_code == 422, r.text[:200]
    # The question stays where it was.
    assert _open_grants(TOM) == [("8001", WEEK_END)]
    assert _open_grants(MUTE) == []


def test_the_pass_list_offers_only_people_who_can_answer(
    client, seeded, switch_on
):
    """⚠️ Narrower than Susan's picker, deliberately: she can grant the
    permission afterwards and the answerer cannot, so offering a name that
    cannot receive the question would be offering a dead end."""
    r = client.get(f"{BASE}/hours-answer/can-pass-to", headers=_auth(seeded, TOM))
    assert r.status_code == 200, r.text[:300]
    ids = {p["user_id"] for p in r.json()["people"]}
    assert PAT in ids and YARD in ids          # hold the permission
    assert MUTE not in ids                     # does not
    assert TOM not in ids                      # cannot pass to themselves


def test_the_answerer_never_sees_pay_on_any_of_their_routes(
    client, seeded, switch_on
):
    """The PR A guarantee, re-asserted across everything PR B added."""
    _ask(client, seeded)
    w = seeded["weeks"][49]
    for path in (f"{BASE}/hours-answer/questions",
                 f"{BASE}/hours-answer/scope",
                 f"{BASE}/hours-answer/can-pass-to",
                 f"{BASE}/hours-answer/weeks/{w}/timecard/8001"):
        r = client.get(path, headers=_auth(seeded, TOM))
        assert r.status_code == 200, f"{path}: {r.status_code}"
        leaks = hours_answer.pay_bearing_keys(r.json())
        assert leaks == [], f"{path} leaked {leaks}"
