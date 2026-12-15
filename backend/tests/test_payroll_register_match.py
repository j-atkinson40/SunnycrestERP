"""The register match, through the endpoint — Payroll 5a close.

⚠️ **THIS FILE EXISTS BECAUSE `explain_dues_difference` HAD TEN CALLERS AND ALL
TEN WERE TESTS.** Enumerated 2026-12-15: the comparison, the cause attribution
and its "only when the recompute lands exactly" discipline were complete,
correct and reachable from nowhere a user could stand. CLAUDE.md §11 names the
shape — complete machinery behind an unprovisioned entrance — and its own test
is *"what produces this system's input in production, and has it ever run?"*
Every assertion here therefore goes **through the route**, never through
`register_match.build` directly: the route is the thing that did not exist.

⚠️ **THE EXPECTED DUES ARE HAND-DERIVED AND SHOWN.** The typed-rate figures
(18.68, 14.29, 16.05) are the literals from `test_payroll_dues_golden.GOLDEN`,
derived from the spec before the engine existed. The derived-rate figures
(18.84, 14.38) are worked below by the same method, and the fact that the
method reproduces the golden table on the typed rates is the control on it.

    E02 at the DERIVED rate (24.54 * 1.5 = 36.81, which is what a NULL
        `ot_rate` means):
          dues_wage  = 40*24.54 + 12.8*36.81 = 981.60 + 471.168 = 1452.768
          dues_hours = 40 + 12.8                                =   52.8
          a = 1452.768 * 0.0145                                 = 21.065136 -> 21.07
          b = (1452.768/52.8) * 0.6461
            = 27.5145454545... * 0.6461                         = 17.777147... -> 17.78
          c = 52.8 * 0.02 = 1.056                               ->  1.06
          dues = min(21.07, 17.78) + 1.06                       = 18.84   (b binds)
        At the workbook's TYPED 35.835 the same arithmetic gives 18.68 — the
        golden row. So a member whose rate is stored NULL and whose check was
        cut from the workbook differs by exactly 0.16, and that difference is
        EXPLAINED.

    E07 at the DERIVED rate (22.34 * 1.5 = 33.51):
          dues_wage  = 32*22.34 + 6.68*33.51 = 714.88 + 223.8468 = 938.7268
          dues_hours = 32 + 6.68                                 =   38.68
          a = 938.7268 * 0.0145                                  = 13.611538... -> 13.61
          b = (938.7268/38.68) * 0.6461                          = 15.680232... -> 15.68
          c = 38.68 * 0.02 = 0.7736                              ->  0.77
          dues = min(13.61, 15.68) + 0.77                        = 14.38   (a binds)
        At the typed 32.535 it is 14.29. The register in this fixture deducts
        **9.99** from E07, which neither rate produces — so the difference is
        reported with NO CAUSE, which is the discipline this whole module turns
        on.

⚠️ **THE REGISTER ROWS ARE WRITTEN DIRECTLY, AND THAT IS A STATED LIMIT.** This
file is about the comparison, not the parse; `test_payroll_register_parser.py`
and `test_payroll_register_upload.py` own the import path, and the local walk
(`test_payroll_real_files_local.py`) drives a real register end to end. What
the direct write buys is exact control over the four states — matches, differs
with a cause, differs without one, and cannot be compared — which a fixture PDF
cannot give without becoming a second answer key.

Uses the canonical `testco` dev tenant. Payroll child rows are swept by the
module fixture.
"""
from __future__ import annotations

import io
import uuid
from datetime import date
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
from app.services.payroll.data_gate import PAYROLL_DATA_ENABLED
from app.services.payroll.register_match import ANSWERS, FINDING_KIND
from app.services.payroll.week_focus import DECISION_OUTCOMES, finding_key
from app.services.payroll.week_findings import TYPED_FROM_WORKBOOK
from tests._payroll_switch import read_switch, write_switch
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

