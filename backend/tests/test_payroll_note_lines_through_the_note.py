"""Susan's two remaining note lines, rendered through `emit_for_user`.

James, 2026-12-10: *"Two of the eight untested note lines are payroll's own:
the weekly dues line and the 'returned to you' line. Those are the lines Susan
relies on, so test them through the note now instead of waiting."* And in the
dispatch: *"Render weekly_dues and payroll_question_returned through
emit_for_user in tests (lower the ratchet ceiling from 8 to 6)."*

⚠️ **WHY THESE TWO FIRST, AND IT IS NOT ONLY THAT THEY ARE PAYROLL'S.**

`weekly_dues` is the fragment `test_note_composed_by_area.py` names as THE
payroll fragment — and asserts from the REGISTRY (`"weekly_dues" in payroll`),
never from a note. So the one fragment the area suite leans on for its
"she sees payroll and nothing else" claim had never been shown to render.

`payroll_question_returned` shipped in the SAME COMMIT (#67) as
`payroll_question_for_you`, which turned out to return `predicate={}` and
reach nobody's note for a week. The only reason anyone believed this one was
sound is that somebody read its predicate by hand. Reading is not rendering.

⚠️ **AND BOTH HAD A SECOND WAY TO BE INVISIBLE THAT A CONDITION TEST CANNOT
SEE.** `_weekly_dues_condition`'s own comment records it: a first version set
`synthesized_text` and left `spans` empty, the API returned the sentence, every
test passed, and the line rendered as an EMPTY PARAGRAPH — present in the DOM,
zero height, invisible on the one screen it exists for, found by a walk-through
rather than by an assertion. So these tests assert the SPANS, not only the
fragment id.

⚠️ **WHAT THIS FILE DOES NOT DO: re-prove the dues arithmetic.**
`test_payroll_note_lines.py` hand-proves the total and the denominator, and
that is the right place for it. The claim here is narrower and was the missing
one — that the line reaches a note at all, with words in it.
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
    PayrollHoursImport, PayrollHoursLine, PayrollRate, PayrollReportEmployee,
    PayrollRuleSet, PayrollWeek, PayrollWeekLine,
)
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User
from app.services.fragments.emission import emit_for_user
from app.services.fragments.platform_defaults import (
    PAYROLL_QUESTION_RETURNED,
    WEEKLY_DUES,
)
from app.services.payroll import hours_answer, hours_questions
from tests._payroll_switch import payroll_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture
from tests._two_step import tenant_token

_canonical_tenant = make_canonical_tenant_fixture()

HEADERS = {"X-Company-Slug": "testco"}
TODAY = "/api/v1/note/today"

WEEK_END = date(2026, 12, 5)
WEEK_NO = 49
CHECK_DATE = date(2026, 12, 10)
#: Wednesday 09:00 — the moment the sweep hands an unanswered question back.
#: Injected, never waited for.
AT_RETURN = datetime(2026, 12, 9, 9, 0)

MEMBERS = {"9301": "Staring", "9302": "Leopardi"}

PFX = "nl-"
SUSAN, SUSAN_ROLE = f"{PFX}susan", f"{PFX}susan-role"
TOM, TOM_ROLE = f"{PFX}tom", f"{PFX}tom-role"
IDS = ((SUSAN, SUSAN_ROLE), (TOM, TOM_ROLE))

FINDING_KEY = f"clustered_early_departure::{WEEK_END.isoformat()}"


def _purge(db) -> None:
    db.execute(text("DELETE FROM payroll_hours_questions WHERE tenant_id=:t"),
               {"t": TESTCO_ID})
    db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
               {"t": TESTCO_ID})
    for tbl, col in (("payroll_week_results", "week_id"),
                     ("payroll_week_lines", "week_id")):
        db.execute(text(
            f"DELETE FROM {tbl} WHERE {col} IN "
            "(SELECT id FROM payroll_weeks WHERE tenant_id=:t AND week_end_date=:w)"),
            {"t": TESTCO_ID, "w": WEEK_END})
    db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t AND week_end_date=:w"),
               {"t": TESTCO_ID, "w": WEEK_END})
    db.execute(text("DELETE FROM payroll_hours_lines WHERE tenant_id=:t "
                    "AND week_end_date=:w"), {"t": TESTCO_ID, "w": WEEK_END})
    db.execute(text("DELETE FROM payroll_hours_imports WHERE tenant_id=:t "
                    "AND week_end_date=:w"), {"t": TESTCO_ID, "w": WEEK_END})
    db.execute(text("DELETE FROM payroll_rates WHERE employee_id IN "
                    "(SELECT id FROM payroll_report_employees WHERE tenant_id=:t "
                    " AND payentry_file_number = ANY(:f))"),
               {"t": TESTCO_ID, "f": list(MEMBERS)})
    db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t "
                    "AND payentry_file_number = ANY(:f)"),
               {"t": TESTCO_ID, "f": list(MEMBERS)})
    for uid, rid in IDS:
        db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": uid})
        # ⚠️ `user_id`. `DailyNote.subject_id` is a PROPERTY, not a column, and
        # the note endpoint WRITES rows on a GET.
        db.execute(text("DELETE FROM note_fragment_renders WHERE user_id=:u"), {"u": uid})
        db.execute(text("DELETE FROM daily_notes WHERE user_id=:u"), {"u": uid})
        db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})
        db.execute(text("DELETE FROM role_permissions WHERE role_id=:r"), {"r": rid})
        db.execute(text("DELETE FROM roles WHERE id=:r"), {"r": rid})
    db.commit()


@pytest.fixture(scope="module")
def seeded():
    """One CALCULATED week with two union members, and two actors.

    ⚠️ **CALCULATED, NOT IMPORTED, AND THE DISTINCTION IS THE FRAGMENT'S OWN.**
    `_weekly_dues_condition` filters `status IN ("calculated", "approved")` and
    says why: an imported week has hours and no numbers, so a dues total read
    off it would be zero — and a zero total on the note is a claim that this
    week's dues are nothing. A fixture that stopped at `imported` would make
    every assertion here pass vacuously on an absent line.
    """
    from app.database import SessionLocal
    from app.services.payroll import service as payroll_service

    db = SessionLocal()
    try:
        _purge(db)
        # ⚠️ **ENSURE, DO NOT INSERT — AND THE CLEAN DATABASE IS WHY.** The
        # canonical seeds give testco a rule set, and `payroll_rule_sets` is
        # unique on `(tenant_id, effective_date)`. The first draft added one
        # unconditionally and passed on a POLLUTED database (where testco had
        # none) and raised on a freshly-seeded one. ⚠️ Reused rather than
        # deleted-and-replaced: it is shared seeded data, and a suite that
        # removes it breaks every other suite that assumes it — which is the
        # litter problem pointing the other way.
        existing_rules = (
            db.query(PayrollRuleSet)
            .filter(PayrollRuleSet.tenant_id == TESTCO_ID)
            .order_by(PayrollRuleSet.effective_date.desc())
            .first()
        )
        if existing_rules is None:
            db.add(PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                                  effective_date=date(2026, 1, 1)))
            db.flush()
        emp_ids: dict[str, str] = {}
        for fn, name in MEMBERS.items():
            e = PayrollReportEmployee(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                payentry_file_number=fn, display_name=name, dept="PRECAST",
                is_union_member=True, active=True, initiation_fee_due=False)
            db.add(e); db.flush(); emp_ids[fn] = e.id
            db.add(PayrollRate(id=str(uuid.uuid4()), employee_id=e.id,
                               reg_rate=D("30.00"), ot_rate=D("45.00"),
                               effective_date=date(2026, 1, 1)))

        imp = PayrollHoursImport(
            id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
            source_kind="employee_hours", file_sha256=f"{WEEK_NO:064d}",
            filename="nl-49.pdf", week_end_date=WEEK_END,
            rows_parsed=len(MEMBERS), report={})
        db.add(imp); db.flush()
        wk = PayrollWeek(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                         week_number=WEEK_NO, week_end_date=WEEK_END,
                         check_date=CHECK_DATE, status="imported")
        db.add(wk); db.flush()
        for fn in MEMBERS:
            db.add(PayrollWeekLine(id=str(uuid.uuid4()), week_id=wk.id,
                                   employee_id=emp_ids[fn],
                                   reg_hrs=D("40.00"), ot_hrs=D("0.00")))
            db.add(PayrollHoursLine(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID, import_id=imp.id,
                week_end_date=WEEK_END, emp_id=fn, name=MEMBERS[fn],
                work_date=WEEK_END, pay_type="REG", hours=D("8.00")))
        db.commit()
        payroll_service.calculate_week(db, wk)
        db.commit()

        PEOPLE = (
            (SUSAN, SUSAN_ROLE, ("payroll.view", "payroll.approve")),
            (TOM, TOM_ROLE, (hours_answer.HOURS_ANSWER,)),
        )
        for uid, rid, perms in PEOPLE:
            db.add(Role(id=rid, company_id=TESTCO_ID, name=f"NL {uid}", slug=rid,
                        is_system=False, is_active=True, limited_to_areas=None))
            db.flush()
            for key in perms:
                db.add(RolePermission(role_id=rid, permission_key=key))
            db.add(User(id=uid, email=f"{uid}@testco.example.com",
                        hashed_password="not-a-credential", is_active=True,
                        first_name=uid.split("-")[-1].title(), last_name="Line",
                        role_id=rid, company_id=TESTCO_ID))
        db.commit()

        # ── Controls. Each of these is a precondition every test below
        # silently assumes, and a fixture that half-built would make the
        # assertions pass on an absent line rather than fail on a broken one.
        got = db.execute(text(
            "SELECT status FROM payroll_weeks WHERE id=:i"), {"i": wk.id}).scalar()
        assert got == "calculated", (
            f"the week is {got!r}; `_weekly_dues_condition` only reports "
            "calculated/approved weeks, so nothing would render")
        assert db.execute(text(
            "SELECT count(*) FROM payroll_week_lines WHERE week_id=:i"),
            {"i": wk.id}).scalar() == len(MEMBERS)
        assert db.execute(text(
            "SELECT count(*) FROM payroll_report_employees WHERE tenant_id=:t "
            "AND is_union_member AND payentry_file_number = ANY(:f)"),
            {"t": TESTCO_ID, "f": list(MEMBERS)}).scalar() == len(MEMBERS), (
            "the members must be union members or the dues report has no rows")

        yield {
            "week_id": wk.id,
            "tokens": {u: tenant_token(u, TESTCO_ID) for u, _r in IDS},
        }
    finally:
        _purge(db)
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
    """Unconditional, before AND after — never conditional on rows existing."""
    from app.database import SessionLocal
    db = SessionLocal()
    for i in range(2):
        db.execute(text("DELETE FROM payroll_hours_questions WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.commit()
        if i == 0:
            yield
    db.close()


def _emit(who, fragment_id=None):
    """What the composer actually hands the note for this user."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.id == who).first()
        assert u is not None, who
        ids = [fragment_id] if fragment_id else None
        return emit_for_user(db, user=u, fragment_ids=ids)
    finally:
        db.close()


