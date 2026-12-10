"""Tom types "questions" and gets his questions — Opas's answerer entrance.

James, 2026-12-09: *"add one. When Tom opens Opas and types 'questions', he
should get his questions."* and, on the entry: *"a capability 'Questions for
me' for audience payroll.hours_answer, phrases 'questions', 'my questions',
'payroll questions', 'hours questions', 'questions from Susan', opening
/payroll/questions; shows the open count when there are any ("2 questions
waiting"). Grant-scoped like the routes; a test that a payroll.view-only user
doesn't see it and an answerer with no open questions sees it with no count."*

⚠️ **THE GAP THIS CLOSES WAS THE THIRD OF THREE, AND THE OTHER TWO WERE ALREADY
SHUT.** Ruling 3 opened the answerer's ROUTES to an area-limited holder; #68
opened the note REMINDER that tells him a question is waiting. Neither gave him
a way to ASK for the page: `capabilities_for` filters by area with the note's
own predicate, so an answerer limited to `production` had the permission, the
page and the note line, and nothing to type.

⚠️ **EVERY ASSERTION GOES THROUGH THE ROUTE OR THROUGH `capabilities_for`, NOT
THROUGH `CAPABILITIES`.** The registry is a declaration; what a person is
offered is what the composer returns. #67 shipped a note fragment whose
condition was right and which reached no note at all, because its tests
asserted the logic and never the surface — James, 2026-12-09: *"test what the
user sees."*
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core import areas as areas_mod
from app.core.areas import GRANT_SCOPED_PERMISSION
from app.core.security import create_access_token
from app.main import app
from app.models.payroll_report import PayrollRate, PayrollReportEmployee
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User
from app.services.opas.capabilities import (
    CAPABILITIES,
    capabilities_for,
    match_phrase,
)
from app.services.payroll import hours_answer, hours_questions
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

_canonical_tenant = make_canonical_tenant_fixture()

HEADERS = {"X-Company-Slug": "testco"}
CAPS = "/api/v1/opas/capabilities"

ENTRY = "payroll_questions_for_me"
PFX = "qfm-"

WEEK_END = date(2026, 12, 5)
OTHER_WEEK = date(2026, 11, 28)
MEMBERS = {"9201": "Staring", "9202": "Leopardi"}

#: (suffix, limited_to_areas, permissions)
#:
#: ⚠️ **ITS OWN UNLIMITED ROLE, NOT TESTCO'S SEEDED `office`.**
#: `test_opas_capabilities.py` borrows that role and asserts it is NULL-areas;
#: on a database where anything has given it an area limit the whole file
#: ERRORS in setup — which is the control working, and is also a file that
#: cannot run. A suite that depends on shared state it neither creates nor
#: clears is the shape PR A's 48 silent skips came from.
PROBES: tuple[tuple[str, list[str] | None, tuple[str, ...]], ...] = (
    # The answerer. Unlimited role, one payroll permission — Tom today.
    ("tom", None, (GRANT_SCOPED_PERMISSION,)),
    # A second answerer, so "the count is the CALLER's" has somebody to
    # be confused with.
    ("pat", None, (GRANT_SCOPED_PERMISSION,)),
    # ⚠️ The ruling's named negative: `payroll.view` and nothing else.
    ("susan", None, ("payroll.view", "payroll.approve", "payroll.upload")),
    # ⚠️ The grant-scoped claim: limited to production, holding only the
    # answerer's permission. A future yard lead.
    ("yard", ["production"], (GRANT_SCOPED_PERMISSION,)),
    # Unlimited and holding everything, to prove the entry is not simply
    # invisible to everyone.
    ("boss", None, (GRANT_SCOPED_PERMISSION, "payroll.view", "payroll.upload",
                    "payroll.approve")),
)


def _purge(db) -> None:
    db.execute(text("DELETE FROM payroll_hours_questions WHERE tenant_id=:t"),
               {"t": TESTCO_ID})
    db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
               {"t": TESTCO_ID})
    db.execute(text("DELETE FROM payroll_rates WHERE employee_id IN "
                    "(SELECT id FROM payroll_report_employees WHERE tenant_id=:t "
                    " AND payentry_file_number = ANY(:f))"),
               {"t": TESTCO_ID, "f": list(MEMBERS)})
    db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t "
                    "AND payentry_file_number = ANY(:f)"),
               {"t": TESTCO_ID, "f": list(MEMBERS)})
    db.execute(text("DELETE FROM audit_logs WHERE user_id LIKE :p"), {"p": f"{PFX}user-%"})
    db.execute(text("DELETE FROM users WHERE id LIKE :p"), {"p": f"{PFX}user-%"})
    db.execute(text("DELETE FROM role_permissions WHERE role_id LIKE :p"),
               {"p": f"{PFX}role-%"})
    db.execute(text("DELETE FROM roles WHERE id LIKE :p"), {"p": f"{PFX}role-%"})
    db.commit()


@pytest.fixture(scope="module")
def actors():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        _purge(db)
        for fn, name in MEMBERS.items():
            e = PayrollReportEmployee(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                payentry_file_number=fn, display_name=name, dept="PRECAST",
                is_union_member=True, active=True, initiation_fee_due=False)
            db.add(e); db.flush()
            db.add(PayrollRate(id=str(uuid.uuid4()), employee_id=e.id,
                               reg_rate=D("30.00"), ot_rate=D("45.00"),
                               effective_date=date(2026, 1, 1)))

        tokens: dict[str, str] = {}
        ids: dict[str, str] = {}
        for suffix, areas, perms in PROBES:
            rid, uid = f"{PFX}role-{suffix}", f"{PFX}user-{suffix}"
            db.add(Role(id=rid, company_id=TESTCO_ID, name=f"QFM {suffix}",
                        slug=f"{PFX}{suffix}", is_system=False, is_active=True,
                        limited_to_areas=areas))
            db.flush()
            for key in perms:
                db.add(RolePermission(role_id=rid, permission_key=key))
            db.add(User(id=uid, email=f"{PFX}{suffix}@testco.example.com",
                        hashed_password="not-a-credential", is_active=True,
                        first_name="QFM", last_name=suffix.title(),
                        role_id=rid, company_id=TESTCO_ID))
            ids[suffix] = uid
            tokens[suffix] = create_access_token(
                {"sub": uid, "company_id": TESTCO_ID})
        db.commit()

        # ── Controls. Without these the assertions below could all be about
        # unlimited users holding nothing, and would prove nothing.
        for suffix, areas, _p in PROBES:
            got = db.execute(text("SELECT limited_to_areas FROM roles WHERE id=:r"),
                             {"r": f"{PFX}role-{suffix}"}).scalar()
            assert got == areas, f"{suffix}: stored areas {got!r}, wanted {areas!r}"
        assert db.execute(text(
            "SELECT count(*) FROM role_permissions WHERE role_id=:r "
            "AND permission_key=:k"),
            {"r": f"{PFX}role-susan", "k": GRANT_SCOPED_PERMISSION}
        ).scalar() == 0, "the payroll.view probe must NOT hold the answerer's key"
        assert db.execute(text(
            "SELECT count(*) FROM role_permissions WHERE role_id=:r "
            "AND permission_key LIKE 'payroll.%'"),
            {"r": f"{PFX}role-yard"}
        ).scalar() == 1, "the yard probe must hold exactly one payroll key"

        yield {"tokens": tokens, "ids": ids}
    finally:
        _purge(db)
        db.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def clean_questions(actors):
    """Unconditional, before AND after — not conditional on rows existing."""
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


def _ask(actors, of, *, emp="9201", week=WEEK_END, key=None):
    """A question the way the app makes one — `hours_questions.ask`."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        row = hours_questions.ask(
            db, tenant_id=TESTCO_ID, week_end_date=week,
            finding_key=key or f"clustered_early_departure::{week.isoformat()}",
            finding_code="clustered_early_departure",
            question_text="Were they let go early?",
            why_lines=["Three of nine left within four minutes."],
            emp_id=emp, asked_by_user_id=actors["ids"]["susan"],
            asked_of_user_id=actors["ids"][of])
        db.commit()
        return row.id
    finally:
        db.close()


