"""Drafts: composed by the platform, sent by a person.

⚠️ **THE PROPERTY THIS WHOLE LAYER EXISTS FOR IS AN ABSENCE**, and an absence
is the hardest thing to test honestly: `compose` must not send. So the mock
counts CALLS and the tests assert zero — and a break that makes `compose` send
turns that zero into one, which is the only reading that distinguishes "did
not send" from "the mock was never wired".
"""
from __future__ import annotations

import hashlib
import uuid
from unittest.mock import patch

import pytest

from app.database import SessionLocal
from app.models.document_delivery import DocumentDelivery
from app.models.message_draft import DISCARDED, DRAFT, SENT
from app.services.delivery.delivery_service import (
    AttachmentInput,
    RecipientInput,
    SendParams,
)
from app.services.drafts import service as drafts
from tests._payroll_tenant import create_payroll_tenant, purge_payroll_tenants


@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        purge_payroll_tenants(s)
        s.close()


@pytest.fixture(scope="module")
def tenant(db):
    return create_payroll_tenant(db)


PDF = b"%PDF-1.4 the week's input sheet"


def _params(company_id: str, **over) -> SendParams:
    base = dict(
        company_id=company_id,
        channel="email",
        recipient=RecipientInput(type="email_address", value="sue@example.com",
                                 name="Sue"),
        subject="Week 44 input sheet",
        body="Here is week 44.",
        attachments=[AttachmentInput(filename="input-sheet.pdf",
                                     content_type="application/pdf",
                                     content=PDF)],
        caller_module="payroll.reports_carousel",
    )
    base.update(over)
    return SendParams(**base)


class _Sent:
    """Counts how often the wire was used, and writes a REAL delivery row.

    ⚠️ **A FAKE ID WOULD NOT HAVE EXERCISED THE LINK.** The first version
    returned `id="delivery-1"`, and `message_drafts.sent_delivery_id` is a
    foreign key — so every send test blew up on a `ForeignKeyViolation`. The
    constraint was right and the fixture was modelling the implementation
    loosely: a draft that claims it was sent must point at a delivery that
    exists, and only a real row proves that holds.
    """

    def __init__(self):
        self.calls: list[SendParams] = []

    def __call__(self, db, params):
        self.calls.append(params)
        row = DocumentDelivery(
            id=str(uuid.uuid4()),
            company_id=params.company_id,
            channel=params.channel,
            recipient_type=params.recipient.type,
            recipient_value=params.recipient.value,
            status="sent",
        )
        db.add(row)
        db.flush()
        return row


# ── composing sends nothing ──────────────────────────────────────────────────

def test_compose_does_NOT_send(db, tenant):
    """⚠️ **THE WHOLE POINT.** Every other path in this codebase that builds an
    email also puts it on the wire. This one stops."""
    sender = _Sent()
    with patch("app.services.delivery.delivery_service.send", sender):
        draft = drafts.compose(
            db, company_id=tenant.company_id, about_kind="payroll_week",
            about_id="week-44", params=_params(tenant.company_id),
            created_by_user_id=tenant.payroll_user_id)
        db.commit()

    assert sender.calls == [], "compose reached the wire"
    assert draft.status == DRAFT
    assert draft.sent_at is None and draft.sent_delivery_id is None


def test_the_attachment_is_frozen_with_its_digest(db, tenant):
    draft = drafts.compose(
        db, company_id=tenant.company_id, about_kind="payroll_week",
        about_id="week-44", params=_params(tenant.company_id))
    db.commit()
    got = drafts.get(db, company_id=tenant.company_id, draft_id=draft.id)
    assert len(got.attachments) == 1
    a = got.attachments[0]
    assert a.content == PDF
    assert a.size_bytes == len(PDF)
    # ⚠️ So "is this the file they reviewed" is answerable, not assumed.
    assert a.sha256 == hashlib.sha256(PDF).hexdigest()


def test_the_bytes_are_NOT_in_the_draft_row(db, tenant):
    """⚠️ A listing query must never drag megabytes — and `bytes` is not JSON.
    The params are stored without them."""
    draft = drafts.compose(
        db, company_id=tenant.company_id, about_kind="payroll_week",
        about_id="week-44", params=_params(tenant.company_id))
    db.commit()
    assert "attachments" not in draft.send_params


