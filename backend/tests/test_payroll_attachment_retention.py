"""How long payroll attachment bytes live — the three states.

⚠️ **ONE RULE, THREE STATES — James, 2026-12-07:**

    accepted, not yet parsed   kept until parsed. NEVER swept.
    parsed and verified        bytes deleted. Hash, rows and record kept.
    refused or unparseable     kept 14 days for retry, then deleted and logged.

⚠️ **THE MIDDLE STATE IS WHAT THIS FILE IS REALLY FOR.** Phase 1 is the door
and has no parser, so every accepted file is waiting. A sweep written as
"anything older than fourteen days" would delete the first real Payentry
emails and report a clean run doing it.
`test_a_waiting_file_survives_day_fifteen` is the one that would catch that,
and it is the reason the clock here is frozen rather than mocked around.

⚠️ **`tick=True` ON EVERY FREEZE.** A hard freeze gives every row created
inside it the same timestamp, which broke an ordering assertion in
`test_outgoing_copies` on 2026-12-07. The DATE is what these tests pin.
"""
from __future__ import annotations

import os
import uuid

import pytest
from cryptography.fernet import Fernet
from freezegun import freeze_time

from app.models.payroll_inbound import (
    InboundPayrollMessage,
    PayrollInboundAttachment,
)
from app.services.payroll import inbound_retention, inbound_storage
from tests._tenant import TESTCO_ID, make_canonical_tenant_fixture

_canonical_tenant = make_canonical_tenant_fixture()

#: The day everything is held on, and the two days that matter after it.
HELD_ON = "2026-12-07"
DAY_13 = "2026-12-20"        # inside the window
DAY_15 = "2026-12-22"        # past it
DAY_200 = "2027-06-25"       # long past it


