"""`POST /payroll-reports/register/upload` — the register import, end to end.

Three things are asserted, and the first is the one that would hurt most if it
were wrong:

1. **IDEMPOTENCE.** Uploading the same register twice inserts nothing the
   second time. The natural way to use this is to pull a fresh year from
   Payentry and upload it, so overlapping uploads are the NORMAL case — and a
   dues figure that doubled because a register was uploaded twice is the
   failure that matters.
2. **THE DATA SWITCH REFUSES FIRST.** A register is the most sensitive payroll
   file a tenant has. The switch is checked before the bytes are interpreted.
3. **THE REPORT IS STORED, NOT JUST RETURNED.** The anomalies that need a
   person outlive the request that found them.

⚠️ Uploads go as an ADMIN. The endpoint is admin-only for the same reason the
hours upload is, so uploading as anyone else would be refused by the admin gate
(or, on a tenant with area limits seeded, by the area guard) and this file
would be asserting the wrong refusal.
"""
from __future__ import annotations


import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.main import app
from app.models.company import Company
from app.models.payroll_report import PayrollCheck, PayrollCheckLine, PayrollRegisterImport
from app.models.user import User
from tests._payroll_switch import payroll_switch
from tests._tenant import (
    TESTCO_ID,
    drop_company,
    ensure_company,
    make_canonical_tenant_fixture,
)
from tests._two_step import tenant_token
from tests.fixtures.payroll import register_fixture

_canonical_tenant = make_canonical_tenant_fixture()

HEADERS = {"X-Company-Slug": "testco"}
ADMIN_UID = "register-admin"
UPLOAD = "/api/v1/payroll-reports/register/upload"
IMPORTS = "/api/v1/payroll-reports/register/imports"
PEOPLE_STATUS = "/api/v1/payroll-reports/register/people/status"


def H(token):
    """Auth + tenant headers, as `_upload` builds them inline."""
    return {"Authorization": f"Bearer {token}", **HEADERS}


@pytest.fixture(scope="module")
def token():
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        rid = db.execute(text(
            "SELECT id FROM roles WHERE company_id=:c AND slug='admin' LIMIT 1"
        ), {"c": TESTCO_ID}).scalar()
        if rid is None:
            pytest.skip("testco has no 'admin' role")
        db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": ADMIN_UID})
        db.execute(text("DELETE FROM users WHERE id=:u"), {"u": ADMIN_UID})
        db.add(User(id=ADMIN_UID, email=f"{ADMIN_UID}@testco.example.com",
                    hashed_password="not-a-credential", first_name="Register",
                    last_name="Admin", role_id=rid, company_id=TESTCO_ID))
        db.commit()
        yield tenant_token(ADMIN_UID, TESTCO_ID)
    finally:
        db.execute(text("DELETE FROM audit_logs WHERE user_id=:u"), {"u": ADMIN_UID})
        db.execute(text("DELETE FROM users WHERE id=:u"), {"u": ADMIN_UID})
        db.commit()
        db.close()


@pytest.fixture(autouse=True)
def clean_register_rows():
    """No check rows before or after. The idempotence test needs a known start."""
    from app.database import SessionLocal

    def wipe():
        db = SessionLocal()
        try:
            db.query(PayrollCheckLine).filter(
                PayrollCheckLine.tenant_id == TESTCO_ID).delete()
            db.query(PayrollCheck).filter(
                PayrollCheck.tenant_id == TESTCO_ID).delete()
            db.query(PayrollRegisterImport).filter(
                PayrollRegisterImport.tenant_id == TESTCO_ID).delete()
            db.commit()
        finally:
            db.close()

    wipe()
    yield
    wipe()


@pytest.fixture
def switch():
    """Turn the payroll data switch on for a test, and off again after."""
    from app.database import SessionLocal

    # ⚠️ ON FOR THE BODY, AS FOUND AFTERWARDS. This used to REMOVE the key on
    # the way out whatever the tenant held, which left every tenant's switch
    # off and blanked a live note mid-walk-through. See
    # `tests/_payroll_switch.py`.
    with payroll_switch(TESTCO_ID, True):
        yield


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture(scope="module")
def register_bytes():
    return register_fixture.build()


