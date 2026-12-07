"""Payentry's reports arriving by email — the address, and the record.

⚠️ **ONE CODE PATH, AND THESE TABLES ARE NOT A SECOND ONE.** The parsers, the
detector and the week logic are the upload path's. These two tables record HOW
a file arrived and WHAT WAS DECIDED about it; they do not hold parsed payroll
data and they are not an alternative import.

⚠️ **THE OUTCOME SET IS ONE ENTRY PER REMEDY.** `accepted` / `refused` with the
difference living in a free-text reason would make the one thing the reader
needs the one thing nothing can query. "Your allow-list is empty" and "this
sender is not on your allow-list" are the same refusal and different actions,
so they are different outcomes. See `r241_payroll_inbound_email`.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


#: ⚠️ SINGLE PRODUCER. The migration, the model and the service all read these
#: from here; the migration's CHECK was written from the same list. A string
#: spelled twice is a string that will disagree with itself.
OUTCOMES: tuple[str, ...] = (
    "accepted",
    "duplicate",
    "refused_unknown_address",
    "refused_address_retired",
    "refused_switch_off",
    "refused_no_allowed_senders",
    "refused_sender_not_allowed",
    "refused_authentication",
    "refused_attachment_type",
    "refused_attachment_too_large",
    "refused_unrecognised_attachment",
    "refused_no_attachment",
    "refused_storage_unavailable",
    "refused_upload",
)

SOURCES: tuple[str, ...] = ("email", "upload")

#: The outcomes that mean the message got through every check.
ACCEPTING_OUTCOMES: frozenset[str] = frozenset({"accepted", "duplicate"})


class PayrollInboundAddress(Base):
    """The address Payentry is told to send to.

    ⚠️ **A RETIRED ROW IS KEPT, AND NOT FOR TIDINESS.** Mail to a rotated-out
    address would otherwise vanish without a record — at precisely the moment
    somebody has changed a setting in Payentry and wants to know whether it
    took. The kept row turns that silence into "that address was replaced on
    the 7th".
    """

    __tablename__ = "payroll_inbound_addresses"
    __table_args__ = (
        Index("ux_payroll_inbound_address_token", "token", unique=True),
        # ⚠️ PARTIAL. `active=false` rows are kept and there may be many,
        # so the uniqueness is over the ACTIVE ones only.
        Index("ux_payroll_inbound_address_one_active", "tenant_id",
              unique=True, postgresql_where=text("active")),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    #: The random local-part token. ⚠️ Lowercase base32, NOT
    #: `secrets.token_urlsafe` — see the migration. A token whose distinctness
    #: depends on case loses entropy the first time a relay lower-cases it.
    token: Mapped[str] = mapped_column(String(64), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now)
    created_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    retired_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class InboundPayrollMessage(Base):
    """One arriving message, accepted or refused, and why.

    ⚠️ **`tenant_id` IS NULLABLE AND NULL IS A FACT, NOT A GAP.** It means no
    tenant could be resolved from the address the mail was sent to. Refusing to
    record such a message would make address-probing the one event that leaves
    no evidence. A NULL-tenant row in a tenant-scoped table is a cross-tenant
    hazard if a read path forgets its filter, so there is exactly one tenant
    read path — `inbound_service.recent_for_tenant` — and a test asserts it
    never returns a row belonging to another tenant or to none.
    """

    __tablename__ = "inbound_payroll_messages"
    __table_args__ = (
        CheckConstraint(
            "outcome IN (%s)" % ", ".join(f"'{o}'" for o in OUTCOMES),
            name="ck_inbound_payroll_message_outcome"),
        CheckConstraint(
            "source IN (%s)" % ", ".join(f"'{s}'" for s in SOURCES),
            name="ck_inbound_payroll_message_source"),
        Index("ix_inbound_payroll_message_tenant_received",
              "tenant_id", "received_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=True, index=True)
    inbound_address_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("payroll_inbound_addresses.id", ondelete="SET NULL"),
        nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False,
                                        default="email")
    provider: Mapped[str] = mapped_column(String(32), nullable=False,
                                          default="resend")
    #: ⚠️ The webhook REDELIVERY key. Svix retries on any non-2xx, so the same
    #: message arrives repeatedly and must be recorded once.
    provider_message_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now)
    from_address: Mapped[str] = mapped_column(String(320), nullable=False,
                                              default="")
    to_address: Mapped[str] = mapped_column(String(320), nullable=False,
                                            default="")
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    #: ⚠️ As the provider spelled them — `pass` / `fail` / `gray` /
    #: `processing_failed` / `unknown`. NOT collapsed to booleans: `gray` and
    #: `fail` are different facts and a boolean has to be wrong about one.
    spf: Mapped[str | None] = mapped_column(String(20), nullable=True)
    dkim: Mapped[str | None] = mapped_column(String(20), nullable=True)
    dmarc: Mapped[str | None] = mapped_column(String(20), nullable=True)
    outcome: Mapped[str] = mapped_column(String(40), nullable=False)
    #: Plain words. ⚠️ Never blank on a refusal — a refusal with no sentence is
    #: the shape that tells a person nothing they can act on.
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: One entry per attachment: name, content_type, size, sha256,
    #: recognised_as, storage_key.
    attachments: Mapped[list] = mapped_column(JSON, nullable=False,
                                              default=list)
    #: Worth telling a person, but not the outcome — chiefly "Payentry sent a
    #: link, not a file".
    findings: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now)
