"""The inbound payroll address, its settings, and the decision about a message.

⚠️ **EVERY CHECK MUST PASS, AND THE ORDER IS NOT COSMETIC.** The address is
resolved first because nothing else can be asked without a tenant. Then the
switch, the sender and the verdicts — all answerable from what the webhook
carries plus the tenant's own settings — and only then is a byte of any
attachment fetched. A refused message therefore costs no provider call and no
storage, and a tenant whose switch is off never has its mail downloaded.

⚠️ **AN EMPTY ALLOW-LIST ACCEPTS NOTHING, AND THAT IS THE DEFAULT.** Not "no
restriction configured" — the opposite. The same reading `data_gate` applies to
the payroll switch: the safe meaning of "nobody has said" is "not allowed". An
inbound address that accepted mail from anyone the moment it was created would
be a door that defaults to open, which is the thing it exists to prevent.

⚠️ **NEVER FOLLOW A LINK IN A MESSAGE.** Not in the body, not in a header. If
Payentry sends a download link instead of a file, that is recorded as a finding
and the message is refused for having no attachment. Fetching attachment bytes
through Resend's own API is TRANSPORT, not link-following — the distinction is
that the URL comes from the provider we authenticate to, over a channel we
initiated, and never from the message's own content. `inbound_resend` is the
only module allowed to make that call and it builds every URL from the API base
plus an id.
"""
from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.payroll_inbound import (
    InboundPayrollMessage,
    PayrollInboundAddress,
)
from app.services.payroll import export_sniff
from app.services.payroll.data_gate import is_payroll_data_enabled

# ─────────────────────────────────────────────────────────── settings keys
#
# Single producer, like `PAYROLL_DATA_ENABLED`. Stored on
# `Company.settings_json`, which is `text` and not JSONB — do not write JSONB
# operators against it.

#: The admin-edited list of addresses this tenant accepts payroll mail from.
#: ⚠️ ABSENT AND `[]` MEAN THE SAME THING HERE — nothing is accepted — which is
#: the opposite of the `roles.limited_to_areas` convention and deliberate for
#: the same reason the data switch collapses absent to false.
PAYROLL_INBOUND_ALLOWED_SENDERS = "payroll_inbound_allowed_senders"

#: Per-attachment ceiling.
PAYROLL_INBOUND_MAX_ATTACHMENT_BYTES = "payroll_inbound_max_attachment_bytes"

#: ⚠️ **A DECLARED SETTING, STATUS ASSUMED — James's ruling 3 of 2026-12-07:
#: "Max size is a declared setting until measured on the real account."** 25 MB
#: is `MAX_REGISTER_BYTES`, the largest file the upload path takes, chosen so
#: email is not stricter than the card it replaces. It is NOT Resend's limit:
#: Resend's own maximum received-message size is not stated in its public docs
#: and has not been measured on our account.
DEFAULT_MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024

#: Provenance for the above, served beside it so a reader cannot find the
#: number without finding out how much it is worth.
MAX_ATTACHMENT_BYTES_PROVENANCE = {
    "status": "assumed",
    "note": (
        "James, 2026-12-07: a declared setting until measured on the real "
        "Resend account. 25 MB matches the register upload card's limit so "
        "email is no stricter than the surface it replaces. Resend's own "
        "received-message ceiling is not stated in its public docs and has "
        "not been measured here."
    ),
}

#: The three types the upload path takes, by content type AND by extension.
#: ⚠️ **BOTH, BECAUSE NEITHER IS TRUSTWORTHY ALONE AND NEITHER DECIDES.** A
#: content type is a claim by the sending client (Payentry's mailer sends
#: `application/octet-stream` for anything it is unsure about) and an extension
#: is a claim by whoever named the file. This pair is a cheap PRE-FILTER that
#: avoids downloading a 20 MB video; the thing that actually decides what a
#: file is remains `export_sniff.detect` over the bytes.
ACCEPTED_CONTENT_TYPES: frozenset[str] = frozenset({
    "application/pdf",
    "text/csv",
    "application/csv",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    # Payentry's mailer is not reliable about types; the extension carries
    # these, and the bytes settle it either way.
    "application/octet-stream",
    "",
})
ACCEPTED_EXTENSIONS: frozenset[str] = frozenset({
    ".pdf", ".csv", ".xls", ".xlsx"})