def _upload(client, token, content, filename="register.pdf"):
    return client.post(
        UPLOAD,
        headers={"Authorization": f"Bearer {token}", **HEADERS},
        files={"file": (filename, content, "application/pdf")},
    )


# ── the switch refuses first ─────────────────────────────────────────────────

@pytest.fixture
def switch_off():
    """The switch explicitly OFF for a test that asserts the refusal.

    ⚠️ **THESE TESTS USED TO INHERIT THE OFF STATE RATHER THAN SET IT, AND THAT
    IS WHY THEY WERE GREEN.** Six suites leaked the switch off (see
    `tests/_payroll_switch.py`); fixing the leaks removed the accidental
    guarantee and these assertions failed immediately — against a tenant whose
    switch was ON, a test named "refused while the switch is off" was measuring
    whatever the previous suite happened to leave. A test asserting the behaviour
    of a state now establishes that state.
    """
    with payroll_switch(TESTCO_ID, False):
        yield


def test_upload_is_refused_while_the_data_switch_is_off(
        client, token, register_bytes, switch_off):
    r = _upload(client, token, register_bytes)
    assert r.status_code == 403, f"{r.status_code}: {r.text[:300]}"
    assert r.json()["detail"]["code"] == "payroll_data_disabled"


def test_nothing_is_stored_when_the_switch_refuses(
        client, token, register_bytes, switch_off):
    """⚠️ The refusal is before the bytes are interpreted, not after."""
    from app.database import SessionLocal

    _upload(client, token, register_bytes)
    db = SessionLocal()
    try:
        assert db.query(PayrollCheck).filter(
            PayrollCheck.tenant_id == TESTCO_ID).count() == 0
        assert db.query(PayrollRegisterImport).filter(
            PayrollRegisterImport.tenant_id == TESTCO_ID).count() == 0
    finally:
        db.close()


# ── the happy path ───────────────────────────────────────────────────────────

def test_a_register_imports_its_checks_and_lines(client, token, register_bytes, switch):
    from app.database import SessionLocal

    r = _upload(client, token, register_bytes)
    assert r.status_code == 200, f"{r.status_code}: {r.text[:400]}"
    body = r.json()
    assert body["checks_parsed"] == register_fixture.EXPECTED_CHECKS
    assert body["checks_inserted"] == register_fixture.EXPECTED_CHECKS
    assert body["checks_duplicate"] == 0
    assert body["checks_failed"] == 0
    # ⚠️ Counted, not merely absent — a block-detection change that started
    # swallowing real checks would show up here as a number, not as silence.
    assert body["summary_blocks_skipped"] == register_fixture.EXPECTED_SUMMARY_BLOCKS

    db = SessionLocal()
    try:
        checks = db.query(PayrollCheck).filter(
            PayrollCheck.tenant_id == TESTCO_ID).all()
        assert {c.emp_id for c in checks} == register_fixture.EXPECTED_PEOPLE
        assert {c.person for c in checks} == set(
            register_fixture.EXPECTED_DISPLAY_NAMES.values())
        assert all(c.lines for c in checks), "a check with no lines is a parse fault"
    finally:
        db.close()


def test_a_negative_deduction_survives_the_round_trip(client, token, register_bytes, switch):
    """⚠️ Stored negative, read back negative.

    A reimbursement is printed as a NEGATIVE deduction. `abs()` anywhere on the
    way in or out would overstate total deductions by twice the amount and
    break the agreement with the printed total that validates the parse.
    """
    from app.database import SessionLocal
    from decimal import Decimal

    assert _upload(client, token, register_bytes).status_code == 200
    db = SessionLocal()
    try:
        line = (db.query(PayrollCheckLine)
                .filter(PayrollCheckLine.tenant_id == TESTCO_ID,
                        PayrollCheckLine.code == "CellReimb")
                .one())
        assert line.amount == Decimal("-20.00")
    finally:
        db.close()


