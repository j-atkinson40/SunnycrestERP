"""The week's input sheet and the month's dues — the workbook's last two tabs.

James, 2026-12-16: *"The Input tab is the important gap. It's the sheet Susan
works from to enter payroll in Payentry, and it's the one she'll miss most."*

⚠️ **THE SHAPE IS MEASURED OFF THE REAL WORKBOOK, NOT DESCRIBED.**
`Payroll 2026 INPUT.xlsx`, md5 `b07dcd0a7b3b26fec786b80a034c799b`, read
2026-12-16. Week 44's `Input` tab: departments **101, 201, 103, 106, 107, 108,
111** in that order — note 201 between 101 and 103, and 111 last, which is NOT
numeric order and is why `DEPT_ORDER` is a literal rather than a `sorted()`.
Salaried people carry `s` where their REG hours would be. The totals row reads
REG **616.45**, OT **75.76**, PERS **4**, SICK **12**, MISC$ **3500**, UNION
DUES **193.93**.

⚠️ **THE WORKBOOK ITSELF IS NOT IN THE REPOSITORY AND IS NOT READ BY THESE
TESTS.** It is a real payroll file with real names and real pay. What is here
is the SHAPE it proved — the department order, the `s`, the totals row — which
is what the sheet has to reproduce. The line-by-line comparison against the
real file is a local walk, where the file can be read in place.
"""
from __future__ import annotations

import io
import uuid
from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.deps import get_current_user, get_db
from app.main import app
from app.models.company import Company
from app.models.payroll_report import (
    PayrollCheck,
    PayrollCheckLine,
    PayrollRate,
    PayrollReportEmployee,
    PayrollRuleSet,
)
from app.models.user import User
from app.services.payroll import monthly_dues_report
from app.services.payroll.data_gate import PAYROLL_DATA_ENABLED
from app.services.payroll.input_sheet import (
    COLUMNS,
    DEPT_ORDER,
    NEVER_PAID,
    NO_DEPARTMENT_ON_CHECKS,
    NO_DEPT,
)
from tests._payroll_switch import read_switch, write_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

PAYROLL_CHILD_TABLES = (
    "payroll_week_results", "payroll_week_lines", "payroll_week_misc",
    "payroll_weeks", "payroll_check_lines", "payroll_checks",
    "payroll_rates", "payroll_rule_sets", "payroll_report_employees",
)
_canonical_tenant = make_canonical_tenant_fixture(child_tables=PAYROLL_CHILD_TABLES)

BASE = "/api/v1/payroll-reports"
ACTOR_ID = "payroll-input-sheet-actor"
WEEK_END = date(2026, 10, 31)
CHECK_DATE = date(2026, 11, 5)

#: file number, dept, reg, ot, union member?, salaried?
#:
#: ⚠️ **THE DEPARTMENTS ARE CHOSEN TO BREAK NUMERIC ORDER**, because that is
#: what the workbook does: 201 sits between 101 and 103 and 111 comes last. A
#: fixture whose departments happened to sort correctly would pass against a
#: `sorted()` that the real sheet would then print wrong.
PEOPLE = [
    ("I01", "101", "40", "7",  True,  False),
    ("I02", "201", "40", "2",  True,  False),
    ("I03", "103", "32", "0",  True,  False),
    # ⚠️ **SALARIED AND WITH HOURS, AND A BREAK TEST FORCED THAT.** With
    # `reg="0"` the REG-total test could not fail: including a salaried
    # person's zero changes nothing, so "the total leaves them out" was
    # asserted against a fixture where leaving them out and putting them in
    # give the same number. `classify_employment` says in terms that a
    # salaried person can be paid some hourly work.
    ("I04", "111", "36", "0",  False, True),    # salaried, last department
    ("I05", None,  "0",  "0",  False, False),   # no department anywhere
]
SALARIED = "I04"
NO_DEPT_PERSON = "I05"


def _csv() -> bytes:
    buf = io.StringIO()
    buf.write("file_number,display_name,dept,reg_hrs,personal_hrs,ot_hrs\n")
    for emp, _d, reg, ot, *_ in PEOPLE:
        buf.write(f"{emp},Member {emp},PRECAST,{reg},0,{ot}\n")
    return buf.getvalue().encode("utf-8")


