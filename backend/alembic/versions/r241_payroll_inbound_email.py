"""Payroll 6 Phase 1: one inbound address per tenant, and a record of every message

Payentry mails its reports. Until now the only way a report entered the
platform was a person choosing a file on a form, so there was nowhere to put
"a message arrived, and here is what happened to it".

  `payroll_inbound_addresses`
      The address Payentry is told to send to. One ACTIVE row per tenant; a
      rotation deactivates the old row rather than deleting it.

      ⚠️ **THE RETIRED ROW IS KEPT ON PURPOSE AND IT IS NOT HOUSEKEEPING.**
      "Make a new address" means the old one stops working — and mail to an
      address that no longer resolves would otherwise vanish with no record,
      at exactly the moment somebody has changed a setting in Payentry and
      wants to know whether it took. Keeping the row lets a message to the old
      address be recorded, refused, and EXPLAINED ("that address was
      replaced"). Deleting it would turn a legible mistake into silence.

  `inbound_payroll_messages`
      Every message, accepted or refused: when, from whom, the provider's
      verdicts, each attachment's name, type, size, hash and what it was
      recognised as, the outcome and the reason in plain words.

      ⚠️ **THIS ALSO CLOSES A GAP THAT HAS NOTHING TO DO WITH EMAIL.** A
      refused UPLOAD left no trace of any kind: `app/middleware/` holds only
      `integrity_monitor.py`, there is no request-audit middleware, and every
      refusal in `upload_export` and `upload_register` raises before
      `audit_service.log_action` is reached. So "Susan says the upload was
      rejected" has been unanswerable. Uploads write here too.

### Two columns that are nullable for reasons worth stating

`inbound_payroll_messages.tenant_id` is NULLABLE, and NULL means **no tenant
could be resolved from the address the mail was sent to**. A message to a token
that matches nothing has no tenant by construction, and the alternative —
refusing to record it — would leave address-probing as the one event that
produces no evidence. ⚠️ A NULL-tenant row in a tenant-scoped table is a
cross-tenant hazard if a read path forgets its filter, so the tenant read path
is a single named function and is tested for it.

`payroll_inbound_addresses.created_by_user_id` is nullable with ON DELETE SET
NULL, like every other actor column here: the address outlives the admin who
made it.

### Why the token is base32 and not `secrets.token_urlsafe`

Every other token in this codebase is `secrets.token_urlsafe(32)`. ⚠️ **THAT
ALPHABET IS WRONG FOR AN EMAIL LOCAL PART.** base64url is mixed case, and while
RFC 5321 makes the local part case-SENSITIVE, real mail systems routinely
lower-case it; Payentry, a relay, or a person retyping it from a screen would
all collapse `aB` and `Ab` onto one string. A token whose distinctness depends
on case is a token that loses entropy silently in transit. Lowercase base32
over 20 random bytes is 32 characters and 160 bits, survives case-folding
unchanged, and contains nothing that needs quoting in an address.

Revision ID: r241_payroll_inbound_email
Revises: r240_register_import_file_hash
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa

revision = "r241_payroll_inbound_email"
down_revision = "r240_register_import_file_hash"
branch_labels = None
depends_on = None


#: Every outcome a message can have. ⚠️ **ONE PER REMEDY, WHICH IS WHY THERE
#: ARE THIS MANY.** An enum of `accepted` / `refused` would make the reason
#: string the only place the difference lived, and the difference is precisely
#: what the reader needs: "your allow-list is empty" and "this sender is not on
#: your allow-list" are the same refusal and different actions.
OUTCOMES = (
    # Every check passed and the attachments are ours.
    #
    # ⚠️ `accepted` DOES NOT MEAN "IMPORTED". Phase 1 is the door: it decides
    # and it stores the bytes. The link to the import row is Phase 2, and an
    # accepted message with no import is the honest state until then.
    "accepted",
    # Accepted, and every recognised attachment is a file already imported.
    "duplicate",
    # The address resolved to no tenant at all.
    "refused_unknown_address",
    # The address resolved, but to a rotated-out row.
    "refused_address_retired",
    # The tenant's payroll data switch is off.
    "refused_switch_off",
    # The tenant has no allowed senders. Distinct from the next one because
    # the remedy is "add one", not "check which".
    "refused_no_allowed_senders",
    "refused_sender_not_allowed",
    # SPF / DKIM / DMARC did not all pass.
    "refused_authentication",
    # Attachments present, none of them a type we take.
    "refused_attachment_type",
    "refused_attachment_too_large",
    # The right types, but no attachment the detector recognised.
    "refused_unrecognised_attachment",
    # No attachment at all — including the link-instead-of-a-file case.
    "refused_no_attachment",
    # ⚠️ FAIL-CLOSED, AND IT IS AN OUTCOME RATHER THAN A 500. Attachment bytes
    # must be copied into our own storage on arrival; if that storage is not
    # configured the message is REFUSED and says so, because the alternative
    # is accepting mail whose files were never saved.
    "refused_storage_unavailable",
    # A refused UPLOAD, recorded here so it leaves a trace. The source column
    # says which door it came through.
    "refused_upload",
)

#: How a report reached the platform. `upload` rows are the gap-closing half.
SOURCES = ("email", "upload")


def upgrade() -> None:
    op.create_table(
        "payroll_inbound_addresses",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        # 32 chars today; the column is wider so a future alphabet change does
        # not need a migration to fit.
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False,
                  server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("created_by_user_id", sa.String(length=36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retired_by_user_id", sa.String(length=36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"),
                  nullable=True),
    )
    # ⚠️ GLOBALLY UNIQUE, NOT PER TENANT. The token IS the tenant lookup — the
    # door has nothing else to go on — so a token appearing twice would make
    # the routing ambiguous and the winner arbitrary.
    op.create_index("ux_payroll_inbound_address_token",
                    "payroll_inbound_addresses", ["token"], unique=True)
    # ⚠️ **AT MOST ONE ACTIVE ADDRESS PER TENANT, ENFORCED RATHER THAN
    # INTENDED.** A partial unique index, because `active=false` rows are kept
    # and there may be many of them. Without this, a rotation that failed
    # halfway could leave two live addresses for one tenant and the card would
    # show whichever the query happened to order first.
    op.create_index("ux_payroll_inbound_address_one_active",
                    "payroll_inbound_addresses", ["tenant_id"], unique=True,
                    postgresql_where=sa.text("active"))

    op.create_table(
        "inbound_payroll_messages",
        sa.Column("id", sa.String(length=36), primary_key=True),
        # NULLABLE — see the module docstring.
        sa.Column("tenant_id", sa.String(length=36),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=True, index=True),
        sa.Column("inbound_address_id", sa.String(length=36),
                  sa.ForeignKey("payroll_inbound_addresses.id",
                                ondelete="SET NULL"),
                  nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False,
                  server_default="email"),
        sa.Column("provider", sa.String(length=32), nullable=False,
                  server_default="resend"),
        # Resend's `email_id`. ⚠️ The idempotency key for webhook REDELIVERY:
        # Svix retries on any non-2xx, so the same message can arrive many
        # times and must be recorded once.
        sa.Column("provider_message_id", sa.String(length=255), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        # 320 = 64 local + @ + 255 domain, the RFC maximum.
        sa.Column("from_address", sa.String(length=320), nullable=False,
                  server_default=""),
        sa.Column("to_address", sa.String(length=320), nullable=False,
                  server_default=""),
        # Nullable: a message with no Subject header is legal.
        sa.Column("subject", sa.String(length=500), nullable=True),
        # ⚠️ The provider's verdicts, stored as the provider spelled them —
        # `pass` / `fail` / `gray` / `processing_failed` / `unknown`. NOT
        # collapsed to booleans: "gray" and "fail" are different facts and a
        # boolean would have to pick one of them to be wrong about.
        sa.Column("spf", sa.String(length=20), nullable=True),
        sa.Column("dkim", sa.String(length=20), nullable=True),
        sa.Column("dmarc", sa.String(length=20), nullable=True),
        sa.Column("outcome", sa.String(length=40), nullable=False),
        # Plain words, for a person. Never blank on a refusal.
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        # One entry per attachment: name, content_type, size, sha256,
        # recognised_as, storage_key.
        sa.Column("attachments", sa.JSON(), nullable=False,
                  server_default="[]"),
        # Things worth telling a person that are not the outcome — chiefly
        # "Payentry sent a link, not a file".
        sa.Column("findings", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(
            "outcome IN (%s)" % ", ".join(f"'{o}'" for o in OUTCOMES),
            name="ck_inbound_payroll_message_outcome"),
        sa.CheckConstraint(
            "source IN (%s)" % ", ".join(f"'{s}'" for s in SOURCES),
            name="ck_inbound_payroll_message_source"),
    )
    # The card shows the last 20 for one tenant, newest first.
    op.create_index("ix_inbound_payroll_message_tenant_received",
                    "inbound_payroll_messages",
                    ["tenant_id", "received_at"])
    # ⚠️ **PARTIAL, BECAUSE AN UPLOAD ROW HAS NO PROVIDER MESSAGE ID.** A plain
    # unique index would collapse every upload refusal onto one row, since
    # they all carry NULL — and in Postgres NULLs do not collide, so it would
    # in fact permit them; the partial index says what is meant rather than
    # relying on that.
    op.create_index("ux_inbound_payroll_message_provider_id",
                    "inbound_payroll_messages",
                    ["provider", "provider_message_id"], unique=True,
                    postgresql_where=sa.text("provider_message_id IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("ux_inbound_payroll_message_provider_id",
                  table_name="inbound_payroll_messages")
    op.drop_index("ix_inbound_payroll_message_tenant_received",
                  table_name="inbound_payroll_messages")
    op.drop_table("inbound_payroll_messages")
    op.drop_index("ux_payroll_inbound_address_one_active",
                  table_name="payroll_inbound_addresses")
    op.drop_index("ux_payroll_inbound_address_token",
                  table_name="payroll_inbound_addresses")
    op.drop_table("payroll_inbound_addresses")