def test_the_import_report_is_stored_and_not_only_returned(client, token,
                                                           register_bytes, switch):
    """The anomalies that need a person outlive the request that found them."""
    from app.database import SessionLocal

    body = _upload(client, token, register_bytes).json()
    assert [a["emp_id"] for a in body["report"]["union_salary_anomalies"]] == ["E04"]

    db = SessionLocal()
    try:
        record = db.query(PayrollRegisterImport).filter(
            PayrollRegisterImport.id == body["import_id"]).one()
        assert record.report == body["report"], "the stored report drifted from the response"
        assert [a["emp_id"] for a in record.report["union_salary_anomalies"]] == ["E04"]
        assert record.filename == "register.pdf"
        assert record.uploaded_by_user_id == ADMIN_UID
    finally:
        db.close()


# ── idempotence ──────────────────────────────────────────────────────────────

def test_uploading_the_same_register_twice_inserts_nothing_the_second_time(
        client, token, register_bytes, switch):
    """⚠️ THE ONE THAT MATTERS.

    Pulling a fresh year and uploading it is the intended workflow, so an
    overlapping upload is normal. If this were wrong every dues figure for the
    overlap would double, and the report would look entirely plausible.
    """
    from app.database import SessionLocal

    first = _upload(client, token, register_bytes).json()
    second = _upload(client, token, register_bytes).json()

    assert first["checks_inserted"] == register_fixture.EXPECTED_CHECKS
    assert second["checks_inserted"] == 0
    assert second["checks_duplicate"] == register_fixture.EXPECTED_CHECKS

    db = SessionLocal()
    try:
        assert db.query(PayrollCheck).filter(
            PayrollCheck.tenant_id == TESTCO_ID
        ).count() == register_fixture.EXPECTED_CHECKS
        # And no orphaned lines from a half-written second pass.
        assert db.query(PayrollCheckLine).filter(
            PayrollCheckLine.tenant_id == TESTCO_ID,
            PayrollCheckLine.code == "CellReimb",
        ).count() == 1
    finally:
        db.close()


def test_the_report_counts_DISTINCT_PEOPLE_not_checks(client, token,
                                                      register_bytes, switch):
    """The figure the payroll setup page reports as "N checks for M people".

    ⚠️ **IT IS NOT A SECOND NAME FOR THE CHECK COUNT, AND THE FIXTURE CANNOT
    PROVE THAT ON ITS OWN.** Five checks for five people here, so `employees`
    and `checks_inserted` are the same number and an implementation returning
    either would pass this assertion alone. The duplicate test below is the
    discriminator: on a re-upload `checks_inserted` falls to 0 while the file
    still accounts for the same five people.
    """
    body = _upload(client, token, register_bytes).json()
    assert body["report"]["employees"] == len(register_fixture.EXPECTED_PEOPLE)


def test_the_people_count_survives_a_re_upload_that_inserts_nothing(
        client, token, register_bytes, switch):
    """⚠️ THE ONE THAT MAKES THE FIGURE ABOVE MEAN ANYTHING.

    An administrator re-running step 2 of the setup page must not be told the
    register covers "0 people" — it covers the whole roster whether or not it
    wrote a row. Counting only the inserted side would say zero, and zero would
    read as "this file was empty".
    """
    _upload(client, token, register_bytes)
    second = _upload(client, token, register_bytes).json()

    assert second["checks_inserted"] == 0
    assert second["checks_duplicate"] == register_fixture.EXPECTED_CHECKS
    assert second["report"]["employees"] == len(register_fixture.EXPECTED_PEOPLE)


# ── the import log: so a client that lost the response can CHECK ────────────
#
# ⚠️ ADDED 2026-11-17 BECAUSE A PAGE WAS GUESSING. The payroll setup page told
# an administrator "nothing has been changed" after an upload whose response it
# never received — a claim it could not make. There was no endpoint that could
# answer "did my import land?", so there was nothing for it to ask.


