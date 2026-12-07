"""Copying an arriving attachment's bytes into our own storage.

⚠️ **JAMES'S RULING 3 OF 2026-12-07: "Copy every attachment's bytes into our
own storage on arrival. That makes Resend's retention irrelevant."** Resend's
retention window for received mail and its attachments is not stated in its
public documentation and has not been measured on our account, so Phase 2
cannot depend on the file still being there when it parses it.

⚠️ **AND THIS CONFLICTS WITH A SHIPPED DECISION, WHICH IS REPORTED RATHER THAN
QUIETLY RESOLVED.** `PayrollRegisterImport`'s docstring records a deliberate
choice: *"The PDF itself is NOT stored. It carries names, pay rates, child
support and garnishment lines; the parsed rows are what the reports need, and
keeping the source document would be a second copy of the most sensitive file
the tenant has."* Storing an arriving register is exactly that second copy.

The ruling's stated PURPOSE — make Resend's retention irrelevant — is satisfied
by holding the bytes until they have been parsed and then letting them go, which
keeps both commitments. Phase 1 has no parser to hand them to, so the bytes are
stored and NOTHING DELETES THEM YET. That is a gap with a name, not an
oversight: `discard_after_import` is the Phase 2 half, and whether a register's
bytes are kept at all after parsing is James's to rule on, not a route's.

⚠️ **NEVER A PUBLIC URL.** `legacy_r2_client.upload_bytes` returns one and this
module discards it. The bucket's public base is configured
(`R2_PUBLIC_URL`) and a payroll register reachable over an unauthenticated URL
would be the disclosure the data switch exists to prevent. Reads go through
`download_bytes`, which is authenticated; the stored key additionally carries
its own random component so a key cannot be guessed from a tenant id and a
date.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
from typing import Callable

logger = logging.getLogger(__name__)

#: Key prefix. Separate from the legacy image tree so a lifecycle rule or a
#: bucket policy can address payroll files without naming every other object.
_PREFIX = "payroll-inbound"


class StorageUnavailable(RuntimeError):
    """Our own storage is not configured or did not accept the bytes.

    ⚠️ **AN OUTCOME, NOT A 500.** The message is refused and says so, because
    accepting mail whose files were never saved would report success over
    nothing — the shape that once had the hours upload reporting `stored: 168`
    over an empty table.
    """


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def storage_key(*, tenant_id: str, message_id: str, digest: str,
                filename: str) -> str:
    """Where the bytes live.

    ⚠️ **A RANDOM COMPONENT, NOT ONLY DERIVABLE PARTS.** A key built purely
    from tenant, date and digest is guessable by anyone who can guess those,
    and the bucket has a public base configured. The digest is included
    because it makes a key self-describing for an audit; the random suffix is
    what makes it unguessable.
    """
    ext = ""
    dot = (filename or "").rfind(".")
    if dot > 0:
        ext = (filename or "")[dot:].lower()[:8]
    return (f"{_PREFIX}/{tenant_id}/{message_id}/"
            f"{digest[:16]}-{secrets.token_hex(8)}{ext}")


def _default_put(key: str, content: bytes, content_type: str) -> None:
    from app.services import legacy_r2_client

    # ⚠️ The return value is a PUBLIC URL and is deliberately dropped.
    legacy_r2_client.upload_bytes(content, key, content_type=content_type)


def _default_get(key: str) -> bytes:
    from app.services import legacy_r2_client

    return legacy_r2_client.download_bytes(key)


_put: Callable[[str, bytes, str], None] = _default_put
_get: Callable[[str], bytes] = _default_get


def set_backend(put, get) -> None:
    """Test seam — see `inbound_resend.set_transport` for the same reasoning."""
    global _put, _get
    _put, _get = put, get


def reset_backend() -> None:
    global _put, _get
    _put, _get = _default_put, _default_get


def store(*, tenant_id: str, message_id: str, filename: str,
          content: bytes, content_type: str = "application/octet-stream") -> str:
    """Copy the bytes in and return the key. Raises `StorageUnavailable`."""
    digest = sha256(content)
    key = storage_key(tenant_id=tenant_id, message_id=message_id,
                      digest=digest, filename=filename)
    try:
        _put(key, content, content_type or "application/octet-stream")
    except Exception as exc:
        # ⚠️ Bare, and then RAISED rather than swallowed. `upload_bytes`
        # raises RuntimeError when R2 is unconfigured and botocore's
        # ClientError on a rejected put; both mean the same thing to the door.
        raise StorageUnavailable(str(exc)) from exc
    return key


def fetch(key: str) -> bytes:
    """Read stored bytes back. Authenticated; never a public URL."""
    try:
        return _get(key)
    except Exception as exc:
        raise StorageUnavailable(str(exc)) from exc
