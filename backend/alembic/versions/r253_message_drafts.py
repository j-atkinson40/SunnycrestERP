"""Message drafts — composed by the platform, sent by a person.

⚠️ **A PLATFORM LAYER, NOT A PAYROLL FEATURE.** James, 2026-12-21: *"build
drafts as a platform layer, not payroll-only... Canon already says every
outgoing message is reviewed by a person; payroll is its first user. Design it
so invoices, statements and inbox replies can use it later without rework."*

Twelve modules already call `delivery_service` and send immediately. This does
not replace them; it gives them somewhere to stop.

⚠️ **A DRAFT IS A STORED `SendParams`, AND THAT IS THE WHOLE DESIGN.** That
dataclass already exists and already round-trips — its own docstring says so:
*"Dataclass so tests + the /resend endpoint can round-trip params cleanly."*
Sending a draft is `delivery_service.send(db, params)` with the stored params,
so there is ONE send path and drafts only defer it. A second sender would be a
second set of channel rules, retry semantics and audit rows, and the one a
caller happened to use would be the one nobody had checked.

⚠️ **ATTACHMENTS ARE FROZEN AT COMPOSE TIME, IN THEIR OWN TABLE.** A person
reviews a PDF and sends it; re-rendering at send could hand them different
figures from the ones they approved — the payroll copy routes rebuild
server-side, so a week that recalculated in between would change underneath
them. `outgoing_copies` already takes this position for the same reason: *"The
frozen data."*

Bytes live in a child table rather than in the draft row so a listing query
never drags megabytes, and are capped — an uncapped blob column is an
unbounded growth path nobody notices until it is large.

⚠️ **`about_kind`/`about_id` IS POLYMORPHIC AND DELIBERATELY OPAQUE**, the
same position `outgoing_copies.subject` takes: *"a column that tried to be a
period and an invoice number and a case id would be none of them."* A payroll
report draft is about `("payroll_week", <week id>)`; an invoice reminder will
be about `("invoice", <id>)`. No FK, because the targets are in different
tables and a union FK is not a thing.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "r253_message_drafts"
down_revision = "r252_collapse_doubled_commas_in_names"
branch_labels = None
depends_on = None

#: ⚠️ Stated, not implied. A report PDF is a page or two; this is a ceiling on
#: a mistake, not a budget. The service refuses above it rather than truncating.
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024


def upgrade() -> None:
    op.create_table(
        "message_drafts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36),
                  sa.ForeignKey("companies.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        # What it is about, in the caller's own terms. Opaque here on purpose.
        sa.Column("about_kind", sa.String(48), nullable=False),
        sa.Column("about_id", sa.String(64), nullable=False),
        # The stored SendParams, minus attachments (which have their own rows).
        sa.Column("send_params", postgresql.JSONB, nullable=False),
        # ⚠️ Denormalised so a list of drafts needs no JSON parsing and no
        # second query. Written from send_params and never edited apart.
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("recipient_value", sa.String(255), nullable=True),
        sa.Column("recipient_name", sa.String(255), nullable=True),
        sa.Column("subject", sa.String(500), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("created_by_user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        # ⚠️ Set ONLY by a person pressing send. The delivery row is the proof
        # it went, and the link is what makes "was this sent, and by whom"
        # answerable from the draft rather than by correlating timestamps.
        sa.Column("sent_delivery_id", sa.String(36),
                  sa.ForeignKey("document_deliveries.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("sent_by_user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("discarded_by_user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("discarded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('draft', 'sent', 'discarded')",
                           name="ck_message_drafts_status"),
    )
    op.create_index("ix_message_drafts_about", "message_drafts",
                    ["company_id", "about_kind", "about_id"])
    # ⚠️ Partial: the open drafts are the ones anything lists. Sent and
    # discarded rows are history and are read by id.
    op.create_index("ix_message_drafts_open", "message_drafts",
                    ["company_id", "created_at"],
                    postgresql_where=sa.text("status = 'draft'"))

    op.create_table(
        "message_draft_attachments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("draft_id", sa.String(36),
                  sa.ForeignKey("message_drafts.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False),
        sa.Column("content", sa.LargeBinary, nullable=False),
        sa.Column("size_bytes", sa.Integer, nullable=False),
        # ⚠️ So "is this the file they reviewed" is answerable, not assumed.
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("message_draft_attachments")
    op.drop_index("ix_message_drafts_open", table_name="message_drafts")
    op.drop_index("ix_message_drafts_about", table_name="message_drafts")
    op.drop_table("message_drafts")
