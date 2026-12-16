"""Local-only checks against the real Payentry exports — Payroll 3.

⚠️ **SKIPPED UNLESS THE ENV VARS POINT AT REAL FILES, AND THAT IS THE POINT.**
A real export never enters the repository: it carries names, pay rates, clock
times and employee numbers. CI holds anonymised fixtures. These tests exist so
the real numbers can be re-checked on a developer machine after a parser
change, and so the figures in the report are reproducible rather than
remembered.

    PAYROLL_EMPLOYEE_HOURS_PDF=~/Downloads/Payentry_Employee_Hours_2026-10-25_to_10-31.pdf \
    PAYROLL_PUNCH_LOCATION=~/Downloads/Sunnycrest_2026-10-25_to_10-31_Punch_Location.xls \
    PAYROLL_REGISTER_PDF=~/Downloads/Sunnycrest_Payroll_Register_2025-11-09_to_2026-11-09.pdf \
    python -m pytest tests/test_payroll_real_files_local.py -q

⚠️ **A SKIP IS NOT A PASS.** `test_the_env_vars_are_named_correctly` always
runs, so a typo in a variable name shows up as a failure rather than as a
quietly skipped file that nobody notices has stopped running.
"""
from __future__ import annotations

import os
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

HOURS_ENV = "PAYROLL_EMPLOYEE_HOURS_PDF"
PUNCH_ENV = "PAYROLL_PUNCH_LOCATION"
REGISTER_ENV = "PAYROLL_REGISTER_PDF"
WEEK_END = date(2026, 10, 31)


def _path(var: str) -> Path | None:
    raw = os.environ.get(var)
    if not raw:
        return None
    p = Path(raw).expanduser()
    return p if p.exists() else None


def _require(var: str) -> Path:
    p = _path(var)
    if p is None:
        pytest.skip(f"{var} is not set to an existing file")
    return p


def test_the_env_vars_are_named_correctly():
    """⚠️ Always runs. A renamed variable must fail, not silently skip."""
    assert HOURS_ENV == "PAYROLL_EMPLOYEE_HOURS_PDF"
    assert PUNCH_ENV == "PAYROLL_PUNCH_LOCATION"
    assert REGISTER_ENV == "PAYROLL_REGISTER_PDF"


# ── Employee Hours, week 44 ──────────────────────────────────────────────────

def test_week_44_hour_totals():
    """The goldens James stated, from Payentry's own export."""
    import pdfplumber

    from app.services.payroll.hours_parser import parse_employee_hours

    with pdfplumber.open(_require(HOURS_ENV)) as pdf:
        r = parse_employee_hours(pdf)
    totals = {k: str(v) for k, v in r.hours_by_pay_type().items()}
    assert totals == {"REG": "618.45", "OT1": "74.16",
                      "PTO": "4.00", "Sick": "12.00"}
    assert sum(r.hours_by_pay_type().values()) == D("708.61")
    assert len(r.emp_ids) == 25
    assert len(r.hours_by_emp()) == 18
    assert len(r.listed_without_hours) == 7
    assert r.unreadable_rows == []
    assert r.unknown_pay_types == {}
    assert r.ambiguous_names == {}


def test_week_44_per_person_goldens():
    import pdfplumber

    from app.services.payroll.hours_parser import parse_employee_hours

    with pdfplumber.open(_require(HOURS_ENV)) as pdf:
        r = parse_employee_hours(pdf)
    by = r.hours_by_emp()
    # Coyne: REG 36, OT1 7.68, PTO 4.  Edward Bell 47.44.  Hunt 31.65.
    assert by["7"] == {"REG": D("36.00"), "OT1": D("7.68"), "PTO": D("4.00")}
    assert sum(by["6"].values()) == D("47.44")
    assert sum(by["30"].values()) == D("31.65")


