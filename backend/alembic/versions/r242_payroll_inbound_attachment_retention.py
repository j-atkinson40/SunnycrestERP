"""Payroll attachment bytes get a lifetime, and three states rather than two

⚠️ **THE RULE, STATED ONCE, FOR EVERY PAYROLL FILE.** James, 2026-12-07:

    accepted, not yet parsed   kept until parsed. NEVER swept.
    parsed and verified        bytes deleted. Hash, rows and record kept.
    refused or unparseable     kept 14 days for retry, then deleted and logged.

⚠️ **THE MIDDLE STATE IS THE ONE THAT NEEDED SAYING, AND LEAVING IT OUT WOULD
HAVE DELETED THE FIRST REAL PAYENTRY EMAILS.** Phase 1 is the door and has no
reader; Phase 2 adds the parse. Between those two, every accepted file sits
waiting — so a sweep written as "anything older than 14 days" would have
removed exactly the files the next phase exists to read, and would have looked
like it was working. `held_for_import` has no `expires_at` and the sweep's
query cannot reach it.

### Why a table, when Phase 1 deliberately used a JSON column

`inbound_payroll_messages.attachments` is JSON and was the right shape for
"record what arrived". It is the wrong shape for a sweep: the sweep asks
"which bytes are past their expiry", which is a query over attachments, not
over messages, and one message can hold several in different states. The
Phase 1 migration said this table would arrive if retention needed rows. It
does.

⚠️ The JSON column is KEPT and still written. It is the human-readable record
on card 5 and it outlives the bytes — after a release there is no row's worth
of file left, and the message must still be able to say what arrived.

### What is NOT stored, and that is not an omission

An attachment refused on TYPE or SIZE is never downloaded, so there is nothing
to retain and no row here. Only bytes we actually hold get a lifetime.

⚠️ **AND UPLOADS HOLD NO BYTES AT ALL, WHICH IS WHY THEY GET NO ROWS.** The
upload path parses in the request and keeps only rows; a refused upload keeps
name, size and hash. Making refused uploads retain bytes for 14 days would
CREATE a copy of the most sensitive file a tenant has where none exists today,
to enable a retry the person can already do from the file still on their own
machine. Reported rather than built — see the PR.

Revision ID: r242_payroll_inbound_attachment_retention
Revises: r241_payroll_inbound_email
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "r242_payroll_inbound_attachment_retention"
down_revision = "r241_payroll_inbound_email"
branch_labels = None
depends_on = None


#: ⚠️ THREE, NOT TWO. See the module docstring — the middle one is the whole
#: reason this migration exists.
RETENTION_STATES = (
    # Recognised, accepted, and waiting for Phase 2's parser. No expiry.
    "held_for_import",
    # Downloaded and NOT recognised, or (from Phase 2) recognised and
    # unparseable. Kept 14 days so a person can look, then swept.
    "held_for_retry",
    # The bytes are gone. The row stays, and says why and when.
    "released",
)

#: Why the bytes went. Recorded because "deleted" with no reason is a gap in
#: exactly the audit this table exists to provide.
RELEASE_REASONS = (
    "parsed",          # Phase 2: read successfully, so no longer needed.
    "expired",         # The 14-day sweep.
    "superseded",      # The same file arrived again and was parsed.
    "tenant_deleted",  # Cascade housekeeping.
)


def upgrade() -> None:
    op.create_table(
        "payroll_inbound_attachments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("message_id", sa.String(length=36),
                  sa.ForeignKey("inbound_payroll_messages.id",
                                ondelete="CASCADE"),
                  nullable=False, index=True),
        # ⚠️ NOT NULL. A row exists only when bytes are held, and bytes are
        # only ever held for a message that resolved to a tenant.
        sa.Column("tenant_id", sa.String(length=36),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("filename", sa.String(length=500), nullable=False,
                  server_default=""),
        sa.Column("content_type", sa.String(length=255), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        #: ⚠️ KEPT AFTER THE BYTES GO. It is what makes "we have read this file
        #: before" answerable once the file itself is gone.
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("recognised_as", sa.String(length=40), nullable=True),
        #: Where the ciphertext lives. NULLED on release, so a key that no
        #: longer resolves cannot be mistaken for one that does.
        sa.Column("storage_key", sa.String(length=1024), nullable=True),
        #: ⚠️ Fernet, via CREDENTIAL_ENCRYPTION_KEY — the platform's shared
        #: at-rest key. Recorded per row so a future scheme change can tell
        #: which rows predate it.
        sa.Column("encryption", sa.String(length=32), nullable=False,
                  server_default="fernet"),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("held_since", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        #: ⚠️ **NULL FOR `held_for_import`, AND THAT IS THE GUARD.** The sweep
        #: selects on `expires_at IS NOT NULL AND expires_at <= now()`, so a
        #: file waiting to be parsed is not merely skipped by a condition
        #: somebody could invert — it is absent from the query's domain.
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.String(length=32), nullable=True),
        #: Phase 2 fills this when the parse succeeds.
        sa.Column("import_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(
            "state IN (%s)" % ", ".join(f"'{s}'" for s in RETENTION_STATES),
            name="ck_payroll_inbound_attachment_state"),
        sa.CheckConstraint(
            "release_reason IS NULL OR release_reason IN (%s)"
            % ", ".join(f"'{r}'" for r in RELEASE_REASONS),
            name="ck_payroll_inbound_attachment_release_reason"),
        # ⚠️ **THE MIDDLE STATE'S PROTECTION, IN THE SCHEMA RATHER THAN IN THE
        # SWEEP.** A `held_for_import` row may not carry an expiry at all, so
        # no future edit to the sweep's WHERE clause can bring one into range.
        sa.CheckConstraint(
            "(state <> 'held_for_import') OR (expires_at IS NULL)",
            name="ck_payroll_inbound_attachment_import_never_expires"),
        # A released row has no bytes and says when and why.
        sa.CheckConstraint(
            "(state <> 'released') OR "
            "(released_at IS NOT NULL AND release_reason IS NOT NULL "
            " AND storage_key IS NULL)",
            name="ck_payroll_inbound_attachment_released_is_complete"),
    )
    # The sweep's query: expired, still holding bytes.
    op.create_index("ix_payroll_inbound_attachment_sweep",
                    "payroll_inbound_attachments", ["expires_at"],
                    postgresql_where=sa.text(
                        "expires_at IS NOT NULL AND state <> 'released'"))
    # "have we read this file before", per tenant.
    op.create_index("ix_payroll_inbound_attachment_tenant_sha",
                    "payroll_inbound_attachments", ["tenant_id", "sha256"])


def downgrade() -> None:
    op.drop_index("ix_payroll_inbound_attachment_tenant_sha",
                  table_name="payroll_inbound_attachments")
    op.drop_index("ix_payroll_inbound_attachment_sweep",
                  table_name="payroll_inbound_attachments")
    op.drop_table("payroll_inbound_attachments")
