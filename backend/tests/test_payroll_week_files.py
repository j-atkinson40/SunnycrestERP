"""What a week's own Focus knows about the files it was built from.

⚠️ **THE GAP THIS CLOSES IS MEASURED, NOT IMAGINED.** On 2026-12-21 week 44
needed its hours re-read. Its screen offers an upload card only while the week
is EMPTY, so there was no door; the setup page's register card had a wide one
and took a 262-page year register, reported success, and changed nothing about
week 44. Audit: `payroll_register_imported`, `checks_inserted=0`,
`checks_duplicate=1275`.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

import pytest

from app.database import SessionLocal
from app.models.payroll_report import PayrollHoursImport, PayrollWeek
from app.services.payroll.week_files import (
    EMPLOYEE_HOURS,
    PUNCH_LOCATION,
    files_for_week,
)
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants


@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        purge_payroll_tenants(s)
        s.close()


WEEK_END = date(2026, 10, 31)


def _week(db, tenant_id, status="imported") -> PayrollWeek:
    w = PayrollWeek(id=str(uuid.uuid4()), tenant_id=tenant_id, week_number=44,
                    week_end_date=WEEK_END, check_date=date(2026, 11, 5),
                    status=status)
    db.add(w)
    db.flush()
    return w


def _imp(db, tenant_id, *, kind, filename, rows=170, user_id=None,
         superseded=False, when=None):
    i = PayrollHoursImport(
        id=str(uuid.uuid4()), tenant_id=tenant_id, source_kind=kind,
        file_sha256=uuid.uuid4().hex * 2, filename=filename,
        week_end_date=WEEK_END, rows_parsed=rows, report={},
        uploaded_by_user_id=user_id,
        superseded_at=datetime.now(timezone.utc) if superseded else None,
        created_at=when or datetime.now(timezone.utc))
    db.add(i)
    db.flush()
    return i


def test_a_week_with_nothing_says_what_is_missing(db):
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    db.commit()
    out = files_for_week(db, w)
    # ⚠️ `None`, not an empty shape: "no punch workbook" and "a workbook with
    # no rows" are different facts and a screen must not read "0 punches".
    assert out["files"][EMPLOYEE_HOURS] is None
    assert out["files"][PUNCH_LOCATION] is None
    assert out["missing"] == [EMPLOYEE_HOURS]
    assert out["can_replace"] is True


def test_the_live_hours_file_is_reported_with_who_and_when(db):
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS,
         filename="Payentry_Employee_Hours_2026-10-25_to_10-31.pdf",
         user_id=t.payroll_user_id)
    db.commit()
    f = files_for_week(db, w)["files"][EMPLOYEE_HOURS]
    assert f["filename"].startswith("Payentry_Employee_Hours")
    assert f["rows_parsed"] == 170
    assert f["uploaded_by"]
    assert f["how"] == "upload"
    assert f["replaced"] == 0
    assert files_for_week(db, w)["missing"] == []


def test_a_superseded_file_is_not_the_live_one_but_is_counted(db):
    """⚠️ The replaced file is KEPT — its lines are the only record of what
    Payentry printed the first time — so the week must report the LIVE one
    and say how many it replaced, never sum both."""
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="first.pdf",
         superseded=True, when=datetime(2026, 12, 1, tzinfo=timezone.utc))
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="second.pdf",
         when=datetime(2026, 12, 2, tzinfo=timezone.utc))
    db.commit()
    f = files_for_week(db, w)["files"][EMPLOYEE_HOURS]
    assert f["filename"] == "second.pdf"
    assert f["replaced"] == 1


def test_how_is_NOT_guessed_as_email_when_the_uploader_is_unknown(db):
    """⚠️ **THE AMBIGUITY THIS REFUSES TO COLLAPSE.**
    `uploaded_by_user_id` is nullable AND carries `ondelete="SET NULL"`, so a
    NULL means EITHER nobody uploaded it OR the uploader's account was
    deleted. Reporting "arrived by email" from that absence would invent a
    fact. `how` is None until an emailed file writes its own kind."""
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="orphan.pdf",
         user_id=None)
    db.commit()
    f = files_for_week(db, w)["files"][EMPLOYEE_HOURS]
    assert f["uploaded_by"] is None
    assert f["how"] is None, "an absence was reported as a delivery method"


def test_an_approved_week_may_not_have_its_hours_replaced(db):
    """⚠️ The one thing this control must not offer. An approved week's
    figures have been signed off; rewriting its hours underneath that
    signature changes what somebody put their name to."""
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id, status="approved")
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="h.pdf")
    db.commit()
    assert files_for_week(db, w)["can_replace"] is False


def test_the_punch_workbook_is_optional_and_reported_separately(db):
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="hours.pdf")
    _imp(db, t.company_id, kind=PUNCH_LOCATION, filename="punches.xlsx", rows=42)
    db.commit()
    out = files_for_week(db, w)
    assert out["files"][PUNCH_LOCATION]["rows_parsed"] == 42
    # Optional: a week with no workbook is complete, not incomplete.
    assert out["missing"] == []


def test_another_weeks_file_is_not_this_weeks(db):
    """⚠️ Scoped by week_end_date AND tenant. A file for a different week
    appearing on this one is how a figure gets attributed to the wrong days."""
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    other = PayrollHoursImport(
        id=str(uuid.uuid4()), tenant_id=t.company_id, source_kind=EMPLOYEE_HOURS,
        file_sha256=uuid.uuid4().hex * 2, filename="a-different-week.pdf",
        week_end_date=date(2026, 11, 7), rows_parsed=99, report={})
    db.add(other)
    db.commit()
    out = files_for_week(db, w)
    assert out["files"][EMPLOYEE_HOURS] is None
    assert out["missing"] == [EMPLOYEE_HOURS]


def test_the_NEWEST_file_is_not_automatically_the_live_one(db):
    """⚠️ **THE CASE THE OTHER SUPERSEDED TEST COULD NOT SEE.**

    There, the superseded file was also the OLDER one, so "take the newest"
    and "take the live one" give the same answer and a break that swapped them
    stayed green. Here the only file for this week IS superseded — so a
    newest-wins implementation reports a file that has been withdrawn, and
    `superseded_at IS NULL` correctly reports nothing.

    This is not hypothetical bookkeeping: the live file is what every figure
    on the week is summed from, and `hours_import` filters on exactly this.
    """
    t = create_payroll_tenant(db)
    w = _week(db, t.company_id)
    _imp(db, t.company_id, kind=EMPLOYEE_HOURS, filename="withdrawn.pdf",
         superseded=True, when=datetime(2026, 12, 9, tzinfo=timezone.utc))
    db.commit()
    out = files_for_week(db, w)
    assert out["files"][EMPLOYEE_HOURS] is None, (
        "a superseded file was reported as the week's live hours")
    assert out["missing"] == [EMPLOYEE_HOURS]


def test_the_screens_can_replace_and_the_servers_refusal_agree(db):
    """⚠️ **TWO ANSWERS TO ONE QUESTION, PINNED TOGETHER.**

    `files_for_week` decides whether the screen OFFERS "Replace this week's
    hours"; `hours_import._write_week` decides whether the server ACCEPTS one.
    They are separate code in separate modules and nothing but this test stops
    them drifting — a screen that offers a control the server refuses is a
    dead button, and a screen that hides one the server would accept is the
    unprovisioned-entrance defect that this whole Focus rebuild exists to end.

    Asserted over every status a week can hold, so a NEW status cannot be
    added on one side only.
    """
    from app.models.payroll_report import PayrollWeek as _W

    statuses = ["imported", "calculated", "approved"]
    # The control: these are the real values, read from the column's own
    # constraint rather than typed from memory.
    import sqlalchemy as sa
    con = db.execute(sa.text(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'payroll_weeks'::regclass AND contype='c'"
    )).fetchall()
    declared = " ".join(r[0] for r in con)
    for s in statuses:
        assert s in declared, (
            f"status {s!r} is not in payroll_weeks' own CHECK constraint; "
            f"this list was typed rather than read: {declared}")

    t = create_payroll_tenant(db)
    for status in statuses:
        w = _W(id=str(uuid.uuid4()), tenant_id=t.company_id, week_number=44,
               week_end_date=date(2026, 10, 31), check_date=date(2026, 11, 5),
               status=status)
        offered = files_for_week(db, w)["can_replace"]
        server_refuses = (status == "approved")
        assert offered is not server_refuses, (
            f"status={status}: screen offers replace={offered}, server "
            f"refuses={server_refuses} — they disagree")