def _reset(db):
    for stmt in (
        "DELETE FROM payroll_week_results WHERE week_id IN (SELECT id FROM payroll_weeks WHERE tenant_id=:t)",
        "DELETE FROM payroll_week_lines WHERE week_id IN (SELECT id FROM payroll_weeks WHERE tenant_id=:t)",
        "DELETE FROM payroll_week_misc WHERE tenant_id=:t",
        "DELETE FROM payroll_weeks WHERE tenant_id=:t",
        "DELETE FROM payroll_check_lines WHERE check_id IN (SELECT id FROM payroll_checks WHERE tenant_id=:t)",
        "DELETE FROM payroll_checks WHERE tenant_id=:t",
        "DELETE FROM payroll_rates WHERE employee_id IN (SELECT id FROM payroll_report_employees WHERE tenant_id=:t)",
        "DELETE FROM payroll_rule_sets WHERE tenant_id=:t",
        "DELETE FROM payroll_report_employees WHERE tenant_id=:t",
    ):
        db.execute(text(stmt), {"t": TESTCO_ID})


@pytest.fixture(scope="module")
def seeded():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        _reset(db)
        db.commit()
        role = db.execute(text(
            "SELECT id FROM roles WHERE company_id=:c AND slug='admin' LIMIT 1"
        ), {"c": TESTCO_ID}).first()
        if role is None:
            pytest.skip("no 'admin' role in this database — run the role seed")
        if db.get(User, ACTOR_ID) is None:
            db.add(User(id=ACTOR_ID, email="input-sheet@testco.example.com",
                        hashed_password="not-a-real-credential-never-used-for-login",
                        first_name="Input", last_name="Sheet",
                        role_id=role[0], company_id=TESTCO_ID))
        company = db.query(Company).filter(Company.id == TESTCO_ID).first()
        switch = read_switch(TESTCO_ID)
        company.set_setting(PAYROLL_DATA_ENABLED, True)
        db.add(PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                              effective_date=date(2026, 1, 1)))
        db.commit()

        for emp, dept, _r, _o, member, salaried in PEOPLE:
            e = PayrollReportEmployee(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                payentry_file_number=emp, display_name=f"Member {emp}",
                dept=dept, is_union_member=member, active=True,
                initiation_fee_due=False)
            db.add(e)
            db.flush()
            db.add(PayrollRate(id=str(uuid.uuid4()), employee_id=e.id,
                               reg_rate=D("20.00"), ot_rate=None,
                               effective_date=date(2026, 1, 1)))
            # ⚠️ A `Sal` earning line is what makes somebody salaried —
            # `classify_employment` reads the register, not a roster flag.
            chk = PayrollCheck(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                               emp_id=emp, person=f"Member {emp}",
                               check_number=f"IS-{emp}", check_date=CHECK_DATE)
            db.add(chk)
            db.flush()
            db.add(PayrollCheckLine(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID, check_id=chk.id,
                kind="earning", code="Sal" if salaried else "Reg",
                description="pay", hours=None,
                rate=None if salaried else D("20.00"), amount=D("800.00")))
        db.commit()
        yield {"role_id": role[0]}

        _reset(db)
        db.execute(text("DELETE FROM audit_logs WHERE user_id=:i"), {"i": ACTOR_ID})
        db.execute(text("DELETE FROM users WHERE id=:i"), {"i": ACTOR_ID})
        write_switch(TESTCO_ID, switch)
        db.commit()
    finally:
        db.close()


@pytest.fixture(scope="module")
def client(seeded):
    from app.database import SessionLocal

    class _User:
        id = ACTOR_ID
        company_id = TESTCO_ID
        role_id = seeded["role_id"]
        email = "input-sheet@testco.example.com"
        first_name = "Input"
        last_name = "Sheet"
        is_active = True

    def _override_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: _User()
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(scope="module")
def week_id(client) -> str:
    r = client.post(f"{BASE}/weeks/upload",
                    files={"file": ("w44.csv", _csv(), "text/csv")},
                    data={"week_number": 44, "week_end_date": WEEK_END.isoformat(),
                          "format_key": "bridgeable_csv"})
    assert r.status_code in (200, 201), r.text
    wid = r.json()["week"]["id"]
    assert client.post(f"{BASE}/weeks/{wid}/calculate").status_code == 200
    return wid


@pytest.fixture(scope="module")
def sheet(client, week_id) -> dict:
    r = client.get(f"{BASE}/weeks/{week_id}/input-sheet")
    assert r.status_code == 200, r.text
    return r.json()


# ── the shape the workbook proved ────────────────────────────────────────────