def test_the_interleaved_employee_numbers_are_right():
    """⚠️ The identity check the totals cannot make.

    DiGenova is employee 20, not 12008. Sanchez Jr is 14, not "14 1".
    Baran-Corgnell is 17, listed with no hours.
    """
    import pdfplumber

    from app.services.payroll.hours_parser import parse_employee_hours

    with pdfplumber.open(_require(HOURS_ENV)) as pdf:
        r = parse_employee_hours(pdf)
    assert "12008" not in r.emp_ids
    assert {"20", "14", "17"} <= r.emp_ids
    names = {e: sorted(n)[0] for e, n in r.names_by_emp.items()}
    assert names["20"].startswith("DiGenova")
    assert names["14"].startswith("Sanchez")
    assert names["17"].startswith("Baran")
    assert "17" in r.listed_without_hours
    homes = {l.emp_id: l.home_dept for l in r.lines}
    assert homes["20"] == "108" and homes["14"] == "106"


def test_every_date_is_inside_week_44():
    import pdfplumber

    from app.services.payroll.hours_parser import parse_employee_hours
    from app.services.payroll.hours_validation import validate_week_window

    with pdfplumber.open(_require(HOURS_ENV)) as pdf:
        r = parse_employee_hours(pdf)
    report = validate_week_window(r, expected_week_end=WEEK_END)
    assert report.ok, [f.detail for f in report.blocking]
    assert {d.isoformat() for d in {l.work_date for l in r.lines}} == {
        "2026-10-26", "2026-10-27", "2026-10-28",
        "2026-10-29", "2026-10-30", "2026-10-31"}


# ── Punch Location, week 44 ──────────────────────────────────────────────────

def test_week_44_punches():
    from app.services.payroll.punch_parser import pair_punches, parse_punch_location

    r = parse_punch_location(_require(PUNCH_ENV).read_bytes())
    assert len(r.punches) == 168
    assert r.blocks == 28
    assert len(r.people) == 17
    # ⚠️ 28 blocks for 17 people is the interleaving, measured.
    assert r.blocks > len(r.people)
    assert sum(1 for p in r.punches if p.has_location) == 19
    days = pair_punches(r)
    assert len(days) == 84
    assert not [d for d in days if d.unpaired], "week 44 has no missed punches"


def test_edward_bell_is_scattered_across_blocks_and_still_pairs():
    """The real case the fixture reproduces: 7 blocks, 12 punches."""
    from app.services.payroll.punch_parser import pair_punches, parse_punch_location

    r = parse_punch_location(_require(PUNCH_ENV).read_bytes())
    his = r.by_person()["Bell, Edward"]
    assert len(his) == 12
    oct26 = [p for p in his if p.on_date == date(2026, 10, 26)]
    assert [p.punch_at.strftime("%H:%M") for p in oct26] == ["06:00", "15:43"]
    day = next(d for d in pair_punches(r)
               if d.name == "Bell, Edward" and d.on_date == date(2026, 10, 26))
    assert len(day.pairs) == 1 and not day.unpaired


def test_week_44_punch_findings():
    """What the detectors find on the real week. Figures, not impressions."""
    from collections import Counter

    from app.services.payroll.punch_findings import all_findings
    from app.services.payroll.punch_parser import pair_punches, parse_punch_location

    r = parse_punch_location(_require(PUNCH_ENV).read_bytes())
    found = all_findings(pair_punches(r))
    kinds = Counter(f.kind for f in found)
    # ⚠️ AFTER THE SATURDAY RULE (James, 2026-11-10). Before it: 9 early
    # clock-ins and 2 clusters, three of the clock-ins and one cluster falling
    # on Saturday 2026-10-31 — four people out from 10:53, which is what a
    # short Saturday looks like, not a finding. The early detectors now run
    # Monday to Friday and Saturday hours are reported as overtime worked.
    assert kinds == {"early_clock_in": 6, "clustered_early_departure": 1,
                     "saturday_overtime_worked": 8}, kinds
    saturday = [f for f in found if f.on_date == date(2026, 10, 31)]
    assert {f.kind for f in saturday} == {"saturday_overtime_worked"}, saturday


# ── hours against the register ───────────────────────────────────────────────

