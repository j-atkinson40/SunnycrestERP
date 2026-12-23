"""A week imported before automatic calculation calculates when it is opened.

⚠️ **WEEK 44 IS THE MEASURED CASE.** It was imported on 2026-11-10. Automatic
calculation shipped 2026-12-19, so nothing had ever triggered it: production on
2026-12-22 showed `status='imported'`, `calculated_at IS NULL`, zero result
rows, dues `$0.00`, and a header chip reading *"not calculated"* over hours
that were sitting in the week. James: *"A week that's imported but never
calculated should calculate when the Focus opens."*

⚠️ **THIS IS A ONE-TIME CLASS, NOT A RECOMPUTE-ON-READ.** The first run sets
`calculated_at`, so the condition can never be true again for that week. The
tests below pin that, because a catch-up that fired on every open would be a
write on every GET and nothing in the payload would look different.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

import pytest

from app.database import SessionLocal
from app.models.payroll_report import PayrollWeek
from app.services.payroll import autocalculate
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants


@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        purge_payroll_tenants(s)
        s.close()


def _week(db, tenant_id, *, status="imported", calculated=False) -> PayrollWeek:
    w = PayrollWeek(
        id=str(uuid.uuid4()), tenant_id=tenant_id, week_number=44,
        week_end_date=date(2026, 10, 31), check_date=date(2026, 11, 5),
        status=status,
        calculated_at=datetime.now(timezone.utc) if calculated else None)
    db.add(w)
    db.flush()
    return w


def test_an_imported_never_calculated_week_calculates(db):
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    out = autocalculate.catch_up(db, w, may_write=True)
    assert out.ran, (
        f"it did not run: skipped={out.skipped_because!r} "
        f"failed={out.failed_because!r}")
    assert w.calculated_at is not None, "calculated_at was not set"


def test_it_does_NOT_fire_again_once_the_week_has_been_calculated(db):
    """⚠️ Self-limiting, or it is a write on every GET of every week."""
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    assert autocalculate.catch_up(db, w, may_write=True).ran

    again = autocalculate.catch_up(db, w, may_write=True)
    assert not again.ran, (
        "the catch-up fired a SECOND time on the same week; the condition is "
        "meant to be false forever after the first run, otherwise every Focus "
        "open is a database write.")
    assert again.skipped_because


def test_a_week_already_marked_calculated_is_left_alone(db):
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id, status="calculated", calculated=True)
    out = autocalculate.catch_up(db, w, may_write=True)
    assert not out.ran and out.skipped_because


def test_an_approved_week_is_never_touched(db):
    """⚠️ Approved figures are what was paid. Nothing recalculates them."""
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id, status="approved", calculated=True)
    out = autocalculate.catch_up(db, w, may_write=True)
    assert not out.ran, "an approved week was recalculated"


def test_a_VIEW_ONLY_reader_triggers_no_write_and_is_told_why(db):
    """⚠️ A GET that writes under a reader who may not write is still a write.

    And it must not pretend the week is simply empty: the skip reason is what
    stops `$0.00` reading as an answer.
    """
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    out = autocalculate.catch_up(db, w, may_write=False)
    assert not out.ran, "a view-only reader calculated the week"
    assert w.calculated_at is None, "calculated_at was set for a view-only reader"
    assert out.skipped_because and "view" in out.skipped_because, (
        f"the reason given was {out.skipped_because!r}; it has to say why, or "
        f"the screen shows zeroes that look like an answer")


def test_no_week_at_all_is_not_an_error(db):
    out = autocalculate.catch_up(db, None, may_write=True)
    assert not out.ran and out.status == "none"


def test_the_statuses_tested_here_are_the_tables_OWN_check_constraint(db):
    """⚠️ Read from `pg_constraint`, never typed from memory.

    A status renamed in a migration would otherwise leave these tests passing
    over a vocabulary that no longer exists.
    """
    import sqlalchemy as sa
    declared = " ".join(r[0] for r in db.execute(sa.text(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'payroll_weeks'::regclass AND contype='c'"
    )).fetchall())
    for status in ("imported", "calculated", "approved"):
        assert status in declared, (
            f"{status!r} is not in payroll_weeks' CHECK constraint: {declared}")
    assert autocalculate.IMPORTED in declared
    assert autocalculate.APPROVED in declared


# ---------------------------------------------------------------------------
# Through the route, because the route is where the permission gate lives and
# where the commit happens. ⚠️ CLAUDE.md §1a: *test what the user sees.* The
# service tests above prove the condition; these prove the GET behaves.
# ---------------------------------------------------------------------------
from decimal import Decimal as D                              # noqa: E402

from fastapi.testclient import TestClient                     # noqa: E402

from app.main import app                                      # noqa: E402
from app.models.payroll_report import (                       # noqa: E402
    PayrollHoursImport, PayrollHoursLine,
)
from app.models.role import Role                              # noqa: E402
from app.models.role_permission import RolePermission         # noqa: E402
from app.models.user import User                              # noqa: E402
from tests._two_step import tenant_token                      # noqa: E402

WEEK_END = date(2026, 10, 31)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _week_with_hours(db, t):
    """An imported, never-calculated week that has real hours to work from.

    ⚠️ Turns the tenant's payroll switch ON. It defaults OFF — payroll data
    stays behind two-step sign-in — and the Focus route checks it on READS
    too, so without this every test here would 403 and prove nothing.
    """
    from app.models.company import Company
    from app.api.routes.payroll_reports import PAYROLL_DATA_ENABLED
    co = db.query(Company).filter(Company.id == t.company_id).first()
    co.set_setting(PAYROLL_DATA_ENABLED, True)
    db.commit()

    w = _week(db, t.company_id)
    imp = PayrollHoursImport(
        id=str(uuid.uuid4()), tenant_id=t.company_id,
        source_kind="employee_hours", file_sha256=uuid.uuid4().hex * 2,
        filename="hours.pdf", week_end_date=WEEK_END, rows_parsed=2,
        report={"emp_ids": list(t.employee_ids)})
    db.add(imp)
    db.flush()
    for fn in t.employee_ids:
        db.add(PayrollHoursLine(
            id=str(uuid.uuid4()), tenant_id=t.company_id, import_id=imp.id,
            week_end_date=WEEK_END, emp_id=fn, name=f"Member {fn}",
            work_date=date(2026, 10, 26), pay_type="REG", hours=D("8.00")))
    db.commit()
    return w


def _viewer(db, t):
    """A payroll user who may VIEW and nothing else."""
    rid, uid = f"{t.slug}-viewonly-role", f"{t.slug}-viewonly"
    db.add(Role(id=rid, company_id=t.company_id, name="View only", slug=rid,
                is_system=False, is_active=True, limited_to_areas=["payroll"]))
    db.flush()
    db.add(RolePermission(role_id=rid, permission_key="payroll.view"))
    db.add(User(id=uid, email=f"{uid}@example.com",
                hashed_password="not-a-credential", is_active=True,
                first_name="View", last_name="Only", role_id=rid,
                company_id=t.company_id))
    db.commit()
    # ⚠️ Control: the role must really NOT hold approve, or the test below
    # passes for the wrong reason.
    import sqlalchemy as sa
    assert db.execute(sa.text(
        "SELECT count(*) FROM role_permissions WHERE role_id=:r "
        "AND permission_key='payroll.approve'"), {"r": rid}).scalar() == 0
    return uid


def test_opening_the_focus_calculates_the_week(db, client):
    t = create_payroll_tenant(db)
    w = _week_with_hours(db, t)
    tok = tenant_token(t.payroll_user_id, t.company_id)

    r = client.get(f"/api/v1/payroll-reports/weeks/{w.id}/focus",
                   headers={"Authorization": f"Bearer {tok}", "X-Company-Slug": t.slug})
    assert r.status_code == 200, r.text
    assert r.json().get("catch_up", {}).get("ran") is True, (
        f"the Focus did not calculate the week: {r.json().get('catch_up')!r}")

    db.expire_all()
    after = db.get(PayrollWeek, w.id)
    assert after.calculated_at is not None, (
        "the GET reported it calculated but nothing was committed — "
        "`recalculate` does not commit, the route has to")
    assert after.status == "calculated", f"status is {after.status!r}"


def test_a_view_only_user_opening_it_changes_NOTHING(db, client):
    """⚠️ A GET that writes must not write for somebody who may not."""
    t = create_payroll_tenant(db)
    w = _week_with_hours(db, t)
    tok = tenant_token(_viewer(db, t), t.company_id)

    r = client.get(f"/api/v1/payroll-reports/weeks/{w.id}/focus",
                   headers={"Authorization": f"Bearer {tok}", "X-Company-Slug": t.slug})
    assert r.status_code == 200, r.text
    assert r.json().get("catch_up", {}).get("ran") is False
    assert r.json()["catch_up"].get("skipped_because"), (
        "the payload gave no reason; '$0.00' then reads as an answer rather "
        "than as a week nobody has calculated")

    db.expire_all()
    assert db.get(PayrollWeek, w.id).calculated_at is None, (
        "a payroll.view user triggered a write")


def test_a_second_open_reports_no_catch_up_at_all(db, client):
    """⚠️ Once calculated, the key is gone — not `ran: false` forever."""
    t = create_payroll_tenant(db)
    w = _week_with_hours(db, t)
    tok = tenant_token(t.payroll_user_id, t.company_id)
    url = f"/api/v1/payroll-reports/weeks/{w.id}/focus"
    h = {"Authorization": f"Bearer {tok}", "X-Company-Slug": t.slug}

    assert client.get(url, headers=h).json()["catch_up"]["ran"] is True
    assert "catch_up" not in client.get(url, headers=h).json(), (
        "a settled week still carries a catch_up block; the screen would keep "
        "reporting a one-time event on every open")
