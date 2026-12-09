"""`payroll.hours_answer`: who can be asked, and what they are shown.

PR A of Tom's hours questions. Three claims, and the second is the one that
would quietly leak pay:

  (a) the permission exists, is in no role default, and is grantable per user;
  (b) a holder is REFUSED every endpoint that carries pay, and the one endpoint
      it does reach carries no rate, amount or dues key anywhere in the payload;
  (c) the scope is the question, not the role — no grant means no person, and a
      grant admits exactly its person and exactly its week.

⚠️ **(b) IS TESTED IN BOTH DIRECTIONS, AND ONE DIRECTION ALONE WOULD PASS
AGAINST A BROKEN BUILD.** "The answerer sees no pay" is satisfied by an answerer
who sees nothing, and "the panes carry dues" is satisfied by a build where
everyone sees them. So the refusals are parametrised over every pay-bearing
payroll endpoint AND `test_susans_panes_still_carry_the_dues_she_reviews` pins
that the pay is still there for the person entitled to it. A redaction applied
globally would pass the first set and fail the second.

⚠️ **AFTER PR A A HOLDER CAN READ NOTHING, BY DESIGN AND NOT BY OVERSIGHT.**
Nothing in production writes a grant until PR B — `test_NOTHING_IN_PRODUCTION_
GRANTS_A_QUESTION_YET` pins that, and PR B deletes it as it adds the caller. The
granted cases below write their grants by hand through the service, which is the
function PR B will call.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.permissions import (
    ACCOUNTANT_PAYROLL_PERMISSIONS,
    PAYROLL_DEFAULT_PERMISSIONS,
    PERMISSION_DISPLAY_NAMES,
    ROLE_DEFAULTS,
    get_all_permission_keys,
)
from app.main import app
from app.models.payroll_report import (
    PayrollHoursImport,
    PayrollHoursLine,
    PayrollRate,
    PayrollReportEmployee,
    PayrollRuleSet,
    PayrollWeek,
    PayrollWeekLine,
)
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User
from app.services.payroll import hours_answer
from tests._payroll_switch import payroll_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture
from tests._two_step import tenant_token

_canonical_tenant = make_canonical_tenant_fixture()

HEADERS = {"X-Company-Slug": "testco"}
BASE = "/api/v1/payroll-reports"

WEEK_END = date(2026, 11, 28)
OTHER_WEEK_END = date(2026, 11, 21)
CHECK_DATE = date(2026, 12, 3)
IN_WEEK = date(2026, 11, 24)

#: file number -> (reg, ot, rate)
MEMBERS = {"7001": ("40.00", "4.00", "30.00"), "7002": ("38.00", "0.00", "28.00")}

ANSWERER = "hq-answerer"
ANSWERER_ROLE = "hq-answerer-role"
LIMITED = "hq-limited-answerer"
LIMITED_ROLE = "hq-limited-answerer-role"

#: ⚠️ **CREATED BY THIS FIXTURE, NOT BORROWED FROM THE SEED.** Two tests need
#: somebody who holds NO payroll permission, and the first draft looked for a
#: user on testco's `office` role. That role exists locally with zero users, so
#: both tests SKIPPED — and a skipped test asserts nothing while reading as a
#: pass in the count. A test coupled to whichever users a seed happens to have
#: created is the shape CLAUDE.md §11 names twice over.
PLAIN = "hq-plain-user"
PLAIN_ROLE = "hq-plain-user-role"

#: Susan's shape: unlimited, holding the three pay-bearing payroll keys. ⚠️ A
#: DEDICATED ROLE RATHER THAN testco's ADMIN, for two reasons. The admin role
#: resolves through the wildcard branch of `get_user_permissions`, so a positive
#: control built on it would prove the wildcard works rather than that
#: `payroll.view` does. And borrowing a seeded user means the suite SKIPS where
#: no such user exists — which is CI, where testco is created by the canonical
#: fixture with no users at all. A suite whose security tests skip in the gate
#: is a suite the gate cannot report on.
REVIEWER = "hq-reviewer"
REVIEWER_ROLE = "hq-reviewer-role"

#: An admin of our own, for the two `require_admin` settings endpoints. That
#: dependency cannot be removed — `require_admin` wants `is_system AND
#: slug == "admin"` — so the role comes from `seed_default_roles`, which is
#: idempotent, and the USER is ours and is cleaned up.
ADMIN = "hq-admin"


# ─────────────────────────────────────────────────────────────── fixtures


@pytest.fixture(scope="module")
def seeded():
    """Two calculated weeks, two members, and an answerer on an ordinary role.

    ⚠️ **TWO WEEKS, BECAUSE ONE CANNOT TEST THE WEEK BOUND.** A grant about week
    48 must not open week 47, and a fixture with a single week cannot tell the
    difference between a check that enforces the week and one that ignores it.
    """
    from app.database import SessionLocal
    from app.services.payroll import service as payroll_service
    from app.services.role_service import seed_default_roles

    db = SessionLocal()

    def wipe():
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_week_results WHERE week_id IN "
                        "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_week_lines WHERE week_id IN "
                        "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_hours_lines WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_hours_imports WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_rates WHERE employee_id IN "
                        "(SELECT id FROM payroll_report_employees WHERE tenant_id=:t)"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM payroll_rule_sets WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": ADMIN})
        db.execute(text("DELETE FROM users WHERE id=:u"), {"u": ADMIN})
        for uid, rid in ((ANSWERER, ANSWERER_ROLE), (LIMITED, LIMITED_ROLE),
                         (PLAIN, PLAIN_ROLE), (REVIEWER, REVIEWER_ROLE)):
            db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": uid})
            db.execute(text("DELETE FROM users WHERE id=:u"), {"u": uid})
            db.execute(text(
                "DELETE FROM user_permission_overrides WHERE user_id=:u"),
                {"u": uid})
            db.execute(text("DELETE FROM role_permissions WHERE role_id=:r"),
                       {"r": rid})
            db.execute(text("DELETE FROM roles WHERE id=:r"), {"r": rid})
        db.commit()

    try:
        wipe()
        db.add(PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                              effective_date=date(2026, 1, 1)))

        emp_ids = {}
        for fn, (_reg, _ot, rate) in MEMBERS.items():
            e = PayrollReportEmployee(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                payentry_file_number=fn, display_name=f"Member {fn}",
                dept="PRECAST", is_union_member=True, active=True,
                initiation_fee_due=False)
            db.add(e)
            db.flush()
            emp_ids[fn] = e.id
            db.add(PayrollRate(id=str(uuid.uuid4()), employee_id=e.id,
                               reg_rate=D(rate), ot_rate=D(rate) * D("1.5"),
                               effective_date=date(2026, 1, 1)))

        weeks = {}
        for n, end in ((48, WEEK_END), (47, OTHER_WEEK_END)):
            imp = PayrollHoursImport(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                source_kind="employee_hours", file_sha256=f"{n:064d}",
                filename=f"hq-week-{n}.pdf", week_end_date=end,
                rows_parsed=len(MEMBERS), report={})
            db.add(imp)
            db.flush()
            wk = PayrollWeek(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                             week_number=n, week_end_date=end,
                             check_date=CHECK_DATE, status="imported")
            db.add(wk)
            db.flush()
            for fn, (reg, ot, _rate) in MEMBERS.items():
                db.add(PayrollWeekLine(id=str(uuid.uuid4()), week_id=wk.id,
                                       employee_id=emp_ids[fn],
                                       reg_hrs=D(reg), ot_hrs=D(ot)))
                db.add(PayrollHoursLine(
                    id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                    import_id=imp.id, week_end_date=end, emp_id=fn,
                    name=f"Member {fn}",
                    work_date=end - (WEEK_END - IN_WEEK),
                    pay_type="REG", hours=D("8.00")))
            weeks[n] = wk
        db.commit()

        for wk in weeks.values():
            payroll_service.calculate_week(db, wk)
        db.commit()

        # Tom's shape: an ordinary, UNLIMITED role, plus the one permission.
        # ⚠️ `limited_to_areas=None` is the point — James, 2026-12-08: "Tom keeps
        # his normal role (not area-limited)". The limited sibling below is the
        # control that proves the area guard still answers first.
        db.add(Role(id=ANSWERER_ROLE, company_id=TESTCO_ID, name="HQ Yard",
                    slug="hq-answerer", is_system=False, is_active=True,
                    limited_to_areas=None))
        db.add(Role(id=LIMITED_ROLE, company_id=TESTCO_ID,
                    name="HQ Yard (area-limited)", slug="hq-answerer-limited",
                    is_system=False, is_active=True,
                    limited_to_areas=["production"]))
        db.flush()
        for rid in (ANSWERER_ROLE, LIMITED_ROLE):
            db.add(RolePermission(role_id=rid,
                                  permission_key=hours_answer.HOURS_ANSWER))
        db.add(User(id=ANSWERER, email=f"{ANSWERER}@testco.example.com",
                    hashed_password="not-a-credential", first_name="Tom",
                    last_name="Answerer", role_id=ANSWERER_ROLE,
                    company_id=TESTCO_ID))
        db.add(User(id=LIMITED, email=f"{LIMITED}@testco.example.com",
                    hashed_password="not-a-credential", first_name="Tom",
                    last_name="Limited", role_id=LIMITED_ROLE,
                    company_id=TESTCO_ID))

        # Somebody with no payroll permission at all, for the two tests that
        # need one. No RolePermission rows: this role grants nothing.
        db.add(Role(id=PLAIN_ROLE, company_id=TESTCO_ID, name="HQ Plain",
                    slug="hq-plain", is_system=False, is_active=True,
                    limited_to_areas=None))
        db.flush()
        db.add(User(id=PLAIN, email=f"{PLAIN}@testco.example.com",
                    hashed_password="not-a-credential", first_name="Plain",
                    last_name="Person", role_id=PLAIN_ROLE,
                    company_id=TESTCO_ID))
        db.commit()

        # ── Controls. The fixture must really hold what every test assumes.
        assert db.execute(text(
            "SELECT count(*) FROM role_permissions WHERE role_id=:r "
            "AND permission_key='payroll.view'"), {"r": ANSWERER_ROLE}
        ).scalar() == 0, "the answerer role must NOT hold payroll.view"
        assert db.execute(text(
            "SELECT count(*) FROM role_permissions WHERE role_id=:r "
            "AND permission_key=:k"),
            {"r": ANSWERER_ROLE, "k": hours_answer.HOURS_ANSWER}
        ).scalar() == 1, "the answerer role must hold hours_answer"
        assert db.execute(text(
            "SELECT limited_to_areas FROM roles WHERE id=:r"),
            {"r": ANSWERER_ROLE}).scalar() is None, \
            "the answerer role must be UNLIMITED — see James, 2026-12-08"
        assert db.execute(text(
            "SELECT count(*) FROM role_permissions WHERE role_id=:r"),
            {"r": PLAIN_ROLE}).scalar() == 0, \
            "the plain role must grant nothing"

        # ── Susan: the positive control for every refusal below.
        db.add(Role(id=REVIEWER_ROLE, company_id=TESTCO_ID, name="HQ Reviewer",
                    slug="hq-reviewer", is_system=False, is_active=True,
                    limited_to_areas=None))
        db.flush()
        for key in ("payroll.view", "payroll.approve", "payroll.upload"):
            db.add(RolePermission(role_id=REVIEWER_ROLE, permission_key=key))
        db.add(User(id=REVIEWER, email=f"{REVIEWER}@testco.example.com",
                    hashed_password="not-a-credential", first_name="Susan",
                    last_name="Reviewer", role_id=REVIEWER_ROLE,
                    company_id=TESTCO_ID))

        # ── An admin of our own, on the seeded system `admin` role.
        seed_default_roles(db, TESTCO_ID)
        db.commit()
        admin_role = db.execute(text(
            "SELECT id FROM roles WHERE company_id=:c AND slug='admin' "
            "AND is_system LIMIT 1"), {"c": TESTCO_ID}).scalar()
        assert admin_role is not None, \
            "seed_default_roles did not produce a system admin role"
        db.add(User(id=ADMIN, email=f"{ADMIN}@testco.example.com",
                    hashed_password="not-a-credential", first_name="HQ",
                    last_name="Admin", role_id=admin_role,
                    company_id=TESTCO_ID))
        db.commit()

        # Control: the reviewer really holds view and really is unlimited.
        assert db.execute(text(
            "SELECT count(*) FROM role_permissions WHERE role_id=:r "
            "AND permission_key='payroll.view'"), {"r": REVIEWER_ROLE}
        ).scalar() == 1
        assert db.execute(text(
            "SELECT count(*) FROM role_permissions WHERE role_id=:r "
            "AND permission_key=:k"),
            {"r": REVIEWER_ROLE, "k": hours_answer.HOURS_ANSWER}
        ).scalar() == 0, "the reviewer must NOT hold hours_answer"

        yield {
            "weeks": {n: w.id for n, w in weeks.items()},
            "emp_ids": emp_ids,
            "tokens": {
                "answerer": tenant_token(ANSWERER, TESTCO_ID),
                "limited": tenant_token(LIMITED, TESTCO_ID),
                "reviewer": tenant_token(REVIEWER, TESTCO_ID),
                "admin": tenant_token(ADMIN, TESTCO_ID),
            },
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
    """The switch on for the body, PUT BACK as found — see tests/_payroll_switch."""
    with payroll_switch(TESTCO_ID, True):
        yield


@pytest.fixture
def granted(seeded):
    """An open grant: the answerer asked about member 7001, week 48.

    ⚠️ Written through `hours_answer.grant`, which is the function PR B will
    call, rather than by raw INSERT. A fixture that inserted its own row would
    be testing a shape PR A invented and PR B might not produce.
    """
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.commit()
        row = hours_answer.grant(
            db, tenant_id=TESTCO_ID, user_id=ANSWERER, emp_id="7001",
            week_end_date=WEEK_END, question_id="hq-fake-question-1",
            granted_by_user_id=None)
        db.commit()
        gid = row.id
        # Control: the row is really there and really open.
        assert db.execute(text(
            "SELECT count(*) FROM payroll_question_grants "
            "WHERE id=:g AND revoked_at IS NULL"), {"g": gid}).scalar() == 1
        yield gid
    finally:
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.commit()
        db.close()


def _auth(seeded, who):
    return {**HEADERS, "Authorization": f"Bearer {seeded['tokens'][who]}"}


# ───────────────────────────────── (a) the permission exists and is narrow


def test_the_permission_exists_and_is_named_for_what_it_shows():
    assert hours_answer.HOURS_ANSWER == "payroll.hours_answer"
    assert hours_answer.HOURS_ANSWER in get_all_permission_keys()
    label = PERMISSION_DISPLAY_NAMES[hours_answer.HOURS_ANSWER]
    # The label is what an admin reads on the role screen before granting it.
    # "Payroll Hours Answer" (the auto-generated name) says nothing about the
    # boundary, which is the only interesting thing about this key.
    assert "hours" in label.lower()
    assert "never pay" in label.lower()


def test_hours_answer_is_in_no_role_default():
    """Granted per user, never by role — James, 2026-12-08.

    ⚠️ **WITH `payroll.view` AS THE POSITIVE CONTROL.** "Not in any list" is
    satisfied by a build where the lists are empty or unreachable, so the same
    loop must find a key that IS there.
    """
    key = hours_answer.HOURS_ANSWER
    for slug, perms in ROLE_DEFAULTS.items():
        assert key not in perms, f"{key} leaked into ROLE_DEFAULTS[{slug!r}]"
    assert key not in PAYROLL_DEFAULT_PERMISSIONS
    assert key not in ACCOUNTANT_PAYROLL_PERMISSIONS

    # Positive control: the loop CAN see a payroll key in these lists.
    #
    # ⚠️ **THE MIDDLE LINE USED TO END `or True` AND THEREFORE ASSERTED
    # NOTHING.** Corrected 2026-12-08. It was written as a control and was
    # unfalsifiable — the exact shape §11 calls documentation rather than
    # coverage, committed inside the file that quotes that rule. `payroll.view`
    # really is on four roles, so the real assertion passes.
    assert "payroll.view" in PAYROLL_DEFAULT_PERMISSIONS
    holders = sorted(s for s, p in ROLE_DEFAULTS.items() if "payroll.view" in p)
    assert holders, "no ROLE_DEFAULTS entry grants payroll.view — control dead"
    assert "payroll.view" in ACCOUNTANT_PAYROLL_PERMISSIONS


def test_the_permission_is_grantable_to_a_user_on_an_ordinary_role(seeded):
    """The grant path is `UserPermissionOverride`, not a role change.

    `_validate_permission_slug` refuses a slug that is not in the registry, so
    this also proves the registry entry is reachable from the grant endpoint —
    which a check on `get_all_permission_keys()` alone does not.
    """
    from app.database import SessionLocal
    from app.services.permission_service import (
        grant_permission, user_has_permission,
    )
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == PLAIN).first()
        assert not user_has_permission(user, db, hours_answer.HOURS_ANSWER), \
            "the control user already holds it — the test proves nothing"
        try:
            grant_permission(db, PLAIN, hours_answer.HOURS_ANSWER, TESTCO_ID)
            db.expire_all()
            user = db.query(User).filter(User.id == PLAIN).first()
            assert user_has_permission(user, db, hours_answer.HOURS_ANSWER)
        finally:
            db.execute(text(
                "DELETE FROM user_permission_overrides WHERE user_id=:u "
                "AND permission_key=:k"),
                {"u": PLAIN, "k": hours_answer.HOURS_ANSWER})
            db.commit()
    finally:
        db.close()


# ────────────────────────── (b) every pay-bearing endpoint is refused


#: Every payroll endpoint gated on `payroll.view` / `.approve` / `.upload`.
#: ⚠️ READS ONLY — a holder with no write permission would be refused the writes
#: by the same gate, and a POST that got through to a handler could change state
#: in a shared database. The reads are where a leak would actually be served.
PAY_BEARING_READS = (
    "focus",
    "union_dues",
    "member",
    "timecard_view_route",
    "weeks",
    "current_week",
    "formats",
    "report",
    "monthly_remittance",
    "rules",
    "register_imports",
    "register_people_status",
    "r115",
)


def _pay_bearing_url(seeded, name):
    w = seeded["weeks"][48]
    emp_uuid = seeded["emp_ids"]["7001"]
    return {
        "focus": f"{BASE}/weeks/{w}/focus",
        "union_dues": f"{BASE}/weeks/{w}/panes/union-dues",
        "member": f"{BASE}/weeks/{w}/panes/member/{emp_uuid}",
        "timecard_view_route": f"{BASE}/weeks/{w}/panes/timecard/7001",
        "weeks": f"{BASE}/weeks",
        "current_week": f"{BASE}/weeks/current",
        "formats": f"{BASE}/formats",
        "report": f"{BASE}/weeks/{w}/reports/weekly_dues_detail",
        "monthly_remittance": f"{BASE}/reports/monthly-dues-remittance"
                              "?year=2026&month=11",
        "rules": f"{BASE}/rules",
        "register_imports": f"{BASE}/register/imports",
        "register_people_status": f"{BASE}/register/people/status",
        "r115": f"{BASE}/r115?year=2026&month=11",
    }[name]


@pytest.mark.parametrize("name", PAY_BEARING_READS)
def test_the_answerer_is_refused_every_endpoint_that_carries_pay(
    client, seeded, switch_on, name
):
    """403 on the server, not hidden in the UI — James, 2026-12-08."""
    r = client.get(_pay_bearing_url(seeded, name), headers=_auth(seeded, "answerer"))
    assert r.status_code == 403, f"{name}: {r.status_code} {r.text[:200]}"


@pytest.mark.parametrize("name", PAY_BEARING_READS)
def test_a_payroll_reviewer_reaches_every_one_of_those_same_endpoints(
    client, seeded, switch_on, name
):
    """The positive control for the refusals above.

    ⚠️ **WITHOUT THIS, THE REFUSAL SUITE PASSES AGAINST A BUILD WHERE PAYROLL IS
    BROKEN FOR EVERYONE.** 403 for the answerer is only evidence that the
    permission is the thing refusing if somebody who holds the permission gets
    through. 404 and 409 are accepted here — an empty remittance month is a real
    answer; 403 is not.

    ⚠️ Run as the REVIEWER, not the admin: an admin resolves through the
    wildcard branch and would prove the wildcard works rather than that
    `payroll.view` is what opens these.
    """
    r = client.get(_pay_bearing_url(seeded, name), headers=_auth(seeded, "reviewer"))
    assert r.status_code != 403, f"{name}: reviewer refused — {r.text[:200]}"
    assert r.status_code < 500, f"{name}: {r.status_code} {r.text[:200]}"


def test_susans_panes_still_carry_the_dues_she_reviews(client, seeded, switch_on):
    """The redaction is scoped to the answerer's surface, not applied globally.

    ⚠️ **THIS IS THE TEST THAT FAILS IF SOMEBODY "FIXES" THE LEAK BY STRIPPING
    PAY EVERYWHERE.** Every other test in this file would still pass.
    """
    w = seeded["weeks"][48]
    emp_uuid = seeded["emp_ids"]["7001"]
    r = client.get(f"{BASE}/weeks/{w}/panes/member/{emp_uuid}",
                   headers=_auth(seeded, "reviewer"))
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body.get("dues") is not None, "the member pane lost its dues figure"
    assert body.get("dues_wage") is not None
    assert hours_answer.pay_bearing_keys(body), \
        "the member pane carries no pay-bearing key — the scan is not working"


def test_an_area_limited_role_HOLDING_the_permission_now_passes_the_guard(
    client, seeded, switch_on
):
    """⚠️ **[REVERSED 2026-12-09 BY JAMES'S RULING 3 — THIS TEST USED TO ASSERT
    THE OPPOSITE AND WAS RIGHT TO.]**

    It read `test_an_area_limited_role_is_refused_even_holding_the_permission`
    and asserted 403, with a note that the permission "reads as access and
    produces none". That was the behaviour, PR A reported it, and James ruled:
    *"Tom's role isn't limited, so it doesn't matter today, but a future yard
    lead's might be. Answering is already narrower than any area, since it's
    one person's one week, so let the question routes through for anyone who
    holds an open question about them."*

    ⚠️ **PASSING THE GUARD IS NOT SEEING ANYTHING.** The hatch opens the ROUTE;
    the route still refuses without an open grant. That is what the empty scope
    below asserts, and what
    `test_an_area_limited_holder_with_a_grant_sees_exactly_that_person_week`
    asserts from the other side. A test that only checked the 200 would be
    celebrating the hatch without checking the thing behind it.
    """
    r = client.get(f"{BASE}/hours-answer/scope", headers=_auth(seeded, "limited"))
    assert r.status_code == 200, f"{r.status_code} {r.text[:200]}"
    assert r.json()["people"] == [], "the guard opened AND the route let them in"


def test_the_hatch_does_not_open_the_rest_of_payroll_for_a_limited_holder(
    client, seeded, switch_on
):
    """The fifth escape hatch is five exact routes, not a prefix.

    ⚠️ **THE FAILURE A PREFIX WOULD HAVE CAUSED, PINNED.** The guard's own
    history records it: the common set was a prefix until 2026-11-06, admitted
    17 unreviewed writes, and that is how `GET /locations/users` disclosed
    another user's access level. A limited holder must still be refused every
    payroll route that is not on the list.
    """
    for name in ("focus", "union_dues", "weeks", "rules", "report"):
        r = client.get(_pay_bearing_url(seeded, name),
                       headers=_auth(seeded, "limited"))
        assert r.status_code == 403, f"{name}: {r.status_code} {r.text[:160]}"


def test_an_unlimited_holder_without_the_permission_gets_nothing_either(
    client, seeded, switch_on
):
    """The hatch is keyed on the PERMISSION, not on the path.

    ⚠️ Without this, a route list that opened for everybody would pass every
    other test in this file — the limited user holds the permission, and the
    reviewer is refused by `require_permission` one layer down rather than by
    the guard. This checks the guard's own condition.
    """
    from app.core.areas import GRANT_SCOPED_PERMISSION, is_grant_scoped

    assert GRANT_SCOPED_PERMISSION == "payroll.hours_answer"
    # Positive control: the matcher really recognises one of the five.
    assert is_grant_scoped("GET", "/payroll-reports/hours-answer/scope")
    # And really refuses a sibling nobody listed.
    assert not is_grant_scoped("GET", "/payroll-reports/weeks")
    assert not is_grant_scoped("POST", "/payroll-reports/hours-answer/scope")

    r = client.get(f"{BASE}/hours-answer/scope", headers=_auth(seeded, "reviewer"))
    assert r.status_code == 403, f"{r.status_code} {r.text[:200]}"


# ──────────────── (b) and what the one reachable endpoint actually sends


def test_the_scope_is_empty_and_says_so_before_anybody_asks(
    client, seeded, switch_on
):
    r = client.get(f"{BASE}/hours-answer/scope", headers=_auth(seeded, "answerer"))
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["people"] == []
    # ⚠️ An empty list and a broken endpoint render identically; the sentence is
    # the difference, so it is asserted rather than assumed.
    assert "Nobody has asked you" in body["sentence"]


def test_the_timecard_carries_no_rate_amount_or_dues_key_anywhere(
    client, seeded, switch_on, granted
):
    """James's check, asserted on the response content.

    The scan walks the whole payload — every nested day row too — and the
    assertion names what it found so a failure says which field leaked.
    """
    w = seeded["weeks"][48]
    r = client.get(f"{BASE}/hours-answer/weeks/{w}/timecard/7001",
                   headers=_auth(seeded, "answerer"))
    assert r.status_code == 200, r.text[:300]
    body = r.json()

    leaks = hours_answer.pay_bearing_keys(body)
    assert leaks == [], f"pay reached the answerer: {leaks}"

    # And it is not empty-by-accident: the hours Tom was asked about are there.
    assert body["days"], "the timecard carried no days — nothing was shown"
    # ⚠️ COMPARED AS A NUMBER. `payroll_hours_lines.hours` is NUMERIC(…,4) and
    # the pane serves `str(Decimal)`, so the literal is "8.0000". Pinning the
    # string would make this test about the column's scale rather than about
    # whether Tom was shown the hours.
    assert D(body["days"][0]["total_hours"]) == D("8")
    assert "punch_data_present" in body


def test_the_timecard_shows_hours_and_punches_and_no_coordinates(
    client, seeded, switch_on, granted
):
    """Hours and punches, per the permission's own wording — and never where."""
    w = seeded["weeks"][48]
    body = client.get(f"{BASE}/hours-answer/weeks/{w}/timecard/7001",
                      headers=_auth(seeded, "answerer")).json()
    day = body["days"][0]
    assert {"work_date", "pay_type", "total_hours", "punch_count",
            "any_punch_has_location"} <= set(day)
    raw = str(body).lower()
    for banned in ("latitude", "longitude", "lat", "lon", "coordinate"):
        assert banned not in raw, f"{banned} reached the answerer"


