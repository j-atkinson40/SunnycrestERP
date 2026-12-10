"""A reminder about your OWN open question belongs to you, whatever your area.

James, 2026-12-09, ruling on the gap PR C shipped with written on it: *"extend
the note's filter so a fragment scoped to the caller's own open questions …
shows regardless of area, with the same grant-scoped tests as ruling 3: only
your own questions, nothing else from payroll."*

⚠️ **THE DEFECT THIS CLOSES, AND WHY IT LOOKED LIKE NOTHING.** `payroll.hours_answer`
is granted to somebody who does a different job. Ruling 3 opened the answerer's
ROUTES to an area-limited holder — so a yard lead limited to `production` could
use `/payroll/questions`. The note, a different surface, kept filtering by AREA,
and `production` is not admitted `payroll`. He had the permission, he had the
page, and the one surface whose job is to tell him a question is waiting said
nothing. Nothing errored. Nothing looked broken. He simply never knew to look.

⚠️ **AND THE OBVIOUS FIX IS THE WRONG ONE.** Retagging the fragment `CROSS_AREA`
reads like "it spans areas" and does the opposite: `area_admits_read` refuses
`CROSS_AREA` to EVERY limited role by design, so the reminder would have left
the payroll-limited answerer too. `test_the_reminder_is_still_tagged_payroll`
and `test_a_payroll_limited_answerer_still_gets_it` are the pair that pins that.

Five claims:

  (a) the area-limited answerer gets his own reminder — on `emit_for_user` and
      on the real `GET /note/today`;
  (b) ONLY his own: a question asked of somebody else does not reach him;
  (c) nothing else from payroll: a payroll fragment that is NOT on the exempt
      list is still refused him, even with the same audience and the same area —
      so the exemption is per-id, not per-area and not per-audience;
  (d) the exemption moves the AREA check only. A holder-less user with the same
      area limit gets nothing AND the condition never runs for him;
  (e) the list cannot be extended to a `payroll.view` fragment by editing a
      tuple — registration refuses it.
"""
from __future__ import annotations

import dataclasses
import uuid
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.areas import (
    GRANT_SCOPED_FRAGMENTS,
    GRANT_SCOPED_PERMISSION,
    area_admits_read,
    is_grant_scoped_fragment,
)
from app.main import app
from app.models.payroll_report import PayrollRate, PayrollReportEmployee
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User
from app.services.fragments.emission import emit_for_user
from app.services.fragments.platform_defaults import (
    PAYROLL_QUESTION_FOR_YOU,
    PAYROLL_QUESTIONS_WAITING,
)
# ⚠️ `_REGISTRY` is the real dict; `get_registry()` returns a COPY. The first
# draft of this file registered a probe, popped it from the copy, and asserted
# `PROBE not in get_registry()` — which passed while the probe stayed in the
# real registry for every later test in the run. A teardown control that reads
# a copy cannot see the leak it exists to catch.
from app.services.fragments.registry import (
    _REGISTRY,
    get_registry,
    register_fragment,
)
from app.services.fragments.types import (
    Audience,
    EndTransition,
    FragmentDeclaration,
    FragmentDeclarationError,
    FragmentInstance,
    Outcome,
)
from app.services.fragments.synthesis import compose, plain
from app.services.payroll import hours_answer, hours_questions
from tests._payroll_switch import payroll_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture
from tests._two_step import tenant_token

_canonical_tenant = make_canonical_tenant_fixture()

HEADERS = {"X-Company-Slug": "testco"}
TODAY = "/api/v1/note/today"

WEEK_END = date(2026, 12, 5)
MEMBERS = {"9101": "Staring", "9102": "Leopardi"}