def test_the_import_log_is_empty_before_anything_is_uploaded(client, token):
    """⚠️ A POSITIVE CONTROL ON THE EMPTY CASE, and it is the case that matters.

    The page uses an ABSENCE from this log to tell James "nothing was saved, it
    is safe to try again". If this endpoint answered emptily for some unrelated
    reason — wrong tenant filter, a 403 swallowed by a client — that advice
    would be wrong in the dangerous direction.
    """
    r = client.get(IMPORTS, headers=H(token))
    assert r.status_code == 200, r.text[:200]
    assert r.json() == {"imports": [], "count": 0}


def test_an_upload_appears_in_the_log_with_its_counts(client, token,
                                                     register_bytes, switch):
    posted = _upload(client, token, register_bytes).json()
    r = client.get(IMPORTS, headers=H(token))
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1
    row = body["imports"][0]
    assert row["import_id"] == posted["import_id"]
    assert row["filename"] == "register.pdf"
    assert row["checks_inserted"] == register_fixture.EXPECTED_CHECKS
    assert row["pages"] == posted["pages"]
    # The stored report travels too, so a client that lost the upload response
    # can still show the findings rather than only the counts.
    assert row["report"]["employees"] == len(register_fixture.EXPECTED_PEOPLE)


def test_the_log_is_newest_first(client, token, register_bytes, switch):
    _upload(client, token, register_bytes, filename="first.pdf")
    _upload(client, token, register_bytes, filename="second.pdf")
    names = [i["filename"] for i in client.get(IMPORTS, headers=H(token)).json()["imports"]]
    assert names[:2] == ["second.pdf", "first.pdf"], names


def test_the_log_requires_the_payroll_read_permission(client, register_bytes):
    """Unauthenticated is refused. The log names files and counts, and an
    unauthenticated reader has no business with either."""
    r = client.get(IMPORTS, headers=HEADERS)
    assert r.status_code in (401, 403), r.status_code


def test_the_log_NEVER_shows_another_tenant_s_imports(client, token):
    """⚠️ **THE CROSS-TENANT GUARD, AND IT WAS MISSING UNTIL BREAK-TESTED.**

    When this endpoint was first written the three tests above all passed with
    the `tenant_id` filter DELETED — so there was no guard at all on a read
    that names payroll files and their check counts. The ordering test fired on
    its break; this one had no break to fire on, because the local database's
    other tenants hold no imports.

    A second tenant with a register import of its own is therefore CREATED
    here, which is the only way the assertion can discriminate. Without it the
    test would be the shape CLAUDE.md §11 names: green, in contact with
    nothing.
    """
    from app.database import SessionLocal

    other_id = "register-isolation-co"
    created = False
    db = SessionLocal()
    try:
        created = ensure_company(db, company_id=other_id,
                                 slug="register-isolation-co",
                                 name="Register Isolation Co")
        if not created:
            pytest.skip("could not create an isolated second tenant")
        db.add(PayrollRegisterImport(
            tenant_id=other_id, uploaded_by_user_id=None,
            filename="SOMEBODY_ELSES_REGISTER.pdf", pages=1,
            checks_parsed=1, checks_inserted=1, checks_failed=0,
            summary_blocks_skipped=0, report={}))
        db.commit()

        # POSITIVE CONTROL: the row really is there, so an empty answer below
        # cannot be an empty table masquerading as isolation.
        assert db.query(PayrollRegisterImport).filter(
            PayrollRegisterImport.tenant_id == other_id).count() == 1

        body = client.get(IMPORTS, headers=H(token)).json()
        names = [i["filename"] for i in body["imports"]]
        assert "SOMEBODY_ELSES_REGISTER.pdf" not in names, names
        assert body["count"] == 0, body
    finally:
        if created:
            db.query(PayrollRegisterImport).filter(
                PayrollRegisterImport.tenant_id == other_id).delete()
            db.commit()
            drop_company(db, company_id=other_id,
                         child_tables=("payroll_register_imports",))
        db.close()


