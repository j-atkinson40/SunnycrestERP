"""The weekly dues sheet Susan prints and sends.

James, 2026-12-14: *"a printable weekly dues report from the weekly Focus and
the union dues pane: the week, each member's hours, dues working (A/B/C), dues,
the total, and the deduction list… and it records a copy (outgoing_copies, kind
weekly_dues) like the union form."*

Five claims:

  (a) the sheet carries the workbook's Dues tab — the columns are the REPORT'S
      own declaration, not a second list, and the A/B/C working is on it;
  (b) the deduction list is members PAYING only, while the sheet itself is
      every member — two different questions about the same rows;
  (c) the figures are hand-proven against the spec's formula;
  (d) printing records a copy, and the copy freezes what the SERVER built;
  (e) marking sent needs `payroll.approve`; printing needs only `payroll.view`.

⚠️ **NOTHING HERE RECOMPUTES DUES.** The sheet reads stored results, like every
other report in this arc. The hand-proof below is therefore a proof about the
ENGINE's stored figures, written out so a reader can check the sheet against the
spec rather than against the code that produced it.
"""
from __future__ import annotations

import json
import uuid
from datetime import date
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.models.payroll_report import (
    PayrollHoursImport, PayrollHoursLine, PayrollWeek, PayrollWeekLine,
)
from app.services.payroll import weekly_dues_report
from tests._payroll_switch import payroll_switch
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants
from tests._two_step import tenant_token

BASE = "/api/v1/payroll-reports"
WEEK_END = date(2026, 12, 5)
CHECK_DATE = date(2026, 12, 10)
MON = date(2026, 11, 30)

#: Two members, chosen so the cap binds one way for one and the other way for
#: the other — see the hand-proof in `test_the_working_matches_the_spec`.
MEMBERS = {"9101": "Alder", "9102": "Birch"}


@pytest.fixture(scope="module")
def seeded():
    from app.database import SessionLocal
    from app.services.payroll import service as payroll_service

    db = SessionLocal()
    try:
        tenant = create_payroll_tenant(db, members=MEMBERS,
                                       reg_rate=D("30.00"), ot_rate=D("45.00"))
        imp = PayrollHoursImport(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id,
            source_kind="employee_hours", file_sha256="d" * 64,
            filename="hours.pdf", week_end_date=WEEK_END, rows_parsed=2,
            report={})
        db.add(imp)
        db.flush()

        week = PayrollWeek(
            id=str(uuid.uuid4()), tenant_id=tenant.company_id, week_number=49,
            week_end_date=WEEK_END, check_date=CHECK_DATE, status="imported")
        db.add(week)
        db.flush()

        # 40 REG for Alder, 20 REG for Birch — two different dues outcomes.
        for emp_id, name, hrs in (("9101", "Alder", "40.00"),
                                  ("9102", "Birch", "20.00")):
            db.add(PayrollHoursLine(
                id=str(uuid.uuid4()), tenant_id=tenant.company_id,
                import_id=imp.id, week_end_date=WEEK_END, emp_id=emp_id,
                name=name, work_date=MON, pay_type="REG", hours=D(hrs)))
            db.add(PayrollWeekLine(
                id=str(uuid.uuid4()), week_id=week.id,
                employee_id=tenant.employee_ids[emp_id],
                reg_hrs=D(hrs), ot_hrs=D("0.00")))
        db.commit()
        payroll_service.calculate_week(db, week)
        db.commit()

        # ⚠️ **A READ-ONLY PAYROLL USER, BECAUSE THE FIXTURE DOES NOT MODEL
        # ONE.** `_payroll_tenant` gives a payroll role with view+approve+upload
        # and an answerer with `hours_answer` only — neither can tell the
        # print-needs-view / sent-needs-approve split apart. Break-tested
        # 2026-12-14: without this user, removing the approve check left the
        # permission test GREEN, so the check was untested and the test said so
        # in its own docstring without closing the gap.
        from app.models.role import Role
        from app.models.role_permission import RolePermission
        from app.models.user import User

        viewer_role = f"{tenant.slug}-viewer-role"
        viewer_uid = f"{tenant.slug}-viewer"
        db.add(Role(id=viewer_role, company_id=tenant.company_id,
                    name=f"Viewer {tenant.slug}", slug=viewer_role,
                    is_system=False, is_active=True, limited_to_areas=None))
        db.flush()
        db.add(RolePermission(role_id=viewer_role, permission_key="payroll.view"))
        db.add(User(id=viewer_uid, email=f"{viewer_uid}@example.com",
                    hashed_password="not-a-credential", is_active=True,
                    first_name="Viewer", last_name="Only",
                    role_id=viewer_role, company_id=tenant.company_id))
        db.commit()

        token = tenant_token(tenant.payroll_user_id, tenant.company_id)
        yield {
            "tenant": tenant, "week": week, "week_id": week.id,
            "headers": {"X-Company-Slug": tenant.slug,
                        "Authorization": f"Bearer {token}"},
            "answerer_headers": {
                "X-Company-Slug": tenant.slug,
                "Authorization": f"Bearer "
                                 f"{tenant_token(tenant.answerer_user_id, tenant.company_id)}"},
            "viewer_headers": {
                "X-Company-Slug": tenant.slug,
                "Authorization": f"Bearer "
                                 f"{tenant_token(viewer_uid, tenant.company_id)}"},
        }
    finally:
        purge_payroll_tenants(db)
        db.close()


