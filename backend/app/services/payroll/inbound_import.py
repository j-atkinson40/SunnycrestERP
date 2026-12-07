"""Handing an arrived attachment to the importer that already reads it.

⚠️ **NO NEW PARSER, NO SECOND CODE PATH.** `import_hours`, `import_punches`
and `import_register` all take BYTES rather than a request — which Payroll 3
did on purpose, so that "the scheduled job of Phase 4 hands it exactly what an
upload does and there is no second code path to drift". This module is that
caller. Everything it does is choose which importer by what the detector said,
in what order, and what to record.

⚠️ **THE WEEK COMES FROM THE FILE, AND ONE EXISTING CHECK GOES INERT BECAUSE
OF IT — SAID HERE SO NOBODY READS A GREEN IMPORT AS MORE THAN IT IS.** An
upload carries `week_end_date` from a form field a person filled in, so
`validate_week_window`'s `wrong_week` compares two independent things. An
email has no such field; the only source is the dates inside the file. So on
this path `expected_week_end` is DERIVED from the parse, `wrong_week` compares
a value with itself and can never fire, and the check that remains real is
`spans_more_than_one_week` — which is independent of the expectation and still
blocking.

⚠️ **SO THE INDEPENDENT SIGNAL IS REPLACED, NOT DROPPED.** Email has one an
upload does not: WHEN IT ARRIVED. Payentry sends Monday morning for the week
that ended Saturday, so a file whose week is not the one the arrival implies
is worth saying out loud. Recorded as a finding and never blocking — a late
send, a re-send and a catch-up are all legitimate, and refusing them would
turn a useful remark into an outage.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.services.payroll import export_sniff, inbound_retention
from app.services.payroll.hours_validation import week_bounds

logger = logging.getLogger(__name__)

#: Hours before punches before the register. ⚠️ **AN ORDER, NOT A PREFERENCE.**
#: Resolving a Punch Location name needs THIS week's Employee Hours names as
#: its first source (the 2026-11-10 ruling), so punches cannot be read until
#: the hours in the same message have been.
IMPORT_ORDER = (
    export_sniff.EMPLOYEE_HOURS_PDF,
    export_sniff.PUNCH_LOCATION_WORKBOOK,
    export_sniff.PAYROLL_REGISTER_PDF,
)


@dataclass
class ImportOutcome:
    """What one attachment's import did."""

    filename: str
    recognised_as: str
    imported: bool = False
    duplicate: bool = False
    detail: str = ""
    import_id: str | None = None
    week_end_date: date | None = None
    findings: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "filename": self.filename,
            "recognised_as": self.recognised_as,
            "imported": self.imported,
            "duplicate": self.duplicate,
            "detail": self.detail,
            "import_id": self.import_id,
            "week_end_date": (self.week_end_date.isoformat()
                              if self.week_end_date else None),
        }


def week_from_hours_bytes(content: bytes) -> date | None:
    """The Sun–Sat week the file's own dates fall in, or None if unreadable.

    ⚠️ Parsed WITHOUT storing anything. The import re-parses; doing it twice
    costs a second and keeps "which week is this" answerable before any
    decision that depends on it.
    """
    import io

    import pdfplumber

    from app.services.payroll.hours_parser import (
        HoursParseError,
        parse_employee_hours,
    )

    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            parsed = parse_employee_hours(pdf)
    except (HoursParseError, Exception):                       # noqa: BLE001
        return None
    dates = sorted({l.work_date for l in parsed.lines})
    if not dates:
        return None
    return week_bounds(dates[0])[1]


def arrival_week(received_on: date) -> date:
    """The week Payentry's Monday email is about: the one that ended Saturday.

    ⚠️ **A RULE WITH A STATUS, NOT A FACT.** James, 2026-12-07: Payentry mails
    Employee Hours and Punch Location every Monday morning for the previous
    week. Status `assumed` — it is stated, and has not yet been checked
    against a real send. Used ONLY to raise a finding, never to decide a week.
    """
    return week_bounds(received_on - timedelta(days=1))[1]