PAYROLL_CHILD_TABLES = (
    "payroll_week_results",
    "payroll_week_lines",
    "payroll_week_decisions",
    "payroll_weeks",
    "payroll_check_lines",
    "payroll_checks",
    "payroll_rates",
    "payroll_rule_sets",
    "payroll_report_employees",
)

_canonical_tenant = make_canonical_tenant_fixture(child_tables=PAYROLL_CHILD_TABLES)

BASE = "/api/v1/payroll-reports"
ACTOR_ID = "payroll-register-match-actor"

WEEK_END = date(2026, 10, 31)
WEEK_NUMBER = 44
CHECK_DATE = date(2026, 11, 5)

#: file number, reg hours, ot hours, reg rate, stored ot_rate (None = derive)
PEOPLE = [
    # Differs, and the workbook's typed 35.835 explains it exactly.
    ("E02", "40", "12.8", "24.54", None),
    # Agrees: the stored rate is the one the check was cut from.
    ("E04", "40", "2",    "24.39", "36.585"),
    # Differs, and nothing tested reproduces it.
    ("E07", "32", "6.68", "22.34", None),
    # Zero hours, so zero dues and no Union line — absent and zero agree.
    ("E09", "0",  "0",    "22.34", None),
    # ⚠️ **THE REAL-WORLD CASE, ADDED AFTER THE WALK.** The register prints an
    # OT rate of exactly 1.5x the Reg rate — which is what it does on all 773
    # checks of the real year register that print both — so the "stale
    # workbook rate" the explainer looks for is the SAME rate we used, and it
    # must decline even though the figures differ. Without this row the suite
    # only ever exercised the synthetic case where the two rates disagree.
    ("E20", "40", "5",    "20.00", None),
]

#: What the register deducted, per person. E09 gets no Union line at all.
DEDUCTED = {"E02": "18.68", "E04": "16.05", "E07": "9.99",
            "E20": "14.00"}

#: What the register PRINTS as the overtime rate — the workbook's typed one,
#: which is the whole mechanism: Payentry pays what the workbook says.
PRINTED_OT = {"E02": "35.835", "E04": "36.585", "E07": "32.535",
              # 20.00 * 1.5 — the same rate a NULL `ot_rate` derives.
              "E20": "30.00"}

#: Somebody the register deducted dues from and we have no week line for.
STRANGER = "E99"
STRANGER_DUES = "12.34"

OURS = {"E02": "18.84", "E04": "16.05", "E07": "14.38", "E09": "0.00",
        # 40*20.00 + 5*30.00 = 950.00 over 45 hours.
        #   a = 950.00 * 0.0145            = 13.775    -> 13.78
        #   b = (950.00/45) * 0.6461
        #     = 21.1111... * 0.6461        = 13.63990... -> 13.64
        #   c = 45 * 0.02                 = 0.90
        #   dues = min(13.78, 13.64) + 0.90                = 14.54   (b binds)
        "E20": "14.54"}


def _csv() -> bytes:
    buf = io.StringIO()
    buf.write("file_number,display_name,dept,reg_hrs,personal_hrs,ot_hrs\n")
    for emp, reg, ot, *_ in PEOPLE:
        buf.write(f"{emp},Member {emp},PRECAST,{reg},0,{ot}\n")
    return buf.getvalue().encode("utf-8")