#: (user, role, limited_to_areas, permissions)
#: ⚠️ `nq-` ids, and every actor seeded here rather than borrowed. PR A's suite
#: borrowed testco's seeded users and SKIPPED wholesale in CI, where testco has
#: none — 48 tests that reported nothing for as long as nobody looked.
PEOPLE = (
    # ⚠️ THE RULING'S SUBJECT. Limited to production, holding nothing of
    # payroll but the one permission.
    ("nq-yard", "nq-yard-role", ["production"], (hours_answer.HOURS_ANSWER,)),
    # The same job, limited to payroll instead — the actor who would have LOST
    # the reminder had the fix been a CROSS_AREA retag.
    ("nq-clerk", "nq-clerk-role", ["payroll"], (hours_answer.HOURS_ANSWER,)),
    # An unlimited holder: the control that (c) is about the area filter rather
    # than about the probe fragment being broken.
    ("nq-tom", "nq-tom-role", None, (hours_answer.HOURS_ANSWER,)),
    # The asker.
    ("nq-susan", "nq-susan-role", None, ("payroll.view",)),
    # ⚠️ Same area limit as the yard lead, WITHOUT the permission. The
    # exemption must not reach him — claim (d).
    ("nq-mute", "nq-mute-role", ["production"], ()),
)
IDS = tuple((u, r) for u, r, _a, _p in PEOPLE)

YARD, CLERK, TOM, SUSAN, MUTE = (p[0] for p in PEOPLE)

#: A payroll fragment with the SAME audience and the SAME area as the exempt
#: one, deliberately NOT on the list. Claim (c) turns on it.
PROBE = "nq_probe_payroll_not_exempt"


@pytest.fixture(scope="module")
def seeded():
    from app.database import SessionLocal

    db = SessionLocal()

    def wipe():
        db.execute(text("DELETE FROM payroll_hours_questions WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_rates WHERE employee_id IN "
                        "(SELECT id FROM payroll_report_employees "
                        " WHERE tenant_id=:t AND payentry_file_number = ANY(:f))"),
                   {"t": TESTCO_ID, "f": list(MEMBERS)})
        db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t "
                        "AND payentry_file_number = ANY(:f)"),
                   {"t": TESTCO_ID, "f": list(MEMBERS)})
        for uid, rid in IDS:
            db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": uid})
            # ⚠️ `user_id`. `DailyNote.subject_id` is a PROPERTY, not a column,
            # and the note endpoint WRITES rows on a GET.
            db.execute(text("DELETE FROM note_fragment_renders WHERE user_id=:u"),
                       {"u": uid})
            db.execute(text("DELETE FROM daily_notes WHERE user_id=:u"), {"u": uid})
            db.execute(text("DELETE FROM user_permission_overrides WHERE user_id=:u"),
                       {"u": uid})
            db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})
            db.execute(text("DELETE FROM role_permissions WHERE role_id=:r"), {"r": rid})
            db.execute(text("DELETE FROM roles WHERE id=:r"), {"r": rid})
        db.commit()

    try:
        wipe()
        for fn, name in MEMBERS.items():
            e = PayrollReportEmployee(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                payentry_file_number=fn, display_name=name, dept="PRECAST",
                is_union_member=True, active=True, initiation_fee_due=False)
            db.add(e); db.flush()
            db.add(PayrollRate(id=str(uuid.uuid4()), employee_id=e.id,
                               reg_rate=D("30.00"), ot_rate=D("45.00"),
                               effective_date=date(2026, 1, 1)))

        for uid, rid, areas, perms in PEOPLE:
            db.add(Role(id=rid, company_id=TESTCO_ID, name=f"NQ {uid}", slug=rid,
                        is_system=False, is_active=True, limited_to_areas=areas))
            db.flush()
            for key in perms:
                db.add(RolePermission(role_id=rid, permission_key=key))
            db.add(User(id=uid, email=f"{uid}@testco.example.com",
                        hashed_password="not-a-credential",
                        first_name=uid.split("-")[-1].title(), last_name="Probe",
                        role_id=rid, company_id=TESTCO_ID))
        db.commit()

        # ── Controls: the fixture holds what every test assumes. Without these
        # every assertion below could be about an unlimited user and prove
        # nothing — `[]` and `None` are both falsey and mean opposite things.
        for uid, rid, areas, _perms in PEOPLE:
            got = db.execute(text("SELECT limited_to_areas FROM roles WHERE id=:r"),
                             {"r": rid}).scalar()
            assert got == areas, f"{uid}: stored areas {got!r}, wanted {areas!r}"
        assert db.execute(text(
            "SELECT count(*) FROM role_permissions WHERE role_id='nq-mute-role'"
        )).scalar() == 0, "the mute role must grant nothing"
        assert not area_admits_read("payroll", {"production": "change"}), (
            "the premise of this whole file is that `production` is not "
            "admitted `payroll` — if that changed, these tests are vacuous"
        )

        yield {"tokens": {u: tenant_token(u, TESTCO_ID) for u, _r in IDS}}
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
    """Unconditional, before AND after.

    ⚠️ A teardown that skipped when rows already existed could be stopped by
    the very leak it should clean — CLAUDE.md §11, shape 1.
    """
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


