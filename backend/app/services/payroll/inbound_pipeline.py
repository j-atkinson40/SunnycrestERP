"""One arriving message, from signature to stored record.

⚠️ **THE ORDER IS THE DESIGN.** Each check is answerable from strictly less
information than the one after it, so the cheapest refusals happen first and a
refused message costs no provider call and no storage:

    1. the address resolves to a tenant         (webhook `to`)
    2. that tenant's payroll data switch is on  (tenant settings)
    3. the sender is on the tenant's allow-list (webhook `from`)
    --- only now is the full message fetched ---
    4. SPF, DKIM and DMARC all came back `pass` (provider verdicts)
    5. an attachment is a type we take, under the limit
    --- only now are any bytes fetched ---
    6. the bytes are one of the three reports   (`export_sniff.detect`)

A tenant whose switch is off therefore never has its mail downloaded, which is
the point of putting the switch above the fetch rather than below it.

⚠️ **EVERY RETURN PATH RECORDS.** There is no branch that decides and does not
write a row. A refusal that only ever became an HTTP status is one nobody can
audit afterwards, and "Susan says it was rejected" is the question this table
exists to answer.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.company import Company
from app.services.payroll import (
    export_sniff,
    inbound,
    inbound_import,
    inbound_resend,
    inbound_retention,
    inbound_storage,
)

logger = logging.getLogger(__name__)

#: Phrases that mean Payentry sent a pointer instead of a file. Matched against
#: the SUBJECT and the attachment names only — never by reading the body for
#: links, which we do not do.
_LINK_WORDS = ("download", "available to download", "view report",
               "click here", "retrieve your report")


@dataclass
class Received:
    """What the webhook told us. Metadata only — Resend sends nothing else."""

    provider_message_id: str
    to_address: str
    from_address: str
    subject: str | None
    #: Each: {"id", "filename", "content_type"}. ⚠️ NO SIZE — the webhook
    #: omits it; it arrives with the full message fetch.
    attachments: list[dict]
    received_at: datetime | None = None


def _link_finding(received: Received, *, has_attachments: bool) -> list[dict]:
    """"Payentry sent a link, not a file" — recorded, never followed.

    ⚠️ **ONLY WHEN THERE IS NOTHING ATTACHED.** A covering note that says
    "download" beside a real attachment is not this case, and flagging it would
    train the reader to ignore the finding.
    """
    if has_attachments:
        return []
    haystack = (received.subject or "").lower()
    if not any(word in haystack for word in _LINK_WORDS):
        return []
    return [{
        "kind": "link_not_file",
        "detail": ("Payentry sent a link, not a file. The link was recorded "
                   "and not followed; download the report from Payentry and "
                   "upload it."),
    }]


def _summary(imported, outcomes) -> str:
    """One line for the message, not a repeat of every attachment's.

    ⚠️ **THE PER-FILE DETAIL IS RENDERED BESIDE EACH ATTACHMENT ALREADY.**
    The walk's first screenshot had the card printing the same two sentences
    twice — once as the message's reason, once per file — which reads as two
    different facts until you notice they are not. This says what the MESSAGE
    did; the files speak for themselves.
    """
    weeks = sorted({o.week_end_date for o in imported if o.week_end_date})
    not_read = [o for o in outcomes if not o.imported]
    parts: list[str] = []
    if weeks:
        week = weeks[0]
        parts.append(f"Week ending {week:%b %-d} arrived: "
                     + ", ".join(sorted(
                         (o.recognised_as or "").replace("_", " ")
                         for o in imported)) + ".")
    elif imported:
        parts.append(", ".join(sorted(
            (o.recognised_as or "").replace("_", " ")
            for o in imported)) + " imported.")
    if imported and all(o.duplicate for o in imported):
        # ⚠️ SAID AT THE MESSAGE LEVEL TOO. "payroll register imported" on a
        # file we had already read is true and misleading; a person scanning
        # the log needs to see that nothing new came in.
        parts.append("Every file had already been imported.")
    if not_read:
        parts.append(f"{len(not_read)} not read — see the file below.")
    return " ".join(parts).strip()


def _with_import_outcomes(attachments, outcomes) -> list:
    """Fold what each import did back onto the message's attachment record.

    ⚠️ Matched on FILENAME, which is the only key both sides hold — and the
    `.get` default means an attachment with no matching outcome keeps its
    Phase 1 shape rather than losing fields.
    """
    by_name = {o.filename: o.as_dict() for o in outcomes}
    out = []
    for a in (attachments or []):
        merged = dict(a)
        done = by_name.get(a.get("name"))
        if done:
            merged["import"] = {k: v for k, v in done.items()
                                if k not in ("filename", "recognised_as")}
            if done.get("imported"):
                # ⚠️ **THE RECORD MUST AGREE WITH THE CUSTODY ROW.** A
                # successful read releases the bytes, so this JSON's
                # `storage_key` is stale the moment it does — and card 5 reads
                # THIS, not the attachment table. Leaving it would have the
                # page say a file is stored while the file is gone, which is
                # the worse direction of the two to be wrong in. Caught by the
                # walk-through, not by a unit test.
                merged["storage_key"] = None
        out.append(merged)
    return out


def _not_read_sentence(outcomes) -> str:
    """Why an accepted message produced no import, in a person's words."""
    if not outcomes:
        return ("Accepted and stored. Nothing on it could be read into a "
                "week.")
    return " ".join(f"{o.filename}: {o.detail}" for o in outcomes
                    if o.detail) or "Accepted and stored."


