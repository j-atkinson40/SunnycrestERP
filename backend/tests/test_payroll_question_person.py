"""Every question names the person it is about.

⚠️ **MEASURED ON THE LIVE SCREEN, 2026-12-22.** James, signed in as the
payroll user and reading week 44: *"'Open 25's timecard' / 'He didn't work'
shows an id and assumes a 'he'. #25 is Stevenson, the one person whose
question really matters here."*

Two faults. An id is not a person — nobody holds thirty Payentry file numbers
in their head, and the question that mattered most was wearing the least
identity. And "he" is a guess: the roster carries no gender and never will.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest

from app.database import SessionLocal
from app.models.payroll_report import (
    PayrollCheck, PayrollCheckLine, PayrollReportEmployee,
)
from app.services.payroll import question_person
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants


@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        purge_payroll_tenants(s)
        s.close()


def _paid(db, tenant_id, fn, *, on, hours, gross="1200.00"):
    c = PayrollCheck(id=str(uuid.uuid4()), tenant_id=tenant_id, emp_id=fn,
                     person=f"Person {fn}", check_date=on,
                     check_number=uuid.uuid4().hex[:8])
    db.add(c)
    db.flush()
    db.add(PayrollCheckLine(id=str(uuid.uuid4()), tenant_id=tenant_id,
                            check_id=c.id, kind="earning", code="REG",
                            hours=D(hours), amount=D(gross)))
    db.flush()
    return c


def test_the_label_leads_with_the_name_and_keeps_the_number():
    assert question_person.label("Stevenson, Harlan", "25") == \
        "Stevenson, Harlan · #25"


def test_a_person_with_no_name_is_still_not_a_bare_number():
    """⚠️ "Employee #25" at least says what 25 IS."""
    assert question_person.label(None, "25") == "Employee #25"
    assert question_person.label("", "25") == "Employee #25"


def test_the_label_never_invents_a_pronoun():
    for name, fn in (("Stevenson, Harlan", "25"), (None, "25"), (None, None)):
        got = question_person.label(name, fn).lower()
        for word in (" he ", " she ", " his ", " her ", "he's"):
            assert word not in f" {got} ", f"{got!r} contains {word!r}"


def test_context_carries_what_a_decision_needs(db):
    t = create_payroll_tenant(db, members={"25": "Stevenson, Harlan"})
    _paid(db, t.company_id, "25", on=date(2026, 10, 29), hours="40.00")
    _paid(db, t.company_id, "25", on=date(2026, 10, 22), hours="42.00")
    db.commit()

    got = question_person.context(db, tenant_id=t.company_id, file_number="25")
    assert got is not None
    assert got["label"] == "Stevenson, Harlan · #25"
    assert got["last_paid"] == "2026-10-29", got["last_paid"]
    assert got["last_paid_phrase"] == "2026-10-29"
    assert len(got["recent_weeks"]) == 2
    assert got["is_union_member"] is True
    assert got["reg_rate"] is not None, "a rate is part of answering"


def test_somebody_never_paid_says_so_rather_than_leaving_a_gap(db):
    """⚠️ The ABSENCE is the point: a person with no check on the register is
    the shape of somebody who should not be producing a missing-from-export
    question at all."""
    t = create_payroll_tenant(db, members={"77": "Newhire, Dana"})
    db.commit()
    got = question_person.context(db, tenant_id=t.company_id, file_number="77")
    assert got["last_paid"] is None
    assert got["last_paid_phrase"] == question_person.NEVER_PAID
    assert got["last_paid_phrase"] == "never paid on the register"


def test_a_null_payroll_status_stays_null_and_is_not_read_as_active(db):
    """⚠️ All 30 production roster rows carry NULL. Conflating that with
    "active" is what produced six unanswerable questions."""
    t = create_payroll_tenant(db, members={"88": "Nostatus, Sam"})
    db.commit()
    got = question_person.context(db, tenant_id=t.company_id, file_number="88")
    assert got["payroll_status"] is None, (
        f"got {got['payroll_status']!r}; the column is null and the screen "
        f"has to say so rather than fill it in")


def test_a_file_number_on_nobody_is_None_not_a_stub(db):
    """⚠️ That is the unknown-employee finding. A stub person hides it."""
    t = create_payroll_tenant(db)
    db.commit()
    assert question_person.context(
        db, tenant_id=t.company_id, file_number="999999") is None


def test_attach_names_every_finding_that_has_a_person(db):
    t = create_payroll_tenant(db, members={"25": "Stevenson, Harlan"})
    db.commit()
    findings = [
        {"code": "configured_member_missing_from_export", "file_number": "25"},
        # ⚠️ A clock-time finding is about a DAY and names several people in
        # its detail. Forcing one subject on it would pick arbitrarily.
        {"code": "unpaired_punch", "file_number": None},
    ]
    question_person.attach(db, tenant_id=t.company_id, findings=findings)
    assert findings[0]["person"]["label"] == "Stevenson, Harlan · #25"
    assert "person" not in findings[1], (
        "a finding about a day was given a person; it names several and "
        "picking one of them would be arbitrary")


def test_attach_describes_each_person_ONCE_however_many_questions(db):
    """⚠️ `describe` is several queries. Three questions about one person must
    not be three descriptions."""
    t = create_payroll_tenant(db, members={"25": "Stevenson, Harlan"})
    db.commit()
    calls = {"n": 0}
    real = question_person.context

    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)

    question_person.context = counting            # noqa: B010
    try:
        findings = [{"code": f"c{i}", "file_number": "25"} for i in range(3)]
        question_person.attach(db, tenant_id=t.company_id, findings=findings)
    finally:
        question_person.context = real            # noqa: B010
    assert calls["n"] == 1, (
        f"described the same person {calls['n']} times for 3 questions")
    assert all(f["person"]["file_number"] == "25" for f in findings)


def test_the_recent_window_is_peoples_own_and_not_a_second_four(db):
    """⚠️ A second literal 4 here would drift from `people.RECENT_WEEKS`."""
    from app.services.payroll import people
    assert question_person.RECENT_WEEKS is people.RECENT_WEEKS