@pytest.fixture
def inside_the_reminder_window(monkeypatch):
    """Freeze the tenant clock inside [Tuesday 12:00, Wednesday 09:00).

    ⚠️ The condition imports `tenant_now` INSIDE its body, so patching the
    module attribute reaches it. Patching a name the condition captured at
    import would not, and the test would silently measure the real clock —
    green on the ~21 hours a week when the window happens to be open and red
    the rest of the time.
    """
    from app.services.payroll import question_sweep

    frozen = hours_questions.reminder_due_at(WEEK_END) + timedelta(minutes=30)
    assert frozen < hours_questions.return_due_at(WEEK_END), (
        "the frozen clock must sit inside the window, or every reminder "
        "assertion below is about a closed window"
    )
    monkeypatch.setattr(question_sweep, "tenant_now", lambda db, tid: frozen)
    return frozen


def _ask(of, *, emp="9101", key="clustered_early_departure::2026-12-02"):
    """Create a question the way the app creates one.

    ⚠️ `hours_questions.ask`, not a hand-built row. A fixture assembled from
    reading the model can assert a shape the system never produces, and then
    certify it — CLAUDE.md §11, *fixtures modelled on the implementation*.
    """
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        row = hours_questions.ask(
            db, tenant_id=TESTCO_ID, week_end_date=WEEK_END,
            finding_key=key, finding_code="clustered_early_departure",
            question_text="Three men clocked out together at 2:12pm. Were "
                          "they let go early?",
            why_lines=["Three of nine left within four minutes.",
                       "The shift runs to 3:30pm."],
            emp_id=emp, asked_by_user_id=SUSAN, asked_of_user_id=of)
        db.commit()
        return row.id
    finally:
        db.close()


def _emitted_ids(who):
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == who).first()
        assert user is not None, who
        return {e.declaration.fragment_id for e in emit_for_user(db, user=user)}
    finally:
        db.close()


def _payroll_ids(ids):
    reg = get_registry()
    return {i for i in ids if i in reg and reg[i].area == "payroll"}


def _auth(seeded, who):
    return {**HEADERS, "Authorization": f"Bearer {seeded['tokens'][who]}"}


# ── (a) he gets his own reminder ─────────────────────────────────────────────


def test_the_area_limited_answerer_gets_his_own_reminder(
    seeded, switch_on, inside_the_reminder_window
):
    """⚠️ THE RULING. Before this change `emit_for_user` dropped the fragment
    on the AREA check, before the audience and before the condition — so he got
    an empty note while a question sat waiting on him."""
    _ask(YARD)
    assert PAYROLL_QUESTION_FOR_YOU in _emitted_ids(YARD), (
        "the area-limited answerer got no reminder about his own open question"
    )


def test_he_gets_it_on_the_actual_note(
    client, seeded, switch_on, inside_the_reminder_window
):
    """⚠️ `emit_for_user` is where the filter lives; the NOTE is where he reads.

    Two surfaces, and the route adds the area guard on top of the composer. A
    test only at the composer would pass while `GET /note/today` answered 403
    — which is the exact pair of facts Payroll 5a was closing.
    """
    _ask(YARD)
    r = client.get(TODAY, headers=_auth(seeded, YARD))
    assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
    ids = {p.get("fragment_id") for p in r.json()["prose"]}
    assert PAYROLL_QUESTION_FOR_YOU in ids, f"his note carried: {sorted(ids)}"


# ── (b) only his own ────────────────────────────────────────────────────────