def test_the_scan_can_fail(seeded):
    """The break test for `assert_pay_free`, as a unit.

    ⚠️ **A CHECK THAT CANNOT GO RED IS DOCUMENTATION.** The two tests above
    assert an absence; this one proves the instrument that reads that absence
    can see. Three shapes, because the scan walks three: a top-level key, a key
    nested in a dict, and a key inside a list of rows.
    """
    for payload, expect in (
        ({"dues": "1.00"}, "dues"),
        ({"working": {"ot_rate_used": "45.00"}}, "working.ot_rate_used"),
        ({"days": [{"hours": "8"}, {"amount": "360.00"}]}, "days[].amount"),
    ):
        assert hours_answer.pay_bearing_keys(payload) == [expect], payload
        with pytest.raises(hours_answer.PayLeak) as exc:
            hours_answer.assert_pay_free(payload, where="unit")
        assert expect in str(exc.value)

    # And it does NOT fire on the hours vocabulary it must let through.
    clean = {"days": [{"pay_type": "REG", "total_hours": "8.00",
                       "parsed_hours": "8.00", "punch_count": 2}],
             "total_parsed": "40.00", "total_corrected": "0.00"}
    assert hours_answer.pay_bearing_keys(clean) == []
    assert hours_answer.assert_pay_free(clean, where="unit") is clean