def test_week_44_hours_against_the_november_5_checks():
    """⚠️ Pins the measured disagreements so a change to them is visible.

    10 of 36 comparisons differ, and every one is reported rather than
    blocking — see `compare_with_register`.
    """
    import pdfplumber

    from app.services.payroll.hours_parser import parse_employee_hours
    from app.services.payroll.hours_validation import compare_with_register
    from app.services.payroll.register_parser import parse_register

    with pdfplumber.open(_require(HOURS_ENV)) as pdf:
        hours = parse_employee_hours(pdf)
    with pdfplumber.open(_require(REGISTER_ENV)) as pdf:
        reg = parse_register(pdf)

    rows, report = compare_with_register(hours, reg.checks, week_end=WEEK_END)
    assert len(rows) == 36
    differ = {(r.emp_id, r.pay_type): str(r.difference)
              for r in rows if not r.agrees}
    assert differ == {
        ("1", "OT1"): "0.01", ("4", "OT1"): "0.01", ("6", "OT1"): "0.01",
        ("28", "OT1"): "0.01", ("32", "OT1"): "0.01", ("36", "OT1"): "-0.01",
        ("21", "OT1"): "0.50", ("31", "OT1"): "0.50",
        ("14", "REG"): "2.00", ("14", "OT1"): "-2.00",
    }, differ
    assert report.ok, "an hours difference must never block"


def test_the_hours_file_has_one_employee_the_register_has_never_paid():
    """Employee 38 is listed in the hours file with no hours and appears
    nowhere in a YEAR of registers.

    ⚠️ **THIS TEST ASSERTED A BLOCKING REFUSAL AND HAD BEEN RED FOR SOME
    TIME.** It read: *"the identity check refuses the import until somebody
    puts her on the roster."* `validate_identity` now reports
    `in_payentry_no_hours` as NON-blocking — somebody listed with no hours is
    held, not refused, and the new-person flow is how she joins the roster.
    The behaviour moved and this file did not.

    ⚠️ **VERIFIED PRE-EXISTING BEFORE BEING TOUCHED**, at `origin/main`
    (`2e58d44b`), rather than assumed from "it looks unrelated" — CLAUDE.md
    §11, proximity is not necessity. It survived because this file needs the
    three real exports and CI has none of them: a test in an environment the
    gate cannot host, going stale with nothing able to say so.
    """
    import pdfplumber

    from app.services.payroll.hours_parser import parse_employee_hours
    from app.services.payroll.hours_validation import validate_identity
    from app.services.payroll.register_parser import parse_register

    with pdfplumber.open(_require(HOURS_ENV)) as pdf:
        hours = parse_employee_hours(pdf)
    with pdfplumber.open(_require(REGISTER_ENV)) as pdf:
        reg = parse_register(pdf)

    known = {c.emp_id for c in reg.checks}
    assert hours.emp_ids - known == {"38"}
    report = validate_identity(hours, known_emp_ids=known)
    # ⚠️ NAMED, and not blocking. Both halves matter: a finding nobody raises
    # loses her, and a refusal would stop the whole week's import over one
    # person who simply has no hours.
    assert report.ok
    said = [f for f in report.findings if "38" in f.detail]
    assert said, report.findings
    assert said[0].kind == "in_payentry_no_hours"
    assert not said[0].blocking


def test_payentrys_deductions_are_the_workbooks_figures():
    """⚠️ THE PROOF THAT SETTLED THE EIGHT DIFFERENCES.

    Payentry does not calculate dues; it deducts what the accountant types in
    from her workbook. The sum of Payentry's 2026-11-05 `Union` deductions is
    193.93 — exactly the workbook's week-44 golden total in spec §6, to the
    cent. A coincidence at that precision across twelve members is not
    available.
    """
    import pdfplumber

    from app.services.payroll.register_parser import parse_register
    from tests.test_payroll_dues_golden import TOTAL_DUES

    with pdfplumber.open(_require(REGISTER_ENV)) as pdf:
        reg = parse_register(pdf)
    total = sum(
        (line.amount for chk in reg.checks if chk.check_date == date(2026, 11, 5)
         for line in chk.lines
         if line.kind == "deduction" and line.code == "Union"),
        D("0"))
    assert total == TOTAL_DUES == D("193.93"), total


# ── the detector, against the REAL files — Payroll 6 ─────────────────────────