def _one(who, fragment_id):
    got = [e for e in _emit(who, fragment_id)
           if e.declaration.fragment_id == fragment_id]
    return got[0] if len(got) == 1 else (got or None)


def _prose(client, seeded, who):
    r = client.get(TODAY, headers={
        "Authorization": f"Bearer {seeded['tokens'][who]}", **HEADERS})
    assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
    return r.json()["prose"]


def _ask_then_return(seeded):
    """Ask Tom, then let Wednesday 09:00 hand it back. Clock INJECTED."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        row = hours_questions.ask(
            db, tenant_id=TESTCO_ID, week_end_date=WEEK_END,
            finding_key=FINDING_KEY, finding_code="clustered_early_departure",
            question_text="Were they let go early?",
            why_lines=["Three of nine left within four minutes."],
            emp_id="9301", asked_by_user_id=SUSAN, asked_of_user_id=TOM)
        db.commit()
        qid = row.id
        # ⚠️ THE CONTROL FIRST: at 08:59 nothing returns. Without it, a sweep
        # that returned everything unconditionally would satisfy the assertion
        # below.
        assert hours_questions.return_unanswered(
            db, tenant_id=TESTCO_ID,
            now_local=datetime(2026, 12, 9, 8, 59)) == []
        db.commit()
        returned = hours_questions.return_unanswered(
            db, tenant_id=TESTCO_ID, now_local=AT_RETURN)
        db.commit()
        assert [r.id for r in returned] == [qid], returned
        return qid
    finally:
        db.close()


# ── weekly_dues ────────────────────────────────────────────────────────────


def test_weekly_dues_renders_through_the_composer(seeded, switch_on):
    """⚠️ THE CLAIM THE AREA SUITE HAS BEEN LEANING ON WITHOUT EVER MAKING."""
    got = _one(SUSAN, WEEKLY_DUES)
    assert got is not None and not isinstance(got, list), (
        f"the dues line did not emit for the payroll user: {got!r}")
    assert got.instance.subject_id == seeded["week_id"], (
        "(5) IDENTITY: the line must be keyed on the WEEK")


def test_weekly_dues_reaches_her_actual_note(client, seeded, switch_on):
    """⚠️ `emit_for_user` is where the filter lives; the note is where she reads."""
    ids = {p.get("fragment_id") for p in _prose(client, seeded, SUSAN)}
    assert WEEKLY_DUES in ids, f"her note carried: {sorted(i for i in ids if i)}"


def test_weekly_dues_has_WORDS_in_it(client, seeded, switch_on):
    """⚠️ **THE EMPTY-PARAGRAPH DEFECT, WHICH ONLY THE SURFACE CAN SEE.**

    `NotePage` draws `<Spans spans={f.spans} />`. A payload carrying
    `synthesized_text` and no spans returns the sentence over the API and
    renders as a line of zero height — present in the DOM, invisible on the one
    screen it exists for. The condition's own comment records that this
    happened and was found by a walk rather than by a test. So: spans, and text
    in them.
    """
    line = next(p for p in _prose(client, seeded, SUSAN)
                if p.get("fragment_id") == WEEKLY_DUES)
    spans = line.get("spans") or []
    assert spans, f"the dues line rendered with NO spans: {line}"
    rendered = "".join(s.get("text", "") for s in spans)
    assert rendered.strip(), f"spans present but empty: {spans}"
    assert "$" in rendered, f"no figure in the dues line: {rendered!r}"
    assert f"Week {WEEK_NO}" in rendered, rendered
    # ⚠️ The payload's `text` is `payload.synthesized_text`, which `compose`
    # DERIVES from the spans — so the two cannot drift. Asserted because a
    # client that ignores spans reads that field, and the empty-paragraph
    # defect was exactly a payload where the two disagreed.
    assert line.get("text", "").strip() == rendered.strip(), (
        f"text={line.get('text')!r} spans={rendered!r}")

    # ⚠️ **AND THE FIGURE, HAND-PROVEN**, because a money total on a note is
    # read as a fact. Two members, 40 regular hours each at $30.00:
    #     wages          2 x 40 x 30.00        = 2,400.00
    #     dues_pct       2,400.00 x 0.0145     =    34.80
    #     dues_per_hour  80 x 0.02             =     1.60
    #                                            --------
    #                                              36.40
    # Computed by hand from the seeded rate and the canonical rule set, never
    # from the code under test.
    assert "$36.40" in rendered, (
        f"the dues total is not 36.40: {rendered!r} — if the canonical rule "
        "set's dues_pct or dues_per_hour changed, re-derive the arithmetic "
        "above rather than editing the literal")


def test_weekly_dues_carries_a_measured_span_pointing_at_the_week(
    client, seeded, switch_on
):
    """Provenance: the total is a figure the system computed and can point at.
    §1a — "every factual claim carries its provenance", and inference is
    typographically distinct from measurement."""
    line = next(p for p in _prose(client, seeded, SUSAN)
                if p.get("fragment_id") == WEEKLY_DUES)
    # ⚠️ The serialized shape is flat — `{text, state, href, entity_id}` — not
    # a nested item. The first draft read `s["item"]` and found nothing on a
    # line that was carrying its provenance correctly: a false negative from a
    # constructed shape.
    spans = line.get("spans") or []
    measured = [s for s in spans if s.get("state") == "measured"]
    assert measured, f"no measured span on the dues line: {spans}"
    assert any(s.get("entity_id") == seeded["week_id"] for s in measured), measured
    # The control: plain connective tissue is NOT marked measured, or the
    # distinction carries no information.
    assert any(s.get("state") == "plain" for s in spans), spans


def test_weekly_dues_says_nothing_with_the_data_switch_off(seeded):
    """⚠️ The control that every assertion above is about a LINE and not about
    a fragment that always emits. The switch is tenant-wide and off by
    default; a tenant holding no payroll data must not have a payroll total on
    its home page."""
    with payroll_switch(TESTCO_ID, False):
        got = [e for e in _emit(SUSAN, WEEKLY_DUES)]
    assert got == [], f"the dues line emitted with payroll data OFF: {got}"


def test_the_answerer_does_not_get_the_dues_line(seeded, switch_on):
    """Tom holds `payroll.hours_answer` and must never see pay. The dues line
    is `payroll.view`, and this is the audience gate saying so on the surface
    rather than in a comment."""
    got = [e for e in _emit(TOM, WEEKLY_DUES)]
    assert got == [], f"the answerer was shown a dues total: {got}"


# ── payroll_question_returned ──────────────────────────────────────────────


def test_a_returned_question_renders_through_the_composer(seeded, switch_on):
    """⚠️ The fragment that shipped beside the broken one and was believed
    sound because somebody read its predicate."""
    qid = _ask_then_return(seeded)
    got = _one(SUSAN, PAYROLL_QUESTION_RETURNED)
    assert got is not None and not isinstance(got, list), (
        f"the returned line did not emit: {got!r}")
    assert got.instance.subject_id == qid, (
        "(5) IDENTITY: keyed on the QUESTION — two returned questions about "
        "one week are two decisions")
    assert got.instance.predicate.get("finding_key") == FINDING_KEY, (
        "(3) SCOPE: it must open the week scoped to the finding it is about")


def test_the_returned_line_reaches_her_note_with_words(client, seeded, switch_on):
    """Named, and the sentence James specified: *"Tom hasn't answered about
    Staring; decide yourself."*"""
    _ask_then_return(seeded)
    line = next((p for p in _prose(client, seeded, SUSAN)
                 if p.get("fragment_id") == PAYROLL_QUESTION_RETURNED), None)
    assert line is not None, "the returned line is not on her note"
    rendered = "".join(s.get("text", "") for s in (line.get("spans") or []))
    assert rendered.strip(), f"the returned line rendered empty: {line}"
    assert "Staring" in rendered, f"it does not name the person: {rendered!r}"
    assert "decide yourself" in rendered.lower(), rendered


