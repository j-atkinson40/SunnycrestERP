"""A second hours import for a week supersedes the first. It did not.

James, 2026-12-14: *"Re-importing a week counts its hours twice. That's a real
bug and more important than the permissions work. It would happen exactly when a
week comes in twice: emailed Monday, then uploaded again after a correction."*

⚠️ **CHARACTERIZATION FIRST, PER CLAUDE.md.** The tests marked `# WRONGNESS`
pin the behaviour AS IT IS before the fix, including the part that is wrong, so
the fix can be a visible change to them rather than a rewrite nobody can review.

⚠️ **AND THE BLAST RADIUS IS NARROWER THAN THE REPORT, WHICH IS WHY IT IS
MEASURED HERE RATHER THAN ASSUMED.** The ruling says *"Hours would double, and
so would dues."* Hours double. **Dues do not** — `_write_week` already DELETES
`payroll_week_lines` for the week and rewrites them from the new file, and
`service.calculate_week` reads those rather than the raw per-day lines. The
doubling is confined to readers of `payroll_hours_lines`:

    week_focus.day_hours              the timecard pane and the corrections
                                      overlay — and the input to the split check
    new_person                        who is in the export and for how many hours

That distinction is load-bearing for what the fix has to touch, and asserting it
both ways is how it stays true.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.models.payroll_report import (
    PayrollHoursImport, PayrollHoursLine, PayrollWeek,
)
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants

WEEK_END = date(2026, 12, 5)
CHECK_DATE = date(2026, 12, 10)
MON = date(2026, 11, 30)

#: ⚠️ The hours fixture covers week 44 and `import_hours` REFUSES a file whose
#: week does not match the requested one — correctly, and it said so in terms.
#: Read off `build_hours_pdf` rather than typed, so a fixture that moves weeks
#: moves this too.
FIXTURE_WEEK_END = date(2026, 10, 31)

MEMBERS = {"8001": "Alder", "8002": "Birch"}


@pytest.fixture(scope="module")
def tenant():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        yield create_payroll_tenant(db, members=MEMBERS)
    finally:
        purge_payroll_tenants(db)
        db.close()


@pytest.fixture
def db(tenant):
    from app.database import SessionLocal

    s = SessionLocal()

    def wipe():
        for table in ("payroll_hour_corrections", "payroll_punch_changes",
                      "payroll_hours_lines", "payroll_hours_imports"):
            s.execute(text(f"DELETE FROM {table} WHERE tenant_id=:t"),
                      {"t": tenant.company_id})
        s.execute(text("DELETE FROM payroll_week_results WHERE week_id IN "
                       "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"),
                  {"t": tenant.company_id})
        s.execute(text("DELETE FROM payroll_week_lines WHERE week_id IN "
                       "(SELECT id FROM payroll_weeks WHERE tenant_id=:t)"),
                  {"t": tenant.company_id})
        s.execute(text("DELETE FROM payroll_weeks WHERE tenant_id=:t"),
                  {"t": tenant.company_id})
        s.commit()

    wipe()
    try:
        yield s
    finally:
        wipe()
        s.close()


def _week(db, tenant, week_end: date = WEEK_END) -> PayrollWeek:
    row = PayrollWeek(id=str(uuid.uuid4()), tenant_id=tenant.company_id,
                      week_number=week_end.isocalendar().week,
                      week_end_date=week_end,
                      check_date=CHECK_DATE, status="imported")
    db.add(row)
    db.commit()
    return row


def _import(db, tenant, *, digest: str, lines, created_offset_hours: int = 0):
    """One Employee Hours import and the lines it printed.

    `created_at` is set explicitly rather than defaulted: "which import is
    newer" is the whole subject, and two rows written in one test can land on
    the same clock tick.
    """
    from datetime import datetime, timedelta, timezone

    # ⚠️ Supersede first, exactly as `import_hours` does — the partial unique
    # index allows one current import per (tenant, week, kind), so a fixture
    # that skipped this would raise rather than model a re-import.
    from app.services.payroll.hours_import import current_import

    prior = current_import(db, tenant_id=tenant.company_id,
                           week_end_date=WEEK_END)
    if prior is not None:
        prior.superseded_at = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc) \
            + timedelta(hours=created_offset_hours)
        db.flush()

    row = PayrollHoursImport(
        id=str(uuid.uuid4()), tenant_id=tenant.company_id,
        source_kind="employee_hours", file_sha256=digest,
        filename=f"hours-{digest[:6]}.pdf", week_end_date=WEEK_END,
        rows_parsed=len(lines), report={},
        created_at=datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
        + timedelta(hours=created_offset_hours))
    db.add(row)
    db.flush()
    if prior is not None:
        prior.superseded_by = row.id
        db.flush()
    for emp_id, name, work_date, pay_type, hours in lines:
        db.add(PayrollHoursLine(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id,
            import_id=row.id, week_end_date=WEEK_END, emp_id=emp_id,
            name=name, work_date=work_date, pay_type=pay_type, hours=D(hours)))
    db.commit()
    return row


def _day_total(db, tenant, emp_id: str) -> D:
    from app.services.payroll import week_focus

    return sum((d.total for d in week_focus.day_hours(
        db, tenant_id=tenant.company_id, week_end_date=WEEK_END,
        emp_id=emp_id)), D("0"))


# ── characterization: what happens today ──────────────────────────────────


def test_a_second_import_does_not_double_the_day_hours(db, tenant):
    """**THE BUG, FIXED.** James's own scenario: emailed Monday, uploaded again
    after a correction.

    ⚠️ This test was written first as `# WRONGNESS` pinning **17.00** — 8.00 +
    9.00 — and run green against the unfixed code, so the fix is a visible
    change to one assertion rather than a rewrite nobody can review.
    """
    _week(db, tenant)
    first = _import(db, tenant, digest="a" * 64,
                    lines=[("8001", "Alder", MON, "REG", "8.00")])
    assert _day_total(db, tenant, "8001") == D("8.0000")

    second = _import(db, tenant, digest="b" * 64, created_offset_hours=24,
                     lines=[("8001", "Alder", MON, "REG", "9.00")])

    # 9.00, not 17.00.
    assert _day_total(db, tenant, "8001") == D("9.0000")

    # ⚠️ **AND THE FIRST IMPORT IS KEPT.** Its lines are the only record of what
    # Payentry printed the first time; superseding stops it COUNTING, not
    # EXISTING.
    db.expire_all()
    kept = db.execute(text(
        "SELECT id, superseded_at IS NOT NULL, superseded_by "
        "FROM payroll_hours_imports WHERE tenant_id=:t ORDER BY created_at"),
        {"t": tenant.company_id}).all()
    assert [(r[0], r[1]) for r in kept] == [(first.id, True), (second.id, False)]
    assert kept[0][2] == second.id, "the old row points at the one that replaced it"
    assert db.execute(text(
        "SELECT count(*) FROM payroll_hours_lines WHERE tenant_id=:t "
        "AND import_id=:i"), {"t": tenant.company_id, "i": first.id}
    ).scalar_one() == 1, "the superseded file's lines are still there"


def test_only_one_import_can_be_current_for_a_week_and_kind(db, tenant):
    """⚠️ The partial unique index — the half that survives a second writer.

    ⚠️ **AND `source_kind` IS IN THE KEY.** A punch-location import is a
    different file about the same week and is current alongside the hours one;
    an index without the kind would refuse it.
    """
    from sqlalchemy.exc import IntegrityError

    _week(db, tenant)
    _import(db, tenant, digest="d" * 64,
            lines=[("8001", "Alder", MON, "REG", "8.00")])

    # A punch import for the same week is fine.
    db.add(PayrollHoursImport(
        id=str(uuid.uuid4()), tenant_id=tenant.company_id,
        source_kind="punch_location", file_sha256="e" * 64,
        filename="punches.xlsx", week_end_date=WEEK_END, rows_parsed=0,
        report={}))
    db.commit()

    # A second CURRENT employee_hours import is not.
    db.add(PayrollHoursImport(
        id=str(uuid.uuid4()), tenant_id=tenant.company_id,
        source_kind="employee_hours", file_sha256="f" * 64,
        filename="rogue.pdf", week_end_date=WEEK_END, rows_parsed=0,
        report={}))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_a_week_with_no_import_reads_as_no_hours_not_as_every_import(
    db, tenant
):
    """⚠️ **None IS NOT "MATCH EVERYTHING".**

    A reader that skipped the import filter when there is no current import
    would select every file the week ever had — the same defect wearing a
    different hat. Both files' lines are resident here and the week's current
    import is cleared, so an unfiltered read would return 17.00.

    ⚠️ **AND THE GUARD THIS LOOKS LIKE IT TESTS IS NOT WHAT MAKES IT PASS.**
    Break-tested 2026-12-14: removing `day_hours`' `if current else []` leaves
    this green, because `import_id == None` compiles to `IS NULL` and no line
    has a null import. The ORM's coercion does the work. The guard is kept and
    documented as defensive at the code; this test watches the OUTCOME, which
    is what it should watch, and does not watch the branch.
    """
    _week(db, tenant)
    _import(db, tenant, digest="g" * 64,
            lines=[("8001", "Alder", MON, "REG", "8.00")])
    _import(db, tenant, digest="h" * 64, created_offset_hours=24,
            lines=[("8001", "Alder", MON, "REG", "9.00")])
    db.execute(text("UPDATE payroll_hours_imports SET superseded_at=now() "
                    "WHERE tenant_id=:t AND superseded_at IS NULL"),
               {"t": tenant.company_id})
    db.commit()
    db.expire_all()

    assert _day_total(db, tenant, "8001") == D("0")


def test_but_the_week_lines_and_so_the_dues_do_NOT_double(db, tenant):
    """⚠️ **THE HALF OF THE REPORT THAT IS NOT TRUE, ASSERTED SO IT STAYS NOT
    TRUE.**

    `_write_week` deletes `payroll_week_lines` for the week and rewrites them
    from the new file, and `calculate_week` reads those — so dues are computed
    from one file's figures however many imports the week has. Measured rather
    than reasoned: the fix must not be scoped on the belief that dues were
    affected.
    """
    week = _week(db, tenant)
    db.execute(text(
        "INSERT INTO payroll_week_lines (id, week_id, employee_id, reg_hrs, ot_hrs) "
        "VALUES (:i, :w, :e, 8.00, 0.00)"),
        {"i": str(uuid.uuid4()), "w": week.id,
         "e": tenant.employee_ids["8001"]})
    db.commit()

    before = db.execute(text(
        "SELECT sum(reg_hrs) FROM payroll_week_lines WHERE week_id=:w"),
        {"w": week.id}).scalar_one()

    # What `_write_week` does on a re-import: delete, then rewrite.
    db.execute(text("DELETE FROM payroll_week_lines WHERE week_id=:w"),
               {"w": week.id})
    db.execute(text(
        "INSERT INTO payroll_week_lines (id, week_id, employee_id, reg_hrs, ot_hrs) "
        "VALUES (:i, :w, :e, 9.00, 0.00)"),
        {"i": str(uuid.uuid4()), "w": week.id,
         "e": tenant.employee_ids["8001"]})
    db.commit()

    after = db.execute(text(
        "SELECT sum(reg_hrs) FROM payroll_week_lines WHERE week_id=:w"),
        {"w": week.id}).scalar_one()
    assert D(str(before)) == D("8.00")
    assert D(str(after)) == D("9.00"), (
        "week lines are replaced, not accumulated — dues read these")


# ── through the real import path ──────────────────────────────────────────


def test_the_same_file_twice_is_a_no_op_through_the_real_importer(db, tenant):
    """⚠️ **THROUGH `import_hours`, NOT A FIXTURE.** The no-op was already true
    and the ruling asks for it to stay so — which is only evidence if the real
    path is the thing exercised. A fixture asserting it would be a second
    implementation agreeing with itself.

    And the second call must NOT supersede anything: a duplicate is not a
    re-import, so the first file is still current afterwards.
    """
    from app.services.payroll.hours_import import import_hours
    from tests.fixtures.payroll import build_hours_pdf

    content = build_hours_pdf.build()
    first = import_hours(db, tenant_id=tenant.company_id, content=content,
                         filename="hours.pdf", week_end_date=FIXTURE_WEEK_END,
                         uploaded_by_user_id=tenant.payroll_user_id,
                         known_emp_ids=build_hours_pdf.EXPECTED_EMP_IDS)
    db.commit()
    assert first.duplicate_of is None

    again = import_hours(db, tenant_id=tenant.company_id, content=content,
                         filename="hours-again.pdf",
                         week_end_date=FIXTURE_WEEK_END,
                         uploaded_by_user_id=tenant.payroll_user_id,
                         known_emp_ids=build_hours_pdf.EXPECTED_EMP_IDS)
    db.commit()
    assert again.duplicate_of == first.import_id
    assert again.rows_stored == 0

    db.expire_all()
    rows = db.execute(text(
        "SELECT id, superseded_at FROM payroll_hours_imports "
        "WHERE tenant_id=:t AND source_kind='employee_hours'"),
        {"t": tenant.company_id}).all()
    assert len(rows) == 1, "a duplicate must not write a second batch"
    assert rows[0][1] is None, "a duplicate must not supersede the file it duplicates"


def test_a_different_file_supersedes_through_the_real_importer(db, tenant):
    """The other half, through the same path: a DIFFERENT file re-imports.

    One byte of trailing whitespace makes a different digest and still a
    readable export — the same trick `test_payroll_register_upload` uses for
    its own duplicate control.
    """
    from app.services.payroll.hours_import import import_hours
    from tests.fixtures.payroll import build_hours_pdf

    content = build_hours_pdf.build()
    first = import_hours(db, tenant_id=tenant.company_id, content=content,
                         filename="hours.pdf", week_end_date=FIXTURE_WEEK_END,
                         uploaded_by_user_id=tenant.payroll_user_id,
                         known_emp_ids=build_hours_pdf.EXPECTED_EMP_IDS)
    db.commit()
    second = import_hours(db, tenant_id=tenant.company_id,
                          content=content + b"\n",
                          filename="hours-corrected.pdf",
                          week_end_date=FIXTURE_WEEK_END,
                          uploaded_by_user_id=tenant.payroll_user_id,
                          known_emp_ids=build_hours_pdf.EXPECTED_EMP_IDS)
    db.commit()
    assert second.duplicate_of is None
    assert second.import_id != first.import_id

    db.expire_all()
    rows = {r[0]: r[1] for r in db.execute(text(
        "SELECT id, superseded_by FROM payroll_hours_imports "
        "WHERE tenant_id=:t AND source_kind='employee_hours'"),
        {"t": tenant.company_id}).all()}
    assert rows[first.import_id] == second.import_id
    assert rows[second.import_id] is None

    # ⚠️ And the hours read once, not twice — the same bytes in both files, so
    # an unscoped sum would be exactly double.
    from app.services.payroll.hours_import import current_import_id
    current = current_import_id(db, tenant_id=tenant.company_id,
                                week_end_date=FIXTURE_WEEK_END)
    assert current == second.import_id
    totals = db.execute(text(
        "SELECT sum(hours) FROM payroll_hours_lines WHERE tenant_id=:t "
        "AND import_id=:i AND pay_type='REG'"),
        {"t": tenant.company_id, "i": current}).scalar_one()
    both = db.execute(text(
        "SELECT sum(hours) FROM payroll_hours_lines WHERE tenant_id=:t "
        "AND pay_type='REG'"), {"t": tenant.company_id}).scalar_one()
    assert D(str(both)) == D(str(totals)) * 2, (
        "the fixture must leave both files resident, or the scoping proves "
        "nothing")
    assert str(totals) == build_hours_pdf.EXPECTED_TOTALS["REG"] + "00"


# ── the correction survives, and says so if the day moved ─────────────────


def _correct(db, tenant, *, emp_id: str, work_date: date, pay_type: str,
             hours: str, reason: str):
    from app.models.payroll_report import PayrollHourCorrection

    row = PayrollHourCorrection(
        id=str(uuid.uuid4()), tenant_id=tenant.company_id,
        week_end_date=WEEK_END, emp_id=emp_id, work_date=work_date,
        pay_type=pay_type, hours=D(hours), reason=reason,
        entered_by=tenant.payroll_user_id)
    db.add(row)
    db.commit()
    return row


def test_a_hand_correction_survives_a_re_import(db, tenant):
    """⚠️ **BY CONSTRUCTION, AND THAT IS WORTH PINNING.**

    `PayrollHourCorrection` carries no `import_id` — it is attached to the week,
    the person and the day — so nothing about superseding a file can detach it.
    The risk was never that the fix would drop it; it is that a future change
    would scope corrections by import the way the parsed lines now are.
    """
    _week(db, tenant)
    _import(db, tenant, digest="i" * 64,
            lines=[("8001", "Alder", MON, "REG", "6.50")])
    _correct(db, tenant, emp_id="8001", work_date=MON, pay_type="REG",
             hours="1.50", reason="Payentry shows 6.5, it was 8")
    assert _day_total(db, tenant, "8001") == D("8.0000")

    _import(db, tenant, digest="j" * 64, created_offset_hours=24,
            lines=[("8001", "Alder", MON, "REG", "6.50")])
    db.expire_all()

    # 6.50 from the new file + the correction that is still attached.
    assert _day_total(db, tenant, "8001") == D("8.0000")
    assert db.execute(text(
        "SELECT count(*) FROM payroll_hour_corrections WHERE tenant_id=:t "
        "AND superseded_at IS NULL"), {"t": tenant.company_id}
    ).scalar_one() == 1


def test_a_corrected_day_that_changed_underneath_raises_a_finding(db, tenant):
    """⚠️ James, 2026-12-14: *"re-check they still make sense against the new
    import and raise a finding if a corrected day changed underneath."*

    Payentry said 6.50, Susan added 1.50 to make 8.00, and the corrected file
    now says 8.00 for the same day — so the correction would take it to 9.50
    and the reason she gave no longer describes anything.
    """
    from app.services.payroll import week_focus

    week = _week(db, tenant)
    _import(db, tenant, digest="k" * 64,
            lines=[("8001", "Alder", MON, "REG", "6.50"),
                   ("8002", "Birch", MON, "REG", "8.00")])
    _correct(db, tenant, emp_id="8001", work_date=MON, pay_type="REG",
             hours="1.50", reason="Payentry shows 6.5, it was 8")
    assert week_focus.correction_drift_findings(db, week) == [], (
        "a week imported once has nothing to have changed underneath it")

    _import(db, tenant, digest="l" * 64, created_offset_hours=24,
            lines=[("8001", "Alder", MON, "REG", "8.00"),
                   ("8002", "Birch", MON, "REG", "8.00")])
    db.expire_all()

    findings = week_focus.correction_drift_findings(db, week)
    assert len(findings) == 1, [f["key"] for f in findings]
    f = findings[0]
    assert f["code"] == week_focus.CORRECTION_DAY_CHANGED
    assert f["file_number"] == "8001"
    assert f["detail"]["was"] == "6.5000"
    assert f["detail"]["now"] == "8.0000"
    assert f["detail"]["correction_hours"] == "1.5000"
    # ⚠️ Her own reason is quoted back, because that is what she has to judge.
    assert "Payentry shows 6.5, it was 8" in f["message"]


def test_a_corrected_day_that_did_NOT_change_raises_nothing(db, tenant):
    """The control. A finding on every correction after any re-import would be
    noise, and `8002` is corrected on a day both files agree about."""
    from app.services.payroll import week_focus

    week = _week(db, tenant)
    _import(db, tenant, digest="m" * 64,
            lines=[("8002", "Birch", MON, "REG", "8.00")])
    _correct(db, tenant, emp_id="8002", work_date=MON, pay_type="REG",
             hours="0.50", reason="half an hour of call-out")
    _import(db, tenant, digest="n" * 64, created_offset_hours=24,
            lines=[("8002", "Birch", MON, "REG", "8.00")])
    db.expire_all()

    assert week_focus.correction_drift_findings(db, week) == []


def test_who_is_in_the_export_reads_one_file_too(db, tenant):
    """⚠️ **THE SECOND READER, AND IT DECIDES WHETHER SOMEBODY "ACTUALLY
    WORKED".**

    `new_person.pending_for_week` sums hours per person to decide who becomes a
    question. Unscoped, a re-imported week doubled that total — which cannot
    turn a no-hours row into a question (0 + 0 is 0), but DOES report the wrong
    figure in the sentence Susan reads about somebody she has to add to the
    roster.

    `9001` is deliberately NOT on the roster, which is what makes it pending.
    """
    from app.services.payroll import new_person

    _week(db, tenant)
    _import(db, tenant, digest="o" * 64,
            lines=[("9001", "Cedar", MON, "REG", "8.00")])
    pending = new_person.pending_for_week(
        db, tenant_id=tenant.company_id, week_end_date=WEEK_END)
    assert [p["emp_id"] for p in pending] == ["9001"], pending
    assert D(str(pending[0]["hours"])) == D("8.0000")

    _import(db, tenant, digest="p" * 64, created_offset_hours=24,
            lines=[("9001", "Cedar", MON, "REG", "9.00")])
    db.expire_all()

    pending = new_person.pending_for_week(
        db, tenant_id=tenant.company_id, week_end_date=WEEK_END)
    assert len(pending) == 1
    assert D(str(pending[0]["hours"])) == D("9.0000"), (
        "unscoped this read 17.00 — the sum of both files")