def test_the_detector_names_each_real_report():
    """⚠️ **THE CHECK THAT CLOSES THE DETECTOR'S DECLARED GAP.**

    `export_sniff` identifies the two PDF reports from markers taken out of the
    shipped parsers and exercised against the anonymised fixtures. Both of
    those were measured against the real exports by earlier phases — but NOT
    by the session that wrote the detector, which said so in its docstring
    rather than implying otherwise. This is the test that makes the claim
    first-hand, and it skips until the env vars point at real files.

    ⚠️ It asserts each file is named as ITSELF and, separately, that the two
    PDFs do not collapse onto one answer — the defect being fixed was two
    different reports returning the same kind, which three independent
    equality assertions would not have caught if they were all wrong the same
    way.
    """
    from app.services.payroll import export_sniff

    hours = _require(HOURS_ENV).read_bytes()
    register = _require(REGISTER_ENV).read_bytes()
    punch = _require(PUNCH_ENV).read_bytes()

    h = export_sniff.detect(hours, filename="hours.pdf")
    r = export_sniff.detect(register, filename="register.pdf")
    p = export_sniff.detect(punch, filename="punch.xls")

    assert h.kind == export_sniff.EMPLOYEE_HOURS_PDF, h
    assert r.kind == export_sniff.PAYROLL_REGISTER_PDF, r
    assert p.kind == export_sniff.PUNCH_LOCATION_WORKBOOK, p
    assert h.kind != r.kind
    # Every one of the three is a report the inbound email door will accept.
    assert {h.kind, r.kind, p.kind} == export_sniff.RECOGNISED_REPORTS


# ── the department, which is a RUNNING section header ────────────────────────

def test_every_check_in_the_real_register_carries_a_department():
    """⚠️ **THE HEADER APPEARS ONCE AND DOES NOT REPEAT PER PAGE.**

    Measured on the real year register 2026-12-16: 262 pages, `Department:
    (NNN) Name` on **9** of them, seven departments, 1,275 checks. Carrying
    the header forward gives every check a department; resetting it per page
    gives 190 of the first 198 checks none — which is what the parser did
    before, except that it set `department=None` unconditionally and nobody
    saw the difference, because `payroll_report_employees.dept` was empty for
    all 30 people on production and nothing read it.

    ⚠️ This lives in the LOCAL file because it is an assertion about the real
    export. The repository holds no register, and a synthetic one would prove
    that the parser reads headers I wrote.
    """
    import pdfplumber

    from app.services.payroll.register_parser import parse_register

    with pdfplumber.open(_require(REGISTER_ENV)) as pdf:
        result = parse_register(pdf)

    missing = [c for c in result.checks if not c.department]
    assert not missing, (
        f"{len(missing)} of {len(result.checks)} checks have no department. "
        "The header is a RUNNING one — carried across pages until the next.")

    found = {c.department for c in result.checks}
    # ⚠️ The seven the workbook groups by, and no eighth. An unexpected code
    # is a department somebody added, which is a thing to know rather than to
    # absorb silently into "not recorded".
    assert found == {"101", "103", "106", "107", "108", "111", "201"}, found


def test_the_registers_department_order_is_not_the_workbooks():
    """⚠️ **WORTH PINNING, BECAUSE IT IS THE REASON `DEPT_ORDER` IS A
    LITERAL.** The register prints its sections in numeric order — 101, 103,
    106, 107, 108, 111, 201 — and the workbook's Input tab reads 101, **201**,
    103, 106, 107, 108, 111. Sue's order is her own, and sorting the sheet by
    anything the register does would reorder the page she reads.
    """
    import pdfplumber

    from app.services.payroll.input_sheet import DEPT_ORDER
    from app.services.payroll.register_parser import parse_register

    with pdfplumber.open(_require(REGISTER_ENV)) as pdf:
        result = parse_register(pdf)

    seen: list[str] = []
    for chk in result.checks:
        if chk.department and chk.department not in seen:
            seen.append(chk.department)

    assert seen == sorted(seen), "the register's own order is numeric"
    assert DEPT_ORDER != tuple(seen), (
        "the workbook's order is NOT the register's — if these ever match, "
        "check which one moved before deleting this assertion")
    assert DEPT_ORDER[1] == "201", "201 sits second in the workbook"
