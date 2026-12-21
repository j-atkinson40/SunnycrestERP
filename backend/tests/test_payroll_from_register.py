"""Adding one person to the roster from the register.

⚠️ **THE CASE THIS WAS BUILT FOR IS A REAL ONE AND IT IS PINNED HERE.** `#38
Leopardi` had six checks and no roster row on production for six days: in no
people list, resolving to nothing in Opas, no pane to open. Two mechanisms
could have created her and neither could be reached — one behind a 125-second
full reconcile that had last run four weeks before her first check, the other
with no frontend caller at all.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest

from app.database import SessionLocal
from app.models.payroll_report import (
    PayrollCheck,
    PayrollCheckLine,
    PayrollReportEmployee,
)
from app.services.payroll import from_register
from app.services.payroll import service as payroll_service
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants


@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        purge_payroll_tenants(s)
        s.close()


def _check(db, *, tenant_id, emp_id, when, number, person, lines):
    c = PayrollCheck(id=str(uuid.uuid4()), tenant_id=tenant_id, emp_id=emp_id,
                     person=person, check_number=number, check_date=when,
                     source_page=1)
    db.add(c)
    db.flush()
    for kind, code, hours, amount in lines:
        db.add(PayrollCheckLine(id=str(uuid.uuid4()), tenant_id=tenant_id,
                                check_id=c.id, kind=kind, code=code,
                                hours=hours, amount=amount))
    db.flush()
    return c


EARN = ("earning", "Reg", D("40.00"), D("1200.00"))
DUES = ("deduction", "Union", None, D("17.40"))


@pytest.fixture(scope="module")
def tenant(db):
    """A roster of two, and a register that has paid four people."""
    t = create_payroll_tenant(db, members={"7001": "Onroster, A",
                                           "7002": "Onroster, B"})
    # On the roster AND in the register — must not be offered.
    _check(db, tenant_id=t.company_id, emp_id="7001", when=date(2026, 12, 10),
           number="a1", person="Onroster, A", lines=[EARN, DUES])
    # In the register, NOT on the roster. The Leopardi shape: several checks,
    # a Union deduction on only the last one.
    for i, day in enumerate([12, 19, 26]):
        _check(db, tenant_id=t.company_id, emp_id="38", when=date(2026, 11, day),
               number=f"L{i}", person="Leopardi,, Mariesa E", lines=[EARN])
    _check(db, tenant_id=t.company_id, emp_id="38", when=date(2026, 12, 10),
           number="L9", person="Leopardi,, Mariesa E", lines=[EARN, DUES])
    # In the register, not on the roster, and NO union dues ever.
    _check(db, tenant_id=t.company_id, emp_id="9", when=date(2026, 12, 10),
           number="n1", person="Ninth, Person", lines=[EARN])
    db.commit()
    return t


def _rules(db, tenant_id):
    def rules_for_date(when: date):
        return payroll_service.rules_from_row(
            payroll_service.resolve_rule_set(db, tenant_id, when))
    return rules_for_date


# ── who is offered ───────────────────────────────────────────────────────────

def test_only_people_with_no_roster_row_are_offered(db, tenant):
    found = from_register.missing_from_roster(db, tenant_id=tenant.company_id)
    assert [c.emp_id for c in found] == ["9", "38"]      # numeric sort, 9 then 38
    # ⚠️ The control: somebody who IS on the roster and IS in the register must
    # not appear. Without this the list could be "everyone the register paid".
    assert "7001" not in [c.emp_id for c in found]


def test_what_the_register_says_about_each_candidate(db, tenant):
    found = {c.emp_id: c for c in
             from_register.missing_from_roster(db, tenant_id=tenant.company_id)}
    leo = found["38"]
    assert leo.display_name == "Leopardi,, Mariesa E"
    assert leo.checks == 4
    assert leo.first_paid == date(2026, 11, 12)
    assert leo.last_paid == date(2026, 12, 10)
    # ⚠️ One dues line out of four checks still PROVES membership.
    assert leo.register_shows_union_dues is True
    # And absence proves nothing, so it is named "shows dues", not "not a member".
    assert found["9"].register_shows_union_dues is False


def test_another_tenants_register_is_not_this_tenants_candidates(db, tenant):
    """⚠️ `emp_id` IS A PAYENTRY FILE NUMBER, not a key. Every tenant has a #38."""
    other = create_payroll_tenant(db, members={"7001": "Other, A"})
    _check(db, tenant_id=other.company_id, emp_id="38", when=date(2026, 12, 10),
           number="o1", person="Someone, Else", lines=[EARN])
    db.commit()
    found = from_register.missing_from_roster(db, tenant_id=tenant.company_id)
    assert [c.display_name for c in found if c.emp_id == "38"] \
        == ["Leopardi,, Mariesa E"]
    # The control: the other tenant's #38 really is there to be found.
    assert [c.emp_id for c in
            from_register.missing_from_roster(db, tenant_id=other.company_id)] == ["38"]