# ── the roster status: a check that costs less than what it checks ──────────
#
# ⚠️ ADDED 2026-11-17. The reconcile answered **499 after 125 s** in a browser
# and committed 19 s later; the page promised to check what was saved and had
# nothing cheap enough to ask. The first fix proposed was "re-run the dry run
# and see whether `fill` proposals remain" — the SAME call, measured at 153 s.


def test_the_roster_status_is_four_counts_and_a_timestamp(client, token):
    r = client.get(PEOPLE_STATUS, headers=H(token))
    assert r.status_code == 200, r.text[:200]
    body = r.json()
    assert set(body) == {"employees", "with_display_name", "union_members",
                         "last_reconciled_at"}
    # Shapes, not values — the counts depend on whatever this tenant holds.
    assert isinstance(body["employees"], int)
    assert isinstance(body["with_display_name"], int)
    assert isinstance(body["union_members"], int)


def test_the_roster_status_requires_a_signed_in_caller(client):
    r = client.get(PEOPLE_STATUS, headers=HEADERS)
    assert r.status_code in (401, 403), r.status_code


def test_the_roster_status_is_cheap(client, token):
    """⚠️ **THE POINT OF THE ENDPOINT, ASSERTED AS A QUERY COUNT.**

    It exists only because the obvious check was the thing that timed out. An
    implementation that grew a per-check loop would be useless for its one job
    and would look fine in every other test, so the cost is pinned here.

    Four counts and one audit lookup. The ceiling is deliberately loose — this
    guards against an N+1, not against one extra index scan.
    """
    from app.database import engine
    from sqlalchemy import event

    seen = []

    def before(conn, cur, stmt, params, ctx, many):
        seen.append(stmt)

    event.listen(engine, "before_cursor_execute", before)
    try:
        r = client.get(PEOPLE_STATUS, headers=H(token))
    finally:
        event.remove(engine, "before_cursor_execute", before)
    assert r.status_code == 200
    # POSITIVE CONTROL: the instrument saw something, so a low count below is
    # not an instrument that never fired.
    assert len(seen) > 0, "the query counter captured nothing"
    assert len(seen) <= 12, f"{len(seen)} statements for four counts:\n" + "\n".join(
        s.split(chr(10))[0][:80] for s in seen)


def test_the_reconcile_does_not_load_lines_one_check_at_a_time(client, token,
                                                               register_bytes,
                                                               switch):
    """⚠️ **THE N+1 THAT MADE THE RECONCILE TAKE TWO MINUTES.**

    Measured against production 2026-11-17, instrumented at the cursor:
    1,275 `payroll_check_lines` SELECTs — one per check — accounting for
    105 s of a 111 s run. Every fact the reconcile derives comes from a
    check's lines, so a lazy relationship means a round trip per check.

    `selectinload` makes it a fixed handful. Asserted as a count rather than a
    duration, because a duration on this hardware would be a flake.
    """
    from sqlalchemy import event

    from app.database import SessionLocal, engine
    from app.services.payroll.register_people import reconcile
    from tests.test_payroll_register_people import DEFAULT_RULES

    _upload(client, token, register_bytes)

    line_queries = []

    def before(conn, cur, stmt, params, ctx, many):
        if "payroll_check_lines" in stmt:
            line_queries.append(stmt)

    db = SessionLocal()
    event.listen(engine, "before_cursor_execute", before)
    try:
        proposals, facts = reconcile(
            db, tenant_id=TESTCO_ID, rules_for_date=lambda when: DEFAULT_RULES)
    finally:
        event.remove(engine, "before_cursor_execute", before)
        db.close()

    # POSITIVE CONTROL FIRST: the reconcile really did read the lines, so a low
    # count is eager loading rather than a reconcile that read nothing.
    assert facts, "the reconcile saw no employees — the count below proves nothing"
    assert len(line_queries) >= 1, "no line query at all; the instrument is blind"
    # One eager load, not one per check.
    assert len(line_queries) <= 3, (
        f"{len(line_queries)} line queries for "
        f"{register_fixture.EXPECTED_CHECKS} checks — the N+1 is back"
    )