# ──────────────────────────── (c) the scope is the question, not the role


def test_no_grant_means_no_timecard(client, seeded, switch_on):
    w = seeded["weeks"][48]
    r = client.get(f"{BASE}/hours-answer/weeks/{w}/timecard/7001",
                   headers=_auth(seeded, "answerer"))
    assert r.status_code == 403, f"{r.status_code} {r.text[:200]}"
    assert "not been asked" in r.json()["detail"]


def test_a_grant_admits_exactly_its_person(client, seeded, switch_on, granted):
    """Asked about 7001 is not asked about 7002."""
    w = seeded["weeks"][48]
    ok = client.get(f"{BASE}/hours-answer/weeks/{w}/timecard/7001",
                    headers=_auth(seeded, "answerer"))
    assert ok.status_code == 200, ok.text[:200]
    no = client.get(f"{BASE}/hours-answer/weeks/{w}/timecard/7002",
                    headers=_auth(seeded, "answerer"))
    assert no.status_code == 403, f"{no.status_code} {no.text[:200]}"


def test_a_grant_admits_exactly_its_week(client, seeded, switch_on, granted):
    """Asked about week 48 is not asked about week 47.

    ⚠️ The bound a four-part check loses first, and the reason the fixture
    carries two weeks: the same man's previous week is a separate fact Susan did
    not ask about.
    """
    other = seeded["weeks"][47]
    r = client.get(f"{BASE}/hours-answer/weeks/{other}/timecard/7001",
                   headers=_auth(seeded, "answerer"))
    assert r.status_code == 403, f"{r.status_code} {r.text[:200]}"