def test_an_oversized_attachment_is_refused_not_truncated(db, tenant):
    """⚠️ A silently shortened attachment is a file somebody reviewed and a
    different file that went."""
    big = b"x" * (drafts.MAX_ATTACHMENT_BYTES + 1)
    with pytest.raises(drafts.AttachmentTooLarge):
        drafts.compose(
            db, company_id=tenant.company_id, about_kind="payroll_week",
            about_id="w", params=_params(
                tenant.company_id,
                attachments=[AttachmentInput(filename="huge.pdf",
                                             content_type="application/pdf",
                                             content=big)]))
    db.rollback()


def test_two_tenants_in_one_call_is_refused(db, tenant):
    other = create_payroll_tenant(db)
    with pytest.raises(ValueError):
        drafts.compose(db, company_id=tenant.company_id,
                       about_kind="x", about_id="y",
                       params=_params(other.company_id))
    db.rollback()


# ── sending is a person's act ────────────────────────────────────────────────

def test_send_uses_the_ONE_send_path_with_the_frozen_bytes(db, tenant):
    draft = drafts.compose(
        db, company_id=tenant.company_id, about_kind="payroll_week",
        about_id="week-44", params=_params(tenant.company_id))
    db.commit()

    sender = _Sent()
    with patch("app.services.delivery.delivery_service.send", sender):
        drafts.send(db, draft, sent_by_user_id=tenant.payroll_user_id)
        db.commit()

    assert len(sender.calls) == 1, "send did not go through delivery_service"
    sent = sender.calls[0]
    # ⚠️ The FROZEN bytes, not a re-render.
    assert [a.content for a in sent.attachments] == [PDF]
    assert sent.recipient.value == "sue@example.com"
    assert draft.status == SENT
    assert draft.sent_by_user_id == tenant.payroll_user_id
    assert draft.sent_at is not None
    assert draft.sent_delivery_id


def test_a_sent_draft_cannot_be_sent_again(db, tenant):
    """⚠️ **ONCE.** The point of holding it is that a person decides; a second
    press must not mean a second email."""
    draft = drafts.compose(
        db, company_id=tenant.company_id, about_kind="payroll_week",
        about_id="week-44", params=_params(tenant.company_id))
    db.commit()
    sender = _Sent()
    with patch("app.services.delivery.delivery_service.send", sender):
        drafts.send(db, draft, sent_by_user_id=tenant.payroll_user_id)
        db.commit()
        with pytest.raises(drafts.DraftNotSendable):
            drafts.send(db, draft, sent_by_user_id=tenant.payroll_user_id)
    assert len(sender.calls) == 1, "the wire was used twice"


def test_a_discarded_draft_can_never_be_sent(db, tenant):
    draft = drafts.compose(
        db, company_id=tenant.company_id, about_kind="payroll_week",
        about_id="week-44", params=_params(tenant.company_id))
    drafts.discard(db, draft, by_user_id=tenant.payroll_user_id)
    db.commit()
    assert draft.status == DISCARDED
    sender = _Sent()
    with patch("app.services.delivery.delivery_service.send", sender):
        with pytest.raises(drafts.DraftNotSendable):
            drafts.send(db, draft, sent_by_user_id=tenant.payroll_user_id)
    assert sender.calls == []


def test_a_sent_draft_cannot_be_discarded(db, tenant):
    draft = drafts.compose(
        db, company_id=tenant.company_id, about_kind="payroll_week",
        about_id="w", params=_params(tenant.company_id))
    db.commit()
    with patch("app.services.delivery.delivery_service.send", _Sent()):
        drafts.send(db, draft, sent_by_user_id=None)
        db.commit()
    with pytest.raises(drafts.DraftNotSendable):
        drafts.discard(db, draft, by_user_id=None)


# ── revising, listing, scoping ───────────────────────────────────────────────