def _payload(client, actors, who):
    r = client.get(CAPS, headers={
        "Authorization": f"Bearer {actors['tokens'][who]}", **HEADERS})
    assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
    return r.json()["capabilities"]


def _entry(client, actors, who):
    return next((c for c in _payload(client, actors, who) if c["id"] == ENTRY), None)


def _ids(client, actors, who):
    return [c["id"] for c in _payload(client, actors, who)]


def _composed(actors, who):
    """The composer's own answer, for the typing tests."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.id == actors["ids"][who]).first()
        role = db.query(Role).filter(Role.id == u.role_id).first()
        return capabilities_for(db, u, limited_to_areas=role.limited_to_areas)
    finally:
        db.close()


# ── the answerer is offered it, over the route ──────────────────────────────


def test_the_answerer_is_offered_it(client, actors):
    """⚠️ Over `GET /opas/capabilities`, not `CAPABILITIES`. The registry is a
    declaration; this is what reaches him."""
    assert ENTRY in _ids(client, actors, "tom")


def test_an_answerer_with_no_open_questions_sees_it_with_no_count(client, actors):
    """The ruling, verbatim: *"an answerer with no open questions sees it with
    no count."*

    ⚠️ The hint is ABSENT, not "0 questions waiting" and not empty string. The
    payload omits an absent hint rather than sending null — the convention
    `test_the_payload_omits_an_absent_hint_rather_than_sending_null` already
    holds for the other entries.
    """
    e = _entry(client, actors, "tom")
    assert e is not None, "the answerer was offered nothing"
    assert "hint" not in e or e["hint"] is None, f"hint was {e.get('hint')!r}"
    assert e["label"] == "Questions for me"
    assert e["target"] == "/payroll/questions"


def test_the_count_appears_and_is_plural_or_singular_correctly(client, actors):
    """*"shows the open count when there are any ('2 questions waiting')."*"""
    _ask(actors, "tom", emp="9201")
    assert _entry(client, actors, "tom")["hint"] == "1 question waiting"

    _ask(actors, "tom", emp="9202", week=OTHER_WEEK)
    assert _entry(client, actors, "tom")["hint"] == "2 questions waiting"


def test_the_count_is_the_CALLERS_and_not_the_tenants(client, actors):
    """⚠️ Two answerers, one question each. A count that read the tenant's open
    questions would say "2 questions waiting" to a man with one."""
    _ask(actors, "tom", emp="9201")
    _ask(actors, "pat", emp="9202", week=OTHER_WEEK)
    assert _entry(client, actors, "tom")["hint"] == "1 question waiting"
    assert _entry(client, actors, "pat")["hint"] == "1 question waiting"


def test_an_answered_question_stops_being_counted(client, actors):
    """The count is OPEN questions. A closed one still exists as a row."""
    from app.database import SessionLocal

    qid = _ask(actors, "tom", emp="9201")
    assert _entry(client, actors, "tom")["hint"] == "1 question waiting"
    db = SessionLocal()
    try:
        opt = hours_questions.ANSWER_OPTIONS["clustered_early_departure"][0]
        hours_questions.answer(
            db, tenant_id=TESTCO_ID, question_id=qid,
            user_id=actors["ids"]["tom"], option_id=opt.option_id, text=None)
        db.commit()
    finally:
        db.close()
    e = _entry(client, actors, "tom")
    assert e is not None, "the entry vanished with the question — it must not"
    assert "hint" not in e or e["hint"] is None, f"hint was {e.get('hint')!r}"


# ── the ruling's named negative ─────────────────────────────────────────────


def test_a_payroll_view_only_user_does_not_see_it(client, actors):
    """*"a test that a payroll.view-only user doesn't see it."*

    She is the one WAITING, not the one waited on. Her own waiting line is on
    her note; this entrance is not hers.
    """
    got = _ids(client, actors, "susan")
    assert ENTRY not in got, f"the asker was offered the answerer's entry: {got}"
    # ⚠️ The control: she is offered her own entries, so the assertion above is
    # not satisfied by an empty list.
    assert "payroll_week_review" in got, f"the asker was offered nothing: {got}"


def test_she_cannot_type_her_way_into_it_either(actors):
    """⚠️ The listing path and the typing path are two gates and both close.

    `match_phrase` resolves against THE CALLER'S COMPOSED LIST. If it matched
    `CAPABILITIES` instead, she would be shown three entries and be able to
    type her way into a fourth — which is the comment on `match_phrase` and
    this is the test of it for the new entry.
    """
    mine = _composed(actors, "susan")
    for text_in in ("questions", "my questions", "hours questions"):
        hit = match_phrase(text_in, mine)
        assert hit is None or hit.id != ENTRY, (
            f"{text_in!r} reached the answerer's entry for a payroll.view user")


# ── grant-scoped, like the routes ──────────────────────────────────────────


def test_an_area_limited_answerer_is_offered_it(client, actors):
    """*"Grant-scoped like the routes."* Limited to `production`, which is not
    admitted `payroll` — and this entry is on `GRANT_SCOPED_CAPABILITIES`."""
    got = _ids(client, actors, "yard")
    assert got == [ENTRY], (
        f"the area-limited answerer was offered {got} — it must be exactly "
        "this one entry and nothing else from payroll"
    )


def test_he_can_type_his_way_to_it(actors):
    """And the typing path, which is what the ruling actually described: he
    opens Opas and types "questions"."""
    mine = _composed(actors, "yard")
    hit = match_phrase("questions", mine)
    assert hit is not None and hit.id == ENTRY, (
        f"typing 'questions' gave {hit.id if hit else None}")


@pytest.mark.parametrize("typed", [
    "questions", "my questions", "payroll questions", "hours questions",
    "questions from susan",
])
def test_every_phrase_james_named_resolves(actors, typed):
    """All five, asserted individually. A loop inside one test reports the
    first failure and hides the rest."""
    hit = match_phrase(typed, _composed(actors, "tom"))
    assert hit is not None and hit.id == ENTRY, (
        f"{typed!r} resolved to {hit.id if hit else None}")


def test_the_phrases_are_matched_case_and_space_insensitively(actors):
    """`match_phrase` normalises; "Questions From Susan" is the same request."""
    for typed in ("Questions", "  MY   QUESTIONS ", "Questions From Susan"):
        hit = match_phrase(typed, _composed(actors, "tom"))
        assert hit is not None and hit.id == ENTRY, typed


# ── the ordering choice, stated and pinned ─────────────────────────────────


def test_hours_questions_does_not_resolve_to_the_UPLOAD(actors):
    """⚠️ **THE REASON THE ENTRY IS FIRST IN THE REGISTRY.**

    `payroll_hours_upload` declares the phrase `"hours"`, and
    `match_phrase`'s containment pass walks the registry in order. For a caller
    holding BOTH, "the hours questions" would otherwise resolve to the upload —
    a wrong surface, which the matcher's own comment says is worse than asking.
    Exact matching still wins first, so "upload hours" is unaffected.
    """
    boss = _composed(actors, "boss")
    ids = [c.id for c in boss]
    assert ENTRY in ids and "payroll_hours_upload" in ids, (
        f"the control needs a caller holding both entries; got {ids}")

    assert match_phrase("the hours questions", boss).id == ENTRY
    assert match_phrase("hours questions", boss).id == ENTRY
    # ⚠️ The control in the other direction: the upload is still reachable.
    assert match_phrase("upload hours", boss).id == "payroll_hours_upload"
    assert match_phrase("hours", boss).id == "payroll_hours_upload"


# ── the registry's own invariants ──────────────────────────────────────────


def test_the_entry_is_declared_the_way_the_ruling_said():
    """The declaration, read off the registry. Not a substitute for the
    behaviour above — a companion to it, so a changed label or permission is a
    visible decision rather than a silent one."""
    e = next(c for c in CAPABILITIES if c.id == ENTRY)
    assert e.label == "Questions for me"
    assert e.permission == GRANT_SCOPED_PERMISSION
    assert e.area == "payroll"
    assert e.target == "/payroll/questions"
    assert e.phrases == ("questions", "my questions", "payroll questions",
                         "hours questions", "questions from susan")


def test_it_is_first_so_the_containment_pass_reaches_it_before_the_upload():
    """Pinned, because the ordering is load-bearing and invisible — see
    `test_hours_questions_does_not_resolve_to_the_UPLOAD`."""
    ids = [c.id for c in CAPABILITIES]
    assert ids[0] == ENTRY, f"registry order is {ids}"
    assert ids.index(ENTRY) < ids.index("payroll_hours_upload")


def test_every_grant_scoped_capability_exists_and_requires_the_answerers_key():
    """⚠️ A typo in `GRANT_SCOPED_CAPABILITIES` is invisible: it matches no
    entry, the entry keeps being filtered by area, and the list still reads as
    if it had been extended. Checked at import too; this is the test of that."""
    by_id = {c.id: c for c in CAPABILITIES}
    assert areas_mod.GRANT_SCOPED_CAPABILITIES, "the list is empty — nothing is exempt"
    for cid, reason in areas_mod.GRANT_SCOPED_CAPABILITIES:
        assert cid in by_id, f"{cid} is exempt from the area gate and does not exist"
        assert by_id[cid].permission == GRANT_SCOPED_PERMISSION
        assert reason.strip(), f"{cid} is exempt with no stated reason"


def test_the_exemption_cannot_be_given_to_a_payroll_view_entry(monkeypatch):
    """⚠️ Extending the exemption is a one-line edit to a tuple. Import-time
    validation refuses it, so the wrong entry is unregisterable rather than
    merely discouraged — the same invariant the fragment registry carries."""
    from app.services.opas import capabilities as caps_mod

    monkeypatch.setattr(
        areas_mod, "GRANT_SCOPED_CAPABILITIES",
        (("payroll_week_review", "a test"),))
    with pytest.raises(ValueError) as e:
        caps_mod._validate_registry()
    assert "GRANT_SCOPED_CAPABILITIES" in str(e.value)


def test_the_validation_passes_on_the_real_registry():
    """⚠️ The control. The test above passes if validation refuses
    EVERYTHING, which is what an inverted condition does."""
    from app.services.opas import capabilities as caps_mod
    caps_mod._validate_registry()


def test_an_unknown_exempt_id_is_refused(monkeypatch):
    from app.services.opas import capabilities as caps_mod

    monkeypatch.setattr(
        areas_mod, "GRANT_SCOPED_CAPABILITIES", (("not_an_entry", "a test"),))
    with pytest.raises(ValueError, match="not an entry"):
        caps_mod._validate_registry()


# ── the count helper agrees with the list it shadows ───────────────────────


def test_the_count_and_the_list_agree(actors):
    """⚠️ `open_count_for_user` is a SECOND query with the same three
    predicates as `open_for_user`. This is what stops them drifting: a
    predicate added to one and not the other fails here."""
    from app.database import SessionLocal

    _ask(actors, "tom", emp="9201")
    _ask(actors, "tom", emp="9202", week=OTHER_WEEK)
    _ask(actors, "pat", emp="9201", week=OTHER_WEEK,
         key="other_person::2026-11-28")
    db = SessionLocal()
    try:
        for who in ("tom", "pat"):
            uid = actors["ids"][who]
            n = hours_questions.open_count_for_user(
                db, tenant_id=TESTCO_ID, user_id=uid)
            rows = hours_questions.open_for_user(
                db, tenant_id=TESTCO_ID, user_id=uid)
            assert n == len(rows), f"{who}: count {n} vs list {len(rows)}"
        # ⚠️ NON-ZERO CONTROL. `0 == 0` satisfies the loop above and is what a
        # helper that always returns zero produces.
        assert hours_questions.open_count_for_user(
            db, tenant_id=TESTCO_ID, user_id=actors["ids"]["tom"]) == 2
    finally:
        db.close()


def test_the_count_does_not_leak_across_tenants(actors):
    """The tenant predicate, with a question that exists and belongs elsewhere."""
    from app.database import SessionLocal

    _ask(actors, "tom", emp="9201")
    db = SessionLocal()
    try:
        assert hours_questions.open_count_for_user(
            db, tenant_id="some-other-tenant",
            user_id=actors["ids"]["tom"]) == 0
    finally:
        db.close()


# ── and the entry does not disturb anybody else's list ────────────────────


def test_the_asker_and_the_answerer_get_disjoint_lists(client, actors):
    """⚠️ The entry is new, and the thing to check is that it ADDED one entry
    to one audience rather than changing what anyone else is offered."""
    susan = set(_ids(client, actors, "susan"))
    tom = set(_ids(client, actors, "tom"))
    assert tom == {ENTRY}, f"the answerer got {sorted(tom)}"
    assert ENTRY not in susan
    assert susan == {"payroll_week_review", "payroll_hours_upload",
                     "payroll_dues_report", "payroll_union_form"}, sorted(susan)