def test_the_duplicate_count_is_not_simply_always_zero(client, token,
                                                       register_bytes, switch):
    """⚠️ A positive control on the test above.

    `checks_inserted == 0` on a second upload would also be true if the import
    silently did nothing at all — if the parse broke, or the switch flipped, or
    the file were unreadable. This pins the FIRST upload to a non-zero insert
    and the SECOND to a non-zero duplicate count, so "nothing happened twice"
    cannot pass as idempotence.
    """
    first = _upload(client, token, register_bytes).json()
    second = _upload(client, token, register_bytes).json()
    assert first["checks_inserted"] > 0
    assert second["checks_duplicate"] > 0
    assert first["checks_inserted"] == second["checks_duplicate"]


# ── refusals ─────────────────────────────────────────────────────────────────

def test_a_file_that_is_not_a_register_is_refused_with_422(client, token, switch):
    """Well-formed request, stated refusal — not a 500."""
    r = _upload(client, token, b"%PDF-1.4\nnot a register\n", filename="wrong.pdf")
    assert r.status_code == 422, f"{r.status_code}: {r.text[:300]}"


def test_an_empty_file_is_refused(client, token, switch):
    r = _upload(client, token, b"", filename="empty.pdf")
    assert r.status_code == 422


def test_an_unauthenticated_upload_is_refused(client, register_bytes):
    r = client.post(UPLOAD, headers=HEADERS,
                    files={"file": ("r.pdf", register_bytes, "application/pdf")})
    assert r.status_code in (401, 403), f"{r.status_code}: {r.text[:200]}"


# ── the detector, which this route never called until 2026-12-07 ─────────────
#
# ⚠️ **WHAT WAS ACTUALLY WRONG was not "no detector" but WHICH COMPONENT
# ANSWERED.** `import_register` raised `RegisterParseError` for anything it
# could not read, so a wrong file already produced a 422 and
# `test_a_file_that_is_not_a_register_is_refused_with_422` above was already
# green. The parser was acting as the detector, and its sentence is about
# PARSING ("could not be read as a readable Payroll Register") where the
# reader needs one about ROUTING ("that is the hours report; it goes on the
# week's card"). So these tests assert the SENTENCE and the CODE, not the
# status — the status never changed, which is exactly why this gap survived.

def test_the_hours_report_sent_here_is_named_as_the_hours_report(
        client, token, switch):
    from tests.fixtures.payroll.build_hours_pdf import build as build_hours

    r = _upload(client, token, build_hours(), filename="hours.pdf")
    assert r.status_code == 422, r.text[:300]
    detail = r.json()["detail"]
    assert detail["code"] == "register_not_recognised", detail
    assert "Employee Hours" in detail["message"]
    # It must say where the file DOES go. A refusal that names only what is
    # wrong leaves her holding a file and no next step.
    assert "week" in detail["message"].lower()
    assert "hours.pdf" in detail["message"]


def test_the_punch_workbook_sent_here_is_named_as_the_punch_workbook(
        client, token, switch):
    from tests.fixtures.payroll.build_punch_xls import build as build_punch

    r = _upload(client, token, build_punch(), filename="punch.xls")
    assert r.status_code == 422, r.text[:300]
    detail = r.json()["detail"]
    assert detail["code"] == "register_not_recognised", detail
    assert "Punch Location" in detail["message"]


