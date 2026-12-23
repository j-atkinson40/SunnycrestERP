"""Weekly payroll reports API — upload, calculate, report, approve.

Accountant/admin only. Reporting only: nothing here runs payroll, pays anyone,
or touches the planned Check integration.

⚠️ **GATED ON A PERMISSION, NOT ON A ROLE NAME — CHANGED 2026-11-03.** These
endpoints originally imported `ACCOUNTING_ROLES` from `completeness.py` —
`("admin", "accountant")` — and refused every other slug. That was right while
those were the only two candidates and WRONG the moment a third role existed:
a user on the new `payroll` role holds `payroll.view` but her slug is
`payroll`, so the slug gate would have refused her from the very endpoints this
module exists to serve.

Gating on `require_permission("payroll.view")` also means per-user overrides
(`UserPermissionOverride`) work here for free, which a slug comparison could
never honour.

Existing access is preserved rather than widened: `payroll.view` was added to
`ACCOUNTANT_DEFAULT_PERMISSIONS`, because an accountant already reached these
endpoints through the old slug gate and must keep doing so. Admin is unaffected —
`get_user_permissions` returns every key for the admin role.

⚠️ **APPROVAL REFUSES, IT DOES NOT WARN.** Recalculating or re-importing an
approved week returns 409. Enforced in the service layer; the route only
translates. A UI-only restriction is not a restriction.

Spec: docs/specs/payroll-reports.md
"""
from __future__ import annotations

import logging

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_admin, require_permission
from app.models.company import Company
from app.services import audit_service
from app.services.permission_service import user_has_permission
from app.services.payroll.rules import DEFAULT_RULES, DEFAULT_RULE_PROVENANCE
from app.services.payroll.week_calendar import current_payroll_week
from app.services.payroll.data_gate import (
    PAYROLL_DATA_ENABLED,
    assert_payroll_data_enabled,
    is_payroll_data_enabled,
)
from app.models.payroll_report import (
    R115_STATUSES,
    PayrollCheck,
    PayrollRegisterImport,
    PayrollReportEmployee,
    PayrollRuleSet,
    PayrollUnionFormR115,
    PayrollWeek,
)
from app.models.user import User
from app.services.payroll import service as payroll_service
from app.services.payroll import computed_correction
from app.services.payroll import autocalculate
from app.services.payroll import people
from app.services.payroll import week_index
from app.services.payroll import hours_answer
from app.services.payroll import hours_questions
from app.services.payroll import week_focus
from app.services.payroll import export_sniff
from app.services.payroll import inbound

logger = logging.getLogger(__name__)
from app.services.payroll.column_mapping import UnverifiedMapping, available_mappings
from app.services.payroll.parsers import ExportParseError, ExportPayload
from app.services.payroll.hours_import import (
    HoursImportRefused,
    import_hours,
)
from app.services.payroll.hours_parser import HoursParseError
from app.services.payroll.register_import import import_register
from app.services.payroll import from_register
from app.services.payroll.register_people import apply_fills, reconcile
from app.services.payroll import r115 as r115_service
from app.services.payroll import r115_form
from app.services.payroll import r115_schedule
from app.services.payroll import r115_settings
from app.services.payroll.register_parser import RegisterParseError
from app.services.payroll.reports import to_csv
from app.services.payroll.rules import RULE_FIELDS, RULE_STATUSES
from app.services.payroll.validation import summarize

router = APIRouter()

#: Upload cap. A weekly payroll export for a single licensee is kilobytes; a
#: 10 MB file is a wrong file, and reading it into memory to discover that is
#: the avoidable part.
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


#: ─────────────────────────────────────────────────────────────────────────────
#: THREE DIFFERENT ANSWERS TO "WHO MAY DO THIS", split 2026-11-03 on James's
#: ruling. One permission previously meant both "can look" and "can change";
#: those separate the moment somebody needs to look without approving.
#:
#:   READ  = payroll.view     — look at reports, and recompute them.
#:   WRITE = payroll.approve  — approve a week, which freezes its figures.
#:   LOAD  = require_admin    — import an export. Later this becomes the
#:                              payroll job's own system actor; the accountant
#:                              never needs to load data herself.
#:
#: Her role holds both permissions, so none of this changes anything for her.
PAYROLL_READ = "payroll.view"
PAYROLL_WRITE = "payroll.approve"

#: ⚠️ **ADDED 2026-11-13, REVERSING PART OF THE 2026-11-03 RULING.** That
#: ruling made the uploads admin-only because "the payroll reviewer never needs
#: to do it: in the finished shape it is the background payroll job running
#: under its own system actor". The premise was that Opas would pull the hours.
#: The Monday pull is designed and NOT built, and until it exists Susan runs her
#: own week from uploads — which is what she was asked to do.
#:
#: ⚠️ The "brings pay data into existence" gate did not go away; it moved to the
#: control that actually is one. The payroll DATA SWITCH stays admin-only, is
#: tenant-wide, and while it is off NO upload works for anyone, admin included.
#: Uploading a week against a tenant whose switch is already on is routine work.
PAYROLL_UPLOAD = "payroll.upload"

#: ⚠️ **A SIBLING OF THE THREE ABOVE, NOT A DEGREE OF THEM.** `view`, `approve`
#: and `upload` all see the week's pay. This one sees hours and punches for the
#: people in questions put to its holder, and is refused every endpoint gated on
#: the other three. See `app/services/payroll/hours_answer.py`.
PAYROLL_HOURS_ANSWER = hours_answer.HOURS_ANSWER


def _get_week(db: Session, week_id: str, tenant_id: str) -> PayrollWeek:
    week = db.execute(
        select(PayrollWeek)
        .where(PayrollWeek.id == week_id)
        .where(PayrollWeek.tenant_id == tenant_id)
    ).scalars().first()
    if week is None:
        # 404 on a cross-tenant id as well as a missing one — the two must be
        # indistinguishable, or the response discloses which ids exist.
        raise HTTPException(404, "Payroll week not found")
    return week


def _week_by_end(db: Session, tenant_id: str, week_end) -> PayrollWeek | None:
    """The week row for a week-ending date, or None.

    ⚠️ Used by the automatic recompute after an upload, which knows the DATE
    it imported rather than the row id — the row may have been created by that
    very import.
    """
    return db.execute(
        select(PayrollWeek)
        .where(PayrollWeek.tenant_id == tenant_id)
        .where(PayrollWeek.week_end_date == week_end)
    ).scalars().first()


def _flag_payload(flags) -> dict:
    return {
        "summary": summarize(flags),
        "flags": [
            {
                "code": f.code,
                "severity": f.severity,
                "message": f.message,
                "file_number": f.file_number,
                "employee_id": f.employee_id,
                "detail": f.detail,
            }
            for f in flags
        ],
    }


#: ⚠️ A sentinel for "the caller did not mention this field", distinct from
#: `None`, which means "clear it". `None` cannot carry both meanings and a
#: form that tried would make one of them unsayable.
_ABSENT = object()


def _week_payload(week: PayrollWeek) -> dict:
    return {
        "id": week.id,
        "week_number": week.week_number,
        "week_end_date": week.week_end_date.isoformat(),
        "check_date": week.check_date.isoformat(),
        "status": week.status,
        "source_file_hash": week.source_file_hash,
        "imported_at": week.imported_at.isoformat() if week.imported_at else None,
        "calculated_at": week.calculated_at.isoformat() if week.calculated_at else None,
        "approved_by": week.approved_by,
        "approved_at": week.approved_at.isoformat() if week.approved_at else None,
        # ⚠️ Both served. `dues_source` is NULL when nobody was asked, and
        # `dues_source_answered` says which of "NULL" and "workbook" this is —
        # a screen that only saw `"workbook"` could not tell an answer from a
        # default and would show Susan a question she had already settled.
        "dues_source": week.dues_source,
        "dues_source_answered": week.dues_source is not None,
    }