def test_a_question_asked_of_someone_else_does_not_reach_him(
    seeded, switch_on, inside_the_reminder_window
):
    """The grant-scoped claim, restated on the note. The exemption admits the
    FRAGMENT past the area check; the condition is what scopes it to him, and
    `needs_reminder` filters on `asked_of_user_id` in the query."""
    _ask(TOM)
    assert PAYROLL_QUESTION_FOR_YOU not in _emitted_ids(YARD), (
        "a question asked of somebody else put a reminder on his note"
    )
    # ⚠️ The control. Without it this passes on an exemption that never works.
    assert PAYROLL_QUESTION_FOR_YOU in _emitted_ids(TOM), (
        "the question reached nobody at all — the assertion above is vacuous"
    )


def test_with_no_open_question_he_gets_no_payroll_line_at_all(
    seeded, switch_on, inside_the_reminder_window
):
    """No question, no grant, nothing. The exemption is not a standing hole."""
    assert _payroll_ids(_emitted_ids(YARD)) == set(), (
        "an area-limited user with no open question picked up payroll lines"
    )


# ── (c) nothing else from payroll ───────────────────────────────────────────


@pytest.fixture
def probe_fragment():
    """A payroll fragment with the exempt one's audience and area, NOT exempt.

    ⚠️ **THIS IS THE ONLY TEST THAT ISOLATES THE AREA FILTER.** Every other
    payroll fragment is `payroll.view`, which this audience must never hold —
    so their absence from his note is explained by the AUDIENCE and proves
    nothing about the area check. This one differs from the exempt fragment in
    exactly one respect: its id is not on the list.
    """
    assert PROBE not in get_registry()
    register_fragment(FragmentDeclaration(
        fragment_id=PROBE,
        label="Probe",
        audience=Audience(required_permission=GRANT_SCOPED_PERMISSION),
        area="payroll",
        kind="prompt",
        condition=lambda db, *, user: [FragmentInstance(
            subject_id="probe",
            payload=compose([plain("A payroll line that is not on the list.")],
                            title="Probe", priority=10),
            # ⚠️ Non-empty, because `_validate_instance` refuses `{}` — the
            # same rule that had silenced the real reminder. A probe rejected
            # at validation emits nothing and would have proved the area
            # filter works by being broken.
            predicate={"week_end": WEEK_END.isoformat()},
            condition_inputs={"n": 1})],
        target_surface="focus",
        target_key="weekly-payroll",
        subject_kind="payroll_week_end",
        end_transition=EndTransition(
            entity_kind="payroll_week_decision",
            resolved_when="payroll_finding_decided",
            outcomes=(Outcome("decided", "{actor} decided it"),),
        ),
    ))
    try:
        yield PROBE
    finally:
        _REGISTRY.pop(PROBE, None)
        assert PROBE not in get_registry(), "the probe outlived its test"


def test_a_payroll_fragment_not_on_the_list_is_still_refused_him(
    seeded, switch_on, inside_the_reminder_window, probe_fragment
):
    """⚠️ THE DISCRIMINATING TEST. Same audience, same area, condition always
    true — and the area filter still refuses it, because the exemption is a
    list of exact ids rather than a property of payroll fragments."""
    _ask(YARD)
    got = _emitted_ids(YARD)
    assert PROBE not in got, (
        "a payroll fragment NOT on the exempt list reached an area-limited "
        "role — the exemption is widening the area rules rather than naming "
        "one fragment"
    )
    assert PAYROLL_QUESTION_FOR_YOU in got, (
        "and the exempt one did not arrive, so the assertion above is "
        "satisfied by the filter refusing everything"
    )
    # ⚠️ The probe is reachable — otherwise its absence above says nothing
    # about the filter and everything about a broken fixture.
    assert PROBE in _emitted_ids(TOM), (
        "the probe fragment never reaches ANYBODY, so refusing it to the yard "
        "lead is not evidence of anything"
    )


def test_his_only_payroll_line_is_the_reminder(
    seeded, switch_on, inside_the_reminder_window
):
    """⚠️ Asserting the SET of payroll ids, with a payroll fragment whose
    condition HOLDS. Susan's `payroll_questions_waiting` is true the moment a
    question is open, so this is not an empty-note pass."""
    _ask(YARD)
    assert _payroll_ids(_emitted_ids(YARD)) == {PAYROLL_QUESTION_FOR_YOU}, (
        f"payroll lines on his note: {sorted(_payroll_ids(_emitted_ids(YARD)))}"
    )
    # The control: that waiting fragment really does hold for somebody.
    assert PAYROLL_QUESTIONS_WAITING in _emitted_ids(SUSAN), (
        "`payroll_questions_waiting` did not fire for the asker, so its "
        "absence from his note is not evidence"
    )