#: 20 bytes of randomness -> 32 base32 characters -> 160 bits.
_TOKEN_BYTES = 20


def new_token() -> str:
    """A local-part token that survives a relay lower-casing the address.

    ⚠️ **NOT `secrets.token_urlsafe`, WHICH IS WHAT EVERY OTHER TOKEN IN THIS
    CODEBASE USES.** base64url is mixed case. RFC 5321 makes the local part
    case-sensitive and real mail systems lower-case it anyway, so `aB` and `Ab`
    would collapse onto one string somewhere between Payentry and us — a token
    that loses entropy in transit without anything failing visibly. Lowercase
    base32 is stable under case-folding and needs no quoting in an address.
    """
    raw = secrets.token_bytes(_TOKEN_BYTES)
    return base64.b32encode(raw).decode("ascii").rstrip("=").lower()


def address_of(token: str, *, domain: str | None = None) -> str:
    """The full address for a token.

    The `payroll-` prefix is for the human reading it on the card and in
    Payentry's settings screen; it carries no meaning for routing, which is
    done entirely on the token.
    """
    from app.config import settings

    return f"payroll-{token}@{domain or settings.PAYROLL_INBOUND_DOMAIN}"


def token_from_address(address: str) -> str | None:
    """Pull the token back out of a recipient address.

    ⚠️ **LOWER-CASED BEFORE COMPARISON, WHICH IS THE WHOLE POINT OF THE
    ALPHABET.** The domain is not checked here: a message can only reach us
    through our own MX, and hard-coding the expected domain would make a
    deployment on a different subdomain silently stop resolving.
    """
    if not address or "@" not in address:
        return None
    local = address.rsplit("@", 1)[0].strip().strip("<>").lower()
    if not local.startswith("payroll-"):
        return None
    token = local[len("payroll-"):]
    return token or None


# ───────────────────────────────────────────────────────────────── address


def active_address(db: Session, tenant_id: str) -> PayrollInboundAddress | None:
    return (
        db.query(PayrollInboundAddress)
        .filter(PayrollInboundAddress.tenant_id == tenant_id,
                PayrollInboundAddress.active.is_(True))
        .first()
    )


def ensure_address(db: Session, tenant_id: str, *,
                   user_id: str | None = None) -> PayrollInboundAddress:
    """The tenant's active address, created on first ask."""
    existing = active_address(db, tenant_id)
    if existing is not None:
        return existing
    row = PayrollInboundAddress(
        tenant_id=tenant_id, token=new_token(), active=True,
        created_by_user_id=user_id)
    db.add(row)
    db.flush()
    return row


def rotate_address(db: Session, tenant_id: str, *,
                   user_id: str | None = None) -> PayrollInboundAddress:
    """Retire the current address and issue a new one.

    ⚠️ **THE OLD ROW IS RETIRED, NOT DELETED, AND THE RETIREMENT IS FLUSHED
    BEFORE THE NEW ROW IS ADDED.** There is a partial unique index allowing one
    active row per tenant; adding the new row first would violate it. Keeping
    the old row is what lets mail to the old address be recorded and explained
    rather than disappearing — which matters most right after a rotation, when
    somebody is checking whether they updated Payentry correctly.
    """
    current = active_address(db, tenant_id)
    if current is not None:
        current.active = False
        current.retired_at = datetime.now(timezone.utc)
        current.retired_by_user_id = user_id
        db.flush()
    row = PayrollInboundAddress(
        tenant_id=tenant_id, token=new_token(), active=True,
        created_by_user_id=user_id)
    db.add(row)
    db.flush()
    return row


