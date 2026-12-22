"""A message composed by the platform and held for a person to send.

⚠️ **A PLATFORM LAYER, NOT A PAYROLL FEATURE.** Twelve modules already call
`delivery_service` and send immediately. This gives them somewhere to stop.
Payroll's report carousel is the first user; invoices, statements and inbox
replies are the next, and the contract is written for them.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Integer, LargeBinary, String, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


#: The three states a draft can be in. `draft` is the only one that can send.
DRAFT = "draft"
SENT = "sent"
DISCARDED = "discarded"


class MessageDraft(Base):
    __tablename__ = "message_drafts"
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'sent', 'discarded')",
                        name="ck_message_drafts_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    company_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)

    #: ⚠️ What it is about, in the CALLER's terms, and opaque here on purpose —
    #: the position `outgoing_copies.subject` takes: *"a column that tried to
    #: be a period and an invoice number and a case id would be none of them."*
    about_kind: Mapped[str] = mapped_column(String(48), nullable=False)
    about_id: Mapped[str] = mapped_column(String(64), nullable=False)

    #: The stored `SendParams`, minus attachments — they have their own rows.
    send_params: Mapped[dict] = mapped_column(JSONB, nullable=False)

    #: ⚠️ Denormalised from `send_params` so listing needs no JSON parsing.
    #: Written by the service, never edited independently of the params.
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    recipient_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recipient_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default=DRAFT)

    created_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False)

    #: ⚠️ Set ONLY when a person pressed send. The delivery row is the proof it
    #: went; the link makes "was this sent, and by whom" answerable from the
    #: draft rather than by correlating timestamps.
    sent_delivery_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("document_deliveries.id", ondelete="SET NULL"),
        nullable=True)
    sent_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)

    discarded_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    discarded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)

    attachments: Mapped[list["MessageDraftAttachment"]] = relationship(
        back_populates="draft", cascade="all, delete-orphan")


class MessageDraftAttachment(Base):
    """Bytes frozen at compose time.

    ⚠️ **FROZEN, NOT RE-RENDERED.** A person reviews a PDF and sends it.
    Re-rendering at send could hand them different figures from the ones they
    approved — the payroll copy routes rebuild server-side, so a week that
    recalculated in between would change underneath them.

    ⚠️ **ITS OWN TABLE** so a list of drafts never drags megabytes.
    """

    __tablename__ = "message_draft_attachments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    draft_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("message_drafts.id", ondelete="CASCADE"),
        nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    #: ⚠️ So "is this the file they reviewed" is answerable, not assumed.
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False)

    draft: Mapped[MessageDraft] = relationship(back_populates="attachments")
