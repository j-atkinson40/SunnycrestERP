"""Resend `email.received` webhook payloads, signed, with real-format files.

⚠️ **THE PAYLOAD SHAPE IS RECORDED FROM RESEND'S PUBLISHED SCHEMA, NOT
INVENTED, AND THE DIFFERENCE BETWEEN THE TWO PAYLOADS MATTERS MORE THAN EITHER
OF THEM.** Resend's `email.received` webhook carries metadata only — no body,
no headers, no verdicts, and not even an attachment's size. The verdicts and
the sizes come from a SECOND call, `GET /emails/receiving/{id}`, whose reply
carries `authentication: {spf, dkim, dmarc}`, `headers`, `attachments[].size`
and a signed `raw` download URL. A fixture that put the verdicts in the webhook
would let the suite pass against a door that reads them from a place they never
arrive.

  webhook (`email.received`)     email_id, from, to, received_for, subject,
                                 message_id, attachments[{id, filename,
                                 content_type, content_disposition,
                                 content_id}]
  fetch (`/emails/receiving/…`)  all of the above PLUS authentication,
                                 headers, text, html, raw,
                                 attachments[].size

⚠️ **THE ATTACHMENTS ARE THE ANONYMISED FIXTURES, NOT PLACEHOLDER BYTES.** The
door's last check is `export_sniff.detect` over the real content, so a
`b"fake pdf"` attachment would exercise the refusal path and never the accept
path. `build_hours_pdf`, `register_fixture` and `build_punch_xls` reproduce the
real exports' geometry; a real export never enters the repository.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

#: The secret the suite configures. ⚠️ A TEST VALUE, and it is a test value in
#: the one way that matters: it is generated nowhere near a real account and is
#: committed on purpose so the signing is reproducible.
TEST_SECRET = "whsec_" + base64.b64encode(b"payroll-6-test-signing-key").decode()

PAYENTRY_SENDER = "reports@payentry.example.com"


def sign(raw: bytes, *, secret: str = TEST_SECRET,
         msg_id: str = "msg_test_1", timestamp: int | None = None) -> dict:
    """Svix headers for a raw body.

    ⚠️ **THE SIGNED STRING IS `{id}.{timestamp}.{body}` AND THE SECRET IS
    base64 AFTER ITS `whsec_` PREFIX.** Written out here rather than by calling
    `svix` to sign, so the test exercises the library's VERIFY path against an
    independently-constructed signature — signing and verifying with the same
    helper would pass even if both were wrong.
    """
    ts = int(timestamp if timestamp is not None else time.time())
    key = base64.b64decode(secret.split("_", 1)[1])
    mac = hmac.new(key, f"{msg_id}.{ts}.".encode() + raw, hashlib.sha256)
    sig = base64.b64encode(mac.digest()).decode()
    return {
        "svix-id": msg_id,
        "svix-timestamp": str(ts),
        "svix-signature": f"v1,{sig}",
    }


def attachment(att_id: str, filename: str, content_type: str) -> dict:
    """One entry as the WEBHOOK carries it — note the absence of `size`."""
    return {
        "id": att_id,
        "filename": filename,
        "content_type": content_type,
        "content_disposition": "attachment",
        "content_id": None,
    }


def webhook(*, email_id: str = "em_test_1", to_address: str,
            from_address: str = PAYENTRY_SENDER,
            subject: str | None = "Employee Hours 11/16/2026 - 11/22/2026",
            attachments: list[dict] | None = None) -> dict:
    return {
        "type": "email.received",
        "created_at": "2026-12-07T11:02:00.000Z",
        "data": {
            "email_id": email_id,
            "created_at": "2026-12-07T11:02:00.000Z",
            "from": from_address,
            "to": [to_address],
            "cc": [],
            "bcc": [],
            "received_for": to_address,
            "message_id": f"<{email_id}@payentry.example.com>",
            "subject": subject,
            "attachments": attachments or [],
        },
    }


def fetched(*, email_id: str = "em_test_1", from_address: str = PAYENTRY_SENDER,
            to_address: str, subject: str | None = "Employee Hours",
            spf: str = "pass", dkim: str = "pass", dmarc: str = "pass",
            attachments: list[dict] | None = None) -> dict:
    """What `GET /emails/receiving/{id}` replies.

    `attachments` entries here DO carry `size`, which is the only place a size
    is available before the bytes are fetched.
    """
    return {
        "object": "email",
        "id": email_id,
        "created_at": "2026-12-07T11:02:00.000Z",
        "from": from_address,
        "to": [to_address],
        "received_for": to_address,
        "subject": subject,
        "text": "Your scheduled report is attached.",
        "html": "<p>Your scheduled report is attached.</p>",
        "headers": {"Return-Path": from_address},
        "authentication": {"spf": spf, "dkim": dkim, "dmarc": dmarc},
        "raw": {"url": "https://example.invalid/never-followed",
                "expires_at": "2026-12-08T11:02:00.000Z"},
        "attachments": attachments or [],
    }


def sized(att: dict, size: int) -> dict:
    """The fetch-side copy of an attachment entry: the webhook one plus size."""
    return {**att, "size": size}


class FakeResend:
    """A stand-in for the two provider calls.

    ⚠️ **IT COUNTS ITS CALLS, which is what makes the ORDER of the door's
    checks testable at all.** "A refused message costs no provider call" is a
    claim about behaviour, and `fetch_calls == 0` is the only way to assert it
    — a test that merely checked the outcome would pass for a door that
    downloaded the mail first and refused afterwards.
    """

    def __init__(self, *, fetched_body: dict | None = None,
                 files: dict[str, bytes] | None = None,
                 fail_fetch: bool = False):
        self.fetched_body = fetched_body or {}
        self.files = files or {}
        self.fail_fetch = fail_fetch
        self.fetch_calls = 0
        self.attachment_calls: list[str] = []

    def __call__(self, method: str, path: str, *, api_key: str):
        if "/attachments/" in path:
            att_id = path.rsplit("/", 1)[-1]
            self.attachment_calls.append(att_id)
            if att_id not in self.files:
                return 404, b"", {}
            return 200, self.files[att_id], {}
        self.fetch_calls += 1
        if self.fail_fetch:
            return 503, b"", {}
        return 200, json.dumps(self.fetched_body).encode(), {}


class FakeStorage:
    """An in-memory stand-in for R2, so no test needs a bucket."""

    def __init__(self, *, fail: bool = False):
        self.objects: dict[str, bytes] = {}
        self.fail = fail

    def put(self, key: str, content: bytes, content_type: str) -> None:
        if self.fail:
            raise RuntimeError("R2 not configured")
        self.objects[key] = content

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def delete(self, key: str) -> None:
        """⚠️ Part of the seam since 2026-12-07 — `discard` used to go
        straight to R2, so a released attachment's object survived in tests
        that thought they had swapped storage out."""
        self.objects.pop(key, None)