def resolve_token(db: Session, token: str) -> PayrollInboundAddress | None:
    """Any address with this token, active or retired.

    ⚠️ **RETIRED ROWS ARE RETURNED ON PURPOSE.** The caller needs to tell "we
    have never issued this" from "that one was replaced", because those are
    different sentences and only one of them is the tenant's own doing.
    """
    if not token:
        return None
    return (
        db.query(PayrollInboundAddress)
        .filter(PayrollInboundAddress.token == token)
        .first()
    )


# ──────────────────────────────────────────────────────────────── settings


def allowed_senders(company) -> list[str]:
    """The tenant's allow-list, lower-cased. Empty means nothing is accepted."""
    raw = company.get_setting(PAYROLL_INBOUND_ALLOWED_SENDERS, []) or []
    if not isinstance(raw, list):
        # A malformed setting is treated as empty — which refuses everything.
        # ⚠️ Fail CLOSED on bad configuration, never open.
        return []
    return sorted({str(s).strip().lower() for s in raw if str(s).strip()})


def set_allowed_senders(company, senders) -> list[str]:
    cleaned = sorted({str(s).strip().lower() for s in (senders or [])
                      if str(s).strip()})
    company.set_setting(PAYROLL_INBOUND_ALLOWED_SENDERS, cleaned)
    return cleaned


def max_attachment_bytes(company) -> int:
    raw = company.get_setting(PAYROLL_INBOUND_MAX_ATTACHMENT_BYTES,
                              DEFAULT_MAX_ATTACHMENT_BYTES)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_MAX_ATTACHMENT_BYTES
    return value if value > 0 else DEFAULT_MAX_ATTACHMENT_BYTES


def sender_matches(from_address: str, allowed: list[str]) -> bool:
    """Is this sender on the list?

    Matches a full address (`reports@payentry.com`) or a whole domain entered
    as `@payentry.com`. ⚠️ **A BARE DOMAIN WITHOUT THE `@` IS NOT A DOMAIN
    RULE** — it would make `payentry.com` match `notpayentry.com.evil.test` if
    this used a substring test, so it does not: an entry is either a full
    address or an `@`-prefixed domain, and anything else matches only itself
    exactly.
    """
    addr = (from_address or "").strip().strip("<>").lower()
    if not addr or not allowed:
        return False
    domain = addr.rsplit("@", 1)[-1] if "@" in addr else ""
    for entry in allowed:
        if entry == addr:
            return True
        if entry.startswith("@") and domain and domain == entry[1:]:
            return True
    return False


# ──────────────────────────────────────────────────── attachment pre-filter


def _extension(filename: str) -> str:
    name = (filename or "").lower()
    dot = name.rfind(".")
    return name[dot:] if dot > 0 else ""


@dataclass
class AttachmentVerdict:
    """What the pre-filter thinks, before any byte is fetched."""

    filename: str
    content_type: str
    size: int | None
    acceptable_type: bool
    too_large: bool
    #: Filled in after the bytes arrive.
    sha256: str | None = None
    recognised_as: str | None = None
    storage_key: str | None = None

    def as_dict(self) -> dict:
        return {
            "name": self.filename,
            "content_type": self.content_type,
            "size": self.size,
            "sha256": self.sha256,
            "recognised_as": self.recognised_as,
            "storage_key": self.storage_key,
        }


def prefilter_attachment(*, filename: str, content_type: str,
                         size: int | None, limit: int) -> AttachmentVerdict:
    """Type and size, from metadata only.

    ⚠️ **A SIZE OF `None` IS NOT "SMALL ENOUGH".** Resend's webhook omits the
    size; it arrives with the full message fetch. If a caller passes None the
    attachment is not marked too large here, and the ceiling is enforced again
    on the real byte count after the fetch — which is the only measurement that
    cannot be wrong.
    """
    ctype = (content_type or "").strip().lower().split(";")[0]
    ext = _extension(filename)
    acceptable = (ctype in ACCEPTED_CONTENT_TYPES) and (
        ext in ACCEPTED_EXTENSIONS)
    return AttachmentVerdict(
        filename=filename or "",
        content_type=ctype,
        size=size,
        acceptable_type=acceptable,
        too_large=bool(size is not None and size > limit),
    )