def _arrival_finding(week_end: date, received_on: date) -> list[dict]:
    expected = arrival_week(received_on)
    if week_end == expected:
        return []
    return [{
        "kind": "week_does_not_match_arrival",
        "detail": (
            f"This file covers the week ending {week_end:%b %-d}, and a "
            f"message arriving on {received_on:%A %b %-d} would normally "
            f"carry the week ending {expected:%b %-d}. Imported anyway — a "
            "late send or a re-send is normal; it is said in case it is not."
        ),
    }]


def _import_hours(db, *, tenant_id, content, filename, received_on,
                  outcome: ImportOutcome) -> ImportOutcome:
    from app.models.payroll_report import PayrollCheck
    from app.services.payroll.hours_import import (
        HoursImportRefused,
        HoursParseError,
        import_hours,
    )
    from app.services.payroll.roster_coverage import known_emp_ids

    week_end = week_from_hours_bytes(content)
    if week_end is None:
        outcome.detail = ("The Employee Hours report could not be read well "
                          "enough to tell which week it covers.")
        return outcome
    outcome.week_end_date = week_end
    outcome.findings.extend(_arrival_finding(week_end, received_on))

    checks = db.query(PayrollCheck).filter(
        PayrollCheck.tenant_id == tenant_id).all()
    try:
        result = import_hours(
            db, tenant_id=tenant_id, content=content, filename=filename,
            week_end_date=week_end,
            # ⚠️ NO USER. This arrived by itself; attributing it to whoever
            # last signed in would be a false actor on a payroll record.
            uploaded_by_user_id=None,
            known_emp_ids=known_emp_ids(db, tenant_id), checks=checks)
    except HoursImportRefused as exc:
        outcome.detail = str(exc)
        outcome.findings.extend(
            {"kind": f.kind, "detail": f.detail}
            for f in (exc.report.findings if exc.report else []))
        return outcome
    except HoursParseError as exc:
        outcome.detail = f"The hours file could not be read: {exc}"
        return outcome

    outcome.imported = True
    outcome.duplicate = result.duplicate_of is not None
    outcome.import_id = result.import_id
    people = len(((result.report or {}).get("emp_ids")) or [])
    outcome.detail = (
        f"Week ending {week_end:%b %-d}: {result.rows_stored} lines for "
        f"{people} people.")
    if outcome.duplicate:
        outcome.detail += " This file had already been imported."
    return outcome


def _import_punches(db, *, tenant_id, content, outcome: ImportOutcome,
                    hours_result) -> ImportOutcome:
    """Punches need the week's hours. ⚠️ Without them the file WAITS.

    If the hours have not arrived, nothing is imported and the bytes stay
    `held_for_import` — which is the retention model doing its job rather than
    a special case: a file that cannot be read YET is a file waiting to be
    read, and it is visible on card 5 until it is.
    """
    from app.services.payroll import punch_import

    if hours_result is None or not hours_result.imported:
        outcome.detail = (
            "The Punch Location workbook is held: it is read against the same "
            "week's Employee Hours, which have not arrived yet.")
        return outcome

    try:
        punched = punch_import.import_punches(
            db, tenant_id=tenant_id, content=content,
            import_id=hours_result.import_id,
            week_end_date=hours_result.week_end_date,
            hours_names_by_emp=(hours_result.names_by_emp or {}))
    except punch_import.PunchParseError as exc:
        outcome.detail = f"The punch workbook could not be read: {exc}"
        return outcome

    outcome.imported = True
    outcome.import_id = hours_result.import_id
    outcome.week_end_date = hours_result.week_end_date
    outcome.detail = (f"{punched.stored} clock events for "
                      f"{punched.people_matched} people.")
    outcome.findings.extend({"kind": "punch_name", "detail": str(f)}
                            for f in (punched.findings or []))
    return outcome


