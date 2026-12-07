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
    BigInteger,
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


#: ⚠️ THREE STATES, AND THE MIDDLE ONE IS THE POINT. See
#: `r242_payroll_inbound_attachment_retention`.
RETENTION_STATES: tuple[str, ...] = (
    "held_for_import",   # accepted, waiting for the parser. NEVER swept.
    "held_for_retry",    # refused or unparseable. 14 days, then gone.
    "released",          # the bytes are gone; the row says when and why.
)

RELEASE_REASONS: tuple[str, ...] = (
    "parsed", "expired", "superseded", "tenant_deleted")

#: How long a refused or unparseable file is kept so a person can look at it.
#: ⚠️ James, 2026-12-07. It applies ONLY to `held_for_retry`; a file waiting to
#: be parsed has no expiry at all and the schema refuses to give it one.
RETRY_RETENTION_DAYS = 14


class PayrollInboundAttachment(Base):
    """One attachment whose BYTES we are holding, and for how long.

    ⚠️ **A ROW EXISTS ONLY WHILE BYTES DO (or did).** An attachment refused on
    type or size is never downloaded, so it has no row — the message's own
    `attachments` JSON still records that it arrived. This table is about
    custody, not about what was received.

    ⚠️ **AND IT OUTLIVES THE BYTES ON PURPOSE.** After a release the row keeps
    the hash, the name, what it was recognised as, and when and why the file
    went. That is what makes "we have read this file before" answerable once
    the file is gone.
    """

    __tablename__ = "payroll_inbound_attachments"
    __table_args__ = (
        CheckConstraint(
            "state IN (%s)" % ", ".join(f"'{s}'" for s in RETENTION_STATES),
            name="ck_payroll_inbound_attachment_state"),
        CheckConstraint(
            "release_reason IS NULL OR release_reason IN (%s)"
            % ", ".join(f"'{r}'" for r in RELEASE_REASONS),
            name="ck_payroll_inbound_attachment_release_reason"),
        # ⚠️ The waiting file's protection, in the schema rather than in the
        # sweep: it may not carry an expiry, so no edit to the sweep's WHERE
        # clause can bring it into range.
        CheckConstraint(
            "(state <> 'held_for_import') OR (expires_at IS NULL)",
            name="ck_payroll_inbound_attachment_import_never_expires"),
        CheckConstraint(
            "(state <> 'released') OR "
            "(released_at IS NOT NULL AND release_reason IS NOT NULL "
            " AND storage_key IS NULL)",
            name="ck_payroll_inbound_attachment_released_is_complete"),
        Index("ix_payroll_inbound_attachment_tenant_sha",
              "tenant_id", "sha256"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    message_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("inbound_payroll_messages.id", ondelete="CASCADE"),
        nullable=False, index=True)
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(500), nullable=False,
                                          default="")
    content_type: Mapped[str | None] = mapped_column(String(255),
                                                     nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    #: ⚠️ Of the PLAINTEXT, and kept after the bytes go.
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    recognised_as: Mapped[str | None] = mapped_column(String(40),
                                                      nullable=True)
    #: NULLED on release — a key that no longer resolves must not be
    #: mistakable for one that does.
    storage_key: Mapped[str | None] = mapped_column(String(1024),
                                                    nullable=True)
    encryption: Mapped[str] = mapped_column(String(32), nullable=False,
                                            default="fernet")
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    held_since: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now)
    #: NULL for `held_for_import`. See the class docstring.
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    release_reason: Mapped[str | None] = mapped_column(String(32),
                                                       nullable=True)
    import_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now)