def test_a_revoked_grant_refuses_and_the_row_survives(
    client, seeded, switch_on, granted
):
    """Closing the question closes the access, and the record of it stays.

    "Tom could see Staring's week on the 3rd" must still be answerable after the
    question is closed, so the revoke is a timestamp rather than a DELETE.
    """
    from app.database import SessionLocal
    w = seeded["weeks"][48]
    db = SessionLocal()
    try:
        closed = hours_answer.revoke(db, tenant_id=TESTCO_ID,
                                     question_id="hq-fake-question-1")
        db.commit()
        # ⚠️ A NUMBER, read before the result it vouches for. `revoke` returning
        # 0 would leave the 403 below passing for the wrong reason.
        assert closed == 1, f"revoke closed {closed} grants, not 1"
    finally:
        db.close()

    r = client.get(f"{BASE}/hours-answer/weeks/{w}/timecard/7001",
                   headers=_auth(seeded, "answerer"))
    assert r.status_code == 403, f"{r.status_code} {r.text[:200]}"

    db = SessionLocal()
    try:
        assert db.execute(text(
            "SELECT count(*) FROM payroll_question_grants WHERE id=:g"),
            {"g": granted}).scalar() == 1, "the grant row was deleted"
        assert db.execute(text(
            "SELECT revoked_at IS NOT NULL FROM payroll_question_grants "
            "WHERE id=:g"), {"g": granted}).scalar() is True
    finally:
        db.close()