# ───────────────────────────────────────────────────────────── the verdicts

#: Resend computes these on its receiving server rather than reading them out
#: of the message, so a sender cannot forge them. ⚠️ ONLY `pass` PASSES.
#: `gray`, `unknown` and `processing_failed` are all "we do not know", and an
#: inbound payroll door treats not-knowing as not-passing.
PASSING_VERDICT = "pass"
AUTHENTICATION_FIELDS = ("spf", "dkim", "dmarc")


def authentication_failures(auth: dict | None) -> list[str]:
    """Which of the three did not come back `pass`.

    ⚠️ **A MISSING BLOCK FAILS ALL THREE.** If the provider told us nothing,
    we know nothing, and "no verdict" must not read as "no problem" — that is
    the shape that turns an unconfigured check into a silently open door.
    """
    auth = auth or {}
    return [f for f in AUTHENTICATION_FIELDS
            if str(auth.get(f, "")).strip().lower() != PASSING_VERDICT]


# ────────────────────────────────────────────────────────────── the record


@dataclass
class Decision:
    outcome: str
    reason: str
    attachments: list = field(default_factory=list)
    findings: list = field(default_factory=list)


def record_message(
    db: Session,
    *,
    tenant_id: str | None,
    address: PayrollInboundAddress | None,
    decision: Decision,
    source: str = "email",
    provider: str = "resend",
    provider_message_id: str | None = None,
    from_address: str = "",
    to_address: str = "",
    subject: str | None = None,
    auth: dict | None = None,
    received_at: datetime | None = None,
) -> InboundPayrollMessage:
    """Write the row. Called on EVERY path, accepted or refused.

    ⚠️ **THERE IS NO CODE PATH THAT DECIDES WITHOUT RECORDING.** That is the
    whole point of the table: "the message was rejected" has to be answerable
    afterwards, and a refusal that only ever became an HTTP status is a refusal
    nobody can audit.
    """
    auth = auth or {}
    row = InboundPayrollMessage(
        tenant_id=tenant_id,
        inbound_address_id=address.id if address is not None else None,
        source=source,
        provider=provider,
        provider_message_id=provider_message_id,
        received_at=received_at or datetime.now(timezone.utc),
        from_address=(from_address or "")[:320],
        to_address=(to_address or "")[:320],
        subject=(subject or None) and str(subject)[:500],
        spf=(str(auth.get("spf")) if auth.get("spf") is not None else None),
        dkim=(str(auth.get("dkim")) if auth.get("dkim") is not None else None),
        dmarc=(str(auth.get("dmarc")) if auth.get("dmarc") is not None
               else None),
        outcome=decision.outcome,
        reason=decision.reason,
        attachments=decision.attachments,
        findings=decision.findings,
    )
    db.add(row)
    db.flush()
    return row


def already_recorded(db: Session, *, provider: str,
                     provider_message_id: str | None):
    """The row for a message we have already decided about, or None.

    ⚠️ **SVIX RETRIES ON ANY NON-2xx, SO REDELIVERY IS THE NORMAL CASE.**
    Without this the same message would be recorded repeatedly and — once
    Phase 2 imports — handed to the parsers more than once.
    """
    if not provider_message_id:
        return None
    return (
        db.query(InboundPayrollMessage)
        .filter(InboundPayrollMessage.provider == provider,
                InboundPayrollMessage.provider_message_id ==
                provider_message_id)
        .first()
    )


def recent_for_tenant(db: Session, tenant_id: str, *, limit: int = 20):
    """The last `limit` messages for ONE tenant, newest first.

    ⚠️ **THE ONLY TENANT READ PATH, AND IT EXISTS AS A NAMED FUNCTION FOR THAT
    REASON.** `inbound_payroll_messages.tenant_id` is nullable — NULL means the
    address resolved to no tenant — so a query that forgot its filter would
    show one tenant another's mail, and unresolved mail to everyone. One
    function, one filter, and a test that asserts it.
    """
    return (
        db.query(InboundPayrollMessage)
        .filter(InboundPayrollMessage.tenant_id == tenant_id)
        .order_by(InboundPayrollMessage.received_at.desc(),
                  InboundPayrollMessage.created_at.desc())
        .limit(limit)
        .all()
    )