@pytest.fixture(autouse=True)
def at_rest_key():
    """⚠️ Without it the door refuses rather than writing plaintext, so the
    key is part of the fixture exactly as the webhook secret is."""
    before = os.environ.get("CREDENTIAL_ENCRYPTION_KEY")
    os.environ["CREDENTIAL_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    inbound_storage.reset_key_cache()
    yield
    if before is None:
        os.environ.pop("CREDENTIAL_ENCRYPTION_KEY", None)
    else:
        os.environ["CREDENTIAL_ENCRYPTION_KEY"] = before
    inbound_storage.reset_key_cache()


class _Bucket:
    """An in-memory stand-in for R2 that can say what it still holds."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}

    def put(self, key, content, content_type):
        self.objects[key] = content

    def get(self, key):
        return self.objects[key]

    def delete(self, key):
        self.objects.pop(key, None)


@pytest.fixture
def bucket():
    b = _Bucket()
    # ⚠️ All three, including delete. Until 2026-12-07 `discard` bypassed
    # the seam entirely, so a "deleted" test could pass while the object
    # stayed in the bucket.
    inbound_storage.set_backend(b.put, b.get, b.delete)
    yield b
    inbound_storage.reset_backend()


@pytest.fixture
def db():
    from app.database import SessionLocal

    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


@pytest.fixture(autouse=True)
def clean():
    from app.database import SessionLocal

    def wipe():
        s = SessionLocal()
        try:
            s.query(PayrollInboundAttachment).filter(
                PayrollInboundAttachment.tenant_id == TESTCO_ID).delete()
            s.query(InboundPayrollMessage).filter(
                InboundPayrollMessage.tenant_id == TESTCO_ID).delete()
            s.commit()
        finally:
            s.close()

    wipe()
    yield
    wipe()


def _message(db) -> str:
    row = InboundPayrollMessage(
        id=str(uuid.uuid4()), tenant_id=TESTCO_ID, outcome="accepted",
        reason="", provider_message_id=f"em_{uuid.uuid4().hex[:8]}")
    db.add(row)
    db.flush()
    return row.id


def _hold(db, bucket, *, recognised_as, content=b"%PDF-payroll bytes"):
    """Store bytes and take custody, at HELD_ON."""
    mid = _message(db)
    key = inbound_storage.store(
        tenant_id=TESTCO_ID, message_id=mid, filename="report.pdf",
        content=content, content_type="application/pdf")
    row = inbound_retention.hold(
        db, tenant_id=TESTCO_ID, message_id=mid, filename="report.pdf",
        content_type="application/pdf", content=content,
        sha256=inbound_storage.sha256(content),
        recognised_as=recognised_as, storage_key=key)
    return row, key


# ═══════════════════════════════ state 1 · waiting to be parsed ══════════

def test_an_accepted_file_is_held_with_NO_expiry(db, bucket):
    with freeze_time(HELD_ON, tick=True):
        row, key = _hold(db, bucket, recognised_as="employee_hours_pdf")
    assert row.state == "held_for_import"
    assert row.expires_at is None
    assert key in bucket.objects


def test_a_waiting_file_survives_day_fifteen(db, bucket):
    """⚠️ **THE ONE THAT MATTERS.** Until Phase 2 adds the reader, every
    accepted email sits waiting. A sweep that treated age as the only input
    would delete the first real Payentry reports on day fifteen and report a
    clean run."""
    with freeze_time(HELD_ON, tick=True):
        row, key = _hold(db, bucket, recognised_as="payroll_register_pdf")
        db.commit()

    for day in (DAY_13, DAY_15, DAY_200):
        with freeze_time(day, tick=True):
            result = inbound_retention.sweep(db)
            db.commit()
        assert result.deleted == 0, f"a waiting file was swept on {day}"
        db.refresh(row)
        assert row.state == "held_for_import"
        assert key in bucket.objects, f"its bytes went on {day}"


def test_the_sweep_query_cannot_even_SEE_a_waiting_file(db, bucket):
    """⚠️ Not "the sweep declines to delete it" — it is outside the query.
    `expires_at IS NOT NULL` is the bound, and a `held_for_import` row may not
    carry one (CHECK constraint in r242)."""
    with freeze_time(HELD_ON, tick=True):
        row, _ = _hold(db, bucket, recognised_as="employee_hours_pdf")
        db.commit()
    with freeze_time(DAY_200, tick=True):
        assert row.id not in {r.id for r in inbound_retention.expired_rows(db)}


def test_the_database_REFUSES_to_give_a_waiting_file_an_expiry(db, bucket):
    """The protection is in the schema, so no later edit to the sweep can
    bring these rows into range."""
    from datetime import datetime, timedelta, timezone

    import sqlalchemy.exc

    with freeze_time(HELD_ON, tick=True):
        row, _ = _hold(db, bucket, recognised_as="employee_hours_pdf")
        db.commit()
    row.expires_at = datetime.now(timezone.utc) + timedelta(days=1)
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        db.commit()
    db.rollback()


# ═══════════════════════════════ state 2 · refused / unparseable ═════════

def test_an_unrecognised_file_is_held_for_exactly_fourteen_days(db, bucket):
    with freeze_time(HELD_ON, tick=True):
        row, _ = _hold(db, bucket, recognised_as=None)
    assert row.state == "held_for_retry"
    assert row.expires_at is not None
    assert (row.expires_at - row.held_since).days == 14


def test_it_survives_day_thirteen_and_is_gone_after_day_fifteen(db, bucket):
    with freeze_time(HELD_ON, tick=True):
        row, key = _hold(db, bucket, recognised_as=None)
        db.commit()

    with freeze_time(DAY_13, tick=True):
        assert inbound_retention.sweep(db).deleted == 0
        db.commit()
    db.refresh(row)
    assert row.state == "held_for_retry"
    assert key in bucket.objects, "deleted inside its own retry window"

    with freeze_time(DAY_15, tick=True):
        result = inbound_retention.sweep(db)
        db.commit()
    assert result.deleted == 1
    db.refresh(row)
    assert row.state == "released"
    assert row.release_reason == "expired"
    assert key not in bucket.objects, "the row says released over a live object"


def test_what_is_kept_after_the_bytes_go(db, bucket):
    """⚠️ The row outlives the file: hash, name, what it was, when and why it
    went. That is what makes "have we seen this file" answerable afterwards."""
    with freeze_time(HELD_ON, tick=True):
        row, _ = _hold(db, bucket, recognised_as=None)
        db.commit()
        kept_hash, kept_name = row.sha256, row.filename
    with freeze_time(DAY_15, tick=True):
        inbound_retention.sweep(db)
        db.commit()
    db.refresh(row)
    assert row.sha256 == kept_hash and len(row.sha256) == 64
    assert row.filename == kept_name
    assert row.released_at is not None
    assert row.storage_key is None, (
        "a key that no longer resolves must not look like one that does")


def test_the_sweep_LOGS_what_it_deleted(db, bucket):
    """A deletion with no account of itself is the gap this table closes."""
    with freeze_time(HELD_ON, tick=True):
        row, _ = _hold(db, bucket, recognised_as=None)
        db.commit()
    with freeze_time(DAY_15, tick=True):
        result = inbound_retention.sweep(db)
        db.commit()
    assert len(result.entries) == 1
    entry = result.entries[0]
    assert entry["sha256"] == row.sha256
    assert entry["filename"] == "report.pdf"
    assert entry["tenant_id"] == TESTCO_ID
    assert entry["held_days"] == 15


def test_a_second_sweep_does_not_double_count(db, bucket):
    with freeze_time(HELD_ON, tick=True):
        _hold(db, bucket, recognised_as=None)
        db.commit()
    with freeze_time(DAY_15, tick=True):
        first = inbound_retention.sweep(db)
        db.commit()
        second = inbound_retention.sweep(db)
        db.commit()
    assert (first.deleted, second.deleted) == (1, 0)


# ═══════════════════════════════ state 3 · parsed ════════════════════════

def test_parsing_releases_the_bytes_and_keeps_everything_else(db, bucket):
    content = b"%PDF-the register"
    with freeze_time(HELD_ON, tick=True):
        row, key = _hold(db, bucket, recognised_as="payroll_register_pdf",
                         content=content)
        db.commit()
        released = inbound_retention.release_parsed(
            db, message_id=row.message_id, sha256=row.sha256,
            import_id="imp-1")
        db.commit()
    assert released == 1
    db.refresh(row)
    assert row.state == "released"
    assert row.release_reason == "parsed"
    assert row.import_id == "imp-1"
    assert row.storage_key is None
    assert key not in bucket.objects
    # ⚠️ The hash survives, which is how a later arrival of the same file is
    # recognised as one we have already read.
    assert row.sha256 == inbound_storage.sha256(content)


def test_exactly_one_production_path_releases_a_parsed_file():
    """⚠️ **[REPLACED 2026-12-07 — IT USED TO ASSERT THERE WAS NO CALLER AT
    ALL, AND IT NAMED THE CONDITION FOR ITS OWN REPLACEMENT.]** The Phase 1
    version read:

        `release_parsed` is Phase 2's entrance and has no production caller
        today. If one appears, this fails and the author decides deliberately
        rather than discovering it.

    Phase 2 is that change, and this is the deliberate decision. The guard is
    kept rather than deleted, narrowed from "none" to "exactly one": deleting
    the bytes is the irreversible step in the retention rule, and a SECOND
    path doing it — a cleanup helper, a well-meant retry — is the thing worth
    being told about. One caller, in the importer, after a read that worked.
    """
    import pathlib as _p
    import subprocess

    root = _p.Path(__file__).resolve().parents[1] / "app"
    hits = subprocess.run(
        ["grep", "-rn", "--include=*.py", r"release_parsed(", str(root)],
        capture_output=True, text=True).stdout.strip().splitlines()
    callers = [h for h in hits
               if "inbound_retention.py" not in h and "def " not in h]
    assert len(callers) == 1, callers
    assert "inbound_import.py" in callers[0], callers


def test_that_guard_can_actually_fire():
    """⚠️ A POSITIVE CONTROL. A grep whose pattern matched nothing would
    satisfy `len(callers) == 1` never — but one that matched everything would
    satisfy it only by luck, and a reader cannot tell the two apart from a
    green run. This shows the pattern finds the real call."""
    import pathlib as _p

    src = (_p.Path(__file__).resolve().parents[1]
           / "app" / "services" / "payroll" / "inbound_import.py").read_text()
    assert "release_parsed(" in src


# ═══════════════════════════════ encryption at rest ══════════════════════

def test_the_bucket_never_holds_the_file_itself(db, bucket):
    content = b"%PDF-1.4 Alpha, Ann  rate 25.0000  net 1243.50"
    with freeze_time(HELD_ON, tick=True):
        _, key = _hold(db, bucket, recognised_as="payroll_register_pdf",
                       content=content)
    raw = bucket.objects[key]
    assert raw != content
    assert b"Alpha, Ann" not in raw, "a name reached the bucket in clear"
    assert b"1243.50" not in raw, "a figure reached the bucket in clear"
    assert inbound_storage.fetch(key) == content


def test_no_at_rest_key_refuses_rather_than_storing_plaintext(db, bucket):
    """⚠️ Fail CLOSED. A store that wrote cleartext when the key was absent
    would put payroll registers in a bucket unencrypted and report success."""
    os.environ.pop("CREDENTIAL_ENCRYPTION_KEY", None)
    inbound_storage.reset_key_cache()
    with pytest.raises(inbound_storage.PayrollBytesEncryptionError):
        inbound_storage.store(tenant_id=TESTCO_ID, message_id="m",
                              filename="r.pdf", content=b"%PDF-x",
                              content_type="application/pdf")
    assert bucket.objects == {}, "something was written without a key"


def test_a_rotated_key_says_so_instead_of_reporting_a_missing_file(db, bucket):
    with freeze_time(HELD_ON, tick=True):
        _, key = _hold(db, bucket, recognised_as="employee_hours_pdf")
    os.environ["CREDENTIAL_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    inbound_storage.reset_key_cache()
    with pytest.raises(inbound_storage.PayrollBytesEncryptionError) as exc:
        inbound_storage.fetch(key)
    assert "key has changed" in str(exc.value)


# ═══════════════════════════════ the controls ════════════════════════════

def test_the_sweep_can_actually_delete_something(db, bucket):
    """⚠️ A POSITIVE CONTROL. Every "survives" assertion above is satisfied by
    a sweep that does nothing at all; this is the one that fails if it does."""
    with freeze_time(HELD_ON, tick=True):
        _hold(db, bucket, recognised_as=None)
        db.commit()
    with freeze_time(DAY_15, tick=True):
        assert inbound_retention.sweep(db).deleted == 1


def test_a_waiting_file_and_an_expired_one_in_the_SAME_message(db, bucket):
    """⚠️ One email can carry both, which is why custody is per ATTACHMENT and
    the state comes from `recognised_as` rather than from the message."""
    with freeze_time(HELD_ON, tick=True):
        mid = _message(db)
        keys = {}
        for label, recognised in (("good", "employee_hours_pdf"),
                                  ("odd", None)):
            content = f"%PDF-{label}".encode()
            k = inbound_storage.store(
                tenant_id=TESTCO_ID, message_id=mid, filename=f"{label}.pdf",
                content=content, content_type="application/pdf")
            inbound_retention.hold(
                db, tenant_id=TESTCO_ID, message_id=mid,
                filename=f"{label}.pdf", content_type="application/pdf",
                content=content, sha256=inbound_storage.sha256(content),
                recognised_as=recognised, storage_key=k)
            keys[label] = k
        db.commit()

    with freeze_time(DAY_15, tick=True):
        result = inbound_retention.sweep(db)
        db.commit()

    assert result.deleted == 1
    assert keys["good"] in bucket.objects, "the waiting file was swept"
    assert keys["odd"] not in bucket.objects, "the expired file was kept"
