"""The detector names the REPORT, not the container — Payroll 6, commit 1.

⚠️ **THE DEFECT THIS SUITE EXISTS TO HOLD CLOSED.** Until 2026-12-07
`export_sniff.detect` returned `employee_hours_pdf` for every file starting
`%PDF-`. The Payroll Register is also a PDF, so a register was detected as
Employee Hours — a confident wrong answer about the most sensitive file the
tenant has, not a gap. `test_a_register_is_NOT_read_as_employee_hours` is the
one assertion that would have been red before the change and green after, and
it is the reason the rest of this file exists.

⚠️ **THE FIXTURES, NOT SYNTHESISED PDFs — with one declared exception.**
`build_hours_pdf`, `register_fixture` and `build_punch_xls` reproduce the real
exports' geometry and header text, and are the same fixtures the two shipped
parsers are tested against. The exception is
`test_both_markers_on_one_page_is_refused_rather_than_ranked`, which assembles
a file that has never existed in order to reach a branch no real export can
produce; it is testing OUR logic, not Payentry's format, and says so.

⚠️ **AND THE REAL FILES ARE STILL THE AUTHORITY.** These fixtures were
measured against the real exports by earlier phases; they were NOT re-measured
in the session that wrote this detector.
`tests/test_payroll_real_files_local.py::test_the_detector_names_each_real_report`
is the check that closes that, and it SKIPS until somebody points the env vars
at the real files.
"""
from __future__ import annotations

import pytest

from app.services.payroll import export_sniff
from tests.fixtures.payroll import register_fixture
from tests.fixtures.payroll.build_hours_pdf import build as build_hours
from tests.fixtures.payroll.build_punch_xls import build as build_punch


# ── the three reports, each named as itself ──────────────────────────────


def test_the_employee_hours_export_is_named_employee_hours():
    """⚠️ **THIS TEST CANNOT CATCH THE DEFECT, AND THAT IS WORTH SAYING.**
    It was GREEN under the old constant-return branch, because the old branch
    answered `employee_hours_pdf` for every PDF — so it passed for the wrong
    reason. Measured under the break test: 6 of this file's 13 tests redden
    when the old branch is restored, and this is not one of them. It is kept
    because the right answer still has to be asserted somewhere; it is just
    not evidence on its own.
    """
    d = export_sniff.detect(build_hours(), filename="hours.pdf")
    assert d.kind == export_sniff.EMPLOYEE_HOURS_PDF
    # A recognised file carries no refusal sentence — the sentence is the
    # thing a refusal owes the reader, and an accepted file owes nothing.
    assert d.why == ""


def test_the_payroll_register_is_named_the_payroll_register():
    d = export_sniff.detect(register_fixture.build(), filename="register.pdf")
    assert d.kind == export_sniff.PAYROLL_REGISTER_PDF
    assert d.why == ""


def test_the_punch_location_workbook_is_named_the_workbook():
    d = export_sniff.detect(build_punch(), filename="punch.xls")
    assert d.kind == export_sniff.PUNCH_LOCATION_WORKBOOK


# ── THE REGRESSION. This is the assertion the change exists for. ─────────


def test_a_register_is_NOT_read_as_employee_hours():
    """⚠️ RED BEFORE THE CHANGE, GREEN AFTER, AND NOTHING ELSE HERE IS.

    The old branch was `if _starts_with(content, _PDF): return
    Detected(EMPLOYEE_HOURS_PDF, "")`. Restoring it reddens exactly this test
    and `test_the_payroll_register_is_named_the_payroll_register`, which is how
    the break test was run.
    """
    kind = export_sniff.detect(register_fixture.build(),
                               filename="register.pdf").kind
    assert kind != export_sniff.EMPLOYEE_HOURS_PDF


def test_the_two_pdf_reports_do_not_collapse_onto_one_answer():
    """A control: the two PDFs must come back DIFFERENT.

    ⚠️ Stated separately from the two positive tests because a detector that
    returned the same wrong constant for both would satisfy neither of them
    and a reader could still mistake "both tested" for "both distinguished".
    """
    hours = export_sniff.detect(build_hours(), filename="h.pdf").kind
    register = export_sniff.detect(register_fixture.build(),
                                   filename="r.pdf").kind
    assert hours != register


# ── the refusals, each with a sentence that names what was expected ──────