def test_an_unreadable_pdf_is_refused_by_the_detector_not_the_parser(
        client, token, switch):
    """⚠️ THE CODE IS THE EVIDENCE OF WHICH COMPONENT ANSWERED.

    `register_not_recognised` can only come from the detector branch;
    `RegisterParseError` reaches the client as a bare string detail with no
    code at all. Asserting the code is how this test distinguishes the two,
    where asserting 422 cannot.
    """
    r = _upload(client, token, b"%PDF-1.4\nnot a register\n",
                filename="wrong.pdf")
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert isinstance(detail, dict) and detail["code"] == (
        "register_not_recognised"), detail


def test_a_real_register_still_imports_after_the_detector_was_added(
        client, token, register_bytes, switch):
    """The control. A guard that refuses everything also passes every refusal
    test in this section, so the accepted case is asserted beside them."""
    r = _upload(client, token, register_bytes)
    assert r.status_code == 200, r.text[:300]
    assert r.json()["checks_inserted"] > 0


def test_the_switch_is_still_answered_before_the_bytes_are_identified(
        client, token, switch_off):
    """⚠️ ORDER MATTERS AND IS ASSERTED. Identifying a report is already
    interpreting the file; a tenant that may not hold payroll data must be
    refused before that happens. With the detector placed first, this returns
    `register_not_recognised` for a switched-off tenant and the switch's own
    refusal would never be reached."""
    from tests.fixtures.payroll.build_hours_pdf import build as build_hours

    r = _upload(client, token, build_hours(), filename="hours.pdf")
    assert r.status_code == 403, f"{r.status_code}: {r.text[:200]}"


# ── the FILE-level duplicate, which this path could not report — r240 ───────

def test_a_first_upload_is_not_a_duplicate_of_anything(
        client, token, register_bytes, switch):
    r = _upload(client, token, register_bytes)
    assert r.status_code == 200, r.text[:300]
    assert r.json()["duplicate_of"] is None


def test_the_same_file_again_names_the_earlier_import(
        client, token, register_bytes, switch):
    """⚠️ **THE CHECK COUNT COULD NOT ANSWER THIS.**
    `checks_duplicate` is already non-zero on a re-upload, but it is about
    CHECKS: it is equally non-zero for a different file covering an
    overlapping date range. Only the digest can say "these are the same
    bytes".
    """
    first = _upload(client, token, register_bytes).json()
    second = _upload(client, token, register_bytes).json()
    assert second["duplicate_of"] == first["import_id"]
    # ...and it is still a different import row. The file being a duplicate
    # does not make the act of importing one.
    assert second["import_id"] != first["import_id"]


def test_a_duplicate_file_is_still_imported_and_still_writes_rates(
        client, token, register_bytes, switch):
    """⚠️ **THE PATH A SHORT-CIRCUIT WOULD HAVE SILENTLY DELETED.**

    Re-uploading the same register is how `rates_written` puts pay rates onto
    checks that were loaded before the rate writer existed — James does it
    deliberately, and the response reports that count precisely because such
    an upload inserts zero checks. A `duplicate_of` that skipped the import
    would have removed a working feature while every refusal test above
    stayed green.
    """
    _upload(client, token, register_bytes)
    second = _upload(client, token, register_bytes).json()

    assert second["duplicate_of"] is not None
    # It did the work: the file was parsed, every check was seen again, and
    # none was inserted.
    assert second["checks_parsed"] > 0
    assert second["checks_duplicate"] == second["checks_parsed"]
    assert second["checks_inserted"] == 0

    # ⚠️ **THE RATE WRITER RAN, WHICH IS NOT THE SAME AS "WROTE SOMETHING",
    # AND THE COUNTS HERE ARE ALL ZERO.** Two wrong versions of this
    # assertion preceded this one: `rates_written > 0` (wrong because on a
    # fresh tenant the FIRST upload writes everything) and `unchanged > 0`
    # (wrong because this fixture tenant has no roster rows at all, so no
    # rate is ever written for any of its three people).
    #
    # What IS evidence the writer examined this tenant's checks is
    # `no_roster_row`: it names the employee ids it found on checks and could
    # not match to a roster. A skipped import would report no rates block at
    # all.
    assert "rates" in second["report"], second["report"].keys()
    rates = second["report"]["rates"]
    assert set(rates) >= {"written", "corrected", "unchanged", "no_roster_row"}
    assert rates["no_roster_row"], rates