def test_asking_the_same_question_twice_does_not_stack_two_grants(seeded):
    """One open row per (person, week), so one revoke really closes it.

    ⚠️ Two open rows and one revocation would leave access open with the
    question closed — the failure this idempotency exists to prevent.
    """
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.commit()
        a = hours_answer.grant(db, tenant_id=TESTCO_ID, user_id=ANSWERER,
                               emp_id="7001", week_end_date=WEEK_END,
                               question_id="q-1")
        db.commit()
        b = hours_answer.grant(db, tenant_id=TESTCO_ID, user_id=ANSWERER,
                               emp_id="7001", week_end_date=WEEK_END,
                               question_id="q-1")
        db.commit()
        assert a.id == b.id
        assert db.execute(text(
            "SELECT count(*) FROM payroll_question_grants "
            "WHERE tenant_id=:t AND revoked_at IS NULL"),
            {"t": TESTCO_ID}).scalar() == 1

        assert hours_answer.revoke(db, tenant_id=TESTCO_ID,
                                   question_id="q-1") == 1
        db.commit()
        assert hours_answer.may_see(
            db, tenant_id=TESTCO_ID, user_id=ANSWERER, emp_id="7001",
            week_end_date=WEEK_END) is False
    finally:
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.commit()
        db.close()


def test_a_grant_does_not_cross_tenants(seeded):
    """`may_see` is tenant-scoped in the query, not checked afterwards."""
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        hours_answer.grant(db, tenant_id=TESTCO_ID, user_id=ANSWERER,
                           emp_id="7001", week_end_date=WEEK_END)
        db.commit()
        assert hours_answer.may_see(db, tenant_id=TESTCO_ID, user_id=ANSWERER,
                                    emp_id="7001", week_end_date=WEEK_END)
        assert not hours_answer.may_see(
            db, tenant_id="some-other-company", user_id=ANSWERER,
            emp_id="7001", week_end_date=WEEK_END)
    finally:
        db.execute(text("DELETE FROM payroll_question_grants WHERE tenant_id=:t"),
                   {"t": TESTCO_ID})
        db.commit()
        db.close()


