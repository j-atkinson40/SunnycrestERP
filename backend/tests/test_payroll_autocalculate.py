"""The week calculates itself.

⚠️ **THIS EXISTS BECAUSE THE CALCULATE STEP HAD NO ENTRANCE.** Production,
2026-12-19: week 44 was uploaded and sat at `status='imported'` with
`calculated_at = NULL` and zero result rows. Dues read $0.00, "The week" said
*"No people on week 44 yet"*, and approve would have refused — three faces of
one fact. `POST /weeks/{id}/calculate` worked; its only callers were two test
files POSTing it directly, so no control on any screen could calculate a week.

⚠️ **AND THAT IS WHY EVERY WALK WAS GREEN.** The walk reached the calculated
state through a door Susan does not have.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.models.payroll_report import PayrollWeek
from app.services.payroll import autocalculate
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

_canonical_tenant = make_canonical_tenant_fixture(child_tables=("payroll_weeks",))

W44 = date(2026, 10, 31)


@pytest.fixture()
def bare():
    """A tenant with weeks and NO rule set — the real missing-rules case."""
    from app.database import SessionLocal

    s = SessionLocal()
    try:
        s.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"),
                  {"t": TESTCO_ID})
        s.execute(text("DELETE FROM payroll_rule_sets WHERE tenant_id=:t"),
                  {"t": TESTCO_ID})
        s.commit()
        yield s
    finally:
        s.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"),
                  {"t": TESTCO_ID})
        s.commit()
        s.close()


@pytest.fixture()
def db(bare):
    """⚠️ **WITH A RULE SET, BECAUSE WITHOUT ONE NOTHING CALCULATES.** The
    first version of this fixture had none and every calculating test failed
    with "no payroll rule set effective on or before…" — which is the service
    reporting a real missing prerequisite, correctly. Seeded here so the tests
    that are about recalculation are about recalculation."""
    from app.models.payroll_report import PayrollRuleSet

    bare.add(PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                            effective_date=date(2026, 1, 1)))
    bare.commit()
    yield bare
    bare.execute(text("DELETE FROM payroll_rule_sets WHERE tenant_id=:t"),
                 {"t": TESTCO_ID})
    bare.commit()


def _week(db, status: str, when: date = W44) -> PayrollWeek:
    w = PayrollWeek(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                    week_number=when.isocalendar()[1], week_end_date=when,
                    check_date=when + timedelta(days=5), status=status)
    db.add(w)
    db.commit()
    return w


def test_a_week_with_no_lines_still_calculates_and_says_so(db):
    """⚠️ An empty week is not a failure. It calculates to nobody, which is a
    real answer and is what a week looks like before its hours land."""
    w = _week(db, "imported")
    out = autocalculate.recalculate(db, w)
    assert out.ran is True, out
    assert out.failed_because is None
    assert out.members == 0
    assert w.status == "calculated"
    assert w.calculated_at is not None


def test_an_APPROVED_week_is_skipped_and_the_reason_is_not_a_failure(db):
    """⚠️ **THE DISTINCTION THE SCREEN DEPENDS ON.** An approved week's figures
    are what was paid. Refusing to rewrite them is correct behaviour, and
    reporting it as a failure would make a working system look broken every
    time somebody answered a question on an old week."""
    w = _week(db, "approved")
    out = autocalculate.recalculate(db, w)
    assert out.ran is False
    assert out.skipped_because and "approved" in out.skipped_because
    assert out.failed_because is None, "skipped is not failed"
    assert w.status == "approved"
    assert w.calculated_at is None, "an approved week was not touched"


def test_there_is_no_week_yet(db):
    """The pre-upload state, which is where somebody lands on a Monday."""
    out = autocalculate.recalculate(db, None)
    assert out.ran is False and out.status == "none"
    assert out.skipped_because


def test_a_missing_rule_set_is_REPORTED_in_the_words_the_server_used(bare):
    """⚠️ **THE REAL FAILURE PATH, NOT A MONKEYPATCHED ONE.** Found by writing
    this file: the first fixture seeded no rule set, every calculating test
    failed, and the message was the service correctly naming a prerequisite
    nobody had met. That is exactly what a user should see, so it is pinned
    here rather than engineered away."""
    w = _week(bare, "imported")
    out = autocalculate.recalculate(bare, w)
    assert out.ran is False
    assert out.failed_because and "rule set" in out.failed_because
    assert out.skipped_because is None
    assert w.status == "imported", "the week was not advanced by a failure"


def test_it_never_raises_so_the_callers_write_survives(db, monkeypatch):
    """⚠️ **THE WHOLE CONTRACT.** The caller has already stored an upload or
    recorded an answer. A recompute that raised would take that with it, and
    the user would be told their answer failed when it did not."""
    from app.services.payroll import service as payroll_service

    w = _week(db, "imported")

    def boom(*a, **k):
        raise payroll_service.PayrollError("no rule set covers this week")

    monkeypatch.setattr(payroll_service, "calculate_week", boom)
    out = autocalculate.recalculate(db, w)
    assert out.ran is False
    assert out.failed_because == "no rule set covers this week"
    assert out.skipped_because is None, "a failure is not a skip"


def test_an_ENGINE_DEFECT_is_reported_too_and_does_not_lose_the_upload(
        db, monkeypatch):
    """⚠️ **THE CLAIM WAS "NEVER RAISES" AND ONLY `PayrollError` WAS CAUGHT.**
    A `TypeError` on a null rate, an `InvalidOperation` on a bad decimal —
    anything that is a defect rather than a stated condition — would have 500'd
    the upload and discarded an import that parsed perfectly. Susan would
    re-upload and reach the same failure.

    The type is in the message because "it broke" is not something she can act
    on or forward."""
    from app.services.payroll import service as payroll_service

    w = _week(db, "imported")

    def boom(*a, **k):
        raise TypeError("unsupported operand type(s) for *: 'NoneType' and 'Decimal'")

    monkeypatch.setattr(payroll_service, "calculate_week", boom)
    out = autocalculate.recalculate(db, w)
    assert out.ran is False
    assert out.failed_because.startswith("TypeError: ")
    assert "NoneType" in out.failed_because
    assert out.skipped_because is None
    assert w.status == "imported"


def test_a_DATABASE_error_is_re_raised_rather_than_promised_away(
        db, monkeypatch):
    """⚠️ **THE ONE THING THAT IS NOT REPORTED, AND THE REASON IS THE
    TRANSACTION.** A `SQLAlchemyError` aborts this session, so the caller's own
    `db.commit()` fails whatever is returned here. Returning "your upload was
    saved, the figures were not worked out" would be a sentence the transaction
    cannot honour — the upload is going with it. A 500 is the truth.

    ⚠️ This is the positive control on the broad catch above: without it,
    `except Exception` would quietly swallow every database fault and report a
    reassuring failure message over a transaction that is already lost."""
    from sqlalchemy.exc import OperationalError

    from app.services.payroll import service as payroll_service

    w = _week(db, "imported")

    def boom(*a, **k):
        raise OperationalError("SELECT 1", {}, Exception("connection closed"))

    monkeypatch.setattr(payroll_service, "calculate_week", boom)
    with pytest.raises(OperationalError):
        autocalculate.recalculate(db, w)


def test_open_weeks_recalculate_and_approved_ones_do_not(db):
    """⚠️ **A ROSTER CHANGE IS NOT A WEEK CHANGE.** Marking somebody a member
    changes what EVERY unapproved week owes — and must not touch one that has
    already gone out."""
    older = _week(db, "approved", date(2026, 10, 24))
    open_a = _week(db, "imported", W44)
    open_b = _week(db, "calculated", date(2026, 11, 7))

    outs = autocalculate.recalculate_open_weeks(db, tenant_id=TESTCO_ID)
    assert len(outs) == 2, "the approved week must not even be attempted"
    assert all(o.ran for o in outs)

    db.refresh(older); db.refresh(open_a); db.refresh(open_b)
    assert older.calculated_at is None
    assert open_a.status == "calculated" and open_b.status == "calculated"


def test_the_summary_names_problems_rather_than_counting_successes(db):
    """⚠️ A count alone reads as success when some of them did not run."""
    good = autocalculate.Recalculation(ran=True, status="calculated", members=3)
    bad = autocalculate.Recalculation(ran=False, status="imported",
                                      failed_because="no rate for #12")
    s = autocalculate.summarise([good, bad])
    assert s == {"weeks": 2, "recalculated": 1, "problems": ["no rate for #12"]}


def test_the_payload_omits_absent_reasons_rather_than_sending_null(db):
    """The render-only-what-exists contract the other payloads keep."""
    d = autocalculate.Recalculation(ran=True, status="calculated",
                                    members=2).as_dict()
    assert d == {"ran": True, "status": "calculated", "members": 2}