def test_the_departments_are_in_the_workbooks_order_not_numeric_order(sheet):
    """⚠️ **201 BETWEEN 101 AND 103, AND 111 LAST.** Sorting would quietly
    reorder the page Susan reads top to bottom, and a fixture whose
    departments happened to sort right would never have caught it."""
    assert DEPT_ORDER == ("101", "201", "103", "106", "107", "108", "111")
    assert [g["dept"] for g in sheet["groups"]] == ["101", "201", "103", "111",
                                                    NO_DEPT]


def test_somebody_with_no_department_is_grouped_last_and_named(sheet):
    """⚠️ **NOT GUESSED INTO ONE AND NOT DROPPED.** Putting them in 103
    because most people are would invent the one fact the sheet is organised
    by; leaving them out would hand Susan a sheet missing somebody she has to
    enter.

    ⚠️ **AND THE REASON IS SERVED, NOT ASSUMED BY THE PAGE.** This asserted a
    COUNT until 2026-12-17, and the page paired that count with a hardcoded
    sentence — *"the roster does not carry a department for anybody yet"* —
    which was true before r251 and went on printing underneath a sheet showing
    seven departments. A count cannot carry a reason, so the reason was in the
    one place nothing could check it.
    """
    last = sheet["groups"][-1]
    assert last["dept"] == NO_DEPT
    assert [r["file_number"] for r in last["rows"]] == [NO_DEPT_PERSON]
    assert [u["file_number"] for u in sheet["unplaced"]] == [NO_DEPT_PERSON]
    assert sheet["unplaced"][0]["reason"] in (NEVER_PAID,
                                              NO_DEPARTMENT_ON_CHECKS)


def test_the_reason_separates_never_paid_from_no_department_on_the_checks(
    client, week_id,
):
    """⚠️ **TWO FACTS THAT ONE SENTENCE CONFLATED, AND THEY NEED DIFFERENT
    THINGS DONE.** Somebody the register HAS paid, whose checks carry no
    department, needs a register re-upload. A new hire it has never paid
    resolves on the next payroll and nobody should do anything. Telling Susan
    to wait for the wrong one is the whole cost of the sentence this replaced,
    and a reason that cannot change is not a reason.

    ⚠️ **THE FIXTURE'S BASELINE IS THE SECOND REASON, NOT THE FIRST**, and
    writing this the other way round failed immediately: `I05` HAS checks —
    the register import gives everyone one — they just carry no department.
    The never-paid state has to be MADE, by taking their checks out of reach
    of the lookup and putting them back.
    """
    from sqlalchemy import text as sa_text

    from app.database import SessionLocal
    from app.services.payroll.input_sheet import (
        NEVER_PAID, NO_DEPARTMENT_ON_CHECKS,
    )

    def reason() -> str:
        r = client.get(f"{BASE}/weeks/{week_id}/input-sheet")
        assert r.status_code == 200, r.text
        unplaced = r.json()["unplaced"]
        assert [u["file_number"] for u in unplaced] == [NO_DEPT_PERSON]
        # ⚠️ The name travels with the reason. A file number alone sends
        # somebody to look it up before they can act on the sentence.
        assert unplaced[0]["display_name"]
        return unplaced[0]["reason"]

    assert reason() == NO_DEPARTMENT_ON_CHECKS

    db = SessionLocal()
    try:
        moved = db.execute(sa_text(
            "UPDATE payroll_checks SET emp_id = :hidden WHERE emp_id = :emp"
        ), {"hidden": f"{NO_DEPT_PERSON}-HIDDEN", "emp": NO_DEPT_PERSON})
        db.commit()
        # ⚠️ A positive control on the mutation itself. Zero rows moved would
        # leave the state unchanged and the assertion below would then be
        # reporting the baseline a second time.
        assert moved.rowcount > 0
        try:
            assert reason() == NEVER_PAID
        finally:
            db.execute(sa_text(
                "UPDATE payroll_checks SET emp_id = :emp WHERE emp_id = :hidden"
            ), {"hidden": f"{NO_DEPT_PERSON}-HIDDEN", "emp": NO_DEPT_PERSON})
            db.commit()
    finally:
        db.close()

    assert reason() == NO_DEPARTMENT_ON_CHECKS