@router.get("/formats")
def list_formats(
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Available column mappings and whether each is verified.

    Surfaced so the unverified state of the Payentry mapping is visible before
    someone tries an upload, rather than only in the 422 they get back.
    """
    from app.services.payroll.column_mapping import load_mapping

    out = []
    for key in available_mappings():
        m = load_mapping(key)
        out.append({
            "format_key": key,
            "verified": m.verified,
            "mapped_fields": len(m.columns),
            "notes": m.notes,
        })
    return {"formats": out}


@router.get("/weeks")
def list_weeks(
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    weeks = db.execute(
        select(PayrollWeek)
        .where(PayrollWeek.tenant_id == current_user.company_id)
        .order_by(PayrollWeek.week_end_date.desc())
    ).scalars().all()
    return {"weeks": [_week_payload(w) for w in weeks], "count": len(weeks)}


@router.get("/weeks/index")
def weeks_index(
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Every week this tenant can open, newest first — the Focus's picker.

    ⚠️ **DECLARED BEFORE ANY `/weeks/{week_id}` ROUTE.** FastAPI matches in
    declaration order, so a later literal path can be swallowed by an earlier
    parameterised one and arrive as `week_id="index"` — a 404 about a week
    nobody asked for. `/weeks/current` sits here for the same reason.

    ⚠️ **AREA AND PERMISSION ARE THE ROUTER'S AND THE DEPENDENCY'S, UNCHANGED.**
    This router carries `area:payroll`, so an area-limited payroll role reaches
    it and an orders-limited one does not; `PAYROLL_READ` is the same gate every
    other read on this router uses. A picker that listed weeks the caller may
    not open would be an index of somebody else's work.
    """
    weeks = week_index.weeks_for_picker(
        db, tenant_id=current_user.company_id, today=date.today())
    return {"weeks": [w.as_dict() for w in weeks], "count": len(weeks)}


@router.get("/weeks/current")
def current_week(
    # ⚠️ **ADDED 2026-11-23 BECAUSE `week_end` WAS HONOURED AS A FLAG AND
    # IGNORED AS A VALUE.** The Focus reads `?week_end=` from the URL to decide
    # it is on a week with no row — and then uploaded against whatever THIS
    # endpoint said today's week was. So `week_end=2026-10-31` rendered "Week
    # 47" and posted week 47, and the importer refused with "the file covers
    # the week ending 2026-10-31, not the requested 2026-11-21" — correctly,
    # about a week nobody had asked for. A late week could not be uploaded at
    # all.
    #
    # Named `week_end` to match what the caller already has. Absent, the
    # behaviour is exactly what it was: the week being worked today.
    week_end: date | None = None,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """The week Susan is working today, whether or not it exists as a row.

    ⚠️ **THE POINT IS THAT IT ANSWERS BEFORE ANY UPLOAD.** Every other payroll
    read needs a `week_id`, and that row is created BY the upload — so with
    nothing uploaded the note had nothing to say, the Payroll page offered no
    link, and the Focus (which carries the upload card) could not open. The
    upload card lived inside the surface the upload had to create.

    `exists` is the whole distinction. When false, the descriptor is derived
    from the calendar and the caller may still open the Focus on it; the row
    appears when the hours are uploaded.
    """
    rules = payroll_service.rules_from_row(
        payroll_service.resolve_rule_set(db, current_user.company_id, date.today())
    ) if _has_rule_set(db, current_user.company_id) else DEFAULT_RULES

    # ⚠️ ANY DAY INSIDE THE REQUESTED WEEK RESOLVES TO THAT WEEK, so a caller
    # may pass the week END it already holds and get that week's descriptor —
    # same single producer, one argument different.
    desc = current_payroll_week(
        week_end or date.today(),
        cutoff_weekday=rules.payentry_cutoff_weekday,
        cutoff_time=rules.payentry_cutoff_time,
    )
    row = (
        db.query(PayrollWeek)
        .filter(PayrollWeek.tenant_id == current_user.company_id,
                PayrollWeek.week_end_date == desc.week_end_date)
        .first()
    )
    payload = desc.as_dict()
    payload["exists"] = row is not None
    payload["week_id"] = row.id if row else None
    payload["status"] = row.status if row else "no_hours_yet"
    # The provenance of the cutoff travels with it: it is an ASSUMED default,
    # and a screen that states a deadline should be able to say who said so.
    payload["cutoff_provenance"] = DEFAULT_RULE_PROVENANCE["payentry_cutoff"]
    # ⚠️ **THE TWO QUESTION DEADLINES, WITH THEIR PROVENANCE, SURFACED HERE AND
    # NOT BY `GET /rules`.** That endpoint serves provenance per STORED COLUMN,
    # and these two deliberately have none — so they would silently never
    # appear there, which is how a rule comes to be stated on a screen with
    # nobody able to say who decided it. Same treatment as the cutoff above,
    # for the same reason, and the times come from the resolved rules rather
    # than from the defaults so a future column is picked up automatically.
    payload["question_deadlines"] = {
        "reminder_at": hours_questions.reminder_due_at(
            desc.week_end_date, rules).isoformat(),
        "reminder_provenance": DEFAULT_RULE_PROVENANCE["question_reminder"],
        "return_at": hours_questions.return_due_at(
            desc.week_end_date, rules).isoformat(),
        "return_provenance": DEFAULT_RULE_PROVENANCE["question_return"],
    }
    return payload


def _has_rule_set(db: Session, tenant_id: str) -> bool:
    """⚠️ `resolve_rule_set` RAISES when no set covers the date — deliberately,
    so a dues figure can always name its rules. This endpoint states a
    DEADLINE, not a dues figure, and must still answer for a tenant that has
    not been given a rulebook yet. So the absence is checked rather than
    caught: catching would also swallow a real resolution failure."""
    return db.query(PayrollRuleSet).filter(
        PayrollRuleSet.tenant_id == tenant_id).first() is not None


def _refusal_sentence(exc: HTTPException) -> str:
    """The sentence a refusal gave the caller, as one string.

    Detail is a dict for the coded refusals and a bare string for the older
    ones, and the record must read the same either way.
    """
    detail = exc.detail
    if isinstance(detail, dict):
        code = detail.get("code") or ""
        message = detail.get("message") or ""
        return f"{code}: {message}".strip(": ").strip() or str(detail)
    return str(detail)


def _records_upload_refusals(handler):
    """Record every refusal this handler raises, then re-raise it unchanged.

    ⚠️ **A DECORATOR RATHER THAN A `try` AROUND EACH BODY, AND THAT IS ABOUT
    COVERAGE, NOT TIDINESS.** Both upload handlers refuse from a dozen places
    — size, empty, the data switch (raised inside `assert_payroll_data_enabled`,
    two call frames down), the detector, each parser's own refusal, the locked
    week. Wrapping the ENTRY POINT catches all of them including the ones a
    future commit adds, where a hand-placed `try` catches the ones somebody
    remembered.

    ⚠️ `functools.wraps` sets `__wrapped__`, which `inspect.signature` follows,
    so FastAPI still sees the real parameter list and still injects `file`,
    `current_user` and the rest. Without that the route would take no
    arguments at all and every upload would 422 on a missing field.
    """
    import functools

    @functools.wraps(handler)
    async def wrapper(*args, **kwargs):
        try:
            return await handler(*args, **kwargs)
        except HTTPException as exc:
            upload = kwargs.get("file")
            user = kwargs.get("current_user")
            content, name = None, ""
            if upload is not None:
                name = getattr(upload, "filename", "") or ""
                try:
                    # ⚠️ The handler has already consumed the stream, so it is
                    # rewound to hash the bytes that were actually refused.
                    await upload.seek(0)
                    content = await upload.read()
                except Exception:                              # noqa: BLE001
                    content = None
            if user is not None:
                # ⚠️ **GUARDED HERE AS WELL AS INSIDE THE RECORDER, AND A TEST
                # FOUND THAT IT HAD TO BE.** `record_upload_refusal` catches
                # its own failures, but a failure to REACH it — an import
                # error, a session factory that raises — happens at this call
                # site and would turn a clear 422 into a 500. The caller is
                # already being refused; the audit must never be able to
                # replace a useful answer with a useless one.
                try:
                    _record_refused_upload(exc, user=user, filename=name,
                                           content=content)
                except Exception:                              # noqa: BLE001
                    logger.exception(
                        "could not record a refused payroll upload")
            raise

    return wrapper


def _record_refused_upload(exc: HTTPException, *, user: User, filename: str,
                           content: bytes | None) -> None:
    """Leave a trace of a refused upload. ⚠️ Never changes the refusal.

    Measured 2026-12-07: there is no request-audit middleware, and every
    refusal in both upload routes raises before `audit_service.log_action`, so
    a rejected upload left nothing behind at all.
    """
    inbound.record_upload_refusal(
        tenant_id=user.company_id,
        user_id=user.id,
        filename=filename or "",
        content=content,
        reason=f"HTTP {exc.status_code} — {_refusal_sentence(exc)}",
    )


@router.post("/weeks/upload", status_code=201)
@_records_upload_refusals
async def upload_export(
    file: UploadFile = File(...),
    week_number: int = Form(...),
    week_end_date: date = Form(...),
    # ⚠️ **NO LONGER THE SELECTOR, AND THAT IS THE FIX.** This defaulted to
    # `"payentry"` — the key of an old GUESSED CSV mapping — and the Focus
    # never sent it, so every upload Susan made was routed to a parser for a
    # file nobody exports and refused by the unverified-mapping guard. The
    # Employee Hours PDF reader sat behind a key that appeared exactly once in
    # the tree, at its own definition: nothing ever passed it.
    #
    # The bytes now choose (see `export_sniff`). This is kept only to pick
    # among the legacy DELIMITED-TEXT mappings, which is the one case content
    # cannot settle — two CSVs with different column layouts are both CSVs.
    format_key: str = Form("payentry"),
    # ⚠️ **ACCEPTED SO IT STOPS BEING SILENTLY DISCARDED.** The Focus has been
    # appending `punch_file` to the upload since Payroll 5a; this endpoint had
    # no such parameter, so FastAPI dropped it and the response said nothing.
    # Punch INGESTION is not built — `PayrollPunch` has no writer anywhere in
    # `app/` — and wiring it needs the name-resolution ruling ("a person
    # confirms each alias; nothing is fuzzy-matched silently"), which is not
    # this fix. So the file is read, classified and REPORTED as not stored,
    # rather than accepted in silence.
    punch_file: UploadFile | None = File(None),
    # ⚠️ `payroll.upload`, NOT admin — changed 2026-11-13. The 2026-11-03
    # ruling made this admin-only because "the payroll reviewer never needs to
    # do it: in the finished shape it is the background payroll job running
    # under its own system actor". That premise was Opas pulling the hours, and
    # the Monday pull is designed but NOT built — so until it exists Susan runs
    # her own week from uploads, which is the job she was given.
    #
    # The data switch below is a SECOND, independent gate on the same endpoint,
    # and it is now the one carrying the "brings pay data into existence"
    # weight: this one asks "are you allowed to load", the switch asks "may this
    # tenant hold payroll data at all". The switch stays ADMIN-ONLY and refuses
    # every upload while it is off, admin included. The future job actor will
    # pass the first and still have to satisfy the second.
    current_user: User = Depends(require_permission(PAYROLL_UPLOAD)),
    db: Session = Depends(get_db),
):
    """Upload a payroll export and create (or replace) the week's lines.

    Admin only. Idempotent on (tenant, week_end_date); an approved week refuses
    with 409, and a tenant whose payroll data switch is off refuses with 403.
    """

    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"Export exceeds {MAX_UPLOAD_BYTES} bytes")
    if not content:
        raise HTTPException(422, "Export is empty")

    # ⚠️ THE DATA SWITCH, CHECKED BEFORE THE BYTES ARE INTERPRETED. Off by
    # default per tenant. This is the enforced half of "no payroll data until
    # two-step sign-in exists" — before 2026-11-03 that was an agreement between
    # people, and anyone holding payroll.view could import an export.
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)

    # ⚠️ **STORED NOW — the "not stored yet" reply added on 2026-11-23 is
    # retired by this.** `PayrollPunch` had no writer anywhere in `app/`, so
    # the three questions that need clock times could not run. The file is
    # read here and written after the hours, because resolving a punch name
    # needs THIS WEEK'S hours names as its first source (the ruling's step 1).
    punch_bytes: bytes | None = None
    punch_outcome: dict | None = None
    if punch_file is not None:
        punch_bytes = await punch_file.read()
        detected_punch = export_sniff.detect(
            punch_bytes, filename=punch_file.filename)
        if detected_punch.kind != export_sniff.PUNCH_LOCATION_WORKBOOK:
            # ⚠️ REFUSED BY CONTENT, like the hours file, and the sentence
            # names what was expected. Silently ignoring the wrong file is how
            # somebody believes punches loaded when they attached a PDF.
            raise HTTPException(422, {
                "code": "punch_file_not_recognised",
                "message": (
                    f"{punch_file.filename or 'the punch file'} is not a Punch "
                    "Location workbook. That export is a spreadsheet; the "
                    "Employee Hours export is the PDF and goes in the other "
                    "field."
                )})

    # ─────────────────────────────────────────────────────────────────────────
    # Payroll 3: Payentry's own Employee Hours PDF.
    #
    # ⚠️ **THE SAME ENDPOINT AND THE SAME PARSER AS THE FUTURE MONDAY PULL.**
    # A new format key rather than a new route, and `import_hours` takes BYTES
    # rather than a request — so the scheduled job of Phase 4 hands it exactly
    # what an upload does and there is no second code path to drift.
    #
    # ⚠️ **IDENTITY IS CHECKED AGAINST THE REGISTER AND THE ROSTER, AND A
    # BLOCKING FINDING REFUSES THE WHOLE FILE.** A naive read of the real
    # export reproduces every hour total while turning one employee number
    # into 12008; the only thing that can reject that is a roster.
    # ⚠️ **ROUTED ON THE BYTES.** `detect` reads magic numbers, never the
    # filename — `.pdf` is a claim by whoever named the file, and the case that
    # matters is the one where it is wrong.
    detected = export_sniff.detect(content, filename=file.filename)

    # ⚠️ **THE REGISTER IS NEW IN THIS LIST, 2026-12-07, AND LEAVING IT OUT
    # WOULD HAVE BEEN WORSE THAN THE DEFECT IT REPLACED.** `detect` used to
    # answer `employee_hours_pdf` for every PDF; now it names the register as
    # itself. Without this branch a register would fall past the hours reader
    # into the LEGACY DELIMITED-TEXT path below and be refused by the
    # unverified-mapping guard — a 422 about a CSV column mapping, on a PDF.
    # The sentence has to send her to the card that does take it.
    if detected.kind == export_sniff.PAYROLL_REGISTER_PDF:
        raise HTTPException(422, {
            "code": "register_not_hours",
            "message": (
                f"{file.filename or 'That file'} is the Payroll Register, not "
                "the Employee Hours report. The register loads from the "
                "payroll setup page; this card takes the week's hours."
            )})

    if detected.kind in (export_sniff.PUNCH_LOCATION_WORKBOOK,
                         export_sniff.UNKNOWN):
        # A plain sentence that NAMES WHAT WAS EXPECTED. "Unsupported file
        # type" is the shape that tells somebody nothing they can act on.
        raise HTTPException(422, {"code": "hours_file_not_recognised",
                                  "message": detected.why})

    if detected.kind == export_sniff.EMPLOYEE_HOURS_PDF:
        known = _known_emp_ids(db, current_user.company_id)
        checks = db.query(PayrollCheck).filter(
            PayrollCheck.tenant_id == current_user.company_id).all()
        try:
            result = import_hours(
                db, tenant_id=current_user.company_id, content=content,
                filename=file.filename or "employee_hours.pdf",
                week_end_date=week_end_date,
                uploaded_by_user_id=current_user.id,
                known_emp_ids=known, checks=checks)
        except HoursImportRefused as exc:
            # 422: the request is well-formed and the refusal is a stated one.
            raise HTTPException(422, {"code": "hours_import_refused",
                                      "message": str(exc),
                                      "findings": [
                                          {"kind": f.kind, "detail": f.detail}
                                          for f in (exc.report.findings
                                                    if exc.report else [])]}) from exc
        except HoursParseError as exc:
            raise HTTPException(422, {"code": "hours_unreadable",
                                      "message": str(exc)}) from exc
        # ⚠️ **BEFORE THE COMMIT, AND I HAD IT AFTER.** The first version ran
        # the punch import below `db.commit()`: the rows were flushed, never
        # committed, and vanished when the session closed — while the reply
        # cheerfully said `stored: 168`. The response counted what the service
        # had ADDED, not what persisted, so the screen would have reported a
        # successful punch load over an empty table.
        #
        # Caught by an end-to-end probe that read the DATABASE rather than the
        # response — the same lesson as the hours upload four days ago, and I
        # reproduced it anyway.
        #
        # Here, hours and punches commit together: a week whose punches failed
        # should not keep half the import.
        # ⚠️ **AFTER THE HOURS, AND THAT ORDER IS THE RULING.** Step 1 is
        # "match Punch Location names via the same week's Employee Hours
        # names" — so the hours must be parsed before a punch name can be
        # resolved. The register and the confirmed aliases follow.
        if punch_bytes is not None:
            from app.services.payroll import punch_import

            try:
                punched = punch_import.import_punches(
                    db, tenant_id=current_user.company_id, content=punch_bytes,
                    import_id=result.import_id,
                    week_end_date=result.week_end_date,
                    hours_names_by_emp=(result.report or {}).get(
                        "names_by_emp") or {})
            except punch_import.PunchParseError as exc:
                raise HTTPException(422, {"code": "punch_unreadable",
                                          "message": str(exc)}) from exc
            punch_outcome = {
                "filename": punch_file.filename if punch_file else None,
                "stored": True,
                **punched.as_dict(),
            }
            audit_service.log_action(
                db, current_user.company_id, "payroll_punches_imported",
                "payroll_hours_import", result.import_id,
                user_id=current_user.id,
                changes={"stored": punched.stored,
                         "unattached": punched.unattached,
                         "people_matched": punched.people_matched,
                         "name_findings": len(punched.findings)})

        audit_service.log_action(
            db, current_user.company_id, "payroll_hours_imported",
            "payroll_hours_import", result.import_id, user_id=current_user.id,
            changes={"filename": file.filename, "week_end_date": str(week_end_date),
                     "rows": result.rows_stored,
                     "duplicate_of": result.duplicate_of})

        # ⚠️ **THE WEEK CALCULATES ITSELF, AND BEFORE THIS NOTHING COULD.**
        # Production, 2026-12-19: week 44 uploaded, imported, and left at
        # `status='imported'` with no result rows — so dues read $0.00, "The
        # week" said "No people yet", and approve would have refused. The
        # calculate endpoint worked; its only callers were two test files
        # POSTing it directly. See `autocalculate`.
        #
        # ⚠️ In the SAME transaction as the import, so a week can never be
        # stored imported-but-uncalculated again. Reported, never raised: a
        # recompute that fails must not undo the upload the user just made.
        recalc = autocalculate.recalculate(
            db, _week_by_end(db, current_user.company_id, result.week_end_date))
        db.commit()
        # ⚠️ **THE SAME `summary` AND `flags` THE CSV PATH RETURNS, SO THE
        # SCREEN DOES NOT HAVE TO KNOW WHICH PARSER RAN.** The upload card
        # reads `r.summary.people`, `r.summary.hours` and `r.flags`; this
        # branch returned none of them, so the first successful PDF upload
        # would have rendered "Week 44 loaded: — people, — hours." — a success
        # sentence reporting nothing, on the week she just loaded. Two shapes
        # behind one button is the client's problem only if the server makes
        # it one.
        shaped = result.report or {}
        hours_by_type = shaped.get("hours_by_pay_type") or {}
        total_hours = sum(Decimal(v) for v in hours_by_type.values())
        # ⚠️ **COUNTED FROM THE STORED ROWS, NOT GUESSED FROM THE REPORT.** My
        # first version read a `rows` key the report does not have, so this was
        # `null` on every upload — and a field that is ALWAYS null is worse
        # than an absent one, because null reads as "measured, and empty".
        # Caught by printing the real response rather than by the tests, which
        # did not assert it.
        with_hours = db.execute(
            text("SELECT count(DISTINCT emp_id) FROM payroll_hours_lines "
                 "WHERE import_id = :i"),
            {"i": result.import_id},
        ).scalar()
        return {"import_id": result.import_id, "week_id": result.week_id,
                "week_end_date": str(result.week_end_date),
                "rows_stored": result.rows_stored,
                "week_lines_written": result.week_lines_written,
                "duplicate_of": result.duplicate_of,
                "report": shaped,
                "punch_file": punch_outcome,
                # What the automatic recompute did, so the screen can say
                # "calculated" or say exactly what stopped it.
                "recalculated": recalc.as_dict(),
                "summary": {
                    # ⚠️ `people` IS EVERYONE THE EXPORT LISTS, not everyone
                    # with hours — 25 and 18 on week 44, and they are different
                    # populations. `with_hours` is stated beside it so neither
                    # can drift into standing for the other.
                    "people": len(shaped.get("emp_ids") or []),
                    "with_hours": with_hours,
                    "listed_without_hours": len(
                        shaped.get("listed_without_hours") or []),
                    "hours": str(total_hours),
                    "rows_stored": result.rows_stored,
                },
                # Blocking findings raise 422 before reaching here, so anything
                # left is a warning — surfaced rather than buried in `report`.
                "flags": [
                    {"code": f.get("kind", "finding"), "severity": "warning",
                     "message": f.get("detail", "")}
                    for f in (shaped.get("findings") or [])
                    if not f.get("blocking")
                ]}

    payload = ExportPayload(
        filename=file.filename or "upload",
        content=content,
        content_type=file.content_type,
    )

    try:
        result = payroll_service.import_week(
            db,
            tenant_id=current_user.company_id,
            payload=payload,
            week_number=week_number,
            week_end_date=week_end_date,
            format_key=format_key,
        )
    except payroll_service.WeekLocked as exc:
        raise HTTPException(409, str(exc)) from exc
    except UnverifiedMapping as exc:
        # 422, not 500: the request is well-formed and the refusal is a stated
        # rule about the mapping, with the remedy in the message.
        raise HTTPException(422, str(exc)) from exc
    except (ExportParseError, FileNotFoundError) as exc:
        raise HTTPException(422, str(exc)) from exc

    db.commit()
    return {
        "week": _week_payload(result.week),
        "import": result.summary,
        **_flag_payload(result.flags),
    }


@router.post("/weeks/{week_id}/calculate")
def calculate(
    week_id: str,
    # ⚠️ `payroll.view`, AND HERE IS THE SHOWING. The ruling is that calculate
    # may be a read permission if and only if it is a deterministic recompute
    # from already-loaded data with no other side effect.
    #
    # Measured against `app/services/payroll/service.py::calculate_week`, its
    # complete set of writes is:
    #   :270  deletes ITS OWN prior results for this week
    #   :319  inserts the recomputed result rows
    #   :341  week.status = "calculated"
    #   :342  week.calculated_at = now()
    #
    # Nothing else. No other table, no money, nothing outside this payroll week.
    # Same lines + same rule set -> identical `values` JSON, so running it twice
    # produces the same figures; `status` is already "calculated" by the second
    # run, and `calculated_at` is the only field that differs — a timestamp
    # recording the recompute itself.
    #
    # ⚠️ THE ONE ARGUMENT FOR `payroll.approve` INSTEAD: `status` advancing
    # imported -> calculated is what makes a week eligible for approval
    # (`approve_week` refuses anything not "calculated"), so calculate is a
    # prerequisite step and not purely an observation. It is left on read
    # because a look-only reviewer who could not recompute could not see
    # figures for a week nobody had calculated — and reports read STORED
    # results, so she still cannot change an approved week's numbers. Flip this
    # one constant to PAYROLL_WRITE if that reading is wrong.
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Recompute dues for the week from loaded data. Refuses on an approved
    week. Deterministic — see the note on the dependency above."""
    week = _get_week(db, week_id, current_user.company_id)

    try:
        result = payroll_service.calculate_week(db, week)
    except payroll_service.WeekLocked as exc:
        raise HTTPException(409, str(exc)) from exc
    except payroll_service.PayrollError as exc:
        raise HTTPException(422, str(exc)) from exc

    db.commit()
    table = payroll_service.build_report(db, week, "weekly_dues_detail")
    return {
        "week": _week_payload(week),
        "rule_set_id": result.rule_set_id,
        "members_calculated": len(result.rows),
        "totals": table.totals,
        **_flag_payload(result.flags),
    }


@router.get("/weeks/{week_id}/reports/{report_key}")
def get_week_report(
    week_id: str,
    report_key: str,
    fmt: str = Query("json", pattern="^(json|csv)$"),
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    week = _get_week(db, week_id, current_user.company_id)

    try:
        table = payroll_service.build_report(db, week, report_key)
    except payroll_service.PayrollError as exc:
        raise HTTPException(404, str(exc)) from exc

    if fmt == "csv":
        return Response(
            content=to_csv(table),
            media_type="text/csv",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="{report_key}_'
                    f'{week.week_end_date.isoformat()}.csv"'
                )
            },
        )
    return {
        "report_key": table.report_key,
        "week": _week_payload(week),
        "columns": [{"key": k, "label": v} for k, v in table.columns],
        "rows": list(table.rows),
        "totals": table.totals,
        "meta": table.meta,
    }


@router.get("/reports/monthly-dues-remittance")
def monthly_remittance(
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
    fmt: str = Query("json", pattern="^(json|csv)$"),
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Per-member dues for a calendar month.

    Grouped by whichever key the tenant's rule set declares. The response echoes
    `meta.group_by` so a stored or exported report states the rule that produced
    it instead of leaving a reader to assume today's default.
    """
    try:
        table = payroll_service.monthly_remittance(
            db, tenant_id=current_user.company_id, year=year, month=month
        )
    except payroll_service.PayrollError as exc:
        raise HTTPException(422, str(exc)) from exc

    if fmt == "csv":
        return Response(
            content=to_csv(table),
            media_type="text/csv",
            headers={"Content-Disposition":
                     f'attachment; filename="monthly_dues_{year}_{month:02d}.csv"'},
        )
    return {
        "report_key": table.report_key,
        "columns": [{"key": k, "label": v} for k, v in table.columns],
        "rows": list(table.rows),
        "totals": table.totals,
        "meta": table.meta,
    }


@router.post("/weeks/{week_id}/new-people/{emp_id}", status_code=201)
def admit_new_person(
    week_id: str,
    emp_id: str,
    body: dict | None = None,
    current_user: User = Depends(require_permission(PAYROLL_UPLOAD)),
    db: Session = Depends(get_db),
):
    """Answer the Focus's "new person — add to the roster?" question.

    ⚠️ **ANSWERING IS THE ACT.** It puts them on the roster AND releases the
    hours that were held because they were not on it. A roster row alone would
    leave the week still missing their hours, silently, with the question gone.

    ⚠️ `payroll.upload`, not admin — the same gate as loading the week. This is
    part of reading Monday's hours, not administering the tenant, and the
    person doing it is the person looking at the week.
    """
    from app.services.payroll import new_person

    body = body or {}
    week = _get_week(db, week_id, current_user.company_id)
    company = db.query(Company).filter(
        Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)

    def _as_date(value):
        if not value:
            return None
        try:
            return date.fromisoformat(str(value))
        except ValueError as exc:
            raise HTTPException(422, {
                "code": "bad_date",
                "message": f"{value!r} is not a date in YYYY-MM-DD form."
            }) from exc

    is_union = bool(body.get("is_union_member"))
    hire_date = _as_date(body.get("hire_date"))
    union_join_date = _as_date(body.get("union_join_date"))

    try:
        result = new_person.admit(
            db, tenant_id=current_user.company_id, emp_id=emp_id,
            week_end_date=week.week_end_date,
            display_name=body.get("display_name"),
            hire_date=hire_date, is_union_member=is_union,
            union_join_date=union_join_date)
    except ValueError as exc:
        # 422: the request is well formed and the refusal is a stated one —
        # there are no held hours for this person in this week.
        raise HTTPException(422, {"code": "nothing_held",
                                  "message": str(exc)}) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_new_person_admitted",
        "payroll_report_employee", result.employee_id,
        user_id=current_user.id,
        changes={"emp_id": emp_id,
                 "week_end_date": str(week.week_end_date),
                 "hours_released": result.hours_released,
                 "is_union_member": is_union,
                 "hire_date": str(hire_date) if hire_date else None})
    db.commit()
    return {
        "emp_id": result.emp_id,
        "employee_id": result.employee_id,
        "week_lines_written": result.week_lines_written,
        "hours_released": result.hours_released,
        # ⚠️ The probation end date is DERIVED, not typed, so the same
        # arithmetic produces it for everybody. Null when not a union job.
        "union_join_date": (str(union_join_date or hire_date)
                            if is_union else None),
        # What the Focus should now show — empty if that was the last one.
        "still_pending": new_person.pending_for_week(
            db, tenant_id=current_user.company_id,
            week_end_date=week.week_end_date),
    }