def test_an_OPEN_question_puts_no_returned_line_on_her_note(
    client, seeded, switch_on
):
    """⚠️ **THE DISCRIMINATING TEST, AND THE FRAGMENT'S OWN REASON FOR
    EXISTING.** It reads the `returned` STATUS, not the clock. A line computed
    from "is it past Wednesday 09:00" would appear while the question was still
    open and Tom could still answer it — two surfaces disagreeing about whose
    question it is.
    """
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        hours_questions.ask(
            db, tenant_id=TESTCO_ID, week_end_date=WEEK_END,
            finding_key=FINDING_KEY, finding_code="clustered_early_departure",
            question_text="Were they let go early?", why_lines=["x"],
            emp_id="9301", asked_by_user_id=SUSAN, asked_of_user_id=TOM)
        db.commit()
    finally:
        db.close()
    got = [e for e in _emit(SUSAN, PAYROLL_QUESTION_RETURNED)]
    assert got == [], f"an OPEN question produced a returned line: {got}"


def test_the_returned_line_says_nothing_with_the_switch_off(seeded):
    _ask_then_return(seeded)
    with payroll_switch(TESTCO_ID, False):
        got = [e for e in _emit(SUSAN, PAYROLL_QUESTION_RETURNED)]
    assert got == [], f"the returned line emitted with payroll data OFF: {got}"


# ── and the two of them together, which is how she will meet them ─────────


def test_both_lines_can_be_on_her_note_at_once(client, seeded, switch_on):
    """⚠️ Asserted together because `emit_for_user` evaluates every fragment in
    one pass and sorts by priority. A fragment that raises is logged and
    skipped, so one of these two failing would leave the other looking fine."""
    _ask_then_return(seeded)
    ids = [p.get("fragment_id") for p in _prose(client, seeded, SUSAN)]
    assert WEEKLY_DUES in ids and PAYROLL_QUESTION_RETURNED in ids, ids
    # The returned decision is priority 85 against the dues line's 80, so it
    # sorts first. Asserted because the order is what she reads.
    assert ids.index(PAYROLL_QUESTION_RETURNED) < ids.index(WEEKLY_DUES), ids
