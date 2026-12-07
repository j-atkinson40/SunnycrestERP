"""Resend's inbound-email webhook — the payroll door.

PUBLIC route: no Bearer token, because the caller is Resend. Authentication is
the Svix signature over the RAW request body, with the signing secret from the
webhook's details page.

⚠️ **NO UNVERIFIED FALLBACK, AND THAT IS A DELIBERATE DEPARTURE FROM THE
NEIGHBOURING WEBHOOK.** `email/webhooks/gmail` has a path that parses the JWT
WITHOUT verification when `google-auth` is missing — an import failure turns
its signature check off. A door onto payroll data must not have that shape: if
`svix` is absent or the secret is unset, this route refuses everything. A check
that can be disabled by a missing package is not a check.

⚠️ **401 ON A BAD SIGNATURE, AND NOTHING IS RECORDED FOR IT.** An unsigned
request is not a message — it is an unauthenticated POST, and writing a row for
each one would let anyone fill the tenant's message log from the open internet.
The audit trail begins once we know Resend sent it.
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.payroll import inbound_pipeline

logger = logging.getLogger(__name__)
router = APIRouter()


class SignatureError(Exception):
    pass


def verify(raw_body: bytes, headers: dict) -> None:
    """Svix signature over the raw body. Raises `SignatureError`.

    ⚠️ **THE RAW BODY, NOT A RE-SERIALISED DICT.** The signature covers the
    exact bytes; `json.dumps(json.loads(body))` differs from the original in
    key order and separators and would fail every time — or, worse, pass on a
    payload that is not the one that was signed.
    """
    from app.config import settings

    secret = (settings.PAYROLL_INBOUND_WEBHOOK_SECRET or "").strip()
    if not secret:
        raise SignatureError(
            "PAYROLL_INBOUND_WEBHOOK_SECRET is not set, so no inbound message "
            "can be verified and none is accepted.")
    try:
        from svix.webhooks import Webhook, WebhookVerificationError
    except ImportError as exc:        # pragma: no cover - dependency is pinned
        raise SignatureError(
            "the svix package is not installed, so the signature cannot be "
            "verified and the message is refused") from exc

    wanted = {k.lower(): v for k, v in headers.items()
              if k.lower() in ("svix-id", "svix-timestamp", "svix-signature")}
    if len(wanted) != 3:
        raise SignatureError("the Svix signature headers are missing")
    try:
        Webhook(secret).verify(raw_body, wanted)
    except WebhookVerificationError as exc:
        raise SignatureError(f"the Svix signature did not verify: {exc}") from exc


def _received(payload: dict):
    """Resend's `email.received` payload -> our `Received`.

    ⚠️ `received_for` IS PREFERRED OVER `to`. A forwarded or BCC'd message can
    carry a `to` that is not our address at all, while `received_for` is the
    recipient Resend actually accepted the mail for — which is the one the
    token has to come from.
    """
    data = payload.get("data") or {}

    def first(value):
        if isinstance(value, list):
            return str(value[0]) if value else ""
        return str(value or "")

    return inbound_pipeline.Received(
        provider_message_id=str(data.get("email_id") or ""),
        to_address=first(data.get("received_for") or data.get("to")),
        from_address=first(data.get("from")),
        subject=(data.get("subject") or None),
        attachments=list(data.get("attachments") or []),
    )


@router.post("/resend", status_code=200)
async def resend_inbound(request: Request,
                         db: Session = Depends(get_db)) -> Response:
    """Receive one `email.received` notification.

    Returns 200 once the message has been DECIDED AND RECORDED, whatever the
    decision. ⚠️ A refused message is a 200: the refusal is our outcome, not
    Resend's failure, and a non-2xx would make Svix retry a message we have
    already made up our mind about.
    """
    raw = await request.body()
    try:
        verify(raw, dict(request.headers))
    except SignatureError as exc:
        logger.warning("payroll inbound webhook refused: %s", exc)
        raise HTTPException(401, detail=str(exc))

    try:
        payload = json.loads(raw)
    except ValueError as exc:
        # Signed by Resend but not readable: a 400 so it is visible, and no
        # row, because we cannot say which message it was about.
        raise HTTPException(400, detail=f"Invalid JSON: {exc}") from exc

    event = str(payload.get("type") or "")
    if event != "email.received":
        # ⚠️ ACKNOWLEDGED, NOT PROCESSED. Resend sends delivery and bounce
        # events on the same webhook; a non-2xx here would make it retry them
        # forever.
        return Response(status_code=200,
                        content=json.dumps({"ignored": event}),
                        media_type="application/json")

    received = _received(payload)
    if not received.provider_message_id:
        raise HTTPException(400, detail="email.received carried no email_id")

    row = inbound_pipeline.handle(db, received)
    db.commit()
    return Response(
        status_code=200,
        content=json.dumps({"message_id": row.id, "outcome": row.outcome}),
        media_type="application/json")