@router.post("/weeks/{week_id}/approve")
def approve(
    week_id: str,
    dues_source: str | None = Form(None),
    # ⚠️ `payroll.approve`, NOT `payroll.view`. Approval is the irreversible
    # step — it freezes the figures and refuses further recalculation — so it is
    # the one action in this module that a look-only reviewer must not be able
    # to take.
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Approve the week, locking it against recalculation. Requires
    `payroll.approve`.

    ⚠️ **`dues_source` IS OPTIONAL AND NOT DEFAULTED HERE.** It records where
    the week's Payentry deductions came from — the workbook Sue types from, or
    Bridgeable's own approved list — and it decides whether a register
    difference is information or a decision. Omitting it leaves the column
    NULL, which means nobody was asked; the screen pre-selects "the workbook"
    and sends it, so an answered week says so and an unanswered one does not
    pretend to.
    """
    week = _get_week(db, week_id, current_user.company_id)

    try:
        payroll_service.approve_week(db, week, user_id=current_user.id,
                                     dues_source=dues_source)
    except payroll_service.WeekLocked as exc:
        raise HTTPException(409, str(exc)) from exc
    except payroll_service.WeekNotCalculated as exc:
        raise HTTPException(409, str(exc)) from exc
    except payroll_service.PayrollError as exc:
        # An unrecognised dues source. 422 rather than 409: the week is fine,
        # the field is not.
        raise HTTPException(422, str(exc)) from exc

    db.commit()
    return {"week": _week_payload(week), "locked": True}


# ─────────────────────────────────────────────────────────────────────────────
# The payroll data switch. Admin only — NOT payroll.view.
#
# ⚠️ GATED ON `require_admin`, DELIBERATELY NARROWER THAN THE REST OF THIS
# MODULE. Everything above answers to `payroll.view` so the payroll role can use
# it; this decides whether payroll data may exist at all, which is a tenant-level
# decision and not the payroll reviewer's to make. A payroll-limited user passes
# the area check on this router and is then refused here, which is the correct
# order of refusals.


@router.get("/settings/data-enabled")
def get_data_enabled(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Is payroll data loading enabled for this company?"""
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    return {
        "setting": PAYROLL_DATA_ENABLED,
        "enabled": is_payroll_data_enabled(company),
    }


@router.put("/settings/data-enabled")
def set_data_enabled(
    enabled: bool = Form(...),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Turn payroll data loading on or off. Audited.

    ⚠️ AUDITED BECAUSE THIS IS THE DECISION, NOT A PREFERENCE. Turning it on is
    the moment a tenant accepts that pay rates and hours may be stored, and the
    record should say who did that and when. A no-op write records nothing, so
    the trail stays readable.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    before = is_payroll_data_enabled(company)
    if before == enabled:
        return {"setting": PAYROLL_DATA_ENABLED, "enabled": before, "changed": False}

    company.set_setting(PAYROLL_DATA_ENABLED, bool(enabled))
    audit_service.log_action(
        db,
        current_user.company_id,
        "payroll_data_enabled_changed",
        "company",
        current_user.company_id,
        user_id=current_user.id,
        changes={PAYROLL_DATA_ENABLED: {"before": before, "after": bool(enabled)}},
    )
    db.commit()
    return {"setting": PAYROLL_DATA_ENABLED, "enabled": bool(enabled), "changed": True}


# ─────────────────────────────────────────── card 5: inbound email ───────
#
# ⚠️ **`require_admin` ON ALL THREE, MATCHING THE DATA SWITCH RATHER THAN THE
# UPLOAD CARDS.** Deciding which addresses may send a tenant its payroll is
# administering the tenant's payroll data, which is the same act as turning the
# switch on — not a job held alongside reviewing a week. It also keeps the
# server gate and the page's `adminOnly` route in agreement, which cards 2 and
# 3 do not (recorded 2026-11-23, still open).


def _inbound_payload(db: Session, company) -> dict:
    """Everything card 5 renders, from one read."""
    from app.config import settings as app_settings

    address_row = inbound.active_address(db, company.id)
    messages = inbound.recent_for_tenant(db, company.id, limit=20)
    return {
        "domain": app_settings.PAYROLL_INBOUND_DOMAIN,
        # ⚠️ null until an admin asks for one. An address is CREATED by a
        # deliberate act, not conjured by looking at the page — a tenant that
        # never set this up should not acquire a live inbound address because
        # somebody opened a settings screen.
        "address": (inbound.address_of(address_row.token)
                    if address_row is not None else None),
        "address_created_at": (address_row.created_at.isoformat()
                               if address_row is not None else None),
        "allowed_senders": inbound.allowed_senders(company),
        "max_attachment_bytes": inbound.max_attachment_bytes(company),
        # The number and how much it is worth travel together.
        "max_attachment_bytes_provenance":
            inbound.MAX_ATTACHMENT_BYTES_PROVENANCE,
        "accepted_extensions": sorted(inbound.ACCEPTED_EXTENSIONS),
        "messages": [{
            "id": m.id,
            "received_at": m.received_at.isoformat() if m.received_at else None,
            "source": m.source,
            "from": m.from_address,
            "subject": m.subject,
            "outcome": m.outcome,
            "reason": m.reason,
            "verdicts": {"spf": m.spf, "dkim": m.dkim, "dmarc": m.dmarc},
            "attachments": m.attachments or [],
            "findings": m.findings or [],
        } for m in messages],
    }


@router.get("/settings/inbound")
def get_inbound_settings(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Card 5: the address, the allow-list, and the last 20 messages."""
    company = db.query(Company).filter(
        Company.id == current_user.company_id).first()
    return _inbound_payload(db, company)


@router.post("/settings/inbound/address", status_code=201)
def issue_inbound_address(
    replace: bool = False,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Create the tenant's inbound address, or replace it.

    ⚠️ **`replace=false` IS IDEMPOTENT AND `replace=true` IS NOT, WHICH IS WHY
    THEY ARE ONE ENDPOINT WITH A FLAG RATHER THAN TWO VERBS.** Creating is
    safe to repeat; rotating breaks the address Payentry is configured with and
    must be asked for explicitly. A single `POST` that always rotated would let
    a double-clicked button silently stop the Monday email.
    """
    company = db.query(Company).filter(
        Company.id == current_user.company_id).first()
    before = inbound.active_address(db, company.id)
    if replace:
        row = inbound.rotate_address(db, company.id, user_id=current_user.id)
    else:
        row = inbound.ensure_address(db, company.id, user_id=current_user.id)

    audit_service.log_action(
        db, company.id,
        "payroll_inbound_address_replaced" if replace
        else "payroll_inbound_address_issued",
        "payroll_inbound_address", row.id, user_id=current_user.id,
        # ⚠️ **THE TOKENS ARE NOT LOGGED.** The address is the credential: it
        # is the only thing standing between the open internet and this
        # tenant's payroll door, and an audit row is read by more people and
        # kept longer than the setting it describes. The ids are enough to
        # reconstruct the sequence.
        changes={"replaced_address_id": before.id if before else None,
                 "was_already_present": before is not None})
    db.commit()
    return _inbound_payload(db, company)


@router.put("/settings/inbound/allowed-senders")
def set_inbound_allowed_senders(
    body: dict,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Replace the allow-list.

    ⚠️ **AN EMPTY LIST IS A VALID, MEANINGFUL VALUE AND IS NOT REFUSED.** It
    means "accept nothing", which is the default and the right setting for a
    tenant that has not confirmed Payentry's sending address yet. Rejecting it
    would leave an admin unable to turn the door back off without an engineer.
    """
    senders = body.get("allowed_senders")
    if not isinstance(senders, list):
        raise HTTPException(422, {
            "code": "allowed_senders_not_a_list",
            "message": ("allowed_senders must be a list of addresses. Send an "
                        "empty list to accept nothing.")})
    for entry in senders:
        text_entry = str(entry).strip()
        # A full address, or a whole domain written `@payentry.com`. ⚠️ A bare
        # domain is REFUSED rather than guessed at: `payentry.com` could mean
        # the address or the domain, and `sender_matches` deliberately does not
        # substring-match, so accepting it would store a rule that silently
        # never fires.
        if not text_entry:
            continue
        if text_entry.startswith("@"):
            if "." not in text_entry[1:] or len(text_entry) < 4:
                raise HTTPException(422, {
                    "code": "allowed_sender_malformed",
                    "message": f"{text_entry} is not a domain. Write a whole "
                               "domain as @payentry.com."})
        elif "@" not in text_entry:
            raise HTTPException(422, {
                "code": "allowed_sender_malformed",
                "message": (f"{text_entry} is neither an address nor a "
                            "domain. Write an address as "
                            "reports@payentry.com, or a whole domain as "
                            "@payentry.com.")})

    company = db.query(Company).filter(
        Company.id == current_user.company_id).first()
    before = inbound.allowed_senders(company)
    after = inbound.set_allowed_senders(company, senders)
    audit_service.log_action(
        db, company.id, "payroll_inbound_allowed_senders_set",
        "company", company.id, user_id=current_user.id,
        changes={"before": before, "after": after})
    db.commit()
    return _inbound_payload(db, company)


@router.get("/settings/union-form")
def get_union_form_settings(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """The tenant's R-115 settings: the deadline and the header's own facts.

    ⚠️ **ONE ENDPOINT FOR FOUR SETTINGS, NOT FOUR ENDPOINTS.** They are edited
    together on one screen and read together by one form header; splitting
    them would make a half-saved header possible and would make the admin
    screen issue four requests to show one panel.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    return r115_settings.all_settings(company)


@router.put("/settings/union-form")
def set_union_form_settings(
    # ⚠️ **A STRING, NOT AN `int`, SO IT CAN BE CLEARED.** Declared
    # `int | None` first, which made `due_day=""` a 422 — and that is the
    # exact body a form sends when somebody empties the field, so the setting
    # could be set and never unset. Parsed below: omitted is unchanged, empty
    # clears, anything else must be a day. The three text fields already
    # worked this way; the number was the odd one out.
    due_day: str | None = Form(None),
    local: str | None = Form(None),
    plant: str | None = Form(None),
    completed_by: str | None = Form(None),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Set or clear the R-115 settings. Audited, and partial by omission.

    ⚠️ **AN OMITTED FIELD IS UNCHANGED; AN EMPTY ONE IS CLEARED.** A PUT that
    treated every absent field as a clear would wipe the local the moment
    somebody saved only the due date. The distinction is carried by the form
    body: a field not sent is absent, a field sent empty is `""`, and only the
    second clears.

    Clearing is a real operation — a tenant whose local changed its deadline,
    or who got a new plant name, must be able to return to "we do not know"
    rather than leave a stale value standing. The screens then say "Not set".
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    before = r115_settings.all_settings(company)
    sent = {k: v for k, v in (
        (r115_settings.R115_LOCAL, local),
        (r115_settings.R115_PLANT, plant),
        (r115_settings.R115_COMPLETED_BY, completed_by),
    ) if v is not None}

    parsed_day: int | None = None
    clear_day = False
    if due_day is not None:
        if due_day.strip() == "":
            clear_day = True
        else:
            try:
                parsed_day = int(due_day)
            except ValueError:
                raise HTTPException(
                    400,
                    detail={
                        "code": "due_day_not_a_number",
                        "message": (
                            f"{due_day!r} is not a day of the month. Send a "
                            "number from 1 to 31, or an empty value to clear "
                            "the deadline."
                        ),
                    },
                ) from None

    if parsed_day is not None and not (1 <= parsed_day <= 31):
        raise HTTPException(
            400,
            detail={
                "code": "due_day_out_of_range",
                "message": (
                    f"{parsed_day} is not a day of the month. The R-115 due day "
                    "is 1 to 31; it is read in the month after the period, and "
                    "a day past the end of that month falls back to its last "
                    "day."
                ),
            },
        )
    for key, value in sent.items():
        if len(value) > r115_settings.MAX_TEXT:
            raise HTTPException(
                400,
                detail={
                    "code": "setting_too_long",
                    "message": (
                        f"{key} is {len(value)} characters; the limit is "
                        f"{r115_settings.MAX_TEXT}. These are header fields on "
                        "a form, not a notes field."
                    ),
                },
            )

    if clear_day:
        company.set_setting(r115_settings.R115_DUE_DAY, None)
    elif parsed_day is not None:
        company.set_setting(r115_settings.R115_DUE_DAY, parsed_day)
    for key, value in sent.items():
        # ⚠️ An empty string CLEARS rather than storing "". `_text` already
        # reads "" back as unset, so storing it would leave a value the code
        # believes is absent — two states that look the same and are not.
        company.set_setting(key, value.strip() or None)

    after = r115_settings.all_settings(company)
    changed = {k: {"before": before[k], "after": after[k]}
               for k in after if before[k] != after[k]}
    if not changed:
        return {**after, "changed": False}

    audit_service.log_action(
        db, current_user.company_id, "payroll_union_form_settings_changed",
        "company", current_user.company_id, user_id=current_user.id,
        changes=changed,
    )
    db.commit()
    return {**after, "changed": True}


# ─────────────────────────────────────────────────────────────────────────────
# Payroll 4 Phase 1 — the register upload.
#
# ⚠️ **UPLOAD ONLY. NOTHING HERE READS PAYENTRY.** James's ruling: the register
# arrives as a file a person downloaded and chose to upload. There is no
# Payentry credential in this process, no scheduled pull, and no outbound call
# of any kind — so there is nothing here to be given a credential later by
# accident.
# ─────────────────────────────────────────────────────────────────────────────

#: Payroll 3. Payentry's own Employee Hours report, as a PDF.
HOURS_FORMAT_KEY = "payentry_employee_hours"


def _known_emp_ids(db: Session, tenant_id: str) -> set[str]:
    """⚠️ MOVED TO `roster_coverage.known_emp_ids` on 2026-12-07 so the email
    import and this route share one definition. Kept as a thin alias because
    four call sites in this file use the private name."""
    from app.services.payroll.roster_coverage import known_emp_ids

    return known_emp_ids(db, tenant_id)


#: A year of registers for one licensee is ~2 MB of PDF. 25 allows several
#: years in one file without allowing a wrong file to be read into memory.
MAX_REGISTER_BYTES = 25 * 1024 * 1024


@router.post("/register/upload")
@_records_upload_refusals
async def upload_register(
    file: UploadFile = File(...),
    # ⚠️ `payroll.upload`, NOT admin — changed 2026-11-13, same reasoning as
    # the hours upload. Susan pulls the Check Register from Payentry today;
    # importing it here is the same act. The data switch below still refuses
    # it outright while payroll data is off for the tenant.
    current_user: User = Depends(require_permission(PAYROLL_UPLOAD)),
    db: Session = Depends(get_db),
):
    """Import a Payentry Payroll Register PDF.

    ⚠️ **NOT ADMIN ONLY — this line said so until 2026-11-23, six commits
    after it stopped being true.** The gate above was deliberately widened to
    `payroll.upload` on 2026-11-13 so Susan could import the register, with a
    comment saying why, and the docstring directly beneath it went on claiming
    the old rule. Untested prose, in the place a reader checks first.

    ⚠️ And the PAGE that calls this is still `adminOnly`
    (`App.tsx`, `/payroll/setup`), so the permission this endpoint now accepts
    cannot actually reach it through the only surface that calls it. Recorded
    rather than resolved: who administers payroll data is a decision, not a
    defect to quietly fix inside a route.

    Refused outright for a tenant whose payroll data switch is off. Idempotent
    on (check number, check date, employee id): re-uploading an overlapping
    range counts the duplicates and changes nothing — and that re-upload is
    the one that writes rates onto checks loaded before the rate writer
    existed, which is why `rates_written` is in the response.

    The response carries the import report — unknown codes, employee ids with
    more than one candidate name, checks carrying both salary and union dues,
    and any check that did not add up. All of it is also stored on the import
    row, because a finding that lives only in a response body is a finding
    nobody can audit later.
    """
    content = await file.read()
    if len(content) > MAX_REGISTER_BYTES:
        raise HTTPException(413, f"Register exceeds {MAX_REGISTER_BYTES} bytes")
    if not content:
        raise HTTPException(422, "Register is empty")

    # ⚠️ THE DATA SWITCH, CHECKED BEFORE THE BYTES ARE INTERPRETED. Off by
    # default per tenant. A register is the most sensitive payroll file there
    # is — names, pay rates, child support, garnishments — so the switch gates
    # it for the same reason it gates the hours export, and first.
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)

    # ⚠️ **THE DETECTOR, WHICH THIS ENDPOINT NEVER CALLED — added 2026-12-07.**
    # `/weeks/upload` has routed on the bytes since 2026-11-23; this route went
    # straight to `import_register` and let the PARSER be the detector. That is
    # not merely inconsistent, it produces the worse sentence: a punch
    # workbook sent here came back as "could not be read as a readable Payroll
    # Register", which is true of a spreadsheet and tells a person nothing
    # about which card takes it.
    #
    # ⚠️ AFTER THE SWITCH, NOT BEFORE. The switch asks "may this tenant hold
    # payroll data at all" and must be answered before any byte of a register
    # is interpreted — identifying the report is already interpretation.
    detected = export_sniff.detect(content, filename=file.filename)
    if detected.kind != export_sniff.PAYROLL_REGISTER_PDF:
        # The sentence NAMES WHAT WAS EXPECTED, and where the other two
        # reports go, because this card is reached from the setup page where
        # all three could plausibly be dropped.
        message = detected.why or (
            f"{file.filename or 'That file'} is not a Payentry Payroll "
            "Register.")
        if detected.kind == export_sniff.EMPLOYEE_HOURS_PDF:
            message = (
                f"{file.filename or 'That file'} is the Employee Hours "
                "report, not the Payroll Register. Hours load from the "
                "week's upload card.")
        elif detected.kind == export_sniff.PUNCH_LOCATION_WORKBOOK:
            message = (
                f"{file.filename or 'That file'} is the Punch Location "
                "workbook. It goes with the week's hours, not here.")
        raise HTTPException(422, {"code": "register_not_recognised",
                                  "message": message})

    try:
        result = import_register(
            db,
            tenant_id=current_user.company_id,
            content=content,
            filename=file.filename or "register.pdf",
            uploaded_by_user_id=current_user.id,
        )
    except RegisterParseError as exc:
        # 422, not 500: the request is well-formed and the refusal is a stated
        # one — this file is not a readable Payroll Register.
        raise HTTPException(422, str(exc)) from exc

    audit_service.log_action(
        db,
        current_user.company_id,
        "payroll_register_imported",
        "payroll_register_import",
        result.import_id,
        user_id=current_user.id,
        changes={
            "filename": file.filename,
            "pages": result.pages,
            "checks_inserted": result.checks_inserted,
            "checks_duplicate": result.checks_duplicate,
            "checks_failed": result.checks_failed,
        },
    )
    db.commit()

    return {
        "import_id": result.import_id,
        "pages": result.pages,
        "checks_parsed": result.checks_parsed,
        "checks_inserted": result.checks_inserted,
        "checks_duplicate": result.checks_duplicate,
        "checks_failed": result.checks_failed,
        "summary_blocks_skipped": result.summary_blocks_skipped,
        # ⚠️ **SAID OUT LOUD, because a backfill upload inserts ZERO checks.**
        # James re-uploads the register to write rates onto a tenant that has
        # none: every check is a duplicate, nothing is inserted, and "0
        # inserted" with no other number reads as "nothing happened".
        "rates_written": result.rates_written,
        "departments_written": result.departments_written,
        # ⚠️ **THE FILE, NOT THE CHECKS — r240.** `checks_duplicate` says how
        # many checks were already here, which is 1,275 on a deliberate
        # re-upload and says nothing about whether this FILE has been read
        # before. `duplicate_of` names the earlier import of the same bytes,
        # or is null. It is a report, never a refusal: re-importing the same
        # register is how rates reach checks loaded before the rate writer.
        "duplicate_of": result.duplicate_of,
        "report": result.report,
    }


@router.get("/register/imports")
def list_register_imports(
    limit: int = 20,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Recent register imports, newest first.

    ⚠️ **THIS EXISTS SO A PAGE CAN STOP GUESSING WHETHER AN UPLOAD LANDED.**
    Added 2026-11-17. Until now nothing could answer "did my import go
    through?" from outside the upload's own response — so a client that got no
    response had no way to find out, and the payroll setup page said "nothing
    has been changed", which it could not know.

    A failed request is the case this is for, and it is the one where the
    client's own account is worth least: a CORS rejection, a timeout or a reset
    on the RETURN leg produces a client-side error for work the server may have
    completed. The only trustworthy account of whether a request arrived comes
    from the thing it arrived at.

    ⚠️ **NOT GATED ON THE DATA SWITCH, matching every other read on this
    router.** The switch gates WRITES — `assert_payroll_data_enabled` is called
    on the uploads and the reconcile, not on the reads. That asymmetry is
    deliberate and documented in `data_gate.py`; this endpoint follows it
    rather than introducing a third rule. It returns counts and filenames, not
    pay data.
    """
    limit = max(1, min(limit, 100))
    rows = (
        db.query(PayrollRegisterImport)
        .filter(PayrollRegisterImport.tenant_id == current_user.company_id)
        .order_by(PayrollRegisterImport.created_at.desc())
        .limit(limit)
        .all()
    )
    return {
        "imports": [
            {
                "import_id": r.id,
                "filename": r.filename,
                "pages": r.pages,
                "checks_parsed": r.checks_parsed,
                "checks_inserted": r.checks_inserted,
                "checks_duplicate": r.checks_duplicate,
                "checks_failed": r.checks_failed,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                # The stored report, so a client that lost the upload response
                # can still show the findings rather than only the counts.
                "report": r.report or {},
            }
            for r in rows
        ],
        "count": len(rows),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Payroll 4 Phase 3 — the rulebook, readable.
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/rules")
def get_rule_sets(
    # ⚠️ READ-ONLY for the payroll area, changed 2026-11-13. Susan needs to see
    # which rules produced a figure she is about to approve — a dues result
    # carries its `rule_set_id` and that is meaningless if she cannot read the
    # set. EDITING the rulebook remains an administration act and there is no
    # write endpoint here at all; rule sets are seeded by script.
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Every effective-dated rule set for this tenant, newest first.

    ⚠️ **EACH VALUE COMES WITH WHO SETTLED IT.** Payroll 1 shipped ten
    constants of which seven faithfully reproduced the accountant's workbook
    and three were open questions, and nothing in the data told them apart — a
    reader seeing `sick_in_dues_hours = True` could not know whether that was a
    decision or a placeholder. `provenance` answers that per key:
    `confirmed` (a person with the authority said so), `measured` (derived from
    real data), `assumed` (reproduces the workbook, nobody confirmed it), or
    `disputed` (two sources disagree and it is NOT settled).

    A `disputed` key is the important one: it means the stored value is being
    used because something has to be, not because it is agreed.
    """
    rows = (
        db.query(PayrollRuleSet)
        .filter(PayrollRuleSet.tenant_id == current_user.company_id)
        .order_by(PayrollRuleSet.effective_date.desc())
        .all()
    )
    out = []
    for row in rows:
        provenance = row.rule_provenance or {}
        out.append({
            "id": row.id,
            "effective_date": row.effective_date.isoformat(),
            "values": {field: str(getattr(row, field)) for field in RULE_FIELDS},
            "provenance": {
                field: provenance.get(field, {"status": "assumed", "source": ""})
                for field in RULE_FIELDS
            },
            "disputed_keys": sorted(
                k for k, v in provenance.items()
                if isinstance(v, dict) and v.get("status") == "disputed"
            ),
        })
    return {"rule_sets": out, "statuses": list(RULE_STATUSES)}


@router.get("/register/people/status")
def register_people_status(
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """What the payroll roster holds, and when it was last reconciled.

    ⚠️ **THIS EXISTS BECAUSE THE OBVIOUS FOLLOW-UP CHECK WAS THE THING THAT
    TIMED OUT.** Measured on production 2026-11-17: the reconcile answered
    **499 after 125 s** — the browser hung up and the server committed 19 s
    later. The first fix proposed for that was "re-run the dry run and see
    whether any `fill` proposals remain", which is the SAME call: a dry run
    took 153 s against the same data. A check that costs what the thing it
    checks cost is not a check.

    So this is four counts and a timestamp — O(1) queries, no rule
    resolution, no per-check arithmetic.

    ⚠️ `last_reconciled_at` COMES FROM THE AUDIT LOG, not from a column on the
    roster, because the audit row is written only on the APPLY path. A roster
    row can be created by other means; "somebody ran the reconcile and it
    committed" is a fact only the audit trail holds.

    Not gated on the data switch, matching every other read on this router.
    """
    tid = current_user.company_id
    total = (
        db.query(PayrollReportEmployee)
        .filter(PayrollReportEmployee.tenant_id == tid)
        .count()
    )
    named = (
        db.query(PayrollReportEmployee)
        .filter(PayrollReportEmployee.tenant_id == tid,
                PayrollReportEmployee.display_name.isnot(None))
        .count()
    )
    members = (
        db.query(PayrollReportEmployee)
        .filter(PayrollReportEmployee.tenant_id == tid,
                PayrollReportEmployee.is_union_member.is_(True))
        .count()
    )
    last = db.execute(text(
        "SELECT created_at FROM audit_logs "
        "WHERE company_id = :c AND action = 'payroll_register_people_reconciled' "
        "ORDER BY created_at DESC LIMIT 1"
    ), {"c": tid}).scalar()
    return {
        "employees": total,
        "with_display_name": named,
        "union_members": members,
        "last_reconciled_at": last.isoformat() if last else None,
    }


@router.post("/register/people/reconcile")
def reconcile_register_people(
    apply: bool = Form(False),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Compare the imported register against the payroll roster.

    Admin only, behind the payroll data switch. **Dry run unless `apply` is
    true**, and even then only `fill` proposals are written.

    ⚠️ **IT NEVER OVERWRITES A CURATED FACT.** Every fact the register
    establishes is one somebody may have corrected by hand — a fixed display
    name, a membership flag set for a member between vacation entitlements. So
    a proposal is `fill` (the roster has nothing, nothing to lose), `agree`
    (already says this), or `conflict` (they disagree and a person decides).
    `conflict` is returned and never written.

    ⚠️ **AND `is_union_member` ONLY EVER FILLS UPWARD.** A dues deduction
    PROVES membership; its absence disproves nothing, because a member on
    leave, between entitlements, or simply not paid in the uploaded range has
    no dues line to show.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)

    # ⚠️ RESOLVED PER CHECK DATE, AND IT REFUSES RATHER THAN FALLING BACK.
    # `resolve_rule_set` deliberately raises when a tenant has no rule set
    # effective on a date, because a dues figure computed from code defaults is
    # a figure that cannot say which rules produced it. A register spans a year,
    # so the rules are resolved per check rather than once.
    # ⚠️ **MEMOISED PER CHECK DATE, AND THE COMMENT BELOW USED TO EXPLAIN WHY
    # IT WAS NOT.** "A register spans a year, so the rules are resolved per
    # check rather than once" is correct about the REQUIREMENT and was being
    # satisfied by re-querying for every check.
    #
    # Measured on production 2026-11-17: `resolve_rule_set` was called **629
    # times across 52 distinct check dates**. The rule set in force on a given
    # date cannot change between two checks that share that date, so 577 of
    # those 629 calls asked a question already answered.
    #
    # ⚠️ **AND THIS IS A CANDIDATE, NOT A DIAGNOSIS.** The reconcile took ~145 s
    # in production and 153 s in a local dry run, and the phase split was never
    # attributed. A 12× cut in rule resolution is worth having on its own; it is
    # NOT a claim that the request now fits inside a browser's patience. The
    # status endpoint above is what makes a slow run survivable, and the two
    # fixes are deliberately independent.
    _rules_by_date: dict = {}

    def rules_for_date(when):
        if when not in _rules_by_date:
            row = payroll_service.resolve_rule_set(db, current_user.company_id, when)
            # Resolution RAISES for a date no rule set covers — deliberately,
            # so a dues figure can always name the rules that produced it.
            #
            # ⚠️ **CACHING AFTER THE CALL IS DEFENSIVE, NOT LOAD-BEARING, AND
            # THE FIRST VERSION OF THIS COMMENT CLAIMED OTHERWISE.** It said a
            # refusal "is never memoised as an answer", which reads as a
            # protection. Break-tested by caching BEFORE resolution: every test
            # stayed green, because this memo is per-REQUEST and the raise
            # aborts that request — so a poisoned entry has no second reader.
            # The protection comes from the memo's lifetime, not from this
            # ordering. Kept anyway: it survives someone later lifting the memo
            # to a wider scope, which is exactly when it would start to matter.
            # CLAUDE.md §11, "a guard whose protection is supplied by a layer
            # beneath it".
            _rules_by_date[when] = payroll_service.rules_from_row(row)
        return _rules_by_date[when]

    try:
        proposals, facts = reconcile(
            db, tenant_id=current_user.company_id, rules_for_date=rules_for_date)
    except payroll_service.PayrollError as exc:
        # 409, not 500: the request is fine and the refusal is a stated one —
        # this tenant has no rulebook covering the checks it has imported.
        raise HTTPException(409, str(exc)) from exc

    applied = []
    if apply:
        applied = apply_fills(db, tenant_id=current_user.company_id,
                              proposals=proposals)
        audit_service.log_action(
            db,
            current_user.company_id,
            "payroll_register_people_reconciled",
            "payroll_report_employee",
            None,
            user_id=current_user.id,
            changes={"applied": [
                {"emp_id": p.emp_id, "field": p.field, "value": str(p.register_says)}
                for p in applied
            ]},
        )
        db.commit()

    def shape(p):
        return {"emp_id": p.emp_id, "field": p.field,
                "register_says": str(p.register_says),
                "roster_says": None if p.roster_says is None else str(p.roster_says),
                "verdict": p.verdict, "why": p.why}

    return {
        "employees_seen": len(facts),
        "union_members_proved": sum(1 for f in facts.values() if f["is_union_member"]),
        "applied": [shape(p) for p in applied],
        "proposals": [shape(p) for p in proposals],
        "conflicts": [shape(p) for p in proposals if p.verdict == "conflict"],
        # ⚠️ Reported, never merged: an id with two printed names is either a
        # parse fault or a real name change, and only a person can tell.
        "ambiguous_names": {
            emp_id: f["name_candidates"] for emp_id, f in facts.items()
            if len(f["name_candidates"]) > 1
        },
        "dry_run": not apply,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Payroll 4 Phase 6 — the R-115 union remittance form.
#
# ⚠️ Two remittance reports exist on purpose and are named distinctly:
#   `monthly_dues_remittance`  — from the HOURS export: dues the rules IMPLY
#   `union_remittance_r115`    — from the REGISTER: dues actually DEDUCTED
# They disagree on 76 checks in a measured year. The form sent to the union
# must state what was taken; the other report is how you learn whether what
# was taken was right. Collapsing them would lose that.
# ─────────────────────────────────────────────────────────────────────────────


def _form_shape(form: PayrollUnionFormR115) -> dict:
    return {
        "id": form.id,
        "year": form.year,
        "month": form.month,
        "status": form.status,
        "member_count": form.member_count,
        "total_dues": str(form.total_dues),
        "total_hours": str(form.total_hours),
        "submitted_at": form.submitted_at.isoformat() if form.submitted_at else None,
        "filed_at": form.filed_at.isoformat() if form.filed_at else None,
        "superseded_by_id": form.superseded_by_id,
        "table": form.rows,
        # ⚠️ **THE REMITTANCE, AND IT IS NOT LINE 4.** This field was built
        # as `line_4` on 2026-11-18 and corrected the same day: line 4 is
        # Total Earnings, and the money is the un-numbered Total Remittance.
        # Served rather than derived client-side so one mapping exists.
        "total_remittance": r115_service.total_remittance(
            (form.rows or {}).get("totals") or {"dues_deducted": str(form.total_dues)}
        ),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Payroll employee status — the entrance r234 never had.
#
# ⚠️ `r234` added `payroll_status` / `payroll_status_since` and NOTHING COULD
# WRITE THEM. Measured on production 2026-11-21: 0 of 30 employees carried a
# value, while the R-115's line 1 and `roster_coverage`'s excused branch both
# read them — so line 1 fell back to counting checks and the excused branch
# had never once been taken.
# ─────────────────────────────────────────────────────────────────────────────


def _employee_or_404(db: Session, tenant_id: str, employee_id: str):
    from app.models.payroll_report import PayrollReportEmployee

    emp = (db.query(PayrollReportEmployee)
           .filter(PayrollReportEmployee.tenant_id == tenant_id,
                   PayrollReportEmployee.id == employee_id)
           .first())
    if emp is None:
        # ⚠️ Filtered on tenant FIRST, so another tenant's employee is a 404
        # and not a 403 — a 403 would confirm the id exists.
        raise HTTPException(404, "no such employee for this company")
    return emp


@router.get("/people")
def list_people(
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Every person on the payroll roster, whether or not they worked a week.

    ⚠️ **DECLARED BEFORE `/employees/{employee_id}/…`**, and on its own path
    rather than `/employees`, so no parameterised route can swallow it.

    ⚠️ **THIS IS THE ENTRANCE THE ROSTER CONTROLS NEVER HAD.** Status and union
    membership could only be set from a pane that opens off the week table —
    which lists people with hours THIS week. The people whose status actually
    needs recording are precisely the ones with no hours.
    """
    return {"people": people.listing(db, tenant_id=current_user.company_id)}


@router.get("/people/missing-from-roster")
def people_missing_from_roster(
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Who the register has paid that the people list has no row for.

    ⚠️ **DECLARED BEFORE `/people/{employee_id}`**, or the parameterised route
    swallows it and `employee_id` arrives as the literal string
    "missing-from-roster".

    ⚠️ **CHEAP ON PURPOSE.** This is what tells somebody whether the Add
    control is worth pressing, and the only existing entrance —
    `/payroll/setup` card 3 — costs 111 s because it derives every fact for
    every employee. `register_people_status` records the rule this follows:
    *"A check that costs what the thing it checks cost is not a check."*
    """
    found = from_register.missing_from_roster(db, tenant_id=current_user.company_id)
    return {"people": [c.as_dict() for c in found]}


@router.post("/people/from-register/{emp_id}", status_code=201)
def add_person_from_register(
    emp_id: str,
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Create one roster row from the register, for somebody who has none.

    ⚠️ **`payroll.approve`, MATCHING THE PANE'S OTHER TWO WRITES, NOT
    `require_admin` LIKE THE FULL RECONCILE.** The reconcile is admin-only
    because it rewrites every fact about every employee. This creates ONE row
    that does not exist and overwrites nothing, which is the same kind of act
    as recording that somebody left — and Susan is the person who knows.

    ⚠️ **RECALCULATES, BECAUSE A NEW MEMBER CHANGES WHAT EVERY OPEN WEEK
    OWES.** Same transaction, same reporting as every other roster write.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)

    _rules_by_date: dict[date, object] = {}

    def rules_for_date(when: date):
        # ⚠️ Per check date and refusing rather than falling back — the same
        # contract the full reconcile uses. A register spans a year and the
        # rulebook is effective-dated.
        if when not in _rules_by_date:
            row = payroll_service.resolve_rule_set(db, current_user.company_id, when)
            _rules_by_date[when] = payroll_service.rules_from_row(row)
        return _rules_by_date[when]

    try:
        made = from_register.add_one(
            db, tenant_id=current_user.company_id, emp_id=emp_id,
            rules_for_date=rules_for_date)
    except from_register.AlreadyOnTheRoster as exc:
        raise HTTPException(409, str(exc)) from exc
    except from_register.NotInTheRegister as exc:
        raise HTTPException(404, str(exc)) from exc
    except payroll_service.PayrollError as exc:
        # The tenant has no rulebook covering this person's checks. A stated
        # refusal, not a fault — 409, as the reconcile route returns.
        raise HTTPException(409, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_person_added_from_register",
        "payroll_report_employee", made["employee_id"], user_id=current_user.id,
        changes={"emp_id": emp_id, "display_name": made["display_name"],
                 "is_union_member": made["is_union_member"]})
    recalc = autocalculate.recalculate_open_weeks(
        db, tenant_id=current_user.company_id)
    db.commit()
    return {**made, "recalculated": autocalculate.summarise(recalc)}


@router.get("/people/{employee_id}")
def get_person(
    employee_id: str,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """One person, with what a decision about them needs.

    The same assembler the week's questions use, so a question and the pane it
    opens cannot disagree about the person they are both describing.
    """
    emp = _employee_or_404(db, current_user.company_id, employee_id)
    return people.describe(db, tenant_id=current_user.company_id, employee=emp)


@router.get("/employees/{employee_id}/status")
def get_employee_status(
    employee_id: str,
    current_user: User = Depends(require_permission("payroll.view")),
    db: Session = Depends(get_db),
):
    """One employee's current payroll status, and how it got there."""
    from app.services.payroll import employee_status as status_service

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    emp = _employee_or_404(db, current_user.company_id, employee_id)
    rows = status_service.history(db, employee_id=emp.id)

    names: dict[str, str] = {}
    ids = {r.changed_by_user_id for r in rows if r.changed_by_user_id}
    if ids:
        for u in db.query(User).filter(User.id.in_(ids)).all():
            names[u.id] = f"{u.first_name} {u.last_name}".strip() or u.email

    status, since = status_service.current(emp)
    return {
        "employee_id": emp.id,
        "display_name": emp.display_name,
        # ⚠️ `null` MEANS NOBODY HAS SAID, and is not the same as "active".
        # The client words the difference; the server does not collapse it.
        "status": status,
        "since": since.isoformat() if since else None,
        "history": [status_service.shape_change(r, by_name=names.get(
            r.changed_by_user_id)) for r in rows],
    }


@router.put("/employees/{employee_id}/status", status_code=201)
def set_employee_status(
    employee_id: str,
    status: str = Form(...),
    since: date = Form(...),
    reason: str = Form(...),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Record a status change. Appends history; never an overwrite.

    ⚠️ **`payroll.approve`, NOT ADMIN.** Susan is the person who knows that
    somebody left — she reconciles the roster against the register every
    week. Requiring an admin would mean the fact is known by one person and
    recordable only by another, which is how it stays unrecorded.
    """
    from app.services.payroll import employee_status as status_service

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    emp = _employee_or_404(db, current_user.company_id, employee_id)
    before = status_service.current(emp)
    try:
        change = status_service.set_status(
            db, employee=emp, status=status, since=since, reason=reason,
            user_id=current_user.id)
    except status_service.EmployeeStatusError as exc:
        raise HTTPException(400, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_employee_status_changed",
        "payroll_report_employee", emp.id, user_id=current_user.id,
        changes={"status": {"before": before[0], "after": change.status},
                 "since": {"before": before[1].isoformat() if before[1] else None,
                           "after": change.since.isoformat()},
                 "reason": change.reason},
    )
    # ⚠️ Recomputed for the same reason as the union change: a status is one of
    # the facts the week's findings are derived from, and "left" is what stops
    # an absent person being reported as a missing member.
    recalc = autocalculate.recalculate_open_weeks(
        db, tenant_id=current_user.company_id)
    db.commit()
    return {
        **status_service.shape_change(
            change,
            by_name=f"{current_user.first_name} {current_user.last_name}".strip()),
        "recalculated": autocalculate.summarise(recalc),
    }


@router.get("/employees/{employee_id}/union")
def get_union_membership(
    employee_id: str,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """What the roster records about this person's union membership."""
    from app.services.payroll import union_membership

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    emp = _employee_or_404(db, current_user.company_id, employee_id)
    return union_membership.shape(emp)


@router.put("/employees/{employee_id}/union", status_code=201)
def set_union_membership(
    employee_id: str,
    is_union_member: bool | None = Form(None),
    union_join_date: str | None = Form(None),
    probation_end_date: str | None = Form(None),
    dues_card_signed_date: str | None = Form(None),
    initiation_fee_due: bool | None = Form(None),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Record union membership, probation and the dues card for one person.

    ⚠️ **THIS ROUTE EXISTS BECAUSE `r249` SHIPPED TWO COLUMNS NOBODY COULD
    FILL.** The only roster writes were `new-people` (which needs held hours in
    a specific week), the payroll-status route, and card 3's fill-from-register
    — and card 3 can only mark somebody a union member once the register shows
    a dues deduction for them, which cannot happen while they are on probation.
    Patrick Davis is exactly that: a union hire whose dues have not started, so
    the fact that would start them is the one fact nothing could record.

    ⚠️ **`payroll.approve`, NOT ADMIN**, for the same reason as the status
    route: Susan is the person who knows, and a fact known by one person and
    recordable only by another stays unrecorded.

    ⚠️ **AN OMITTED FIELD IS LEFT ALONE; AN EMPTY ONE CLEARS THE DATE.** A form
    that could not tell "I did not touch the dues card" from "there is no dues
    card" would make one of those unsayable, and both are things somebody
    means. `""` is the clear; absence is the no-op.
    """
    from app.services.payroll import union_membership

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    emp = _employee_or_404(db, current_user.company_id, employee_id)

    def _date_or_clear(value: str | None, field: str):
        if value is None:
            return _ABSENT
        if value.strip() == "":
            return None
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise HTTPException(422, {
                "code": "bad_date",
                "message": f"{value!r} is not a date in YYYY-MM-DD form "
                           f"({field}).",
            }) from exc

    updates: dict = {}
    for field, raw in (("union_join_date", union_join_date),
                       ("probation_end_date", probation_end_date),
                       ("dues_card_signed_date", dues_card_signed_date)):
        parsed = _date_or_clear(raw, field)
        if parsed is not _ABSENT:
            updates[field] = parsed
    if is_union_member is not None:
        updates["is_union_member"] = is_union_member
    if initiation_fee_due is not None:
        updates["initiation_fee_due"] = initiation_fee_due

    try:
        change = union_membership.set_membership(db, employee=emp,
                                                 updates=updates)
    except union_membership.UnionMembershipError as exc:
        raise HTTPException(422, str(exc)) from exc

    # ⚠️ **AUDITED WITH BOTH HALVES, because this record decides whether a
    # person is charged union dues.** A no-op writes nothing, so the trail
    # stays readable.
    if change.changes:
        audit_service.log_action(
            db, current_user.company_id, "payroll_union_membership_changed",
            "payroll_report_employee", emp.id, user_id=current_user.id,
            changes=change.changes)
    # ⚠️ **A UNION CHANGE CHANGES WHAT EVERY OPEN WEEK OWES.** Davis becoming a
    # member adds his dues to week 44 and to anything else unapproved. Before
    # this the roster moved and the figures did not.
    recalc = autocalculate.recalculate_open_weeks(
        db, tenant_id=current_user.company_id)
    db.commit()
    return {**union_membership.shape(emp), "changed": list(change.moved),
            "recalculated": autocalculate.summarise(recalc)}


# ─────────────────────────────────────────────────────────────────────────────
# Payroll 5c — vacation.
#
# ⚠️ **ONE GET FOR THE PANE, AS 5b DID FOR THE FORM.** Allowance, used,
# scheduled, remaining, this year's pay lines and the prior-year basis arrive
# together. A pane assembled from five calls renders five times and shows four
# intermediate states that are each briefly wrong.
# ─────────────────────────────────────────────────────────────────────────────


def _vacation_rules(db: Session, tenant_id: str):
    """The rule set in force today, or the code defaults.

    Mirrors `current_week`'s handling: `resolve_rule_set` RAISES when no set
    covers the date, and a tenant with no rulebook must still be able to open
    the pane and be told what is missing.
    """
    if _has_rule_set(db, tenant_id):
        return payroll_service.rules_from_row(
            payroll_service.resolve_rule_set(db, tenant_id, date.today()))
    return DEFAULT_RULES


def _shape_vacation(v) -> dict:
    return {"id": v.id, "start_date": str(v.start_date),
            "end_date": str(v.end_date), "hours": str(v.hours),
            "status": v.status, "source": v.source}


def _shape_payment(p) -> dict:
    return {"id": p.id, "vacation_id": p.vacation_id,
            "part_index": p.part_index, "part_count": p.part_count,
            "week_end_date": str(p.week_end_date),
            "vac_pay": str(p.vac_pay), "vac_bonus": str(p.vac_bonus),
            "rate": str(p.rate) if p.rate is not None else None,
            "hours": str(p.hours)}


@router.get("/employees/{employee_id}/vacation")
def get_vacation(
    employee_id: str,
    year: int | None = None,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """One person's vacation year — the pane, in a single call."""
    from app.services.payroll.vacation import service as vac_service

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    emp = _employee_or_404(db, current_user.company_id, employee_id)
    yr = year or date.today().year
    rules = _vacation_rules(db, current_user.company_id)
    view = vac_service.year_view(db, tenant_id=current_user.company_id,
                                 employee=emp, year=yr, rules=rules)

    ent = view.entitlement
    prior = view.prior
    return {
        "employee_id": emp.id,
        "display_name": emp.display_name,
        "union_member": bool(emp.is_union_member),
        "hire_date": str(emp.hire_date) if emp.hire_date else None,
        "year": yr,
        "entitlement": {
            # ⚠️ `null` HOURS IS A STATE, not zero. Nobody has a hire date yet.
            "hours": str(ent.hours) if ent.hours is not None else None,
            "basis": ent.basis, "source": ent.source,
            "years_of_service": ent.years_of_service,
            "why_not": ent.why_not,
        },
        "used_hours": str(view.used_hours),
        "scheduled_hours": str(view.scheduled_hours),
        "remaining_hours": (str(view.remaining_hours)
                            if view.remaining_hours is not None else None),
        "vacations": [_shape_vacation(v) for v in view.vacations],
        "payments": [_shape_payment(p) for p in view.payments],
        "prior_year": {
            "year": prior.year, "basis": prior.basis,
            "gross": str(prior.gross) if prior.gross is not None else None,
            "hours": str(prior.hours) if prior.hours is not None else None,
            "source": prior.source,
            "usable": prior.usable,
            # ⚠️ THE COVERAGE SENTENCE, ALWAYS — it is what turns "we cannot
            # compute this" from a refusal into something actionable.
            "coverage": prior.coverage.sentence(),
            "covers_year": prior.coverage.covers_year,
            "register_gross": (str(prior.register_gross)
                               if prior.register_gross is not None else None),
            "register_hours": (str(prior.register_hours)
                               if prior.register_hours is not None else None),
        },
    }


@router.post("/employees/{employee_id}/vacation", status_code=201)
def add_vacation(
    employee_id: str,
    start_date: date = Form(...),
    end_date: date = Form(...),
    hours: Decimal = Form(...),
    source: str = Form(...),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Record a union pick or an approved request. Audited."""
    from app.services.payroll.vacation import service as vac_service

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    emp = _employee_or_404(db, current_user.company_id, employee_id)
    try:
        row = vac_service.record_vacation(
            db, tenant_id=current_user.company_id, employee=emp,
            start=start_date, end=end_date, hours=hours, source=source,
            user_id=current_user.id)
    except vac_service.VacationError as exc:
        raise HTTPException(400, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_vacation_recorded",
        "payroll_vacation", row.id, user_id=current_user.id,
        changes={"employee_id": emp.id, "start_date": str(start_date),
                 "end_date": str(end_date), "hours": str(hours),
                 "source": row.source})
    db.commit()
    return _shape_vacation(row)


@router.put("/employees/{employee_id}/prior-year/{year}", status_code=201)
def set_prior_year(
    employee_id: str,
    year: int,
    gross: Decimal = Form(...),
    hours: Decimal = Form(...),
    source: str = Form(...),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Enter prior-year gross and hours when the registers cannot give them.

    ⚠️ **THE SOURCE IS REQUIRED AND NON-BLANK** — "2025 Vac Calc tab". A typed
    figure whose origin nobody can name is a figure nobody can check, and this
    one sets somebody's vacation rate for a year.
    """
    from app.models.payroll_report import PayrollPriorYearFigures

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    emp = _employee_or_404(db, current_user.company_id, employee_id)
    if not (source or "").strip():
        raise HTTPException(400, "An entered prior-year figure needs its source.")
    if hours is None or hours <= 0:
        raise HTTPException(400, "Prior-year hours must be more than zero; the "
                                 "average hourly rate divides by them.")

    row = (db.query(PayrollPriorYearFigures)
           .filter(PayrollPriorYearFigures.tenant_id == current_user.company_id,
                   PayrollPriorYearFigures.employee_id == emp.id,
                   PayrollPriorYearFigures.year == year).first())
    before = {"gross": str(row.gross), "hours": str(row.hours)} if row else None
    if row is None:
        row = PayrollPriorYearFigures(
            tenant_id=current_user.company_id, employee_id=emp.id, year=year,
            gross=gross, hours=hours, source=source.strip(),
            entered_by_user_id=current_user.id)
        db.add(row)
    else:
        # ⚠️ ONE ROW PER PERSON PER YEAR — a second entry is an EDIT, so "what
        # is her prior year" has one answer. The audit record carries the old
        # values; the figure itself is not a history.
        row.gross, row.hours = gross, hours
        row.source, row.entered_by_user_id = source.strip(), current_user.id
    db.flush()
    audit_service.log_action(
        db, current_user.company_id, "payroll_prior_year_entered",
        "payroll_prior_year_figures", row.id, user_id=current_user.id,
        changes={"employee_id": emp.id, "year": year, "before": before,
                 "after": {"gross": str(gross), "hours": str(hours)},
                 "source": row.source})
    db.commit()
    return {"employee_id": emp.id, "year": year, "gross": str(row.gross),
            "hours": str(row.hours), "source": row.source}


@router.put("/employees/{employee_id}/entitlement/{year}", status_code=201)
def set_entitlement(
    employee_id: str,
    year: int,
    hours: Decimal = Form(...),
    source: str = Form(...),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Override the allowance for one person for one year, with its source."""
    from app.models.payroll_report import PayrollVacationEntitlement

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    emp = _employee_or_404(db, current_user.company_id, employee_id)
    if not (source or "").strip():
        raise HTTPException(
            400, "An allowance set by hand needs its source — these are set by "
                 "agreement, and the agreement is what somebody checks later.")
    if hours is None or hours < 0:
        raise HTTPException(400, "An allowance cannot be negative.")

    row = (db.query(PayrollVacationEntitlement)
           .filter(PayrollVacationEntitlement.tenant_id == current_user.company_id,
                   PayrollVacationEntitlement.employee_id == emp.id,
                   PayrollVacationEntitlement.year == year).first())
    before = str(row.hours) if row else None
    if row is None:
        row = PayrollVacationEntitlement(
            tenant_id=current_user.company_id, employee_id=emp.id, year=year,
            hours=hours, source=source.strip(), set_by_user_id=current_user.id)
        db.add(row)
    else:
        row.hours, row.source = hours, source.strip()
        row.set_by_user_id = current_user.id
    db.flush()
    audit_service.log_action(
        db, current_user.company_id, "payroll_vacation_entitlement_set",
        "payroll_vacation_entitlements", row.id, user_id=current_user.id,
        changes={"employee_id": emp.id, "year": year, "before": before,
                 "after": str(hours), "source": row.source})
    db.commit()
    return {"employee_id": emp.id, "year": year, "hours": str(row.hours),
            "source": row.source}


def _vacation_or_404(db: Session, tenant_id: str, vacation_id: str):
    from app.models.payroll_report import PayrollVacation

    row = (db.query(PayrollVacation)
           .filter(PayrollVacation.tenant_id == tenant_id,
                   PayrollVacation.id == vacation_id).first())
    if row is None:
        raise HTTPException(404, "no such vacation for this company")
    return row


def _working_for(db: Session, tenant_id: str, vacation, checks: int):
    """The Focus's step 2: the working, or why it cannot be shown."""
    from app.services.payroll.vacation import pay as pay_service
    from app.services.payroll.vacation import service as vac_service

    emp = _employee_or_404(db, tenant_id, vacation.employee_id)
    rules = _vacation_rules(db, tenant_id)
    year = vacation.start_date.year
    view = vac_service.year_view(db, tenant_id=tenant_id, employee=emp,
                                 year=year, rules=rules)

    # ⚠️ **THE BONUS DIVISOR IS THE YEAR'S PAYMENT COUNT, AND THIS VACATION'S
    # CHECKS ARE PART OF IT.** Already-approved payments plus the ones about to
    # be made. Counting only this vacation's checks would pay the whole year's
    # bonus with every vacation.
    already = vac_service.payments_in_year(db, tenant_id=tenant_id,
                                           employee_id=emp.id, year=year)
    try:
        if emp.is_union_member:
            if not view.prior.usable:
                return None, view, (
                    f"{view.prior.coverage.sentence()} Enter "
                    f"{view.prior.year}'s gross and hours, with their source, "
                    "before this can be worked out.")
            if view.entitlement.hours is None:
                return None, view, view.entitlement.why_not
            working = pay_service.union_pay(
                hours=vacation.hours,
                prior_year_gross=view.prior.gross,
                prior_year_hours=view.prior.hours,
                entitlement_hours=view.entitlement.hours,
                rules=rules, checks=checks,
                bonus_part_start=already + 1,
                bonus_part_count=already + checks)
        else:
            rate = _regular_rate_for(db, tenant_id, emp, vacation.start_date)
            if rate is None:
                return None, view, (
                    "No pay rate is on file for this person on or before "
                    f"{vacation.start_date}, so vacation pay cannot be worked "
                    "out.")
            working = pay_service.non_union_pay(
                hours=vacation.hours, regular_rate=rate, checks=checks)
    except pay_service.VacationPayUnavailable as exc:
        return None, view, str(exc)
    return working, view, None


def _regular_rate_for(db: Session, tenant_id: str, emp, on: date):
    """The most recent effective rate on or before `on`.

    ⚠️ **THIS FUNCTION WAS BROKEN WHEN IT SHIPPED IN #50 AND NOTHING NOTICED.**
    It queried `PayrollRate.tenant_id`, `PayrollRate.emp_id` and
    `PayrollRate.hourly_rate` — **none of which exist**. The real columns are
    `employee_id` and `reg_rate`, and the table carries no tenant column at
    all (it is scoped through the employee row). Opening a NON-UNION person's
    vacation pay would have raised `AttributeError`.

    It shipped because every vacation test used a union member, so the
    non-union branch was never driven — a guard reasoned from one caller,
    which this repo has a standing entry about. Found in the week-44 dress
    rehearsal, by looking at `PayrollRate`'s actual columns for an unrelated
    reason.

    ⚠️ **AND IT NOW USES `service.resolve_rate` RATHER THAN A SECOND QUERY.**
    A private copy of "which rate applies on a date" is a second answer to a
    question the engine already answers, and the two would diverge.
    """
    row = payroll_service.resolve_rate(db, emp.id, on)
    return Decimal(str(row.reg_rate)) if row and row.reg_rate is not None else None


def _shape_working(w) -> dict:
    return {
        "union": w.union, "hours": str(w.hours),
        "rate": str(w.rate) if w.rate is not None else None,
        "rate_truncate_dp": w.rate_truncate_dp,
        "prior_year_gross": (str(w.prior_year_gross)
                             if w.prior_year_gross is not None else None),
        "prior_year_hours": (str(w.prior_year_hours)
                             if w.prior_year_hours is not None else None),
        "entitlement_hours": (str(w.entitlement_hours)
                              if w.entitlement_hours is not None else None),
        "bonus_year_total": (str(w.bonus_year_total)
                             if w.bonus_year_total is not None else None),
        "vac_total": str(w.vac_total), "bonus_total": str(w.bonus_total),
        "parts": [{"index": p.index, "count": p.count, "hours": str(p.hours),
                   "vac_pay": str(p.vac_pay), "vac_bonus": str(p.vac_bonus),
                   "total": str(p.total)} for p in w.parts],
    }


@router.get("/vacations/{vacation_id}/pay")
def vacation_pay_working(
    vacation_id: str,
    checks: int = 1,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """The Focus: how it would be paid in `checks` checks, and the working."""
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    vacation = _vacation_or_404(db, current_user.company_id, vacation_id)
    working, view, unavailable = _working_for(
        db, current_user.company_id, vacation, checks)
    return {
        "vacation": _shape_vacation(vacation),
        "checks": checks,
        # ⚠️ Read off the EMPLOYEE, not inferred. My first version wrote
        # `bool(view.entitlement is not None) and None`, which is `None`
        # always — a field that can only ever be null, which §11 names as
        # worse than an absent one because null reads as measured-and-empty.
        "union": bool(working.union) if working else None,
        "working": _shape_working(working) if working else None,
        # ⚠️ A SENTENCE, NOT A BARE null. The Focus renders this instead of the
        # working, and it names what is missing and who can supply it.
        "unavailable": unavailable,
        "already_paid_parts": len(view.payments),
    }


@router.post("/vacations/{vacation_id}/approve", status_code=201)
def approve_vacation_pay(
    vacation_id: str,
    checks: int = Form(1),
    week_end_date: date = Form(...),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Approve the pay. Writes the `Vac` and `VacBonus` lines for the week."""
    from app.models.payroll_report import PayrollVacationPayment

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    vacation = _vacation_or_404(db, current_user.company_id, vacation_id)
    if vacation.status == "paid":
        # ⚠️ 409, NOT A SECOND SET OF LINES. Approving twice would pay the week
        # twice AND move every other bonus part's cents, because the divisor
        # is the year's payment count.
        raise HTTPException(409, "This vacation has already been approved.")
    if vacation.status == "cancelled":
        raise HTTPException(409, "This vacation was cancelled.")

    working, _view, unavailable = _working_for(
        db, current_user.company_id, vacation, checks)
    if working is None:
        raise HTTPException(422, {"code": "vacation_pay_unavailable",
                                  "message": unavailable})

    rule_row = (payroll_service.resolve_rule_set(
        db, current_user.company_id, vacation.start_date)
        if _has_rule_set(db, current_user.company_id) else None)

    written = []
    for part in working.parts:
        row = PayrollVacationPayment(
            tenant_id=current_user.company_id, vacation_id=vacation.id,
            part_index=part.index, part_count=part.count,
            week_end_date=week_end_date, vac_pay=part.vac_pay,
            vac_bonus=part.vac_bonus, rate=working.rate, hours=part.hours,
            rule_set_id=rule_row.id if rule_row is not None else None,
            approved_by_user_id=current_user.id)
        db.add(row)
        written.append(row)
    vacation.status = "paid"
    db.flush()

    audit_service.log_action(
        db, current_user.company_id, "payroll_vacation_pay_approved",
        "payroll_vacation", vacation.id, user_id=current_user.id,
        changes={"checks": checks, "week_end_date": str(week_end_date),
                 "vac_total": str(working.vac_total),
                 "bonus_total": str(working.bonus_total)})
    db.commit()
    return {"vacation": _shape_vacation(vacation),
            "payments": [_shape_payment(p) for p in written]}


def _r115_subject(year: int, month: int) -> str:
    """What an R-115 copy is ABOUT. One producer — the writer and every
    reader derive the subject here, so a copy cannot be filed under
    "2026-10" and looked up under "2026-10-01"."""
    return f"{year}-{month:02d}"


def _r115_copies(db: Session, user: User, *, year: int, month: int,
                 current: dict | None) -> list[dict]:
    """This month's copies, newest first, with names resolved."""
    from app.core.areas import allowed_area_grants
    from app.services.outgoing_copies import registry as copy_registry
    from app.services.outgoing_copies import service as copy_service

    grants = allowed_area_grants(_limited_to_areas(db, user))
    if "r115" not in copy_registry.readable_kinds(grants):
        return []

    rows = copy_service.copies_for(db, tenant_id=user.company_id,
                                   document_kind="r115",
                                   subject=_r115_subject(year, month))
    names: dict[str, str] = {}
    ids = {r.made_by_user_id for r in rows if r.made_by_user_id}
    if ids:
        for u in db.query(User).filter(User.id.in_(ids)).all():
            names[u.id] = f"{u.first_name} {u.last_name}".strip() or u.email
    return [copy_service.shape(r, current=current, made_by_name=names.get(
        r.made_by_user_id)) for r in rows]


def _limited_to_areas(db: Session, user: User):
    """The caller's role's area limit, read from the ROLE — never a request."""
    from app.models.role import Role

    role = db.query(Role).filter(Role.id == user.role_id).first()
    return getattr(role, "limited_to_areas", None) if role else None


@router.get("/weeks/{week_id}/weekly-dues")
def get_weekly_dues_sheet(
    week_id: str,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """The printable weekly dues sheet — the workbook's Dues tab.

    Reading only. Every figure comes from stored results; nothing here
    recomputes dues.
    """
    from app.services.payroll import weekly_dues_report

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)
    return weekly_dues_report.build(db, week)


@router.post("/weeks/{week_id}/weekly-dues/copies", status_code=201)
def record_weekly_dues_copy(
    week_id: str,
    left_as: str = Form(...),
    sent_how: str | None = Form(None),
    email_to: str | None = Form(None),
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Freeze a copy of this week's dues sheet as it leaves.

    ⚠️ **THE SERVER REBUILDS THE FIGURES RATHER THAN TRUSTING THE PAGE.** The
    same position the R-115 copy route takes, and for the same reason: a client
    posting its own content could freeze anything, and a copy is evidence.

    ⚠️ **MARKING SENT NEEDS `payroll.approve`; PRINTING NEEDS ONLY `view`.**
    Printing is reading. Saying the sheet went to Tom is an assertion about the
    outside world. Checked here rather than by a second route, so one place
    builds the copy and one place freezes the content.
    """
    from app.services.outgoing_copies import service as copy_service
    from app.services.payroll import weekly_dues_report

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)

    if left_as == "marked_sent":
        from app.services.permission_service import user_has_permission

        if not user_has_permission(current_user, db, PAYROLL_WRITE):
            raise HTTPException(
                403,
                "Marking the dues sheet sent is an assertion about the outside "
                "world and needs payroll.approve. Printing needs only "
                "payroll.view.")

    sheet = weekly_dues_report.build(db, week)
    try:
        copy = copy_service.record_copy(
            db, tenant_id=current_user.company_id,
            document_kind=weekly_dues_report.DOCUMENT_KIND,
            subject=f"Week {week.week_number} union dues "
                    f"({week.week_end_date.isoformat()})",
            content=weekly_dues_report.copy_content(sheet),
            left_as=left_as, made_by_user_id=current_user.id,
            sent_how=sent_how, email_to=email_to,
        )
    except copy_service.OutgoingCopyError as exc:
        raise HTTPException(422, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_weekly_dues_copy",
        "payroll_week", week.id, user_id=current_user.id,
        changes={"copy_id": copy.id, "left_as": left_as,
                 "sent_how": sent_how})
    db.commit()
    return {"id": copy.id, "left_as": copy.left_as,
            "made_at": copy.made_at.isoformat() if copy.made_at else None,
            "renderer": copy.renderer,
            "renderer_version": copy.renderer_version}


@router.post("/r115/copies", status_code=201)
def record_r115_copy(
    year: int = Form(...),
    month: int = Form(..., ge=1, le=12),
    left_as: str = Form(...),
    sent_how: str | None = Form(None),
    current_user: User = Depends(require_permission("payroll.view")),
    db: Session = Depends(get_db),
):
    """Freeze a copy of this month's R-115 as it leaves.

    ⚠️ **THE SERVER REBUILDS THE FIGURES RATHER THAN TRUSTING THE PAGE.** A
    client posting its own content could freeze anything, and a copy is
    evidence. The cost is a window: if a register is imported between the
    page rendering and the print being taken, the copy records the newer
    figures. That window is small, and the drift it could hide is exactly
    what `differs_from_today` surfaces on every later read.

    ⚠️ **MARKING SENT NEEDS `payroll.approve`; PRINTING NEEDS ONLY `view`.**
    Printing is reading. Saying a form was sent to the union is an assertion
    about the outside world, and it is checked separately below rather than
    by a second route — one place builds the copy, so one place freezes the
    content.
    """
    from app.services.outgoing_copies import service as copy_service
    from app.services.payroll.service import (
        PayrollError,
        resolve_rule_set,
        rules_from_row,
    )

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)

    if left_as == "marked_sent":
        from app.services.permission_service import user_has_permission

        if not user_has_permission(current_user, db, PAYROLL_WRITE):
            raise HTTPException(
                403,
                detail={
                    "code": "insufficient_permission",
                    "message": (
                        "Marking the union form sent is an assertion that it "
                        f"left the building; it needs {PAYROLL_WRITE}. "
                        "Printing it does not."
                    ),
                },
            )

    try:
        rules = rules_from_row(resolve_rule_set(db, current_user.company_id,
                                                date(year, month, 1)))
        built = r115_form.build_lines(db, tenant_id=current_user.company_id,
                                      year=year, month=month, rules=rules)
    except PayrollError as exc:
        raise HTTPException(409, str(exc)) from exc

    content = {
        "lines": built["lines"],
        "header": r115_form.header_for(company, year=year, month=month,
                                       check_dates=built["check_dates"]),
        "check_dates": built["check_dates"],
        "percentage_dues_computed": built["percentage_dues_computed"],
        "percentage_dues_variance": built["percentage_dues_variance"],
    }
    try:
        copy = copy_service.record_copy(
            db, tenant_id=current_user.company_id, document_kind="r115",
            subject=_r115_subject(year, month), content=content,
            left_as=left_as, made_by_user_id=current_user.id,
            sent_how=sent_how,
        )
    except copy_service.OutgoingCopyError as exc:
        raise HTTPException(400, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "outgoing_copy_recorded",
        "outgoing_copy", copy.id, user_id=current_user.id,
        changes={"document_kind": "r115",
                 "subject": _r115_subject(year, month),
                 "left_as": left_as, "sent_how": sent_how},
    )
    db.commit()
    return copy_service.shape(copy, current=built,
                              made_by_name=f"{current_user.first_name} "
                                           f"{current_user.last_name}".strip())


@router.get("/r115")
def get_r115(
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    current_user: User = Depends(require_permission("payroll.view")),
    db: Session = Depends(get_db),
):
    """One month's union form, its stage, and what it would say if built.

    ⚠️ **ONE CALL, BECAUSE THE STAGE AND THE FIGURES MUST NOT BE FETCHED
    SEPARATELY.** A screen that read the form from here and the stage from
    somewhere else could render "Sent" above a table from a later rebuild. The
    Focus asks one question — "where does October stand?" — and gets one
    answer.

    `form` is null for a month nobody has built yet; `preview` then carries
    what it WOULD say, so the screen can show the figures beside the button
    that creates it rather than an empty frame. For a month that HAS a form,
    `preview` is null: the stored table is the record, and showing today's
    recomputation beside it would invite reading the wrong one.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    form = r115_service.live_form(
        db, tenant_id=current_user.company_id, year=year, month=month)

    preview = None
    if form is None:
        try:
            table = r115_service.preview(
                db, tenant_id=current_user.company_id, year=year, month=month)
            preview = {
                "columns": list(table.columns),
                "rows": list(table.rows),
                "totals": table.totals,
                "meta": table.meta,
                "total_remittance": r115_service.total_remittance(table.totals),
            }
        except r115_service.R115Error:
            # ⚠️ NOT AN ERROR TO THE CALLER. "No register covers this month
            # yet" is a true and useful answer to "where does October stand",
            # and a 409 here would make the Focus unable to render the stage
            # it was opened to show. The absence is reported as `preview:
            # null` with the stage still present.
            preview = None

    # ⚠️ THE NUMBERED LINES ARE COMPUTED FOR EVERY MONTH, BUILT OR NOT. The
    # print view lays out the whole form in order, and a month whose form has
    # not been created yet still has to show what it would say — that is what
    # the reader approves. `r115_form` reads the register either way, so the
    # two paths cannot produce different lines.
    from app.services.payroll.service import (
        PayrollError,
        resolve_rule_set,
        rules_from_row,
    )

    # ⚠️ **NO RULE SET IS A REPORTED ABSENCE, NOT A 500 AND NOT A FALLBACK.**
    # `resolve_rule_set` refuses to default on purpose — "seed a rule set
    # rather than falling back to defaults, so the result records which rules
    # produced it" — and lines 5, 6 and 7 are dues components that cannot be
    # computed without one. But the STAGE can: a Focus opened on a tenant
    # whose rules were never seeded must still say where the month stands and
    # why its lines are missing, rather than failing to render at all.
    lines = None
    lines_unavailable = None
    try:
        rules = rules_from_row(resolve_rule_set(db, current_user.company_id,
                                                date(year, month, 1)))
        lines = r115_form.build_lines(db, tenant_id=current_user.company_id,
                                      year=year, month=month, rules=rules)
    except PayrollError as exc:
        lines_unavailable = str(exc)

    return {
        "year": year,
        "month": month,
        "form": _form_shape(form) if form is not None else None,
        "preview": preview,
        "schedule": r115_schedule.schedule_for(
            company, form=form, year=year, month=month, today=date.today()),
        "lines": lines["lines"] if lines else None,
        #: Why the lines are absent, in the words the service used. `null`
        #: when they are present — the two are never both set, so a screen
        #: cannot render a reason beside a table.
        "lines_unavailable": lines_unavailable,
        "warnings": lines["warnings"] if lines else [],
        "adds_up": lines["adds_up"] if lines else None,
        "percentage_dues_computed": (lines["percentage_dues_computed"]
                                     if lines else None),
        "percentage_dues_variance": (lines["percentage_dues_variance"]
                                     if lines else None),
        "initiation_fee_count": lines["initiation_fee_count"] if lines else None,
        "header": r115_form.header_for(
            company, year=year, month=month,
            check_dates=lines["check_dates"] if lines else []),
        # ⚠️ **AREA-FILTERED EVEN HERE, WHERE IT CANNOT CURRENTLY FAIL.**
        # Reaching this route already means passing the payroll area guard,
        # so `readable_kinds` can only say yes today. It is applied anyway
        # because the rule is "copies are visible only to callers who can see
        # that kind's area", and a rule enforced by the route it happens to
        # sit behind is a rule that stops being enforced when the next route
        # serves copies. `tests/test_outgoing_copies.py` holds it.
        "copies": _r115_copies(db, current_user, year=year, month=month,
                               current=lines),
    }


@router.get("/r115/preview")
def preview_r115(
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    # Reading the form is the payroll reviewer's job, so `payroll.view` —
    # unlike the register upload, which brings the data into existence.
    current_user: User = Depends(require_permission("payroll.view")),
    db: Session = Depends(get_db),
):
    """The R-115 as it would be for one month. Stores nothing.

    Always grouped by CHECK DATE, and not by a setting: a register has a check
    date and carries no week-end date at all, so the alternative is not a
    choice here, it is unavailable.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    table = r115_service.preview(
        db, tenant_id=current_user.company_id, year=year, month=month)
    return {
        "report_key": table.report_key,
        "columns": list(table.columns),
        "rows": list(table.rows),
        "totals": table.totals,
        "meta": table.meta,
    }


@router.post("/r115")
def build_r115(
    year: int = Form(...),
    month: int = Form(..., ge=1, le=12),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Create or refresh this month's DRAFT form from the register.

    A submitted or filed form is never rebuilt in place — it refuses with 409,
    the same way an approved payroll week refuses recalculation. The stored
    table is the record of what was sent; rebuilding it would replace that
    record with today's answer.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    try:
        form = r115_service.build(
            db, tenant_id=current_user.company_id, year=year, month=month)
    except r115_service.R115Error as exc:
        raise HTTPException(409, str(exc)) from exc
    audit_service.log_action(
        db, current_user.company_id, "payroll_r115_built",
        "payroll_union_form_r115", form.id, user_id=current_user.id,
        changes={"year": year, "month": month,
                 "member_count": form.member_count,
                 "total_dues": str(form.total_dues)},
    )
    db.commit()
    return _form_shape(form)


@router.post("/r115/{form_id}/status")
def advance_r115(
    form_id: str,
    to_status: str = Form(...),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Move the form through draft -> submitted -> filed.

    `filed` is terminal. A correction is a NEW form that supersedes this one,
    never a change to it: a filed figure that can be overwritten is not
    evidence of anything.
    """
    form = (
        db.query(PayrollUnionFormR115)
        .filter(PayrollUnionFormR115.id == form_id,
                PayrollUnionFormR115.tenant_id == current_user.company_id)
        .first()
    )
    if form is None:
        raise HTTPException(404, "no such R-115 form")
    before = form.status
    try:
        r115_service.advance(db, form, to_status)
    except r115_service.R115Error as exc:
        raise HTTPException(409, str(exc)) from exc
    audit_service.log_action(
        db, current_user.company_id, "payroll_r115_status_changed",
        "payroll_union_form_r115", form.id, user_id=current_user.id,
        changes={"status": {"before": before, "after": form.status}},
    )
    db.commit()
    return _form_shape(form)


@router.post("/r115/{form_id}/supersede")
def supersede_r115(
    form_id: str,
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Replace a submitted or filed form with a fresh draft correction.

    The old form keeps its stored table and gains `superseded_by_id`, so the
    record of what was sent survives the correction.
    """
    form = (
        db.query(PayrollUnionFormR115)
        .filter(PayrollUnionFormR115.id == form_id,
                PayrollUnionFormR115.tenant_id == current_user.company_id)
        .first()
    )
    if form is None:
        raise HTTPException(404, "no such R-115 form")
    try:
        replacement = r115_service.supersede(db, form)
    except r115_service.R115Error as exc:
        raise HTTPException(409, str(exc)) from exc
    audit_service.log_action(
        db, current_user.company_id, "payroll_r115_superseded",
        "payroll_union_form_r115", form.id, user_id=current_user.id,
        changes={"superseded_by": replacement.id},
    )
    db.commit()
    return {"superseded": _form_shape(form), "replacement": _form_shape(replacement),
            "statuses": list(R115_STATUSES)}


# ─────────────────────────────────────────── Payroll 5a: the weekly Focus
#
# ⚠️ **THE READS TAKE `payroll.view`, THE TWO WRITES TAKE `payroll.approve`,
# AND EVERY ONE OF THEM IS BEHIND THE DATA SWITCH.** James's ruling of
# 2026-11-13. Reading a week's dues is the job Susan was given; deciding a
# finding and correcting somebody's hours change what payroll pays, and they
# sit at the change level with the week approval they feed.
#
# ⚠️ The switch is checked on the READS too, not only the writes. A tenant
# whose switch is off holds no payroll data, so a Focus there can only report
# on rows that should not exist — and answering 200 with an empty Focus would
# make "the switch is off" look like "there is nothing this week".


@router.get("/weeks/{week_id}/focus")
def get_week_focus(
    week_id: str,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """The weekly payroll Focus: the dues summary, decisions and corrections."""
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)

    # ⚠️ **A WEEK IMPORTED BEFORE AUTOMATIC CALCULATION EXISTED CALCULATES
    # HERE, ONCE.** Week 44 went in on 2026-11-10; calculation became
    # automatic on 2026-12-19, so nothing had ever triggered it and the Focus
    # read "not calculated" over hours that were sitting right there. James,
    # 2026-12-22: *"A week that's imported but never calculated should
    # calculate when the Focus opens."*
    #
    # ⚠️ The gate is HERE rather than in the service, because this is the
    # layer that knows what the caller may do. `catch_up` is told; it does not
    # ask. A `payroll.view` reader triggers no write and is told why.
    caught_up = autocalculate.catch_up(
        db, week, may_write=user_has_permission(current_user, db, PAYROLL_WRITE))
    if caught_up.ran:
        # ⚠️ Committed HERE and nowhere deeper. `recalculate` deliberately does
        # not commit — it is normally part of a caller's larger unit of work —
        # and on this path the catch-up IS the whole unit.
        db.commit()
        db.refresh(week)

    payload = week_focus.week_focus(db, week)
    # ⚠️ Reported rather than silent, both ways. A week that just calculated
    # should say so, and a week that could NOT should say why instead of
    # showing zeroes that look like an answer.
    if caught_up.ran or caught_up.failed_because or (
            week.status == autocalculate.IMPORTED and week.calculated_at is None):
        payload["catch_up"] = caught_up.as_dict()
    return payload


@router.get("/weeks/{week_id}/input-sheet")
def get_input_sheet(
    week_id: str,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """The week's input sheet — the workbook's `Input` tab.

    Reading only. Hours from the import plus live corrections, vacation from
    approved vacation pay, dues from stored results, misc dollars from what
    Susan typed.
    """
    from app.services.payroll import input_sheet

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)
    return input_sheet.build(db, week)


@router.post("/weeks/{week_id}/input-sheet/copies", status_code=201)
def record_input_sheet_copy(
    week_id: str,
    left_as: str = Form(...),
    sent_how: str | None = Form(None),
    email_to: str | None = Form(None),
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Freeze a copy of the input sheet as it leaves.

    ⚠️ **THE SERVER REBUILDS THE FIGURES RATHER THAN TRUSTING THE PAGE** — the
    same position the weekly dues and R-115 copy routes take, and for the same
    reason: a client posting its own content could freeze anything, and a copy
    is evidence.
    """
    from app.services.outgoing_copies import service as copy_service
    from app.services.payroll import input_sheet

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)
    sheet = input_sheet.build(db, week)
    copy = copy_service.record_copy(
        db, tenant_id=current_user.company_id,
        document_kind=input_sheet.DOCUMENT_KIND,
        subject=week.week_end_date.isoformat(),
        content=input_sheet.copy_content(sheet),
        left_as=left_as, made_by_user_id=current_user.id,
        sent_how=sent_how, email_to=email_to)
    db.commit()
    return {"id": copy.id, "left_as": copy.left_as,
            "made_at": copy.made_at.isoformat() if copy.made_at else None}


@router.post("/weeks/{week_id}/misc", status_code=201)
def set_week_misc(
    week_id: str,
    emp_id: str = Form(...),
    amount: Decimal = Form(...),
    note: str = Form(...),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Record a misc dollar amount for one person on one week.

    ⚠️ **AN OVERLAY, NOT `payroll_week_lines.misc_amt`, WHICH ALREADY EXISTS.**
    `import_week` and `import_hours` delete and re-create every line for a
    week, so a figure written there would be destroyed by the next hours
    upload and the sheet would print a smaller number with nothing saying so.

    ⚠️ **A NOTE IS REQUIRED.** "$3,500" with nothing beside it is unreadable
    six weeks later, which is when anybody asks. The same ruling as an hour
    correction's reason.

    ⚠️ **A CHANGE SUPERSEDES; IT DOES NOT UPDATE.** What the sheet said when it
    was printed survives the correction.
    """
    from app.services.payroll import week_misc

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)
    try:
        entry = week_misc.record(
            db, tenant_id=current_user.company_id,
            week_end_date=week.week_end_date, emp_id=emp_id,
            amount=amount, note=note, user_id=current_user.id)
    except week_misc.MiscError as exc:
        raise HTTPException(422, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_week_misc_recorded",
        "payroll_week_misc", entry.id, user_id=current_user.id,
        changes={"emp_id": emp_id, "amount": str(amount), "note": note,
                 "week_end_date": week.week_end_date.isoformat()})
    db.commit()
    return week_misc.shape(entry)


@router.get("/months/{year}/{month}/dues-by-member")
def get_monthly_dues_by_member(
    year: int,
    month: int,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Each union member's dues deducted in one month — the workbook's
    `Sheet1`. Read off the register's own `Union` lines, never recomputed."""
    from app.services.payroll import monthly_dues_report

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    if not 1 <= month <= 12:
        raise HTTPException(422, f"{month} is not a month.")
    return monthly_dues_report.build(
        db, tenant_id=current_user.company_id, year=year, month=month)


@router.post("/months/{year}/{month}/dues-by-member/copies", status_code=201)
def record_monthly_dues_copy(
    year: int,
    month: int,
    left_as: str = Form(...),
    sent_how: str | None = Form(None),
    email_to: str | None = Form(None),
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Freeze a copy of the month's dues list as it leaves."""
    from app.services.outgoing_copies import service as copy_service
    from app.services.payroll import monthly_dues_report

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    if not 1 <= month <= 12:
        raise HTTPException(422, f"{month} is not a month.")
    report = monthly_dues_report.build(
        db, tenant_id=current_user.company_id, year=year, month=month)
    copy = copy_service.record_copy(
        db, tenant_id=current_user.company_id,
        document_kind=monthly_dues_report.DOCUMENT_KIND,
        subject=f"{year:04d}-{month:02d}",
        content=monthly_dues_report.copy_content(report),
        left_as=left_as, made_by_user_id=current_user.id,
        sent_how=sent_how, email_to=email_to)
    db.commit()
    return {"id": copy.id, "left_as": copy.left_as,
            "made_at": copy.made_at.isoformat() if copy.made_at else None}


@router.get("/weeks/{week_id}/register-match")
def get_register_match(
    week_id: str,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Our approved dues against the Union deduction on the register.

    Reading only. `ours` comes from the stored, approved results; `payentry`
    from the register's own `deduction`/`Union` lines. Matching members are
    counted, not listed, and a difference carries a cause only when the
    recompute with the workbook's printed overtime rate lands on Payentry's
    figure exactly.
    """
    from app.services.payroll import register_match

    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)
    return register_match.build(db, week)


@router.get("/weeks/{week_id}/panes/union-dues")
def get_union_dues_pane(
    week_id: str,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Pane: every member's hours and dues for the week, and the total."""
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)
    try:
        return week_focus.union_dues_pane(db, week)
    except payroll_service.PayrollError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/weeks/{week_id}/panes/member/{employee_id}")
def get_member_pane(
    week_id: str,
    employee_id: str,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Pane: the working behind one member's dues — the figures and the rate."""
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)
    pane = week_focus.member_pane(db, week, employee_id)
    if pane is None:
        raise HTTPException(404, "No dues result for that employee on this week")
    return pane


@router.get("/weeks/{week_id}/panes/timecard/{employee_id}")
def get_timecard_pane(
    week_id: str,
    employee_id: str,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Pane: the week's days for one person, with corrections and punch counts.

    ⚠️ Never coordinates. `any_punch_has_location` is a boolean and the only
    thing stored — James's ruling of 2026-11-10.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)
    return week_focus.timecard_pane(db, week, employee_id)


@router.post("/weeks/{week_id}/corrections", status_code=201)
def post_hour_correction(
    week_id: str,
    emp_id: str = Form(...),
    work_date: date = Form(...),
    pay_type: str = Form(...),
    hours: Decimal = Form(...),
    reason: str = Form(...),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """A hand-entered hours correction. Appended, never written over the import."""
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)
    try:
        row = week_focus.record_correction(
            db, week, emp_id=emp_id, work_date=work_date, pay_type=pay_type,
            hours=hours, reason=reason, user_id=current_user.id,
        )
    except week_focus.FocusWriteError as exc:
        raise HTTPException(422, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_hours_corrected",
        "payroll_week", week.id, user_id=current_user.id,
        changes={"emp_id": emp_id, "work_date": work_date.isoformat(),
                 "pay_type": pay_type, "hours": str(hours),
                 "correction_id": row.id})
    # ⚠️ A correction CHANGES THE HOURS, so it changes the dues. Recomputed in
    # the same transaction; before this the figures stayed as they were until
    # somebody called an endpoint no screen offered.
    recalc = autocalculate.recalculate(db, week)
    db.commit()
    return {"id": row.id, "emp_id": row.emp_id,
            "work_date": row.work_date.isoformat(), "pay_type": row.pay_type,
            "hours": str(row.hours), "reason": row.reason,
            "recalculated": recalc.as_dict()}


@router.post("/weeks/{week_id}/decisions", status_code=201)
def post_week_decision(
    week_id: str,
    finding_key: str = Form(...),
    outcome: str = Form(...),
    note: str = Form(""),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Record what was decided about one finding. Supersedes, never overwrites."""
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)
    try:
        row = week_focus.record_decision(
            db, week, key=finding_key, outcome=outcome, note=note,
            user_id=current_user.id,
        )
    except week_focus.FocusWriteError as exc:
        raise HTTPException(422, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_week_decided",
        "payroll_week", week.id, user_id=current_user.id,
        changes={"finding_key": row.finding_key, "outcome": row.outcome,
                 "decision_id": row.id})
    # ⚠️ **EVERY ANSWER RECALCULATES.** James, 2026-12-19. An answer can change
    # what the week owes — "they did not work" settles a missing member, a
    # correction moves hours between pay types — and a figure that lags one
    # answer behind is worse than one that is plainly not calculated, because
    # it looks finished.
    recalc = autocalculate.recalculate(db, week)
    db.commit()
    return {"id": row.id, "finding_key": row.finding_key,
            "outcome": row.outcome, "note": row.note,
            "recalculated": recalc.as_dict()}


# ───────────────────────────────────── answering a payroll question (PR A)
#
# ⚠️ **A SEPARATE SURFACE, AND THAT IS THE WHOLE SECURITY ARGUMENT.** James,
# 2026-12-08: *"The server leaves pay out of every response it sends to this
# permission; hiding fields in the UI isn't enough."* The way that is satisfied
# is not by redacting the rich panes on the way out — it is that an
# `hours_answer` holder cannot reach them. These two endpoints serve
# `timecard_pane`, which has never carried a rate or a dues figure, and
# `assert_pay_free` re-derives that from the bytes before either returns.
#
# ⚠️ **THE DATA SWITCH IS NOT RE-ASSERTED HERE, MATCHING THE OTHER READS.**
# `assert_payroll_data_enabled` guards writes only; `data_gate.py` records that
# asymmetry as deliberate rather than unnoticed. A tenant whose switch is off has
# no hours to read, so the answerer sees an empty scope either way.


def _answer_scope_or_403(db: Session, user: User, emp_id: str,
                         week_end_date) -> None:
    """Refuse unless an OPEN grant covers exactly this person and week."""
    if not hours_answer.may_see(db, tenant_id=user.company_id, user_id=user.id,
                                emp_id=emp_id, week_end_date=week_end_date):
        # ⚠️ 403 AND THE SAME SENTENCE WHETHER THE WEEK EXISTS OR NOT. A 404 for
        # an unknown week and a 403 for an un-granted one would let a holder
        # enumerate which weeks exist by reading the status code.
        raise HTTPException(
            403,
            "You have not been asked about this person's week. Hours are "
            "visible only while a question about them is open.",
        )


@router.get("/hours-answer/scope")
def hours_answer_scope(
    current_user: User = Depends(require_permission(PAYROLL_HOURS_ANSWER)),
    db: Session = Depends(get_db),
):
    """Whose hours this answerer may read right now, and for which week.

    ⚠️ **EMPTY IS THE NORMAL ANSWER AND SAYS SO.** Until a question is put to
    them a holder may see nobody, so an empty list is the state the permission
    starts in rather than a failure — and the sentence is served with it, because
    "[]" and "something went wrong" render identically otherwise.
    """
    grants = hours_answer.open_grants(
        db, tenant_id=current_user.company_id, user_id=current_user.id)

    people = []
    for g in grants:
        week = db.execute(
            select(PayrollWeek)
            .where(PayrollWeek.tenant_id == current_user.company_id)
            .where(PayrollWeek.week_end_date == g.week_end_date)
            .limit(1)
        ).scalars().first()
        emp = db.execute(
            select(PayrollReportEmployee)
            .where(PayrollReportEmployee.tenant_id == current_user.company_id)
            .where(PayrollReportEmployee.payentry_file_number == g.emp_id)
            .limit(1)
        ).scalars().first()
        people.append({
            "emp_id": g.emp_id,
            # A name if the roster has one, and the file number if it does not.
            # A blank where a name belongs reads as a bug; "9001" reads as a
            # person the roster has not been told about, which is the truth.
            "display_name": (emp.display_name if emp else None) or g.emp_id,
            "week_end_date": g.week_end_date.isoformat(),
            "week_id": week.id if week else None,
            "week_number": week.week_number if week else None,
            "asked_at": g.granted_at.isoformat() if g.granted_at else None,
        })

    return hours_answer.assert_pay_free({
        "people": people,
        "sentence": (
            "You see someone's hours while a question about their week is "
            "open, and nothing else."
            if people else
            "Nobody has asked you about anyone's hours yet."
        ),
    }, where="GET /hours-answer/scope")


@router.get("/hours-answer/weeks/{week_id}/timecard/{emp_id}")
def hours_answer_timecard(
    week_id: str,
    emp_id: str,
    current_user: User = Depends(require_permission(PAYROLL_HOURS_ANSWER)),
    db: Session = Depends(get_db),
):
    """One person's week: days, hours, punch counts. Never pay.

    ⚠️ `emp_id` is the Payentry FILE NUMBER, which is what `timecard_pane`
    filters on. The older pane route spells the same parameter `employee_id`
    and passes it straight through as `emp_id`; this one is named for what it
    holds.
    """
    week = _get_week(db, week_id, current_user.company_id)
    _answer_scope_or_403(db, current_user, emp_id, week.week_end_date)
    pane = week_focus.timecard_pane(db, week, emp_id)
    return hours_answer.assert_pay_free(
        pane, where="GET /hours-answer/.../timecard")


# ───────────────────────────── where hours questions go (admin settings)


@router.get("/settings/hours-questions")
def get_hours_questions_settings(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """The default person questions go to, and everyone who could be picked."""
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    default_id = hours_answer.default_answerer_id(company)
    users = hours_answer.answerable_users(db, current_user.company_id)
    chosen = next((u for u in users if u["user_id"] == default_id), None)
    return {
        "default_user_id": default_id,
        "default_user_name": chosen["name"] if chosen else None,
        # ⚠️ **THREE SEPARATE FACTS, BECAUSE THEY HAVE THREE DIFFERENT
        # REMEDIES.** Nobody set (Susan picks each time) · set to somebody who
        # is no longer active (the card must say so, not render a blank) · set
        # to somebody who cannot answer (grant them the permission). Collapsing
        # any two would leave the admin with no next step.
        "default_user_active": chosen is not None,
        "default_user_can_answer": bool(chosen and chosen["can_answer"]),
        "users": users,
        "permission_key": hours_answer.HOURS_ANSWER,
    }


@router.put("/settings/hours-questions")
def set_hours_questions_settings(
    user_id: str = Form(""),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Set or clear the default person. An empty value clears it.

    ⚠️ **ACCEPTS A PERSON WHO CANNOT ANSWER YET, AND REPORTS IT.** Refusing
    would force an ordering on the admin — grant the permission, then come back
    here — and the two live on different screens. So the setting is stored and
    `default_user_can_answer: false` comes back, which the card turns into "Tom
    cannot answer yet. Give him Answer payroll questions."
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    wanted = (user_id or "").strip()

    if wanted:
        target = db.execute(
            select(User)
            .where(User.id == wanted)
            .where(User.company_id == current_user.company_id)
            .where(User.is_active.is_(True))
            .limit(1)
        ).scalars().first()
        # ⚠️ TENANT-SCOPED AND ACTIVE-SCOPED IN THE LOOKUP, not checked after.
        # A user id from another tenant must not be storable here at all.
        if target is None:
            raise HTTPException(
                422, "That is not an active user of this company.")

    before = hours_answer.default_answerer_id(company)
    hours_answer.set_default_answerer(company, wanted or None)
    audit_service.log_action(
        db, current_user.company_id, "payroll_hours_questions_recipient_set",
        "company", current_user.company_id, user_id=current_user.id,
        changes={"from": before, "to": wanted or None})
    db.commit()

    return get_hours_questions_settings(current_user=current_user, db=db)

# ───────────────────────────────── asking, and answering (PR B)
#
# ⚠️ **TWO SIDES, TWO PERMISSIONS, AND THEY DO NOT OVERLAP.** Susan asks with
# `payroll.approve` — she is the one deciding the week. The answerer reads and
# answers with `payroll.hours_answer` and reaches nothing else. Neither can do
# the other's half.


@router.get("/weeks/{week_id}/questions")
def list_week_questions(
    week_id: str,
    current_user: User = Depends(require_permission(PAYROLL_READ)),
    db: Session = Depends(get_db),
):
    """Every question about this week, in any state — Susan's side.

    ⚠️ **THE PROPOSALS ARE ATTACHED HERE TOO, NOT ONLY ON THE FOCUS.** The card
    beside each finding reads THIS endpoint after every ask and answer, and the
    Focus payload is not re-fetched on those. Without it the "Enter these hours"
    button would appear only after a full reload — present on one read of the
    same questions and absent on the other.
    """
    week = _get_week(db, week_id, current_user.company_id)
    questions = hours_questions.for_week(
        db, tenant_id=current_user.company_id,
        week_end_date=week.week_end_date)
    return {
        "week_id": week.id,
        "questions": computed_correction.attach_proposals(db, week, questions),
        "default_answerer": _default_answerer_payload(db, current_user),
    }


def _default_answerer_payload(db: Session, current_user: User) -> dict:
    """Who questions go to by default, and whether they can answer.

    ⚠️ `null` means NOBODY IS SET, which is the configured state James chose
    for a tenant that has not picked: *"Empty means Susan has to pick each
    time."* The Focus reads this to decide whether its Ask button needs a
    person chosen first.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    uid = hours_answer.default_answerer_id(company)
    if not uid:
        return {"user_id": None, "name": None, "can_answer": False}
    who = next((u for u in hours_answer.answerable_users(db, current_user.company_id)
                if u["user_id"] == uid), None)
    return {
        "user_id": uid,
        "name": who["name"] if who else None,
        "can_answer": bool(who and who["can_answer"]),
    }


@router.post("/weeks/{week_id}/questions", status_code=201)
def ask_week_question(
    week_id: str,
    finding_key: str = Form(...),
    finding_code: str = Form(...),
    question_text: str = Form(...),
    emp_id: str = Form(""),
    why: str = Form(""),
    asked_of_user_id: str = Form(""),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Put one finding to somebody.

    `asked_of_user_id` empty means "the default person"; if nobody is set the
    request is refused rather than guessing, because a question sent to nobody
    is a question Susan believes she asked.

    ⚠️ `why` arrives as newline-separated lines — the "why Opas thinks so"
    block as the Focus rendered it. Copied, not re-derived: findings are
    recomputed on every Focus open and a correction entered in between changes
    what they say. The answerer answered the sentence they were shown.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)

    target = (asked_of_user_id or "").strip() or hours_answer.default_answerer_id(company)
    if not target:
        raise HTTPException(
            422,
            "Nobody is set to receive hours questions, so pick a person. "
            "Payroll setup, card 6, sets a default.")

    who = db.execute(
        select(User)
        .where(User.id == target)
        .where(User.company_id == current_user.company_id)
        .where(User.is_active.is_(True))
        .limit(1)
    ).scalars().first()
    if who is None:
        raise HTTPException(422, "That is not an active user of this company.")

    # ⚠️ **REFUSED, NOT ASKED ANYWAY.** A question put to somebody who cannot
    # open it is a question that will never be answered, and Susan would wait
    # on it. The remedy is on another screen, so the sentence names it.
    if not user_has_permission(who, db, PAYROLL_HOURS_ANSWER):
        raise HTTPException(
            422,
            f"{who.first_name} {who.last_name} cannot answer hours questions "
            "yet. Give them “Answer hours questions” on their permissions "
            "screen first.")

    try:
        row = hours_questions.ask(
            db, tenant_id=current_user.company_id,
            week_end_date=week.week_end_date,
            finding_key=finding_key, finding_code=finding_code,
            question_text=question_text,
            why_lines=[ln for ln in (why or "").split("\n") if ln.strip()],
            emp_id=(emp_id or "").strip() or None,
            asked_by_user_id=current_user.id, asked_of_user_id=target,
        )
    except hours_questions.QuestionError as exc:
        raise HTTPException(409, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_hours_question_asked",
        "payroll_hours_question", row.id, user_id=current_user.id,
        changes={"finding_key": finding_key, "emp_id": row.emp_id,
                 "week_end_date": week.week_end_date.isoformat(),
                 "asked_of_user_id": target})
    db.commit()
    return hours_questions._shape(db, row, tenant_id=current_user.company_id)


@router.post("/weeks/{week_id}/questions/{question_id}/withdraw")
def withdraw_week_question(
    week_id: str,
    question_id: str,
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Take a question back. The answerer's view of that week closes with it."""
    _get_week(db, week_id, current_user.company_id)
    try:
        row = hours_questions.withdraw(
            db, tenant_id=current_user.company_id, question_id=question_id)
    except hours_questions.QuestionError as exc:
        raise HTTPException(409, str(exc)) from exc
    audit_service.log_action(
        db, current_user.company_id, "payroll_hours_question_withdrawn",
        "payroll_hours_question", row.id, user_id=current_user.id,
        changes={"finding_key": row.finding_key})
    db.commit()
    return hours_questions._shape(db, row, tenant_id=current_user.company_id)


@router.post("/weeks/{week_id}/questions/{question_id}/punch-change",
             status_code=201)
def put_punch_changes_on_the_payentry_list(
    week_id: str,
    question_id: str,
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Susan's one press: put the clock-out changes on her list, and decide it.

    James, 2026-12-14: *"The correction's output is the punch change Susan makes
    in Payentry… Bridgeable doesn't choose a pay type."* So this writes no hours
    at all. It records what to change, and what the department's overtime rule
    says to expect once Payentry has worked the split out.

    ⚠️ **THE BODY CARRIES NO FIGURES, AND THAT IS THE POINT.** The press sends a
    question id; the times are re-derived here from the punches and the shift
    rule. A client that posted them would be trusted to have computed them, and
    the one thing an instruction must be is re-derivable from the punches that
    produced it.

    ⚠️ **ONE TRANSACTION FOR THE CHANGES AND THE DECISION.** A clustered
    departure is one answer about several people, so this writes N punch changes
    and one `corrected` decision. Committing the changes without the decision
    would leave the finding reading unanswered on a week Susan has already been
    given instructions for.

    422 when there is nothing to put on the list, with the reason — an approved
    week, a department with no shift rule, a name carrying two employee numbers,
    a clock-out already on the list. The reason is the sentence the card showed.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)

    question = hours_questions.one(
        db, tenant_id=current_user.company_id, question_id=question_id)
    if question is None:
        raise HTTPException(404, "No such question on this tenant.")
    if question["week_end_date"] != week.week_end_date.isoformat():
        # ⚠️ Refused rather than quietly using the question's own week. The
        # corrections would land on a week Susan was not looking at, which is
        # the shape `record_correction` already refuses for a work date.
        raise HTTPException(
            409, "That question is about a different week from the one you are "
                 "entering hours on.")

    try:
        rows, decision = computed_correction.apply(
            db, week, question, user_id=current_user.id)
    except week_focus.FocusWriteError as exc:
        raise HTTPException(422, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_punch_change_listed",
        "payroll_week", week.id, user_id=current_user.id,
        changes={"question_id": question_id,
                 "finding_key": question["finding_key"],
                 "decision_id": decision.id,
                 "punch_changes": [
                     {"punch_change_id": r.id, "emp_id": r.emp_id,
                      "work_date": r.work_date.isoformat(),
                      "from_punch_at": r.from_punch_at.isoformat(),
                      "to_punch_at": r.to_punch_at.isoformat(),
                      "expected_reg": str(r.expected_reg),
                      "expected_ot": str(r.expected_ot)}
                     for r in rows]})
    db.commit()
    return {
        "week_id": week.id,
        "question_id": question_id,
        "decision": {"id": decision.id, "outcome": decision.outcome,
                     "note": decision.note},
        "punch_changes": [
            {"id": r.id, "emp_id": r.emp_id,
             "work_date": r.work_date.isoformat(),
             "from_punch_at": r.from_punch_at.isoformat(),
             "to_punch_at": r.to_punch_at.isoformat(),
             "expected_reg": str(r.expected_reg),
             "expected_ot": str(r.expected_ot)}
            for r in rows],
    }


@router.post("/weeks/{week_id}/payentry-list/tick")
def tick_payentry_list(
    week_id: str,
    ids: str = Form(...),
    ticked: bool = Form(True),
    current_user: User = Depends(require_permission(PAYROLL_WRITE)),
    db: Session = Depends(get_db),
):
    """Tick a line on the Payentry list — "tick each one as you go".

    ⚠️ **ONE CALL PER LINE, NOT PER ROW.** A clustered change is one visit to
    one timecard screen, so the list groups it into one tick and sends every
    change id behind that line together. Ticking them one at a time would let a
    line end up half ticked, which renders as done.

    ⚠️ **THE TICK IS NOT THE CHECK.** This records that Susan entered it in
    Payentry. Whether Payentry then printed what the rule expected is derived
    from the next Employee Hours import, and a ticked line can still differ.
    """
    company = db.query(Company).filter(Company.id == current_user.company_id).first()
    assert_payroll_data_enabled(company)
    week = _get_week(db, week_id, current_user.company_id)

    change_ids = [i for i in (ids or "").split(",") if i.strip()]
    if not change_ids:
        raise HTTPException(422, "No change was named to tick.")

    moved = computed_correction.tick(
        db, tenant_id=current_user.company_id,
        week_end_date=week.week_end_date, change_ids=change_ids,
        ticked=ticked, user_id=current_user.id)
    if moved == 0:
        # ⚠️ A COUNT, so "already in that state" and "no such change on this
        # week" are distinguishable — and the second is a 404 rather than a
        # quiet success over an id that matched nothing.
        live = computed_correction.live_changes(
            db, tenant_id=current_user.company_id,
            week_end_date=week.week_end_date)
        if not {c.id for c in live} & set(change_ids):
            raise HTTPException(
                404, "No live change on this week with that id.")

    audit_service.log_action(
        db, current_user.company_id,
        "payroll_punch_change_ticked" if ticked
        else "payroll_punch_change_unticked",
        "payroll_week", week.id, user_id=current_user.id,
        changes={"change_ids": change_ids, "moved": moved})
    db.commit()
    return {"week_id": week.id, "ticked": ticked, "moved": moved,
            "payentry_checklist": computed_correction.checklist(db, week)}


# ── the answerer's three ────────────────────────────────────────────────


@router.get("/hours-answer/questions")
def hours_answer_questions(
    current_user: User = Depends(require_permission(PAYROLL_HOURS_ANSWER)),
    db: Session = Depends(get_db),
):
    """What is waiting on this person. Empty is the normal state and says so."""
    items = hours_questions.open_for_user(
        db, tenant_id=current_user.company_id, user_id=current_user.id)
    return hours_answer.assert_pay_free({
        "questions": items,
        "sentence": (
            "Answer these and Susan can finish the week."
            if items else "Nothing is waiting on you."
        ),
    }, where="GET /hours-answer/questions")


@router.post("/hours-answer/questions/{question_id}/answer")
def answer_hours_question(
    question_id: str,
    option_id: str = Form(""),
    text: str = Form(""),
    current_user: User = Depends(require_permission(PAYROLL_HOURS_ANSWER)),
    db: Session = Depends(get_db),
):
    """Record the answer. Closes the question and the view of that week."""
    try:
        row = hours_questions.answer(
            db, tenant_id=current_user.company_id, question_id=question_id,
            user_id=current_user.id,
            option_id=(option_id or "").strip() or None,
            text=text,
        )
    except hours_questions.QuestionError as exc:
        raise HTTPException(422, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_hours_question_answered",
        "payroll_hours_question", row.id, user_id=current_user.id,
        changes={"finding_key": row.finding_key,
                 "answer_option_id": row.answer_option_id,
                 "answer_text": row.answer_text})
    db.commit()
    return hours_answer.assert_pay_free(
        hours_questions._shape(db, row, tenant_id=current_user.company_id),
        where="POST /hours-answer/.../answer")


@router.post("/hours-answer/questions/{question_id}/pass")
def pass_hours_question(
    question_id: str,
    to_user_id: str = Form(...),
    current_user: User = Depends(require_permission(PAYROLL_HOURS_ANSWER)),
    db: Session = Depends(get_db),
):
    """Hand the question to somebody else. The grant moves with it."""
    who = db.execute(
        select(User)
        .where(User.id == to_user_id)
        .where(User.company_id == current_user.company_id)
        .where(User.is_active.is_(True))
        .limit(1)
    ).scalars().first()
    if who is None:
        raise HTTPException(422, "That is not an active user of this company.")
    if not user_has_permission(who, db, PAYROLL_HOURS_ANSWER):
        raise HTTPException(
            422,
            f"{who.first_name} {who.last_name} cannot answer hours questions "
            "yet, so the question would go nowhere.")

    try:
        row = hours_questions.pass_to(
            db, tenant_id=current_user.company_id, question_id=question_id,
            user_id=current_user.id, to_user_id=to_user_id)
    except hours_questions.QuestionError as exc:
        raise HTTPException(422, str(exc)) from exc

    audit_service.log_action(
        db, current_user.company_id, "payroll_hours_question_passed",
        "payroll_hours_question", row.id, user_id=current_user.id,
        changes={"finding_key": row.finding_key,
                 "from_user_id": row.passed_from_user_id,
                 "to_user_id": to_user_id})
    db.commit()
    # ⚠️ The caller no longer holds this question, so they get the CONFIRMATION
    # rather than the item — returning the shaped question would render it back
    # into a list it has just left.
    return {"status": "passed", "to": f"{who.first_name} {who.last_name}".strip()}


@router.get("/hours-answer/can-pass-to")
def hours_answer_can_pass_to(
    current_user: User = Depends(require_permission(PAYROLL_HOURS_ANSWER)),
    db: Session = Depends(get_db),
):
    """Who this person may hand a question on to.

    ⚠️ **FILTERED TO HOLDERS, UNLIKE SUSAN'S PICKER.** Susan may ask anybody
    and grant them the permission afterwards; the answerer cannot grant
    anything, so offering a name that cannot receive it would be offering a
    dead end.
    """
    return {
        "people": [
            {"user_id": u["user_id"], "name": u["name"]}
            for u in hours_answer.answerable_users(db, current_user.company_id)
            if u["can_answer"] and u["user_id"] != current_user.id
        ],
    }