def test_the_scope_lists_the_person_asked_about(
    client, seeded, switch_on, granted
):
    r = client.get(f"{BASE}/hours-answer/scope", headers=_auth(seeded, "answerer"))
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert len(body["people"]) == 1
    person = body["people"][0]
    assert person["emp_id"] == "7001"
    assert person["display_name"] == "Member 7001"
    assert person["week_end_date"] == WEEK_END.isoformat()
    assert person["week_number"] == 48
    assert hours_answer.pay_bearing_keys(body) == []


# ⚠️ **`test_NOTHING_IN_PRODUCTION_GRANTS_A_QUESTION_YET` LIVED HERE AND PR B
# DELETED IT, DELIBERATELY.** It asserted that nothing in `app/` called
# `hours_answer.grant`, and its own docstring named the commit that would
# remove it: *"PR B DELETES THIS TEST AS IT ADDS THE CALLER."*
#
# The caller is `hours_questions.ask`, which writes the question and the grant
# in one transaction. It went red on its own the moment that landed — the
# marker discharged itself rather than being quietly outlived, which is the
# point of writing the discharge condition INTO a test rather than into a
# comment. `tests/test_payroll_hours_questions.py` is what replaced it: the
# grant is now asserted against the question that opened it, and against its
# revocation when that question closes.


