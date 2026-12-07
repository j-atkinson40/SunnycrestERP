"""How long a payroll attachment's bytes are kept, and what releases them.

⚠️ **ONE RULE, THREE STATES — James, 2026-12-07:**

    accepted, not yet parsed   `held_for_import`  kept until parsed. NEVER swept.
    parsed and verified        `released`         bytes gone; hash + rows kept.
    refused or unparseable     `held_for_retry`   14 days, then deleted + logged.

⚠️ **THE SWEEP CANNOT SEE A FILE THAT IS WAITING TO BE PARSED, AND NOT BECAUSE
IT CHECKS.** `held_for_import` rows carry NO `expires_at`, enforced by a CHECK
constraint in `r242`. The sweep selects `expires_at IS NOT NULL AND expires_at
<= now()`, so a waiting file is outside the query's domain rather than excluded
by a condition a later edit could invert. Phase 1 has no parser, so every
accepted file is waiting — a sweep that said "older than 14 days" would delete
the first real Payentry emails and look like it was working.

⚠️ **THE ROW OUTLIVES THE BYTES.** After release the row keeps the hash, the
name, what it was recognised as, and when and why the file went. That is what
makes "we have read this file before" answerable once the file is gone, and it
is the audit the deletion owes.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payroll_inbound import (
    RETRY_RETENTION_DAYS,
    PayrollInboundAttachment,
)
from app.services.payroll import inbound_storage

logger = logging.getLogger(__name__)

HELD_FOR_IMPORT = "held_for_import"
HELD_FOR_RETRY = "held_for_retry"
RELEASED = "released"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    """⚠️ **NORMALISED BEFORE `.date()` IS TAKEN, AND A TEST FOUND OUT WHY.**

    `held_since` comes back from the driver as an aware datetime in whatever
    offset the connection presents. Taking `.date()` off that answers "what
    day was it where the server is", so a row held at 00:00 UTC read back at
    UTC-5 reports the previous day and the age is one too many. The log says
    how many days WE held it, which is a UTC question.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _calendar_days_between(start: datetime, end: datetime) -> int:
    """Days as a person counts them — the 7th to the 22nd is fifteen.

    ⚠️ NOT `timedelta.days`, which floors: a file held from 00:00:01 on the
    7th and swept at 00:00:00 on the 22nd is fourteen to that and fifteen to
    a reader.
    """
    return (_as_utc(end).date() - _as_utc(start).date()).days


def hold(
    db: Session,
    *,
    tenant_id: str,
    message_id: str,
    filename: str,
    content_type: str | None,
    content: bytes,
    sha256: str,
    recognised_as: str | None,
    storage_key: str,
) -> PayrollInboundAttachment:
    """Record custody of bytes already written to storage.

    ⚠️ **THE STATE IS DECIDED BY WHETHER THE FILE WAS RECOGNISED, AND BY
    NOTHING ELSE.** A recognised file is waiting for the parser and gets no
    expiry. An unrecognised one is being kept so a person can look at it, and
    gets fourteen days. There is no third input — in particular the message's
    outcome is not consulted, because a message can hold one of each.
    """
    waiting = recognised_as is not None
    row = PayrollInboundAttachment(
        tenant_id=tenant_id,
        message_id=message_id,
        filename=(filename or "")[:500],
        content_type=(content_type or None),
        size_bytes=len(content),
        sha256=sha256,
        recognised_as=recognised_as,
        storage_key=storage_key,
        encryption="fernet",
        state=HELD_FOR_IMPORT if waiting else HELD_FOR_RETRY,
        held_since=_now(),
        expires_at=None if waiting
        else _now() + timedelta(days=RETRY_RETENTION_DAYS),
    )
    db.add(row)
    db.flush()
    return row


def release(db: Session, row: PayrollInboundAttachment, *, reason: str,
            import_id: str | None = None) -> bool:
    """Delete the bytes and mark the row released. Returns whether it changed.

    ⚠️ **THE OBJECT GOES FIRST, THEN THE ROW.** The other order can leave a
    row saying `released` over an object that is still there, which is the one
    outcome this whole module exists to prevent — and it would be invisible,
    because the row is the only thing anybody reads. `discard` is idempotent,
    so a crash between the two is finished by the next pass rather than
    raising on it.
    """
    if row.state == RELEASED:
        return False
    if row.storage_key:
        inbound_storage.discard(row.storage_key)
    row.storage_key = None
    row.state = RELEASED
    row.released_at = _now()
    row.release_reason = reason
    if import_id is not None:
        row.import_id = import_id
    db.flush()
    return True