def handle(db: Session, received: Received) -> object:
    """Decide and record. Returns the stored `InboundPayrollMessage`."""
    # ── redelivery ───────────────────────────────────────────────────────
    existing = inbound.already_recorded(
        db, provider="resend",
        provider_message_id=received.provider_message_id)
    if existing is not None:
        # ⚠️ NOT RE-DECIDED. Svix retries on any non-2xx, so this is the
        # ordinary case, and deciding again would double-record and — once
        # Phase 2 imports — double-import.
        return existing

    token = inbound.token_from_address(received.to_address)
    address = inbound.resolve_token(db, token or "")

    def refuse(outcome, reason, *, attachments=None, findings=None,
               auth=None, tenant_id=None, addr=None):
        return inbound.record_message(
            db,
            tenant_id=tenant_id,
            address=addr,
            decision=inbound.Decision(
                outcome=outcome, reason=reason,
                attachments=attachments or [], findings=findings or []),
            provider_message_id=received.provider_message_id,
            from_address=received.from_address,
            to_address=received.to_address,
            subject=received.subject,
            auth=auth,
            received_at=received.received_at,
        )

    # ── 1. the address ───────────────────────────────────────────────────
    if address is None:
        # ⚠️ tenant_id stays NULL — there is no tenant. Recorded anyway, so
        # address-probing is not the one event that leaves no evidence.
        return refuse(
            "refused_unknown_address",
            "That address has never been issued. Nothing was accepted.")

    if not address.active:
        return refuse(
            "refused_address_retired",
            ("That address was replaced. Copy the current address from the "
             "payroll setup page into Payentry's scheduled reports."),
            tenant_id=address.tenant_id, addr=address)

    tenant_id = address.tenant_id
    company = db.query(Company).filter(Company.id == tenant_id).first()
    if company is None:
        return refuse("refused_unknown_address",
                      "That address no longer belongs to a company.",
                      addr=address)

    # ── 2. the switch ────────────────────────────────────────────────────
    if not inbound.tenant_can_receive(company):
        return refuse(
            "refused_switch_off",
            ("Payroll data loading is turned off for this company, so the "
             "message was not read. An administrator turns it on from the "
             "payroll setup page."),
            tenant_id=tenant_id, addr=address)

    # ── 3. the sender ────────────────────────────────────────────────────
    allowed = inbound.allowed_senders(company)
    if not allowed:
        return refuse(
            "refused_no_allowed_senders",
            ("No allowed senders are set for this company, and an empty list "
             "accepts nothing. Add Payentry's sending address on the payroll "
             "setup page."),
            tenant_id=tenant_id, addr=address)
    if not inbound.sender_matches(received.from_address, allowed):
        return refuse(
            "refused_sender_not_allowed",
            (f"{received.from_address or 'That sender'} is not an allowed "
             "sender for this company. Add it on the payroll setup page if it "
             "is Payentry."),
            tenant_id=tenant_id, addr=address)

    # ── the fetch. Everything above was answerable without it. ───────────
    try:
        full = inbound_resend.fetch_received_email(received.provider_message_id)
    except inbound_resend.ResendUnavailable as exc:
        # ⚠️ **REFUSED, NOT RETRIED-FOREVER AND NOT ACCEPTED.** Without the
        # full message there are no verdicts, and a message whose verdicts we
        # cannot read must not be accepted. Recorded so the operator sees that
        # mail is arriving and the provider read is failing.
        return refuse(
            "refused_authentication",
            (f"The message could not be read back from the provider, so its "
             f"SPF, DKIM and DMARC verdicts are unknown and it was not "
             f"accepted. {exc}"),
            tenant_id=tenant_id, addr=address)

    auth = full.get("authentication") or {}
    failures = inbound.authentication_failures(auth)
    if failures:
        shown = ", ".join(
            f"{f.upper()} {str(auth.get(f, 'no verdict')) or 'no verdict'}"
            for f in failures)
        return refuse(
            "refused_authentication",
            (f"The provider's sender checks did not pass: {shown}. Only a "
             "'pass' on all three is accepted."),
            tenant_id=tenant_id, addr=address, auth=auth)

    # ── 4. attachments: type and size, from metadata ─────────────────────
    limit = inbound.max_attachment_bytes(company)
    # ⚠️ SIZES COME FROM THE FULL MESSAGE, NOT THE WEBHOOK, which omits them.
    sizes = {str(a.get("id")): a.get("size")
             for a in (full.get("attachments") or [])}
    meta = received.attachments or list(full.get("attachments") or [])

    findings = _link_finding(received, has_attachments=bool(meta))
    if not meta:
        return refuse(
            "refused_no_attachment",
            ("The message carried no attachment, so there was nothing to "
             "import."),
            findings=findings, tenant_id=tenant_id, addr=address, auth=auth)

    verdicts = []
    for a in meta:
        aid = str(a.get("id") or "")
        verdicts.append((aid, inbound.prefilter_attachment(
            filename=str(a.get("filename") or ""),
            content_type=str(a.get("content_type") or ""),
            size=sizes.get(aid, a.get("size")),
            limit=limit)))

    usable = [(aid, v) for aid, v in verdicts
              if v.acceptable_type and not v.too_large]
    if not usable:
        too_big = [v for _, v in verdicts if v.too_large]
        if too_big:
            names = ", ".join(v.filename or "an attachment" for v in too_big)
            return refuse(
                "refused_attachment_too_large",
                (f"{names} is larger than the {limit} byte limit for this "
                 "company, so it was not downloaded."),
                attachments=[v.as_dict() for _, v in verdicts],
                findings=findings, tenant_id=tenant_id, addr=address,
                auth=auth)
        names = ", ".join(v.filename or "an attachment" for _, v in verdicts)
        return refuse(
            "refused_attachment_type",
            (f"{names} is not a PDF, CSV or XLS, so it was not downloaded. "
             "Payentry's reports arrive as a PDF or a spreadsheet."),
            attachments=[v.as_dict() for _, v in verdicts],
            findings=findings, tenant_id=tenant_id, addr=address, auth=auth)

    # ── the bytes. Only for attachments that passed the pre-filter. ──────
    #
    # ⚠️ The row is created FIRST, because the storage key contains the
    # message id — a file whose key names no row is a file nobody can trace
    # back to the mail that brought it.
    row = inbound.record_message(
        db, tenant_id=tenant_id, address=address,
        decision=inbound.Decision(outcome="accepted", reason=""),
        provider_message_id=received.provider_message_id,
        from_address=received.from_address,
        to_address=received.to_address,
        subject=received.subject, auth=auth,
        received_at=received.received_at)

    stored: list[inbound.AttachmentVerdict] = []
    recognised: list[inbound.AttachmentVerdict] = []
    for aid, v in usable:
        try:
            content = inbound_resend.fetch_attachment_bytes(
                received.provider_message_id, aid)
        except inbound_resend.ResendUnavailable as exc:
            v.recognised_as = None
            findings.append({"kind": "attachment_unreadable",
                             "detail": f"{v.filename}: {exc}"})
            stored.append(v)
            continue

        # ⚠️ **THE SIZE IS RE-CHECKED ON THE REAL BYTES.** The metadata size is
        # the provider's claim; this is the measurement.
        if len(content) > limit:
            v.too_large = True
            v.size = len(content)
            findings.append({
                "kind": "attachment_too_large",
                "detail": (f"{v.filename} measured {len(content)} bytes, over "
                           f"the {limit} byte limit, and was discarded.")})
            stored.append(v)
            continue

        v.size = len(content)
        v.sha256 = inbound_storage.sha256(content)
        detected = export_sniff.detect(content, filename=v.filename)
        v.recognised_as = (detected.kind
                           if detected.kind in export_sniff.RECOGNISED_REPORTS
                           else None)
        if v.recognised_as is None:
            findings.append({"kind": "attachment_not_recognised",
                             "detail": detected.why or
                             f"{v.filename} is not one of Payentry's reports."})

        # ── take custody of the bytes ────────────────────────────────────
        #
        # ⚠️ **AN UNRECOGNISED FILE IS NOW KEPT TOO, FOR FOURTEEN DAYS, AND
        # PHASE 1 DISCARDED IT.** James's rule of 2026-12-07 is "refused or
        # unparseable → kept 14 days so it can be retried or checked". A file
        # we downloaded and could not identify is exactly that case, and
        # "Payentry sent something odd on Monday" is unanswerable if the only
        # thing kept was its hash. `hold` decides the state from
        # `recognised_as` alone: recognised waits for the parser with no
        # expiry, unrecognised gets the fourteen days.
        try:
            v.storage_key = inbound_storage.store(
                tenant_id=tenant_id, message_id=row.id, filename=v.filename,
                content=content, content_type=v.content_type)
            inbound_retention.hold(
                db, tenant_id=tenant_id, message_id=row.id,
                filename=v.filename, content_type=v.content_type,
                content=content, sha256=v.sha256,
                recognised_as=v.recognised_as, storage_key=v.storage_key)
        except (inbound_storage.StorageUnavailable,
                inbound_storage.PayrollBytesEncryptionError) as exc:
            # ⚠️ Encryption failure lands here too, deliberately. A key we
            # cannot use means bytes we cannot hold safely, and the answer is
            # the same refusal rather than a plaintext fallback.
            row.outcome = "refused_storage_unavailable"
            row.reason = (
                "The attachment could not be copied into our own storage, so "
                f"the message was not accepted: {exc}")
            stored.append(v)
            row.attachments = [x.as_dict() for x in stored] + [
                x.as_dict() for _, x in verdicts if x not in stored]
            row.findings = findings
            db.flush()
            return row

        stored.append(v)
        if v.recognised_as is not None:
            recognised.append(v)

    # Attachments that never made it to the fetch are still recorded.
    rejected = [v for _, v in verdicts if v not in stored]
    row.attachments = [v.as_dict() for v in stored] + [
        v.as_dict() for v in rejected]
    row.findings = findings

    if not recognised:
        row.outcome = "refused_unrecognised_attachment"
        row.reason = (
            "Nothing attached was one of Payentry's reports — not the Employee "
            "Hours report, the Punch Location workbook or the Payroll "
            "Register.")
        db.flush()
        return row

    # ── Phase 2: read what was accepted ──────────────────────────────────
    #
    # ⚠️ **THE SAME IMPORTERS THE UPLOAD CARD CALLS, IN THE SAME ORDER.** No
    # new parser and no second path — `inbound_import` only chooses which
    # importer by what the detector said. A successful read releases the
    # bytes, which is the retention rule's middle state ending the one way it
    # is allowed to.
    row.outcome = "accepted"
    row.reason = ""
    db.flush()
    outcomes = inbound_import.import_accepted(db, row)

    for o in outcomes:
        findings.extend(o.findings)
    row.findings = findings
    row.attachments = _with_import_outcomes(row.attachments, outcomes)

    imported = [o for o in outcomes if o.imported]
    if not imported:
        # ⚠️ ACCEPTED AND NOT READ IS A REAL STATE, NOT A FAILURE. Punches
        # whose hours have not arrived are waiting on purpose; the bytes stay
        # held and card 5 says so.
        row.reason = _not_read_sentence(outcomes)
        db.flush()
        return row

    if all(o.duplicate for o in imported):
        # ⚠️ **NOW REACHABLE.** Phase 1 could not emit this — there was
        # nothing to compare against — and a test asserted it never did.
        row.outcome = "duplicate"
    row.reason = _summary(imported, outcomes)
    db.flush()
    return row