# ───────────────────────────────── where hours questions go (the setting)


def test_nobody_is_set_by_default_and_the_card_can_say_so(client, seeded):
    r = client.get(f"{BASE}/settings/hours-questions",
                   headers=_auth(seeded, "admin"))
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["default_user_id"] in (None, "")
    assert body["permission_key"] == "payroll.hours_answer"
    # Any active user may be picked — James, 2026-12-08.
    ids = {u["user_id"] for u in body["users"]}
    assert ANSWERER in ids
    assert any(u["user_id"] == ANSWERER and u["can_answer"] for u in body["users"])


def test_setting_the_default_person_round_trips_and_clears(client, seeded):
    url = f"{BASE}/settings/hours-questions"
    try:
        r = client.put(url, data={"user_id": ANSWERER},
                       headers=_auth(seeded, "admin"))
        assert r.status_code == 200, r.text[:300]
        assert r.json()["default_user_id"] == ANSWERER
        assert r.json()["default_user_name"] == "Tom Answerer"
        assert r.json()["default_user_can_answer"] is True

        got = client.get(url, headers=_auth(seeded, "admin")).json()
        assert got["default_user_id"] == ANSWERER

        cleared = client.put(url, data={"user_id": ""},
                             headers=_auth(seeded, "admin"))
        assert cleared.status_code == 200
        assert cleared.json()["default_user_id"] is None
    finally:
        client.put(url, data={"user_id": ""}, headers=_auth(seeded, "admin"))