def test_a_salaried_person_shows_s_rather_than_hours(sheet):
    """⚠️ **READ OFF THE EMPLOYMENT FACT, NOT OFF "has no REG hours".** Three
    of week 44's real rows have neither `s` nor hours — one on comp and two
    with none that week — so inferring `s` from an empty REG column would
    print it against all three."""
    rows = {r["file_number"]: r for r in sheet["rows"]}
    assert rows[SALARIED]["salaried"] is True
    assert rows[NO_DEPT_PERSON]["salaried"] is False
    assert rows["I01"]["salaried"] is False


def test_the_reg_total_leaves_out_salaried_people(sheet):
    """The workbook's REG total is over the hourly rows only — `s` is not a
    number and contributes nothing. ⚠️ A total that summed a zero for them
    would be the same figure only by accident."""
    # 40 + 40 + 32 — the three hourly people. ⚠️ The salaried person has 36
    # REG hours in the import and contributes NONE of them, because the
    # workbook prints `s` in that cell and a cell with `s` in it holds no
    # number. 148 would be the answer if they were counted.
    assert D(sheet["totals"]["reg_hrs"]) == D("112")


def test_every_column_the_workbook_has_is_present_even_when_empty(sheet):
    """James: *"Columns that are empty for the whole week are still shown, as
    in the workbook."* ⚠️ A column that vanished when it happened to be zero
    would make Susan check whether she had missed something."""
    keys = [c["key"] for c in sheet["columns"]]
    assert keys == [k for k, _ in COLUMNS]
    for empty in ("bereavement_hrs", "winter_hrs", "vac_amt", "vac_hrs"):
        assert empty in keys
        assert D(sheet["totals"][empty]) == 0


def test_ny_covid_and_wks_pay_are_gone_entirely(sheet):
    """⚠️ **REMOVED, NOT MARKED UNANSWERED.** They were carried as open
    questions on the page until James ruled on 2026-12-16: *"ignore both.
    Remove them from the sheet and the page entirely; no 'unanswered' note."*

    The week line still HAS an `ny_covid_hrs` and a `weeks_pay` column.
    Nothing fills either and nothing now reads either — which is the point:
    a "not produced" line for a column nobody wants reads as unfinished work.
    """
    keys = [c["key"] for c in sheet["columns"]]
    assert "ny_covid_hrs" not in keys
    assert "weeks_pay" not in keys
    assert "open_questions" not in sheet
    assert "stonebucks_amt" not in keys     # retired, ruled earlier


def test_everyone_on_the_roster_gets_a_row(sheet):
    """⚠️ The workbook's own population: it lists people with no hours,
    because Susan still looks for them. A sheet whose length changed week to
    week for unstated reasons would be read as a sheet with somebody missing."""
    assert sheet["row_count"] == len(PEOPLE)


# ── misc dollars ─────────────────────────────────────────────────────────────

def test_a_misc_amount_needs_a_note(client, week_id):
    """⚠️ "$3,500" with nothing beside it is unreadable six weeks later, which
    is when anybody asks."""
    r = client.post(f"{BASE}/weeks/{week_id}/misc",
                    data={"emp_id": "I01", "amount": "3500.00", "note": "  "})
    assert r.status_code == 422
    assert "note" in r.text


def test_a_misc_amount_reaches_the_sheet_and_its_total(client, week_id):
    r = client.post(f"{BASE}/weeks/{week_id}/misc",
                    data={"emp_id": "I01", "amount": "3500.00",
                          "note": "Commission"})
    assert r.status_code == 201, r.text
    got = client.get(f"{BASE}/weeks/{week_id}/input-sheet").json()
    row = next(x for x in got["rows"] if x["file_number"] == "I01")
    assert row["misc_amt"] == "3500.00"
    assert row["misc_note"] == "Commission"
    assert D(got["totals"]["misc_amt"]) == D("3500.00")


def test_changing_it_supersedes_and_leaves_one_live_entry(client, week_id):
    """⚠️ A change supersedes; it does not update. What the sheet said when it
    was printed survives the correction, and a partial unique index forbids
    two live rows — a total that depended on which one a reader summed."""
    from app.database import SessionLocal

    r = client.post(f"{BASE}/weeks/{week_id}/misc",
                    data={"emp_id": "I01", "amount": "3600.00",
                          "note": "Corrected"})
    assert r.status_code == 201, r.text
    db = SessionLocal()
    try:
        live, total = db.execute(text(
            "SELECT count(*) FILTER (WHERE superseded_at IS NULL), count(*) "
            "FROM payroll_week_misc WHERE tenant_id=:t AND emp_id='I01'"),
            {"t": TESTCO_ID}).first()
        assert (live, total) == (1, 2)
    finally:
        db.close()
    got = client.get(f"{BASE}/weeks/{week_id}/input-sheet").json()
    row = next(x for x in got["rows"] if x["file_number"] == "I01")
    assert row["misc_amt"] == "3600.00"


