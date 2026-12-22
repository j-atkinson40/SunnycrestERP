"""Compose a message, hold it, let a person send it.

⚠️ **CANON ALREADY SAYS EVERY OUTGOING MESSAGE IS REVIEWED BY A PERSON**, and
twelve modules currently call `delivery_service` and send immediately. This
does not replace them. It gives them somewhere to stop.

⚠️ **A DRAFT IS A STORED `SendParams`, AND THAT IS THE WHOLE DESIGN.** That
dataclass already round-trips — its own docstring says so — so sending a draft
is `delivery_service.send(db, params)` with the stored params. ONE send path.
A second sender would be a second set of channel rules, retry semantics and
audit rows, and the one a caller happened to use would be the one nobody had
checked.

⚠️ **NOTHING HERE SENDS ANYTHING.** `compose` writes a row and returns. The
only function that reaches the wire is `send`, and it takes the id of the
person pressing the button. That is the property the whole layer exists for,
and it is break-tested.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.message_draft import (
    DISCARDED,
    DRAFT,
    SENT,
    MessageDraft,
    MessageDraftAttachment,
)
from app.services.delivery import delivery_service
from app.services.delivery.delivery_service import (
    AttachmentInput,
    RecipientInput,
    SendParams,
)

#: ⚠️ A ceiling on a MISTAKE, not a budget. A report PDF is a page or two.
#: Refused rather than truncated: a silently shortened attachment is a file
#: somebody reviewed and a different file that went.
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024


class DraftNotFound(Exception):
    """No such draft for this tenant."""


class DraftNotSendable(Exception):
    """The draft has already been sent, or was discarded."""


class AttachmentTooLarge(Exception):
    """An attachment exceeded `MAX_ATTACHMENT_BYTES`."""


def _params_without_attachments(params: SendParams) -> dict:
    """The params as JSON, with the bytes taken out.

    ⚠️ Attachments live in their own rows — a listing query must never drag
    megabytes, and `bytes` is not JSON anyway.
    """
    raw = asdict(params)
    raw.pop("attachments", None)
    return raw


def compose(
    db: Session,
    *,
    company_id: str,
    about_kind: str,
    about_id: str,
    params: SendParams,
    created_by_user_id: str | None = None,
) -> MessageDraft:
    """Write a draft. **Sends nothing.**

    ⚠️ `about_kind`/`about_id` are the caller's own terms and opaque here:
    `("payroll_week", week_id)`, later `("invoice", invoice_id)`. The position
    `outgoing_copies.subject` takes, for the same reason.
    """
    if params.company_id != company_id:
        # ⚠️ Two tenants in one call is a programming error, not a user one.
        # Letting it through would file a draft under one tenant that sends as
        # another.
        raise ValueError(
            f"params.company_id {params.company_id!r} is not {company_id!r}")

    draft = MessageDraft(
        company_id=company_id,
        about_kind=about_kind,
        about_id=about_id,
        send_params=_params_without_attachments(params),
        channel=params.channel,
        recipient_value=params.recipient.value if params.recipient else None,
        recipient_name=params.recipient.name if params.recipient else None,
        subject=params.subject,
        status=DRAFT,
        created_by_user_id=created_by_user_id,
    )
    db.add(draft)
    db.flush()

    for a in params.attachments or ():
        if len(a.content) > MAX_ATTACHMENT_BYTES:
            raise AttachmentTooLarge(
                f"{a.filename} is {len(a.content)} bytes; the limit is "
                f"{MAX_ATTACHMENT_BYTES}")
        db.add(MessageDraftAttachment(
            draft_id=draft.id,
            filename=a.filename,
            content_type=a.content_type,
            content=a.content,
            size_bytes=len(a.content),
            # ⚠️ So "is this the file they reviewed" is answerable later.
            sha256=hashlib.sha256(a.content).hexdigest(),
        ))
    db.flush()
    return draft


def get(db: Session, *, company_id: str, draft_id: str) -> MessageDraft:
    """One draft, tenant-scoped.

    ⚠️ Scoped by tenant in the QUERY, not checked after loading. A check after
    the fact is a check somebody can forget at the next call site.
    """
    draft = db.execute(
        select(MessageDraft)
        .options(selectinload(MessageDraft.attachments))
        .where(MessageDraft.id == draft_id)
        .where(MessageDraft.company_id == company_id)
    ).scalars().first()
    if draft is None:
        raise DraftNotFound(f"no draft {draft_id!r}")
    return draft


def open_drafts(db: Session, *, company_id: str, about_kind: str | None = None,
                about_id: str | None = None) -> list[MessageDraft]:
    """Drafts still waiting for somebody, newest first."""
    q = (select(MessageDraft)
         .where(MessageDraft.company_id == company_id)
         .where(MessageDraft.status == DRAFT))
    if about_kind is not None:
        q = q.where(MessageDraft.about_kind == about_kind)
    if about_id is not None:
        q = q.where(MessageDraft.about_id == about_id)
    return list(db.execute(q.order_by(MessageDraft.created_at.desc()))
                .scalars().all())


def revise(db: Session, draft: MessageDraft, *, recipient: RecipientInput | None = None,
           subject: str | None = None, body: str | None = None) -> MessageDraft:
    """Let a person change what they are about to send.

    ⚠️ **THE DENORMALISED COLUMNS AND THE PARAMS MOVE TOGETHER.** They are two
    records of one fact; updating the column and not the params would send to
    the old address while the screen showed the new one.
    """
    if draft.status != DRAFT:
        raise DraftNotSendable(
            f"draft {draft.id} is {draft.status}; only a draft can be revised")
    params = dict(draft.send_params)
    if recipient is not None:
        params["recipient"] = asdict(recipient)
        draft.recipient_value = recipient.value
        draft.recipient_name = recipient.name
    if subject is not None:
        params["subject"] = subject
        draft.subject = subject
    if body is not None:
        params["body"] = body
    draft.send_params = params
    db.flush()
    return draft


def send(db: Session, draft: MessageDraft, *, sent_by_user_id: str | None):
    """Send a draft, as a person. **The only path here that reaches the wire.**

    ⚠️ **ONCE.** A sent draft is refused rather than sent again — the whole
    point of holding it is that a person decides, and a second press must not
    mean a second email. The status is the guard, and it is checked before
    anything leaves.

    ⚠️ **DOES NOT COMMIT.** The caller owns the transaction, as `autocalculate`
    does — the delivery row, the draft's status and whatever the caller is
    recording belong to one unit of work.
    """
    if draft.status != DRAFT:
        raise DraftNotSendable(
            f"draft {draft.id} is already {draft.status}")

    raw = dict(draft.send_params)
    recipient = raw.pop("recipient", None) or {}
    raw.pop("attachments", None)
    params = SendParams(
        **raw,
        recipient=RecipientInput(**recipient),
        # ⚠️ The FROZEN bytes, read back out — not re-rendered. The person
        # sends the file they reviewed.
        attachments=[
            AttachmentInput(filename=a.filename, content_type=a.content_type,
                            content=a.content)
            for a in sorted(draft.attachments, key=lambda a: a.filename)
        ],
    )
    delivery = delivery_service.send(db, params)

    draft.status = SENT
    draft.sent_delivery_id = delivery.id
    draft.sent_by_user_id = sent_by_user_id
    draft.sent_at = datetime.now(timezone.utc)
    db.flush()
    return delivery


def discard(db: Session, draft: MessageDraft, *, by_user_id: str | None) -> MessageDraft:
    """Put a draft down. A discarded draft can never be sent."""
    if draft.status == SENT:
        raise DraftNotSendable(
            f"draft {draft.id} was already sent; it cannot be discarded")
    draft.status = DISCARDED
    draft.discarded_by_user_id = by_user_id
    draft.discarded_at = datetime.now(timezone.utc)
    db.flush()
    return draft


__all__ = ["MAX_ATTACHMENT_BYTES", "DraftNotFound", "DraftNotSendable",
           "AttachmentTooLarge", "compose", "get", "open_drafts", "revise",
           "send", "discard"]