def test_a_default_person_who_cannot_answer_is_stored_and_flagged(
    client, seeded
):
    """Accepted, with the gap reported — the grant lives on another screen."""
    url = f"{BASE}/settings/hours-questions"
    try:
        r = client.put(url, data={"user_id": PLAIN}, headers=_auth(seeded, "admin"))
        assert r.status_code == 200, r.text[:300]
        body = r.json()
        assert body["default_user_id"] == PLAIN
        assert body["default_user_active"] is True
        # ⚠️ THE WHOLE POINT: stored, and the gap reported rather than refused.
        assert body["default_user_can_answer"] is False
    finally:
        client.put(url, data={"user_id": ""}, headers=_auth(seeded, "admin"))


def test_a_user_from_another_company_cannot_be_set(client, seeded):
    r = client.put(f"{BASE}/settings/hours-questions",
                   data={"user_id": "definitely-not-a-testco-user"},
                   headers=_auth(seeded, "admin"))
    assert r.status_code == 422, f"{r.status_code} {r.text[:200]}"


def test_the_setting_is_admin_only(client, seeded):
    """The answerer may be the subject of this setting and must not edit it."""
    for method in ("get", "put"):
        call = getattr(client, method)
        kwargs = {"data": {"user_id": ANSWERER}} if method == "put" else {}
        r = call(f"{BASE}/settings/hours-questions",
                 headers=_auth(seeded, "answerer"), **kwargs)
        assert r.status_code == 403, f"{method}: {r.status_code} {r.text[:200]}"