# ── (d) the exemption moves the AREA check and nothing else ─────────────────


def test_a_non_holder_with_the_same_area_limit_gets_nothing(
    seeded, switch_on, inside_the_reminder_window
):
    """Same `["production"]` limit, no `payroll.hours_answer`. The audience is
    what refuses him, and it still runs after the exemption."""
    _ask(YARD)
    assert PAYROLL_QUESTION_FOR_YOU not in _emitted_ids(MUTE)
    assert _payroll_ids(_emitted_ids(MUTE)) == set()


def test_the_condition_never_runs_for_the_non_holder(
    seeded, switch_on, inside_the_reminder_window
):
    """⚠️ **"NON-EXISTENCE, NOT INERT", AND IT IS THE REASON THE AREA CHECK IS
    ORDERED FIRST.** The exempt fragment's condition READS payroll — questions,
    employee names. A user the audience excludes must not cause that read, not
    merely have the result discarded.

    A spy on the registered declaration, because the registry captured the
    function object at import: patching the module attribute would not reach it
    and this test would pass without measuring anything.
    """
    from app.database import SessionLocal

    original = _REGISTRY[PAYROLL_QUESTION_FOR_YOU]
    calls: list[str] = []

    def spy(db, *, user):
        calls.append(user.id)
        return original.condition(db, user=user)

    _REGISTRY[PAYROLL_QUESTION_FOR_YOU] = dataclasses.replace(
        original, condition=spy)
    try:
        _ask(YARD)
        db = SessionLocal()
        try:
            for who in (MUTE, YARD):
                u = db.query(User).filter(User.id == who).first()
                emit_for_user(db, user=u, fragment_ids=[PAYROLL_QUESTION_FOR_YOU])
        finally:
            db.close()
    finally:
        _REGISTRY[PAYROLL_QUESTION_FOR_YOU] = original
        assert get_registry()[PAYROLL_QUESTION_FOR_YOU] is original, (
            "the spy outlived its test")

    assert MUTE not in calls, (
        "the condition ran for a user the audience excludes — the exemption "
        "moved the audience check, not just the area check"
    )
    # ⚠️ NON-ZERO POSITIVE CONTROL. `calls == []` satisfies the assertion above
    # and is exactly what a spy that was never wired produces.
    assert calls == [YARD], (
        f"the spy recorded {calls!r} — it must have fired for the holder, or "
        "the assertion above cannot distinguish a working filter from a "
        "harness that never ran the loop"
    )


# ── the tag itself: still payroll, deliberately ─────────────────────────────


def test_the_reminder_is_still_tagged_payroll_not_cross_area():
    """⚠️ The fix that was NOT taken, pinned so it cannot be taken later.

    Retagging `CROSS_AREA` reads like "it spans areas" and, AS THE WHOLE FIX,
    does the opposite: `area_admits_read` refuses `CROSS_AREA` to every limited
    role, so the reminder would have been hidden from the yard lead AND from
    the payroll-limited clerk.

    ⚠️ **AND WITH THE EXEMPT LIST IN PLACE A RETAG NO LONGER HIDES IT**, which
    is exactly why this needs a test rather than a comment. The exemption
    carries the fragment past the area check whatever its tag, so a retag would
    be invisible in behaviour while making the declaration FALSE — payroll
    hours are payroll content — and would leave the fragment's reach resting
    entirely on its membership of a tuple in `areas.py`. The day the id came
    off that list it would vanish for every limited role at once, and the tag
    would be the reason nobody could see why.
    """
    decl = get_registry()[PAYROLL_QUESTION_FOR_YOU]
    assert decl.area == "payroll", (
        f"the reminder is tagged {decl.area!r}. If this is now CROSS_AREA, the "
        "payroll-limited answerer has silently lost it — see the next test."
    )


