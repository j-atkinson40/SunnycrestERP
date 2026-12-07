"""Reading a received message back from Resend — the only module that may.

⚠️ **THE WEBHOOK IS A NOTIFICATION, NOT THE MESSAGE.** Resend's
`email.received` payload carries `email_id`, `from`, `to`, `subject` and
attachment metadata — and explicitly NOT the body, the headers, the
authentication verdicts, or the attachment bytes, and not even an attachment's
size. So the five acceptance checks cannot be answered from the webhook alone;
the verdicts and the sizes come from a second, authenticated call.

⚠️ **WHY THAT IS NOT LINK-FOLLOWING, which is the rule it appears to break.**
James's ruling 4 of 2026-12-07: "fetching attachment bytes through Resend's own
signed URL is transport and allowed. Never follow any link found in a message's
body or headers." The distinction is where the URL comes from. Every request
here is built from `_API_BASE` plus an id we were given by a signed webhook, and
authenticated with our own API key. Nothing in this module ever reads a URL out
of a message. A function that took a URL as an argument would be the beginning
of that defect, so none does.

⚠️ **ONE SEAM, FOR TESTS, AND IT IS NOT A SECOND PRODUCTION PATH.** `_transport`
is swapped by the suite so no test needs network or a Resend account. The
production implementation is the only one in this file; the seam replaces the
HTTP call, not the decision logic above it.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)

def _api_base() -> str:
    """Where the provider lives.

    ⚠️ **OVERRIDABLE, AND THE REASON IS A WALK RATHER THAN A TEST.** Unit
    tests swap `_transport` in-process; a local walk-through drives a REAL
    uvicorn and cannot reach into it, so the one way to exercise the whole
    door end to end — signature, fetch, decode, detect, import — is to point
    the fetch at a local stub.

    ⚠️ It is read from the environment and defaults to the real host, so an
    unset variable is production behaviour. Anyone able to set it already
    holds `RESEND_API_KEY`, which is the thing that would actually matter.
    """
    import os

    return os.environ.get("RESEND_API_BASE") or "https://api.resend.com"

#: Seconds. ⚠️ A BOUND, because the webhook has to answer Resend quickly and a
#: hung provider call would turn into a Svix retry storm against a door that is
#: still working on the first copy.
_TIMEOUT = 15.0


class ResendUnavailable(RuntimeError):
    """The provider could not be read. ⚠️ Never treated as "nothing to see"."""


def _default_transport(method: str, path: str, *,
                       api_key: str) -> tuple[int, bytes, dict]:
    """One HTTP call to Resend. The only place a request leaves this process."""
    import httpx

    url = f"{_api_base()}{path}"
    with httpx.Client(timeout=_TIMEOUT) as client:
        r = client.request(method, url,
                           headers={"Authorization": f"Bearer {api_key}"})
        return r.status_code, r.content, dict(r.headers)


#: Swapped in tests. Production never reassigns it.
_transport: Callable[..., tuple[int, bytes, dict]] = _default_transport


def set_transport(fn) -> None:
    """Test seam. ⚠️ Call `reset_transport` in a teardown, or the next suite
    inherits yours — the leaky-teardown lesson of 2026-11-18."""
    global _transport
    _transport = fn


def reset_transport() -> None:
    global _transport
    _transport = _default_transport


def _api_key() -> str:
    from app.config import settings

    key = (settings.RESEND_API_KEY or "").strip()
    if not key:
        # ⚠️ FAIL CLOSED. Without a key we cannot read the verdicts, and a
        # message whose verdicts we cannot read must not be accepted.
        raise ResendUnavailable(
            "RESEND_API_KEY is not set, so the message's SPF/DKIM/DMARC "
            "verdicts cannot be read and the mail cannot be accepted.")
    return key


def fetch_received_email(email_id: str) -> dict[str, Any]:
    """The full received message: headers, authentication, attachment sizes.

    Returns Resend's object as-is. ⚠️ **NOT RESHAPED HERE.** The caller reads
    the fields it needs; translating the provider's vocabulary in a fetch
    function is where "pass" quietly becomes `True` and `gray` becomes `False`.
    """
    import json

    if not email_id:
        raise ResendUnavailable("no email id to fetch")
    status, body, _ = _transport(
        "GET", f"/emails/receiving/{email_id}", api_key=_api_key())
    if status != 200:
        raise ResendUnavailable(
            f"Resend returned {status} for the received message")
    try:
        return json.loads(body)
    except ValueError as exc:
        raise ResendUnavailable(
            f"Resend's reply was not readable JSON: {exc}") from exc


def fetch_attachment_bytes(email_id: str, attachment_id: str) -> bytes:
    """The attachment's bytes, by id.

    ⚠️ **BY ID, NEVER BY URL, AND THAT IS THE RULING MADE STRUCTURAL.** This
    signature cannot be handed a link from a message body even by mistake,
    because it does not accept one.
    """
    if not email_id or not attachment_id:
        raise ResendUnavailable("no attachment id to fetch")
    status, body, _ = _transport(
        "GET", f"/emails/receiving/{email_id}/attachments/{attachment_id}",
        api_key=_api_key())
    if status != 200:
        raise ResendUnavailable(
            f"Resend returned {status} for attachment {attachment_id}")
    return body