def test_an_hours_re_upload_does_not_destroy_it(client, week_id):
    """⚠️ **THE WHOLE REASON IT IS AN OVERLAY.** `payroll_week_lines` already
    HAS a `misc_amt` column, and writing there looks obviously right:
    `import_week` deletes and re-creates every line for the week, so the
    figure Susan typed would be gone and the sheet would simply print a
    smaller number."""
    r = client.post(f"{BASE}/weeks/upload",
                    files={"file": ("w44b.csv", _csv(), "text/csv")},
                    data={"week_number": 44, "week_end_date": WEEK_END.isoformat(),
                          "format_key": "bridgeable_csv"})
    assert r.status_code in (200, 201), r.text
    wid = r.json()["week"]["id"]
    assert client.post(f"{BASE}/weeks/{wid}/calculate").status_code == 200
    got = client.get(f"{BASE}/weeks/{wid}/input-sheet").json()
    row = next(x for x in got["rows"] if x["file_number"] == "I01")
    assert row["misc_amt"] == "3600.00", (
        "the misc entry did not survive a re-import — which is what writing it "
        "onto the week line would have done")


def test_a_copy_is_recorded_from_the_servers_own_figures(client, week_id):
    """⚠️ The server rebuilds the sheet rather than trusting the page: a client
    posting its own content could freeze anything, and a copy is evidence."""
    r = client.post(f"{BASE}/weeks/{week_id}/input-sheet/copies",
                    data={"left_as": "printed"})
    assert r.status_code == 201, r.text
    assert r.json()["left_as"] == "printed"


# ── the month's dues per member ──────────────────────────────────────────────

def test_the_month_sums_what_the_register_deducted(client, seeded):
    """⚠️ **DEDUCTED, NOT CALCULATED.** The R-115 is filed against money that
    actually left, and our own dues differ from it by the pennies the register
    comparison reports every week."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        emp = db.execute(text(
            "SELECT id FROM payroll_checks WHERE tenant_id=:t AND emp_id='I01'"),
            {"t": TESTCO_ID}).scalar()
        # Two Union lines on one check — a correcting run really does that.
        for amount in ("10.00", "5.00"):
            db.add(PayrollCheckLine(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID, check_id=emp,
                kind="deduction", code="Union", description="Union",
                hours=None, rate=None, amount=D(amount)))
        db.commit()
    finally:
        db.close()

    r = client.get(f"{BASE}/months/2026/11/dues-by-member")
    assert r.status_code == 200, r.text
    body = r.json()
    rows = {m["emp_id"]: m for m in body["members"]}
    # ⚠️ SUMMED, never "the first line".
    assert rows["I01"]["dues"] == "15.00"
    assert body["total_dues"] == "15.00"
    assert body["month_name"] == "November"


def test_a_month_with_nothing_deducted_says_so(client, seeded):
    """An empty month is a real answer, and a different one from an unloaded
    register. Both are stated rather than rendered as a blank table."""
    r = client.get(f"{BASE}/months/2026/1/dues-by-member")
    assert r.status_code == 200
    assert r.json()["member_count"] == 0
    assert r.json()["total_dues"] == "0.00"


def test_a_month_outside_the_calendar_is_refused(client, seeded):
    assert client.get(f"{BASE}/months/2026/13/dues-by-member").status_code == 422


def test_the_month_bounds_come_from_the_calendar(client):
    """⚠️ `calendar.monthrange`, not a 31-day guess — February and the
    thirty-day months would both be wrong, in opposite directions."""
    assert monthly_dues_report.month_bounds(2026, 2) == (
        date(2026, 2, 1), date(2026, 2, 28))
    assert monthly_dues_report.month_bounds(2028, 2)[1] == date(2028, 2, 29)
    assert monthly_dues_report.month_bounds(2026, 11)[1] == date(2026, 11, 30)


def test_a_monthly_copy_is_recorded(client, seeded):
    r = client.post(f"{BASE}/months/2026/11/dues-by-member/copies",
                    data={"left_as": "printed"})
    assert r.status_code == 201, r.text