@pytest.fixture
def db(seeded):
    from app.database import SessionLocal

    s = SessionLocal()
    s.execute(text("DELETE FROM outgoing_copies WHERE tenant_id=:t"),
              {"t": seeded["tenant"].company_id})
    s.commit()
    try:
        yield s
    finally:
        s.execute(text("DELETE FROM outgoing_copies WHERE tenant_id=:t"),
                  {"t": seeded["tenant"].company_id})
        s.commit()
        s.close()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def switch_on(seeded):
    with payroll_switch(seeded["tenant"].company_id, True):
        yield


# ── (a) the workbook's Dues tab ───────────────────────────────────────────


def test_the_columns_are_the_reports_own_declaration(db, seeded):
    """⚠️ **NOT A SECOND LIST.** `weekly_dues_detail` declares the columns, and
    that declaration IS the workbook's Dues tab. A sheet with its own column
    list would drift from the screen the first time either changed."""
    from app.services.payroll import service as payroll_service

    sheet = weekly_dues_report.build(db, seeded["week"])
    report = payroll_service.build_report(db, seeded["week"],
                                         "weekly_dues_detail")
    assert [(c["key"], c["label"]) for c in sheet["columns"]] == \
        [(k, label) for k, label in report.columns]

    keys = {c["key"] for c in sheet["columns"]}
    # The A/B/C working, by name, because that is what the sheet is for.
    assert {"component_a", "component_b", "component_c", "binds"} <= keys
    assert {"dues_wage", "dues_hours", "dues", "initiation_fee"} <= keys


def test_the_sheet_carries_the_week_and_every_member(db, seeded):
    sheet = weekly_dues_report.build(db, seeded["week"])
    assert sheet["week_number"] == 49
    assert sheet["week_end_date"] == WEEK_END.isoformat()
    assert sheet["check_date"] == CHECK_DATE.isoformat()
    assert sheet["members_total"] == 2
    assert {m["display_name"] for m in sheet["members"]} == {"Alder", "Birch"}
    # The formula in words travels with the figures.
    assert sheet["basis"]["percent"]
    assert sheet["basis"]["rule_set_effective"]


# ── (b) the deduction list is a different question ────────────────────────


def test_the_deduction_list_is_payers_only_while_the_sheet_is_everyone(
    db, seeded
):
    """⚠️ **TWO QUESTIONS ABOUT THE SAME ROWS.** Every row is on the sheet and
    in every total — `weekly_dues_detail` says so in terms. The deduction list
    is what Susan hands to Payentry, so a member with zero dues belongs on the
    first and not the second.
    """
    # ⚠️ **RESTORED BY WRITING THE ORIGINAL BACK, NOT BY `rollback()`.** The
    # first version of this test committed the change and then called
    # `db.rollback()` in its `finally` — which does nothing to a committed row.
    # Birch's dues stayed 0.00 for every test that ran afterwards, and the copy
    # test's total came back 18.20 instead of 27.30. A fixture that mutates
    # shared state has to put it back by hand; see CLAUDE.md §11 on a gate that
    # mutates what the next run starts from.
    emp = seeded["tenant"].employee_ids["9102"]
    before = db.execute(text(
        "SELECT values FROM payroll_week_results "
        "WHERE week_id=:w AND employee_id=:e"),
        {"w": seeded["week"].id, "e": emp}).scalar_one()
    assert before["dues"] == "9.10", "precondition: Birch is paying"
    try:
        db.execute(text("""UPDATE payroll_week_results
                           SET values = jsonb_set(values::jsonb, '{dues}', '"0.00"')
                           WHERE week_id=:w AND employee_id=:e"""),
                   {"w": seeded["week"].id, "e": emp})
        db.commit()
        sheet = weekly_dues_report.build(db, seeded["week"])
        assert sheet["members_total"] == 2, "every member stays on the sheet"
        assert [d["name"] for d in sheet["deductions"]] == ["Alder"]
        assert sheet["members_paying"] == 1
    finally:
        db.execute(text("UPDATE payroll_week_results SET values = :v "
                        "WHERE week_id=:w AND employee_id=:e"),
                   {"v": json.dumps(before), "w": seeded["week"].id, "e": emp})
        db.commit()
        # A control: the restore actually landed.
        assert db.execute(text(
            "SELECT values FROM payroll_week_results "
            "WHERE week_id=:w AND employee_id=:e"),
            {"w": seeded["week"].id, "e": emp}).scalar_one()["dues"] == "9.10"