def test_a_different_register_file_is_not_a_duplicate(
        client, token, register_bytes, switch):
    """A control. A `duplicate_of` that were always non-null after the first
    upload would satisfy the test above and be wrong."""
    _upload(client, token, register_bytes)
    # Same report, one byte of trailing whitespace different — a different
    # file by digest, and still a readable register.
    other = register_bytes + b"\n"
    r = _upload(client, token, other, filename="register-again.pdf")
    assert r.status_code == 200, r.text[:300]
    assert r.json()["duplicate_of"] is None, r.json()


def test_the_digest_is_stored_on_the_row_not_only_returned(
        client, token, register_bytes, switch):
    """A finding that lives only in a response body is one nobody can audit
    later — the same rule the import `report` already follows.

    ⚠️ Read back from the DATABASE, not from the response. The hours upload
    once reported a successful punch load over an empty table because the
    reply counted what the service had ADDED rather than what persisted.
    """
    from app.database import SessionLocal
    from app.models.payroll_report import PayrollRegisterImport

    import_id = _upload(client, token, register_bytes).json()["import_id"]
    db = SessionLocal()
    try:
        row = (db.query(PayrollRegisterImport)
               .filter(PayrollRegisterImport.id == import_id).first())
        assert row is not None
        assert row.file_sha256 and len(row.file_sha256) == 64
    finally:
        db.close()


def test_one_tenant_s_file_is_not_another_tenant_s_duplicate(
        client, token, register_bytes, switch):
    """⚠️ THE INDEX IS (tenant_id, file_sha256) FOR THIS REASON. A digest-only
    lookup would let one tenant's import answer another tenant's question —
    and on a register that is a cross-tenant disclosure of the fact of a
    payroll run.

    ⚠️ **SCOPED TO THIS TENANT, AND THE UNSCOPED VERSION WAS A REAL DEFECT IN
    THE TEST.** It read every row carrying the digest across the whole database
    and asserted the set of tenants had one member. That is a claim about other
    people's data, and it was FALSE for a reason that had nothing to do with
    scoping: `register-backfill-walkthrough.spec.ts` uploads these same
    synthetic bytes into its own tenant, so the two could not both have run
    against one database. James, 2026-12-14: *"each test uses only its own
    company's data. The test should look only at its own company."*

    ⚠️ **AND THE SCOPED FORM IS THE STRONGER CLAIM, NOT A WEAKER ONE.** What
    matters is that a digest lookup WITHIN a tenant answers only that tenant's
    question. Asserting one row here, and that re-uploading reports the
    duplicate, exercises the index's two halves directly — whereas the global
    set-of-tenants assertion passed or failed on whoever else happened to share
    a fixture, which is the opposite of evidence.
    """
    from app.models.payroll_report import PayrollRegisterImport
    from app.services.payroll.hours_import import file_sha256

    first = _upload(client, token, register_bytes).json()["import_id"]
    digest = file_sha256(register_bytes)

    from app.database import SessionLocal
    s = SessionLocal()
    try:
        mine = (s.query(PayrollRegisterImport)
                .filter(PayrollRegisterImport.tenant_id == TESTCO_ID,
                        PayrollRegisterImport.file_sha256 == digest).all())
        # Exactly one row in THIS tenant, and it is the one just uploaded.
        assert len(mine) == 1, [r.id for r in mine]
        assert mine[0].id == first
        assert mine[0].tenant_id == TESTCO_ID
    finally:
        s.close()

    # The other half of the same index: within this tenant the digest is
    # recognised, so a second upload of the same bytes is a duplicate rather
    # than a second import.
    again = _upload(client, token, register_bytes, filename="again.pdf")
    assert again.status_code == 200, again.text[:300]
    assert again.json()["duplicate_of"] == first, again.json()