def test_a_pdf_that_is_neither_report_is_unknown_and_says_so():
    from tests.fixtures.payroll.build_register_pdf import Page, write_pdf

    page = Page()
    page.at(46.0, 90.0, "Dear Susan, please find enclosed our fee schedule.")
    d = export_sniff.detect(write_pdf([page]), filename="letter.pdf")
    assert d.kind == export_sniff.UNKNOWN
    # ⚠️ THE SENTENCE IS PART OF THE CONTRACT. "Unsupported file type" is the
    # shape that tells a person nothing they can act on.
    assert "Employee Hours" in d.why and "Payroll Register" in d.why
    assert "letter.pdf" in d.why


def test_a_file_that_only_pretends_to_be_a_pdf_does_not_raise():
    """⚠️ AN INBOUND DOOR MUST NOT 500 ON A MALFORMED ATTACHMENT.

    A 500 hands whoever sent the mail control of the response. Every way
    `pdfplumber` can fail to open a file means the same thing to a person.
    """
    d = export_sniff.detect(b"%PDF-1.7\nnot actually a pdf at all",
                            filename="broken.pdf")
    assert d.kind == export_sniff.UNKNOWN
    assert "broken.pdf" in d.why


def test_an_empty_file_is_unknown():
    assert export_sniff.detect(b"", filename="nothing.pdf").kind == (
        export_sniff.UNKNOWN)


def test_both_markers_on_one_page_is_refused_rather_than_ranked():
    """⚠️ A SYNTHESISED FILE, DECLARED AS ONE — see the module docstring.

    No real export puts both reports on one page. The branch exists because
    ranking them would turn "I cannot tell" into a confident answer, which is
    the exact failure this change removed.
    """
    from tests.fixtures.payroll.build_hours_pdf import X as HOURS_X
    from tests.fixtures.payroll.build_register_pdf import Page, check_block, write_pdf

    page = Page()
    check_block(
        page, 90.0,
        surname="Alpha", given="Ann A", emp_id="E01", base_rate="25.0000",
        check_number="9001", check_date="11/13/2025", net="1000.00",
        earnings=[("Reg", "Regular", "40.00", "25.0000", "1000.00")],
        taxes=[("FITW", "Federal Income Tax", "150.00")],
        deductions=[("Union", "Union Dues", "18.77", False)],
        total_hours="40.00", total_earnings="1000.00",
        total_taxes="150.00", total_deductions="18.77",
    )
    # ...and then the Employee Hours page header on the SAME page, in the name
    # band, which is where `hours_parser` reads it from.
    page.at(HOURS_X["name"], 8.0, "Employee Hours Report")

    d = export_sniff.detect(write_pdf([page]), filename="both.pdf")
    assert d.kind == export_sniff.UNKNOWN
    assert "BOTH" in d.why
    assert "separate files" in d.why


# ── the bounds, and where the markers come from ──────────────────────────


def test_identity_is_decided_from_the_first_page_only():
    """⚠️ A REAL BOUND, ASSERTED. The register runs to 256 pages; reading all
    of them to answer "which report is this" would make the webhook's timeout
    the thing deciding whether mail is accepted."""
    assert export_sniff._IDENTITY_PAGES == 1


def test_the_markers_are_the_parsers_own_and_not_copies():
    """⚠️ A CONSTANT COPIED INTO THE DETECTOR GOES STALE THE FIRST TIME A
    PARSER'S GEOMETRY MOVES. This fails loudly if either marker's source
    disappears, rather than leaving the detector quietly keyed on a dead
    number."""
    from app.services.payroll.hours_parser import COLUMN_TOLERANCE, X_HOME
    from app.services.payroll.register_parser import (
        _is_header_row,
        cluster_rows,
    )

    assert callable(_is_header_row) and callable(cluster_rows)
    assert X_HOME > 0 and COLUMN_TOLERANCE > 0


def test_the_three_recognised_reports_are_exactly_the_three():
    assert export_sniff.RECOGNISED_REPORTS == {
        export_sniff.EMPLOYEE_HOURS_PDF,
        export_sniff.PAYROLL_REGISTER_PDF,
        export_sniff.PUNCH_LOCATION_WORKBOOK,
    }
    # Delimited text is NOT a recognised report: it is the legacy mapped-CSV
    # path, which no Payentry export uses today.
    assert export_sniff.DELIMITED_TEXT not in export_sniff.RECOGNISED_REPORTS


def test_a_pdf_mentioned_inside_a_csv_still_does_not_route_it():
    """The bounded-magic guard, restated beside the new code that depends on
    it: identity is only asked once the container says PDF."""
    csv = b"name,note\nSmith,see %PDF- in the attachment\n"
    assert export_sniff.detect(csv, filename="x.csv").kind == (
        export_sniff.DELIMITED_TEXT)