def test_a_week_with_no_members_says_so_rather_than_serving_an_empty_sheet(
    client, db, seeded, switch_on
):
    """A week calculated from no hours has no members. The sheet is empty and
    the page says which — "no members yet" and "the sheet failed" are the same
    screen otherwise."""
    empty = PayrollWeek(
        id=str(uuid.uuid4()), tenant_id=seeded["tenant"].company_id,
        week_number=48, week_end_date=date(2026, 11, 28),
        check_date=date(2026, 12, 3), status="imported")
    db.add(empty)
    db.commit()
    try:
        r = client.get(f"{BASE}/weeks/{empty.id}/weekly-dues",
                       headers=seeded["headers"])
        assert r.status_code == 200, r.text[:300]
        assert r.json()["members"] == []
        assert r.json()["deductions"] == []
    finally:
        db.execute(text("DELETE FROM payroll_weeks WHERE id=:i"), {"i": empty.id})
        db.commit()


# ── (c) the working, hand-proven against the spec ─────────────────────────


def test_the_working_matches_the_spec(db, seeded):
    """Hand-proven from `docs/specs/payroll-reports.md` §3, not from the code.

        Alder: 40.00 REG at 30.00  ->  dues_wage = 1200.00, dues_hours = 40.00
          a = round2(1200.00 * 0.0145)            = 17.40
          b = round2((1200.00 / 40.00) * 0.6461)  = round2(19.383) = 19.38
          c = round2(40.00 * 0.02)                = 0.80
          dues = min(17.40, 19.38) + 0.80         = 18.20      binds = a

        Birch: 20.00 REG at 30.00  ->  dues_wage =  600.00, dues_hours = 20.00
          a = round2(600.00 * 0.0145)             =  8.70
          b = round2((600.00 / 20.00) * 0.6461)   = round2(19.383) = 19.38
          c = round2(20.00 * 0.02)                =  0.40
          dues = min(8.70, 19.38) + 0.40          =  9.10      binds = a

        total dues = 18.20 + 9.10 = 27.30
    """
    sheet = weekly_dues_report.build(db, seeded["week"])
    by_name = {m["display_name"]: m for m in sheet["members"]}

    alder = by_name["Alder"]
    assert alder["dues_wage"] == "1200.00"
    # ⚠️ `40`, not `40.00` — `reports._hours` normalises trailing zeros.
    # Read off the report rather than assumed; the first version of this test
    # asserted `40.00` and the formatter is the thing that decides.
    assert alder["dues_hours"] == "40"
    assert alder["component_a"] == "17.40"
    assert alder["component_b"] == "19.38"
    assert alder["component_c"] == "0.80"
    assert alder["binds"] == "a"
    assert alder["dues"] == "18.20"

    birch = by_name["Birch"]
    assert birch["component_a"] == "8.70"
    assert birch["component_b"] == "19.38"
    assert birch["component_c"] == "0.40"
    assert birch["dues"] == "9.10"

    assert sheet["total_dues"] == "27.30"
    assert sheet["total_dues_hours"] == "60"
    assert sheet["total_dues_wage"] == "1800.00"
    assert sum(D(d["dues"]) for d in sheet["deductions"]) == D("27.30"), (
        "the deduction list and the sheet's total must be the same money")

    # ⚠️ **EVERY MONEY TOTAL EQUALS THE SUM OF ITS OWN PRINTED COLUMN**, which
    # is the arithmetic the person holding the sheet can do. Hand-proven on
    # this fixture: 1200.00 + 600.00 = 1800.00 and 18.20 + 9.10 = 27.30.
    #
    # ⚠️ **THIS WAS FALSE ON REAL DATA UNTIL 2026-12-17 AND NOTHING COULD SEE
    # IT.** The sheet printed `totals["dues_wage"]`, the EXACT sum, which on
    # week 44 is 13277.29605 — five decimals under a column of two, and
    # 0.00395 away from the 13277.30 those twelve rows add up to. This fixture
    # could not catch it: two wages of 1200 and 600 sum exactly either way, so
    # the rounded and exact totals are the same string. The real week was the
    # only thing that disagreed, and the columns had to stop colliding on
    # paper before anybody could read the total at all.
    assert D(sheet["total_dues_wage"]) == sum(
        D(m["dues_wage"]) for m in sheet["members"]) == D("1800.00")
    assert D(sheet["total_dues"]) == sum(
        D(m["dues"]) for m in sheet["members"]) == D("27.30")


