"""An isolated payroll tenant: its own company, its own rows, nobody else's.

James, 2026-12-10: *"tests that assert money create their own company (or own a
dedicated tenant) with only their rows, never shared testco."* And the reason,
in his words: *"It's the same principle as the union form tests earlier: pin the
data, don't inherit it."*

⚠️ **WHAT WENT WRONG WITHOUT THIS.** `test_payroll_note_lines.py` asserts the
register line's sentence — *"every deduction matches"*, *"1 of 1 deductions
disagree"* — against `testco`. `scripts/seed_week44_walkthrough.py` runs in the
canonical seed sweep and commits register checks into that same tenant, one of
them a one-cent disagreement on `#9003`. So the line truthfully reported *"2 of
4 deductions disagree"* and three tests failed, on any correctly-seeded
database. They were green in CI only because **CI runs no seeds** — the
environment could not host the precondition.

⚠️ **AND A ROLLED-BACK SESSION IS NOT ISOLATION.** Those tests already created
their rows inside a transaction and rolled back, which is why they looked
careful. Rollback protects the DATABASE from the test; it does nothing to
protect the TEST from committed rows that were there first. A money assertion
over a shared tenant reads whatever else lives there.

⚠️ **TEARDOWN GOES THROUGH `purge_companies_by_slug`, NEVER A LOCAL DELETE
LIST.** CLAUDE.md §11: cascade behaviour in this schema is uneven, the order
lives in one place, and the helper is extended rather than copied. Measured
2026-12-10: 24 of 26 `payroll_*` tables cascade from `companies`, so the purge
is mostly the company row — the two that do not are now in the helper.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal as D

from sqlalchemy.orm import Session

#: ⚠️ One prefix, so `purge_companies_by_slug` can find every tenant this
#: module ever made — including one left by a run that died before teardown.
#: A per-test random slug with no shared prefix is unfindable afterwards, which
#: is how litter becomes permanent.
SLUG_PREFIX = "ptest-"


@dataclass(frozen=True)
class PayrollTenant:
    """Ids a test needs. Flat on purpose — a test should not navigate a graph."""

    company_id: str
    slug: str
    payroll_user_id: str
    answerer_user_id: str
    #: Payentry file number -> `payroll_report_employees.id`
    employee_ids: dict[str, str]
    rule_set_id: str


def create_payroll_tenant(
    db: Session,
    *,
    members: dict[str, str] | None = None,
    reg_rate: D = D("30.00"),
    ot_rate: D = D("45.00"),
) -> PayrollTenant:
    """A company with a payroll rule set, union members and rates. Commits.

    ⚠️ **THE RULE SET IS CREATED HERE AND IS THE TENANT'S OWN.** The canonical
    seeds give `testco` one, and a test that reused it inherited whatever rates
    the accountant's workbook currently carries — so the arithmetic a money
    test hand-proves would change underneath it. `payroll_rule_sets` is unique
    on `(tenant_id, effective_date)`; a fresh tenant cannot collide.

    Defaults are the canonical ones, stated so the hand-proof in a test can
    cite them: `dues_pct` 0.0145, `dues_per_hour` 0.02 — see
    `PayrollRuleSet`'s own column defaults.
    """
    from app.models.company import Company
    from app.models.payroll_report import (
        PayrollRate, PayrollReportEmployee, PayrollRuleSet,
    )
    from app.models.role import Role
    from app.models.user import User

    members = members or {"7001": "Staring", "7002": "Leopardi"}
    tag = uuid.uuid4().hex[:8]
    slug = f"{SLUG_PREFIX}{tag}"

    # ⚠️ **`vertical` SET, AND DEFENSIVE RATHER THAN LOAD-BEARING HERE.**
    # Break-tested 2026-12-10: removed it and all 53 tests still passed, so
    # nothing in this file depends on it. It is set because a payroll tenant
    # stands in for `testco`, which is `manufacturing`, and because a null
    # vertical is measurably not harmless elsewhere — `edge_panel_templates`
    # are keyed per vertical, and a walk against a null-vertical tenant failed
    # on a 404 from `GET /edge-panel/resolve` five steps from anything to do
    # with verticals. A fixture that resembles a real tenant costs one
    # argument; a fixture that differs from one in a way nobody wrote down
    # costs an afternoon.
    co = Company(name=f"Payroll Test {tag}", slug=slug,
                 vertical="manufacturing")
    db.add(co)
    db.flush()

    rules = PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=co.id,
                           effective_date=date(2026, 1, 1))
    db.add(rules)
    db.flush()

    employee_ids: dict[str, str] = {}
    for fn, name in members.items():
        e = PayrollReportEmployee(
            id=str(uuid.uuid4()), tenant_id=co.id,
            payentry_file_number=fn, display_name=name, dept="PRECAST",
            is_union_member=True, active=True, initiation_fee_due=False)
        db.add(e)
        db.flush()
        employee_ids[fn] = e.id
        db.add(PayrollRate(id=str(uuid.uuid4()), employee_id=e.id,
                           reg_rate=reg_rate, ot_rate=ot_rate,
                           effective_date=date(2026, 1, 1)))

    #: ⚠️ Two roles, both UNLIMITED. An area-limited role here would drop
    #: payroll fragments at the AREA gate before their conditions ran, and a
    #: test asserting a line is absent would pass for the wrong reason.
    users: dict[str, str] = {}
    for key, perms in (
        ("payroll", ("payroll.view", "payroll.approve", "payroll.upload")),
        ("answerer", ("payroll.hours_answer",)),
    ):
        from app.models.role_permission import RolePermission

        rid = f"{slug}-{key}-role"
        uid = f"{slug}-{key}"
        db.add(Role(id=rid, company_id=co.id, name=f"{key.title()} {tag}",
                    slug=rid, is_system=False, is_active=True,
                    limited_to_areas=None))
        db.flush()
        for pk in perms:
            db.add(RolePermission(role_id=rid, permission_key=pk))
        db.add(User(id=uid, email=f"{uid}@example.com",
                    hashed_password="not-a-credential", is_active=True,
                    first_name=key.title(), last_name="Tenant",
                    role_id=rid, company_id=co.id))
        users[key] = uid
    db.commit()

    # ── Controls. Each is a precondition a money test silently assumes, and a
    # half-built tenant would make an assertion pass on an absent line.
    assert db.query(PayrollRuleSet).filter(
        PayrollRuleSet.tenant_id == co.id).count() == 1
    assert db.query(PayrollReportEmployee).filter(
        PayrollReportEmployee.tenant_id == co.id,
        PayrollReportEmployee.is_union_member.is_(True)).count() == len(members)
    assert db.query(PayrollRate).join(
        PayrollReportEmployee,
        PayrollRate.employee_id == PayrollReportEmployee.id).filter(
        PayrollReportEmployee.tenant_id == co.id).count() == len(members)

    return PayrollTenant(
        company_id=co.id, slug=slug,
        payroll_user_id=users["payroll"], answerer_user_id=users["answerer"],
        employee_ids=employee_ids, rule_set_id=rules.id,
    )


def purge_payroll_tenants(db: Session) -> None:
    """Remove every tenant this module ever created, by prefix.

    ⚠️ Unconditional, and by PREFIX rather than by the id a test is holding:
    a run that died between `create_payroll_tenant` and its teardown leaves a
    tenant no later test knows the id of. Prefix purging is what makes that
    recoverable rather than permanent.
    """
    from tests._cleanup import purge_companies_by_slug

    purge_companies_by_slug(db, f"{SLUG_PREFIX}%")
    db.commit()