def release_parsed(db: Session, *, message_id: str, sha256: str,
                   import_id: str | None = None) -> int:
    """Phase 2's entrance: the parse succeeded, so the bytes are done.

    ⚠️ **NOT CALLED BY ANYTHING YET, AND THAT IS DELIBERATE RATHER THAN
    FORGOTTEN.** Phase 1 has no parser. The function exists now because the
    retention rule is one rule, and writing the release path beside the hold
    path is what keeps the pair legible; `test_nothing_in_phase_1_releases_a
    _waiting_file` asserts no production caller exists yet, so the day one
    appears is a deliberate change rather than a discovery.
    """
    rows = db.execute(
        select(PayrollInboundAttachment).where(
            PayrollInboundAttachment.message_id == message_id,
            PayrollInboundAttachment.sha256 == sha256,
            PayrollInboundAttachment.state != RELEASED,
        )
    ).scalars().all()
    return sum(1 for r in rows
               if release(db, r, reason="parsed", import_id=import_id))


@dataclass
class SweepResult:
    """What a sweep did. ⚠️ Counted per row, and the rows are NAMED."""

    examined: int = 0
    deleted: int = 0
    failed: int = 0
    #: One entry per deletion: tenant, message, filename, hash, age in days.
    #: The deletion log the ruling asks for — a count alone cannot answer
    #: "which file went".
    entries: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"examined": self.examined, "deleted": self.deleted,
                "failed": self.failed, "entries": self.entries}


def expired_rows(db: Session, *, now: datetime | None = None):
    """The rows the sweep may touch.

    ⚠️ **`expires_at IS NOT NULL` IS LOAD-BEARING AND IS NOT A TIDINESS
    FILTER.** It is what keeps every file waiting to be parsed outside this
    query. Removing it would make the sweep delete exactly the files Phase 2
    exists to read.
    """
    at = now or _now()
    return db.execute(
        select(PayrollInboundAttachment).where(
            PayrollInboundAttachment.expires_at.isnot(None),
            PayrollInboundAttachment.expires_at <= at,
            PayrollInboundAttachment.state != RELEASED,
        ).order_by(PayrollInboundAttachment.expires_at)
    ).scalars().all()


def sweep(db: Session, *, now: datetime | None = None) -> SweepResult:
    """Delete the bytes of everything past its retry window, and log each one.

    ⚠️ **PER ROW, WITH THE FAILURE CONTAINED.** One unreachable object must not
    stop the rest of the sweep; the row stays held and the next run tries
    again. A sweep that aborted on the first failure would silently stop
    retaining-and-deleting for every tenant behind it.
    """
    at = now or _now()
    result = SweepResult()
    for row in expired_rows(db, now=at):
        result.examined += 1
        # ⚠️ **CALENDAR DAYS, NOT A TIMEDELTA'S `.days`.** A file held from
        # 00:00:01 on the 7th and swept at 00:00:00 on the 22nd is fifteen
        # days old to a reader and fourteen to `timedelta.days`, which floors.
        # The log is read by a person, so it counts the way a person does.
        age_days = _calendar_days_between(row.held_since, at)
        try:
            release(db, row, reason="expired")
        except Exception as exc:                               # noqa: BLE001
            result.failed += 1
            logger.exception("payroll retention: %s not released: %s",
                             row.id, exc)
            continue
        result.deleted += 1
        result.entries.append({
            "attachment_id": row.id,
            "tenant_id": row.tenant_id,
            "message_id": row.message_id,
            "filename": row.filename,
            "sha256": row.sha256,
            "recognised_as": row.recognised_as,
            "held_days": age_days,
        })
        # ⚠️ **LOGGED WITHOUT THE FILE'S CONTENTS, obviously, and without
        # anything derived from them beyond the hash.** The name is already in
        # the message record a person can read.
        logger.info(
            "payroll retention: deleted bytes for %s (%s) held %s days, "
            "tenant %s", row.filename, row.sha256[:12], age_days,
            row.tenant_id)
    return result


def run_payroll_attachment_retention_sweep(db: Session) -> dict:
    """Scheduler entry point. Commits its own work."""
    result = sweep(db)
    db.commit()
    return result.as_dict()