# ── adding one ───────────────────────────────────────────────────────────────

def test_adding_creates_the_row_with_what_the_register_proves(db, tenant):
    made = from_register.add_one(
        db, tenant_id=tenant.company_id, emp_id="38",
        rules_for_date=_rules(db, tenant.company_id))
    db.commit()
    row = db.query(PayrollReportEmployee).filter_by(
        tenant_id=tenant.company_id, payentry_file_number="38").one()
    assert row.display_name == "Leopardi,, Mariesa E"
    assert row.is_union_member is True
    assert made["employee_id"] == row.id
    # ⚠️ **WHAT THE REGISTER CANNOT SEE IS LEFT UNSET, NOT DEFAULTED.** A
    # department invented here would read on the pane exactly like one
    # somebody recorded — the `is_manufactured` shape from CLAUDE.md §5.
    assert row.dept is None
    assert row.payroll_status is None
    assert row.hire_date is None


def test_she_is_now_offered_to_nobody(db, tenant):
    """The positive control on the add: the candidate list must shrink."""
    found = from_register.missing_from_roster(db, tenant_id=tenant.company_id)
    assert [c.emp_id for c in found] == ["9"]


def test_adding_somebody_already_on_the_roster_is_refused(db, tenant):
    with pytest.raises(from_register.AlreadyOnTheRoster):
        from_register.add_one(db, tenant_id=tenant.company_id, emp_id="7001",
                              rules_for_date=_rules(db, tenant.company_id))
    db.rollback()


def test_adding_somebody_the_register_has_never_paid_is_refused(db, tenant):
    """⚠️ Refused rather than creating an empty row. A roster row for an id no
    register knows is a person with no evidence behind them."""
    with pytest.raises(from_register.NotInTheRegister):
        from_register.add_one(db, tenant_id=tenant.company_id, emp_id="99999",
                              rules_for_date=_rules(db, tenant.company_id))
    db.rollback()
    assert db.query(PayrollReportEmployee).filter_by(
        tenant_id=tenant.company_id, payentry_file_number="99999").count() == 0


def test_adding_somebody_with_no_dues_does_not_claim_membership(db, tenant):
    """⚠️ `is_union_member` must not become True by arriving through this path.
    The register proves membership with a dues line and cannot disprove it; a
    person with no dues line gets no claim either way."""
    from_register.add_one(db, tenant_id=tenant.company_id, emp_id="9",
                          rules_for_date=_rules(db, tenant.company_id))
    db.commit()
    row = db.query(PayrollReportEmployee).filter_by(
        tenant_id=tenant.company_id, payentry_file_number="9").one()
    assert row.is_union_member is not True


# ── the route, and the ordering trap ─────────────────────────────────────────

def test_the_literal_path_is_declared_before_the_parameterised_one():
    """⚠️ **`/people/missing-from-roster` MUST BE DECLARED BEFORE
    `/people/{employee_id}`.** FastAPI matches in declaration order, so the
    parameterised route would otherwise swallow it and `employee_id` would
    arrive as the literal string "missing-from-roster" — a 404 from
    `_employee_or_404` that looks like a missing person rather than a route
    that was never reached.

    Asserted over the ROUTER's own ordering rather than by reading the file,
    because the file's order is not the thing that matters; the router's is.
    """
    from app.api.routes.payroll_reports import router

    paths = [r.path for r in router.routes]
    literal = paths.index("/people/missing-from-roster")
    param = paths.index("/people/{employee_id}")
    assert literal < param, (
        "/people/missing-from-roster is declared AFTER /people/{employee_id}, "
        "so it is unreachable — every request lands on the parameterised route."
    )


def test_the_add_route_is_gated_on_the_same_permission_as_the_panes_writes():
    """⚠️ **`payroll.approve`, NOT admin.** The full reconcile is admin-only
    because it rewrites every fact about every employee; this creates one row
    and overwrites nothing. If it drifted to admin, Susan — the person who
    knows — could not use the control that exists for her.
    """
    import inspect

    from app.api.routes.payroll_reports import (
        PAYROLL_WRITE,
        add_person_from_register,
        set_employee_status,
    )

    def gate(fn):
        dep = inspect.signature(fn).parameters["current_user"].default
        return getattr(dep.dependency, "__closure__", None), dep

    # The two must carry the SAME dependency object shape; compare the
    # permission each closes over rather than asserting a string twice.
    _, add_dep = gate(add_person_from_register)
    _, status_dep = gate(set_employee_status)
    add_perm = add_dep.dependency.__closure__[0].cell_contents
    status_perm = status_dep.dependency.__closure__[0].cell_contents
    assert add_perm == status_perm == PAYROLL_WRITE == "payroll.approve"