# ── (d) and (e) the copy, and who may make which kind ─────────────────────


def test_printing_records_a_copy_of_what_the_server_built(
    client, db, seeded, switch_on
):
    """⚠️ **THE SERVER REBUILDS THE FIGURES RATHER THAN TRUSTING THE PAGE.** The
    request body carries no content; a client posting its own could freeze
    anything, and a copy is evidence."""
    r = client.post(f"{BASE}/weeks/{seeded['week_id']}/weekly-dues/copies",
                    data={"left_as": "printed"}, headers=seeded["headers"])
    assert r.status_code == 201, r.text[:300]
    body = r.json()
    assert body["left_as"] == "printed"
    assert body["renderer"] == "weekly_dues_print"
    assert body["renderer_version"] == "1"

    row = db.execute(text(
        "SELECT document_kind, subject, content, left_as, sent_how "
        "FROM outgoing_copies WHERE tenant_id=:t"),
        {"t": seeded["tenant"].company_id}).all()
    assert len(row) == 1
    kind, subject, content, left_as, sent_how = row[0]
    assert kind == weekly_dues_report.DOCUMENT_KIND == "weekly_dues"
    assert "Week 49 union dues" in subject
    assert left_as == "printed"
    assert sent_how is None
    # The frozen content is the figures, not the layout.
    assert content["total_dues"] == "27.30"
    assert len(content["members"]) == 2
    assert len(content["deductions"]) == 2
    assert content["basis"]["percent"]


def test_marking_sent_needs_approve_while_printing_needs_only_view(
    client, db, seeded, switch_on
):
    """⚠️ **THE SPLIT, ASSERTED THROUGH A USER WHO CAN READ AND NOT APPROVE.**

    Printing is reading. Saying the sheet went to Tom is an assertion about the
    outside world. Three users, three answers:

      answerer  `payroll.hours_answer` only   -> 403 on the route itself
      viewer    `payroll.view` only           -> may PRINT, may not MARK SENT
      payroll   view + approve + upload       -> may do both

    ⚠️ The viewer exists because `_payroll_tenant` models neither of the first
    two halves, and without it the approve check was untested — break-tested
    2026-12-14, removing the check left this green.
    """
    url = f"{BASE}/weeks/{seeded['week_id']}/weekly-dues/copies"

    denied = client.post(url, data={"left_as": "printed"},
                         headers=seeded["answerer_headers"])
    assert denied.status_code == 403, denied.text[:200]

    # Reading: allowed.
    printed = client.post(url, data={"left_as": "printed"},
                          headers=seeded["viewer_headers"])
    assert printed.status_code == 201, printed.text[:300]

    # Asserting it was sent: refused, and the sentence says which permission.
    refused = client.post(
        url, data={"left_as": "marked_sent", "sent_how": "emailed to Tom"},
        headers=seeded["viewer_headers"])
    assert refused.status_code == 403, refused.text[:300]
    assert "payroll.approve" in refused.json()["detail"]

    sent = client.post(
        url, data={"left_as": "marked_sent", "sent_how": "emailed to Tom"},
        headers=seeded["headers"])
    assert sent.status_code == 201, sent.text[:300]
    rows = db.execute(text(
        "SELECT left_as, sent_how FROM outgoing_copies WHERE tenant_id=:t "
        "ORDER BY made_at"), {"t": seeded["tenant"].company_id}).all()
    assert [r[0] for r in rows] == ["printed", "marked_sent"], rows
    assert rows[1][1] == "emailed to Tom"


def test_marking_sent_with_no_method_is_refused(
    client, db, seeded, switch_on
):
    """⚠️ `record_copy` refuses it — *"'sent' with no method is a claim nobody
    can follow up, which is the whole value of recording it."* Asserted through
    the ROUTE, so the 422 and its sentence are what a person would see."""
    r = client.post(f"{BASE}/weeks/{seeded['week_id']}/weekly-dues/copies",
                    data={"left_as": "marked_sent"}, headers=seeded["headers"])
    assert r.status_code == 422, r.text[:300]
    assert "how it was sent" in r.json()["detail"].lower()
    assert db.execute(text(
        "SELECT count(*) FROM outgoing_copies WHERE tenant_id=:t"),
        {"t": seeded["tenant"].company_id}).scalar_one() == 0


def test_the_kind_is_registered_with_an_area(db):
    """⚠️ A kind must declare its AREA before copies of it can be stored or
    shown — *"defaulting it would either leak the copy or hide it with no sign
    it exists."* A dues sheet names every member's wage and hours."""
    from app.services.outgoing_copies.registry import kind_for

    spec = kind_for(weekly_dues_report.DOCUMENT_KIND)
    assert spec.area == "payroll"
    assert spec.renderer == "weekly_dues_print"