def test_a_payroll_limited_answerer_still_gets_it(
    seeded, switch_on, inside_the_reminder_window
):
    """⚠️ The ordinary case, which the exemption must not have cost anything.

    She is admitted `payroll` outright, so she needs no exemption — this is the
    control that the change widened the filter for one fragment rather than
    rewiring the filter. It is also the actor the retag-only fix would have
    broken; `test_the_reminder_is_still_tagged_payroll_not_cross_area` records
    why that no longer shows up as a failure here.
    """
    _ask(CLERK)
    assert PAYROLL_QUESTION_FOR_YOU in _emitted_ids(CLERK), (
        "a payroll-limited holder lost the reminder — this is what retagging "
        "the fragment CROSS_AREA looks like from the outside"
    )


# ── (e) the list is exact, and cannot be handed to the wrong audience ───────


def test_the_exemption_matches_exact_ids_not_prefixes():
    """Exact ids, for the reason `GRANT_SCOPED_ROUTES` uses exact pairs: the
    area guard's common set was a prefix until 2026-11-06 and admitted 17
    unreviewed writes."""
    assert is_grant_scoped_fragment(PAYROLL_QUESTION_FOR_YOU) is True
    assert is_grant_scoped_fragment("payroll_question_for_you_extra") is False
    assert is_grant_scoped_fragment("payroll_question") is False
    assert is_grant_scoped_fragment("payroll_question_returned") is False
    assert is_grant_scoped_fragment("") is False


def test_every_exempt_id_is_a_registered_fragment():
    """⚠️ A typo here is invisible: the entry matches nothing, the fragment
    keeps being filtered by area, and the list still reads as if it had been
    extended."""
    reg = get_registry()
    for fid, reason in GRANT_SCOPED_FRAGMENTS:
        assert fid in reg, f"{fid} is exempt from the area filter and is not registered"
        assert reason.strip(), f"{fid} is exempt with no stated reason"


def test_a_fragment_with_the_wrong_audience_cannot_claim_the_exemption(monkeypatch):
    """⚠️ (e). Extending the exemption to a `payroll.view` fragment is a
    one-line edit to a tuple in `areas.py`. Registration refuses it, so the
    wrong entry is unregisterable rather than merely discouraged."""
    from app.core import areas as areas_mod

    bad = "nq_wrong_audience_probe"
    # ⚠️ Patching the TUPLE, not the function. `is_grant_scoped_fragment`
    # reads the module global at call time, so the registry's imported
    # reference to it sees this. Patching the function instead would have
    # tested a stub rather than the validator.
    monkeypatch.setattr(
        areas_mod, "GRANT_SCOPED_FRAGMENTS", ((bad, "a test"),))

    with pytest.raises(FragmentDeclarationError) as e:
        register_fragment(FragmentDeclaration(
            fragment_id=bad,
            label="Wrong audience",
            audience=Audience(required_permission="payroll.view"),
            area="payroll",
            kind="non_prompt",
            condition=lambda db, *, user: [],
            target_surface="focus",
            target_key="weekly-payroll",
            subject_kind="payroll_week_end",
        ))
    assert "GRANT_SCOPED_FRAGMENTS" in str(e.value)
    assert bad not in get_registry(), "the refused fragment registered anyway"


def test_the_right_audience_does_register(monkeypatch):
    """⚠️ The control. The test above passes if registration refuses
    EVERYTHING, which is what a validator with an inverted condition does."""
    from app.core import areas as areas_mod

    ok = "nq_right_audience_probe"
    monkeypatch.setattr(
        areas_mod, "GRANT_SCOPED_FRAGMENTS", ((ok, "a test"),))
    try:
        register_fragment(FragmentDeclaration(
            fragment_id=ok,
            label="Right audience",
            audience=Audience(required_permission=GRANT_SCOPED_PERMISSION),
            area="payroll",
            kind="non_prompt",
            condition=lambda db, *, user: [],
            target_surface="focus",
            target_key="weekly-payroll",
            subject_kind="payroll_week_end",
        ))
        assert ok in get_registry()
    finally:
        _REGISTRY.pop(ok, None)
        assert ok not in get_registry(), "the probe outlived its test"