def test_revising_moves_the_params_AND_the_column_together(db, tenant):
    """⚠️ Two records of one fact. Updating the column and not the params
    would send to the old address while the screen showed the new one."""
    draft = drafts.compose(
        db, company_id=tenant.company_id, about_kind="payroll_week",
        about_id="w", params=_params(tenant.company_id))
    db.commit()
    drafts.revise(db, draft,
                  recipient=RecipientInput(type="email_address",
                                           value="tom@example.com", name="Tom"),
                  subject="Corrected")
    db.commit()
    assert draft.recipient_value == "tom@example.com"
    assert draft.send_params["recipient"]["value"] == "tom@example.com"
    assert draft.subject == "Corrected"
    assert draft.send_params["subject"] == "Corrected"

    sender = _Sent()
    with patch("app.services.delivery.delivery_service.send", sender):
        drafts.send(db, draft, sent_by_user_id=None)
    assert sender.calls[0].recipient.value == "tom@example.com"


def test_a_sent_draft_cannot_be_revised(db, tenant):
    draft = drafts.compose(
        db, company_id=tenant.company_id, about_kind="payroll_week",
        about_id="w", params=_params(tenant.company_id))
    db.commit()
    with patch("app.services.delivery.delivery_service.send", _Sent()):
        drafts.send(db, draft, sent_by_user_id=None)
        db.commit()
    with pytest.raises(drafts.DraftNotSendable):
        drafts.revise(db, draft, subject="too late")


def test_open_drafts_are_scoped_by_tenant_and_by_subject(db, tenant):
    """⚠️ **ITS OWN SUBJECT, BECAUSE THE TENANT IS MODULE-SCOPED.** The first
    version asserted over `about_id="week-44"` — which three earlier tests in
    this file had already written drafts under. It failed with four rows where
    it expected one, and it was the TEST that was wrong: an assertion over a
    shared fixture's accumulated history is a test of the order it ran in."""
    other = create_payroll_tenant(db)
    subject = f"week-{uuid.uuid4().hex[:8]}"
    invoice = f"INV-{uuid.uuid4().hex[:8]}"

    mine = drafts.compose(db, company_id=tenant.company_id,
                          about_kind="payroll_week", about_id=subject,
                          params=_params(tenant.company_id))
    drafts.compose(db, company_id=tenant.company_id,
                   about_kind="invoice", about_id=invoice,
                   params=_params(tenant.company_id))
    drafts.compose(db, company_id=other.company_id,
                   about_kind="payroll_week", about_id=subject,
                   params=_params(other.company_id))
    db.commit()

    week = drafts.open_drafts(db, company_id=tenant.company_id,
                              about_kind="payroll_week", about_id=subject)
    assert [d.id for d in week] == [mine.id]
    # ⚠️ The control: the other tenant's draft really is there to be found,
    # under the SAME subject — so this proves the tenant filter, not luck.
    assert len(drafts.open_drafts(db, company_id=other.company_id,
                                  about_kind="payroll_week",
                                  about_id=subject)) == 1
    # ⚠️ **NOT PAYROLL-ONLY.** An invoice draft is the same mechanism; this is
    # the assertion that fails if the layer grows a payroll assumption.
    assert len(drafts.open_drafts(db, company_id=tenant.company_id,
                                  about_kind="invoice",
                                  about_id=invoice)) == 1


def test_a_sent_draft_leaves_the_open_list(db, tenant):
    subject = f"2026-11-{uuid.uuid4().hex[:6]}"
    draft = drafts.compose(db, company_id=tenant.company_id,
                           about_kind="statement", about_id=subject,
                           params=_params(tenant.company_id))
    db.commit()
    assert len(drafts.open_drafts(db, company_id=tenant.company_id,
                                  about_kind="statement",
                                  about_id=subject)) == 1
    with patch("app.services.delivery.delivery_service.send", _Sent()):
        drafts.send(db, draft, sent_by_user_id=None)
        db.commit()
    assert drafts.open_drafts(db, company_id=tenant.company_id,
                              about_kind="statement", about_id=subject) == []


def test_another_tenants_draft_is_not_gettable(db, tenant):
    other = create_payroll_tenant(db)
    theirs = drafts.compose(db, company_id=other.company_id,
                            about_kind="payroll_week", about_id="w",
                            params=_params(other.company_id))
    db.commit()
    with pytest.raises(drafts.DraftNotFound):
        drafts.get(db, company_id=tenant.company_id, draft_id=theirs.id)