def tenant_can_receive(company) -> bool:
    """The payroll data switch, asked the same way every other path asks it."""
    return is_payroll_data_enabled(company)


__all__ = [
    "ACCEPTED_CONTENT_TYPES",
    "ACCEPTED_EXTENSIONS",
    "AUTHENTICATION_FIELDS",
    "AttachmentVerdict",
    "DEFAULT_MAX_ATTACHMENT_BYTES",
    "Decision",
    "MAX_ATTACHMENT_BYTES_PROVENANCE",
    "PASSING_VERDICT",
    "PAYROLL_INBOUND_ALLOWED_SENDERS",
    "PAYROLL_INBOUND_MAX_ATTACHMENT_BYTES",
    "active_address",
    "address_of",
    "allowed_senders",
    "already_recorded",
    "authentication_failures",
    "ensure_address",
    "max_attachment_bytes",
    "new_token",
    "prefilter_attachment",
    "recent_for_tenant",
    "record_message",
    "record_upload_refusal",
    "resolve_token",
    "rotate_address",
    "sender_matches",
    "set_allowed_senders",
    "tenant_can_receive",
    "token_from_address",
    "export_sniff",
]


# ────────────────────────────────────────────── the refused-upload record
#
# ⚠️ **THE GAP THIS CLOSES HAS NOTHING TO DO WITH EMAIL.** Measured 2026-12-07:
# `app/middleware/` holds only `integrity_monitor.py`, there is no
# request-audit middleware, and every refusal in `upload_export` and
# `upload_register` raises before `audit_service.log_action` is reached. So a
# refused upload left NO TRACE OF ANY KIND, and "Susan says the upload was
# rejected" was unanswerable.

def record_upload_refusal(
    *,
    tenant_id: str,
    user_id: str | None,
    filename: str,
    content: bytes | None,
    reason: str,
    recognised_as: str | None = None,
) -> str | None:
    """Record a refused upload, in its OWN transaction, and never raise.

    ⚠️ **ITS OWN SESSION, DELIBERATELY.** The refusal is raised as an
    `HTTPException` from the middle of a request whose transaction is about to
    be discarded; a row written on that session would be rolled back with it.
    An audit record of a failure has to outlive the failure.

    ⚠️ **AND IT SWALLOWS ITS OWN ERRORS, WHICH IS THE ONE PLACE THAT IS
    RIGHT.** This runs on a path that is already returning a refusal to the
    caller. If recording fails, the caller must still get the refusal it was
    given — turning a clear 422 into a 500 because the audit write failed
    would replace a useful answer with a useless one. The failure is logged.
    """
    import logging

    from app.database import SessionLocal

    log = logging.getLogger(__name__)
    db = SessionLocal()
    try:
        attachment = AttachmentVerdict(
            filename=filename or "",
            content_type="",
            size=len(content) if content is not None else None,
            acceptable_type=False,
            too_large=False,
        )
        if content:
            from app.services.payroll import inbound_storage

            attachment.sha256 = inbound_storage.sha256(content)
        attachment.recognised_as = recognised_as

        row = record_message(
            db,
            tenant_id=tenant_id,
            address=None,
            decision=Decision(
                outcome="refused_upload",
                reason=reason,
                attachments=[attachment.as_dict()],
            ),
            source="upload",
            # ⚠️ No provider and no message id: this did not come from one.
            # `provider` is NOT NULL with a default of `resend`, so it is set
            # explicitly rather than left to imply a provider that was not
            # involved.
            provider="upload",
            provider_message_id=None,
            from_address="",
            to_address="",
            subject=filename or None,
        )
        db.commit()
        return row.id
    except Exception as exc:                                   # noqa: BLE001
        db.rollback()
        log.exception("could not record a refused payroll upload: %s", exc)
        return None
    finally:
        db.close()