def _reset(db, tenant_id: str) -> None:
    """This tenant's payroll rows, and only this tenant's.

    Child rows are reached through their parents: `payroll_week_lines` and
    `payroll_week_results` carry no tenant_id of their own.
    """
    db.execute(text(
        "DELETE FROM payroll_week_results WHERE week_id IN "
        "(SELECT id FROM payroll_weeks WHERE tenant_id = :t)"
    ), {"t": tenant_id})
    db.execute(text(
        "DELETE FROM payroll_week_lines WHERE week_id IN "
        "(SELECT id FROM payroll_weeks WHERE tenant_id = :t)"
    ), {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_week_decisions WHERE tenant_id = :t"),
               {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_weeks WHERE tenant_id = :t"), {"t": tenant_id})
    db.execute(text(
        "DELETE FROM payroll_check_lines WHERE check_id IN "
        "(SELECT id FROM payroll_checks WHERE tenant_id = :t)"
    ), {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_checks WHERE tenant_id = :t"), {"t": tenant_id})
    db.execute(text(
        "DELETE FROM payroll_rates WHERE employee_id IN "
        "(SELECT id FROM payroll_report_employees WHERE tenant_id = :t)"
    ), {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_rule_sets WHERE tenant_id = :t"), {"t": tenant_id})
    db.execute(text("DELETE FROM payroll_report_employees WHERE tenant_id = :t"),
               {"t": tenant_id})


def _add_check(db, *, emp_id: str, reg_hours: str, ot_hours: str,
               reg_rate: str, ot_rate: str | None, union: str | None,
               number: str) -> None:
    """One check as the register printed it: Reg, OT, and a Union deduction.

    ⚠️ The OT line carries the rate because that is what the real register
    does — all 774 `earning`/`OT` lines in the year's register carry one,
    measured on production 2026-12-14. That rate is the input the cause
    attribution needs, and a fixture without it would make the explainer
    untestable through the route.
    """
    check = PayrollCheck(
        id=str(uuid.uuid4()), tenant_id=TESTCO_ID, emp_id=emp_id,
        person=f"Member {emp_id}", check_number=number,
        check_date=CHECK_DATE,
    )
    db.add(check)
    db.flush()
    lines = [("earning", "Reg", D(reg_hours), D(reg_rate),
              D(reg_hours) * D(reg_rate))]
    if ot_rate is not None and D(ot_hours) > 0:
        lines.append(("earning", "OT", D(ot_hours), D(ot_rate),
                      D(ot_hours) * D(ot_rate)))
    if union is not None:
        lines.append(("deduction", "Union", None, None, D(union)))
    for kind, code, hours, rate, amount in lines:
        db.add(PayrollCheckLine(
            id=str(uuid.uuid4()), tenant_id=TESTCO_ID, check_id=check.id,
            kind=kind, code=code, description=code, hours=hours, rate=rate,
            amount=amount,
        ))


@pytest.fixture(scope="module")
def seeded():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        _reset(db, TESTCO_ID)
        db.commit()

        role = db.execute(text(
            "SELECT id FROM roles WHERE company_id = :c AND slug = 'admin' LIMIT 1"
        ), {"c": TESTCO_ID}).first()
        if role is None:
            pytest.skip("no 'admin' role in this database — run the role seed")
        if db.get(User, ACTOR_ID) is None:
            db.add(User(
                id=ACTOR_ID, email="register-match@testco.example.com",
                hashed_password="not-a-real-credential-never-used-for-login",
                first_name="Register", last_name="Match",
                role_id=role[0], company_id=TESTCO_ID,
            ))
            db.flush()

        company = db.query(Company).filter(Company.id == TESTCO_ID).first()
        switch_as_found = read_switch(TESTCO_ID)
        company.set_setting(PAYROLL_DATA_ENABLED, True)
        db.commit()

        db.add(PayrollRuleSet(id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                              effective_date=date(2026, 1, 1)))
        for emp, _reg, _ot, reg_rate, ot_rate in PEOPLE:
            e = PayrollReportEmployee(
                id=str(uuid.uuid4()), tenant_id=TESTCO_ID,
                payentry_file_number=emp, display_name=f"Member {emp}",
                dept="PRECAST", is_union_member=True, active=True,
                initiation_fee_due=False,
            )
            db.add(e)
            db.flush()
            db.add(PayrollRate(
                id=str(uuid.uuid4()), employee_id=e.id, reg_rate=D(reg_rate),
                ot_rate=D(ot_rate) if ot_rate is not None else None,
                effective_date=date(2026, 1, 1),
            ))
        db.commit()
        yield {"role_id": role[0]}

        _reset(db, TESTCO_ID)
        # ⚠️ The audit rows go first. `audit_logs.user_id` is FK-constrained to
        # `users.id` and the decision this suite records writes one — so the
        # user delete raised a ForeignKeyViolation and left the row behind for
        # the litter tripwire to find.
        db.execute(text("DELETE FROM audit_logs WHERE user_id = :i"), {"i": ACTOR_ID})
        db.execute(text("DELETE FROM users WHERE id = :i"), {"i": ACTOR_ID})
        write_switch(TESTCO_ID, switch_as_found)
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
        email = "register-match@testco.example.com"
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
    """Hours uploaded and calculated, so `ours` is a STORED figure."""
    r = client.post(
        f"{BASE}/weeks/upload",
        files={"file": ("week44.csv", _csv(), "text/csv")},
        data={"week_number": WEEK_NUMBER, "week_end_date": WEEK_END.isoformat(),
              "format_key": "bridgeable_csv"},
    )
    assert r.status_code in (200, 201), r.text
    wid = r.json()["week"]["id"]
    assert client.post(f"{BASE}/weeks/{wid}/calculate").status_code == 200
    return wid


# ── before the register arrives ──────────────────────────────────────────────

def test_a_week_with_no_register_says_so_rather_than_matching_nothing(
    client, week_id
):
    """⚠️ **AN EMPTY COMPARISON MUST NOT READ AS AGREEMENT.**

    This is the state every week is in until the register is loaded, and it is
    the one a zero-length list would misreport. `imported` is False and the
    sentence says what is missing.
    """
    r = client.get(f"{BASE}/weeks/{week_id}/register-match")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["imported"] is False
    assert body["compared"] == 0
    assert body["differing"] == []
    assert body["incomparable"] == []
    assert "has been imported" in body["sentence"]
    assert CHECK_DATE.isoformat() in body["sentence"]


# ── the register ─────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def with_register(seeded, week_id):
    """The four checks, written after the no-register assertion has run."""
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        for i, (emp, reg, ot, reg_rate, _stored) in enumerate(PEOPLE, start=1):
            _add_check(db, emp_id=emp, reg_hours=reg, ot_hours=ot,
                       reg_rate=reg_rate, ot_rate=PRINTED_OT.get(emp),
                       union=DEDUCTED.get(emp), number=f"100{i}")
        # ⚠️ **TWO UNION LINES ON ONE CHECK**, which a correcting run really
        # does produce. Split 6.17 + 6.17 so the fixture only agrees with
        # STRANGER_DUES if the reader SUMS them; taking whichever row came
        # back would report half.
        _add_check(db, emp_id=STRANGER, reg_hours="40", ot_hours="0",
                   reg_rate="20.00", ot_rate=None, union="6.17",
                   number="1099")
        stranger = db.execute(text(
            "SELECT id FROM payroll_checks WHERE tenant_id = :t AND emp_id = :e"
        ), {"t": TESTCO_ID, "e": STRANGER}).first()
        db.add(PayrollCheckLine(
            id=str(uuid.uuid4()), tenant_id=TESTCO_ID, check_id=stranger[0],
            kind="deduction", code="Union", description="Union",
            hours=None, rate=None, amount=D("6.17"),
        ))
        db.commit()
        yield
    finally:
        db.close()


@pytest.fixture(scope="module")
def match(client, week_id, with_register) -> dict:
    r = client.get(f"{BASE}/weeks/{week_id}/register-match")
    assert r.status_code == 200, r.text
    return r.json()


def test_the_counts_name_the_population_they_came_from(match):
    """`matched` + `differing` == `compared`, and the sentence says both.

    ⚠️ A count with no denominator reads the same whether it covered everybody
    or a third of them (CLAUDE.md §11, "a gate reports its denominator"). Three
    people are comparable here — E02 and E07 differ, E04 agrees, and E09 is
    counted as agreeing because nothing was owed and nothing was taken.
    """
    assert match["imported"] is True
    assert match["matched"] == 2          # E04 and E09
    assert len(match["differing"]) == 3   # E02, E07 and E20
    assert match["compared"] == match["matched"] + len(match["differing"])
    assert "2 of 5 match" in match["sentence"]


def test_matching_members_are_counted_and_not_listed(match):
    """James's wording, and the reason for it.

    Eleven agreeing rows above two disagreeing ones buries the two. There is no
    array of matching members to render — the count is the whole report of them.
    """
    assert "matching" not in match
    listed = {d["emp_id"] for d in match["differing"]}
    assert "E04" not in listed
    assert "E09" not in listed
    assert match["matched"] == 2


def test_the_explained_difference_names_both_rates_and_the_cause(match):
    """E02: ours 18.84 at the derived 36.81, Payentry 18.68 at the typed
    35.835, a difference of 0.16 — and the recompute lands on 18.68 exactly, so
    the cause is claimed."""
    row = next(d for d in match["differing"] if d["emp_id"] == "E02")
    assert row["ours"] == OURS["E02"] == "18.84"
    assert row["payentry"] == "18.68"
    assert row["difference"] == "0.16"
    assert row["cause"] == TYPED_FROM_WORKBOOK
    assert row["workbook_ot_rate"] == "35.8350"
    assert row["current_ot_rate"] == "36.8100"   # same scale as the other
    assert match["explained"] == 1


def test_a_difference_nothing_reproduces_carries_no_cause(match):
    """⚠️ **THE DISCIPLINE THIS MODULE TURNS ON.** E07's deduction of 9.99 is
    produced by neither the stored rate (14.38) nor the printed one (14.29). A
    guessed cause would send Susan to change a rate that was not the problem,
    so the row says the difference and stops."""
    row = next(d for d in match["differing"] if d["emp_id"] == "E07")
    assert row["ours"] == OURS["E07"] == "14.38"
    assert row["payentry"] == "9.99"
    assert row["difference"] == "4.39"
    assert row["cause"] is None
    assert row["workbook_ot_rate"] is None


def test_a_deduction_for_somebody_we_have_no_figure_for_is_said(match):
    """⚠️ Said, never dropped. Silently skipping it would make the counts add
    up to a reassuring lie."""
    gaps = {g["emp_id"]: g for g in match["incomparable"]}
    assert STRANGER in gaps
    assert gaps[STRANGER]["payentry"] == STRANGER_DUES
    assert gaps[STRANGER]["ours"] is None
    assert "no dues figure for them" in gaps[STRANGER]["why"]
    assert "cannot be compared" in match["sentence"]


def test_two_union_lines_on_one_check_are_summed(match):
    """⚠️ A correcting run puts two Union lines on one check. Reading the first
    would quietly halve the comparison — and 6.17 against 12.34 is exactly the
    shape of a difference somebody would spend an afternoon on."""
    gaps = {g["emp_id"]: g for g in match["incomparable"]}
    assert gaps[STRANGER]["payentry"] == STRANGER_DUES == "12.34"


def test_the_served_findings_carry_the_one_owned_wording(match):
    """The lines come from `dues_cause_findings`, not from a second copy.

    Two places writing the same sentence would disagree the first time either
    changed, on the sentence that tells Susan what to do about a rate.
    """
    lines = {f["emp_ids"][0]: f for f in match["findings"]}
    assert set(lines) == {"E02", "E07", "E20"}
    assert lines["E02"]["cause"] == TYPED_FROM_WORKBOOK
    assert "$35.8350" in lines["E02"]["line"]
    assert lines["E07"]["cause"] is None
    assert "Unexplained" in lines["E07"]["line"]
    assert all(f["kind"] == FINDING_KIND for f in match["findings"])


def test_a_register_printing_1_5x_cannot_claim_the_workbook_cause(match):
    """⚠️ **THE CASE THE REAL REGISTER ACTUALLY PRESENTS, and the reason this
    test exists rather than the synthetic one above it.**

    Measured 2026-12-15 over the real year register: of 773 checks printing
    both a Reg and an OT rate, **0** print an OT rate that is not exactly 1.5x
    the Reg rate. So the rate the register prints is the rate we already used,
    and the difference is reported with no cause at all — which is right, and
    is why the screen says "doesn't match" on every real difference so far.

    E20 differs by 0.54 and carries a printed rate of 30.00, which is exactly
    1.5 * 20.00.

    ⚠️ **AND A BREAK TEST CORRECTED THIS DOCSTRING'S OWN ACCOUNT OF WHY.** It
    said the null comes from `explain_dues_difference`'s `stale_ot_rate ==
    current_ot_rate` branch. Removing that branch left this test GREEN: the
    flow then reaches `recompute(stale_ot_rate)`, which with an equal rate
    returns `ours` — and `ours != payentry` is what makes a row differ in the
    first place, so it cannot equal `payentry` and the cause is declined one
    line further down. **The equal-rate branch is a short-circuit that cannot
    change the answer**, which is CLAUDE.md §11's "guard whose protection is
    supplied by a layer beneath it": worth keeping, not load-bearing, and now
    documented as which.

    The break that DOES turn this red is removing both guards at once —
    claiming the cause whenever any rate is printed. Then E20 acquires a cause
    it has no business having, and this assertion fails along with the three
    above it.
    """
    row = next(d for d in match["differing"] if d["emp_id"] == "E20")
    assert row["ours"] == OURS["E20"] == "14.54"
    assert row["payentry"] == "14.00"
    assert row["difference"] == "0.54"
    assert row["cause"] is None
    assert row["workbook_ot_rate"] is None
    # ⚠️ The control: the rate WAS read, and was read as equal — not missing.
    # A null cause from an absent rate and a null cause from an equal one are
    # different findings, and only one of them means "the mechanism does not
    # apply here".
    assert row["current_ot_rate"] == "30.0000"


# ── the answers ──────────────────────────────────────────────────────────────

def test_the_three_answers_are_the_5a_briefs(match):
    assert [a["label"] for a in match["answers"]] == [
        "Catch up next week", "Payentry is right", "Ask HR One",
    ]


def test_every_answer_id_is_a_declared_outcome():
    """⚠️ **A DRIFT GUARD ON TWO PLACES THAT KNOW THE SAME NAMES.**

    `POST /weeks/{id}/decisions` validates the outcome against
    `DECISION_OUTCOMES`. An answer served here whose id is not in that set is a
    button that 400s when pressed — which looks exactly like a working button
    until somebody presses it.
    """
    ids = {a["id"] for a in ANSWERS}
    missing = sorted(ids - set(DECISION_OUTCOMES))
    assert not missing, (
        f"these answers are served but are not declared outcomes: {missing}. "
        "Add them to week_focus.DECISION_OUTCOMES or the answer cannot be "
        "recorded."
    )


def test_an_answer_can_be_recorded_against_the_difference_it_belongs_to(
    client, week_id, match
):
    """The end transition. A bounded decision with no way to end it is not one.

    The key is the one the endpoint served, so the answer lands on the finding
    the row is about rather than on a key the page assembled.
    """
    row = next(d for d in match["differing"] if d["emp_id"] == "E02")
    assert row["finding_key"] == finding_key(FINDING_KIND, emp_id="E02")
    r = client.post(
        f"{BASE}/weeks/{week_id}/decisions",
        data={"finding_key": row["finding_key"], "outcome": "catch_up",
              "note": "Catch up next week"},
    )
    assert r.status_code == 201, r.text

    focus = client.get(f"{BASE}/weeks/{week_id}/focus")
    assert focus.status_code == 200
    stored = {d["finding_key"]: d for d in focus.json()["decisions"]}
    assert stored[row["finding_key"]]["outcome"] == "catch_up"
    assert focus.json()["decision_outcomes"]["catch_up"]


def test_an_undeclared_answer_is_refused(client, week_id):
    """⚠️ The positive control on the guard above: the edge really does
    validate, so the drift test is checking something that can fail."""
    r = client.post(
        f"{BASE}/weeks/{week_id}/decisions",
        data={"finding_key": finding_key(FINDING_KIND, emp_id="E07"),
              "outcome": "catch_up_next_week", "note": "wrong id"},
    )
    assert r.status_code == 422, r.text