def _import_register(db, *, tenant_id, content, filename,
                     outcome: ImportOutcome) -> ImportOutcome:
    from app.services.payroll.register_import import (
        RegisterParseError,
        import_register,
    )

    try:
        result = import_register(
            db, tenant_id=tenant_id, content=content, filename=filename,
            uploaded_by_user_id=None)
    except RegisterParseError as exc:
        outcome.detail = f"The register could not be read: {exc}"
        return outcome

    outcome.imported = True
    outcome.import_id = result.import_id
    # ⚠️ **FILE-LEVEL, NOT CHECK-LEVEL.** `checks_duplicate` is non-zero on
    # every deliberate re-upload; `duplicate_of` is the one that says we have
    # read these exact bytes before (r240).
    outcome.duplicate = result.duplicate_of is not None
    outcome.detail = (
        f"{result.checks_inserted} checks added, {result.checks_duplicate} "
        f"already held, {result.rates_written} rates written.")
    if outcome.duplicate:
        outcome.detail += " This file had already been imported."
    return outcome


@dataclass
class _HoursHandle:
    """What the punch import needs from the hours import beside it."""

    imported: bool
    import_id: str | None
    week_end_date: date | None
    names_by_emp: dict


def import_accepted(db: Session, message, *, received_on: date | None = None
                    ) -> list[ImportOutcome]:
    """Read every held attachment on this message, in the required order.

    Releases the bytes of each file it reads successfully — the retention
    rule's middle state ending the only way it is allowed to end.
    """
    from app.models.payroll_inbound import PayrollInboundAttachment

    held = (db.query(PayrollInboundAttachment)
            .filter(PayrollInboundAttachment.message_id == message.id,
                    PayrollInboundAttachment.state == "held_for_import")
            .all())
    if not held:
        return []

    on = received_on or (message.received_at.date() if message.received_at
                         else date.today())
    by_kind = {k: [a for a in held if a.recognised_as == k]
               for k in IMPORT_ORDER}

    outcomes: list[ImportOutcome] = []
    hours_handle: _HoursHandle | None = None

    from app.services.payroll import inbound_storage

    for kind in IMPORT_ORDER:
        for att in by_kind.get(kind) or []:
            outcome = ImportOutcome(filename=att.filename,
                                    recognised_as=kind)
            try:
                content = inbound_storage.fetch(att.storage_key)
            except Exception as exc:                           # noqa: BLE001
                # ⚠️ The bytes are NOT released on a read failure. A file we
                # could not fetch has not been read, and releasing it would
                # destroy the only copy on the strength of a transient error.
                outcome.detail = f"The stored file could not be read: {exc}"
                outcomes.append(outcome)
                continue

            if kind == export_sniff.EMPLOYEE_HOURS_PDF:
                outcome = _import_hours(
                    db, tenant_id=message.tenant_id, content=content,
                    filename=att.filename, received_on=on, outcome=outcome)
                if outcome.imported:
                    from app.services.payroll.hours_import import (
                        PayrollHoursImport,
                    )
                    row = db.get(PayrollHoursImport, outcome.import_id)
                    hours_handle = _HoursHandle(
                        imported=True, import_id=outcome.import_id,
                        week_end_date=outcome.week_end_date,
                        names_by_emp=((row.report or {}).get("names_by_emp")
                                      or {}) if row else {})
            elif kind == export_sniff.PUNCH_LOCATION_WORKBOOK:
                outcome = _import_punches(
                    db, tenant_id=message.tenant_id, content=content,
                    outcome=outcome, hours_result=hours_handle)
            else:
                outcome = _import_register(
                    db, tenant_id=message.tenant_id, content=content,
                    filename=att.filename, outcome=outcome)

            if outcome.imported:
                # ⚠️ **THE RELEASE, AND ONLY ON A READ THAT WORKED.** This is
                # the single production caller of `release_parsed`; the test
                # asserting it had none was removed in the same commit that
                # added this line, deliberately rather than by discovery.
                inbound_retention.release_parsed(
                    db, message_id=message.id, sha256=att.sha256,
                    import_id=outcome.import_id)
            outcomes.append(outcome)

    db.flush()
    return outcomes
