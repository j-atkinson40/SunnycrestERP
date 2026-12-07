"""Holding an arriving payroll attachment's bytes, and letting them go.

⚠️ **ONE RULE FOR EVERY PAYROLL FILE — James, 2026-12-07. Keep a file only as
long as it is needed:**

    accepted, not yet parsed   kept until parsed. NEVER swept.
    parsed and verified        bytes deleted. Hash, rows and record kept.
    refused or unparseable     kept 14 days for retry, then deleted and logged.

⚠️ **THE MIDDLE STATE IS NOT A SOFTENING OF THE RULE, IT IS THE RULE'S HARDEST
CASE.** Phase 1 is the door and has no reader; Phase 2 adds the parse that
releases the bytes. Between the two, every accepted file is waiting — so a
sweep written as "anything older than 14 days" would delete precisely the first
real Payentry emails, and would look like it was working while doing it. A
`held_for_import` row carries NO `expires_at`, enforced by a CHECK constraint,
so the sweep's query cannot reach it however the WHERE clause is later edited.

⚠️ **THIS SUPERSEDES THE CONFLICT REPORTED IN PHASE 1, AND BOTH SIDES OF IT
WERE RIGHT.** Ruling 3 said copy every attachment's bytes in so the provider's
retention stops mattering; `PayrollRegisterImport`'s docstring said the
register PDF is deliberately NOT stored, being "a second copy of the most
sensitive file the tenant has". Holding until parsed and then deleting
satisfies both: the provider becomes irrelevant, and no second copy persists.

⚠️ **UPLOADS HOLD NO BYTES AT ALL, AND THEY ARE NOT AN EXCEPTION TO THE RULE —
they are its shortest case.** The upload path parses inside the request and
keeps only rows; a refused upload keeps name, size and hash and no file. The
rule is "keep a file as long as it is needed", and an uploaded file is needed
for the length of one request.

⚠️ **ENCRYPTED AT REST WHILE HELD.** Fernet, through the platform's shared
`CREDENTIAL_ENCRYPTION_KEY` — the same key surface as Plaid tokens and email
credentials, deliberately not a new one. The ciphertext is what reaches the
bucket; nothing ever writes plaintext there. ⚠️ Fernet base64-encodes, so a
25 MB PDF occupies roughly 34 MB in storage. Stated because a size limit set
on the plaintext does not bound the object.

⚠️ **NEVER A PUBLIC URL.** `legacy_r2_client.upload_bytes` returns one and this
module discards it. The bucket has a public base configured, and a payroll
register reachable over an unauthenticated URL would be the disclosure the data
switch exists to prevent. Reads go through `download_bytes`; the key carries its
own random component so it cannot be guessed from a tenant id and a date.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
from functools import lru_cache
from typing import Callable

logger = logging.getLogger(__name__)

#: Key prefix. Separate from the legacy image tree so a lifecycle rule or a
#: bucket policy can address payroll files without naming every other object.
_PREFIX = "payroll-inbound"


class PayrollBytesEncryptionError(RuntimeError):
    """The at-rest key is missing or the ciphertext will not open.

    ⚠️ Raised rather than falling back to plaintext. A store that silently
    wrote cleartext when the key was absent would put payroll registers in a
    bucket unencrypted and report success.
    """


@lru_cache(maxsize=1)
def _fernet():
    """The platform's shared at-rest key — same surface as Plaid + email."""
    import os

    from cryptography.fernet import Fernet

    key = os.environ.get("CREDENTIAL_ENCRYPTION_KEY")
    if not key:
        raise PayrollBytesEncryptionError(
            "CREDENTIAL_ENCRYPTION_KEY is not set, so payroll attachment "
            "bytes cannot be encrypted at rest and will not be stored.")
    try:
        return Fernet(key.encode() if isinstance(key, str) else key)
    except Exception as exc:                                   # noqa: BLE001
        raise PayrollBytesEncryptionError(
            f"Invalid CREDENTIAL_ENCRYPTION_KEY: {exc}") from exc


def reset_key_cache() -> None:
    """Tests rotate the env var; the cache must not outlive it."""
    _fernet.cache_clear()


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


#: ⚠️ **A DEV-ONLY STORE, AND IT REFUSES TO EXIST ANYWHERE ELSE.** R2 is the
#: only store this door uses in staging or production. But nobody can exercise
#: inbound email on a laptop without one, and a door that cannot be run end to
#: end locally is a door whose first real test is a live Payentry email. So
#: `PAYROLL_INBOUND_STORAGE=filesystem` writes under a local directory —
#: and `_assert_dev_only` raises if `ENVIRONMENT` is anything but dev or test,
#: so the setting cannot be carried into a deployed environment by an inherited
#: variable. (CLAUDE.md §11, the expired-premise shape: a flag set once for a
#: good reason, riding into contexts nobody re-examined.)
_FILESYSTEM = "filesystem"


def _assert_dev_only() -> None:
    from app.config import settings

    env = (settings.ENVIRONMENT or "dev").lower()
    if env not in ("dev", "test", "local"):
        raise StorageUnavailable(
            "PAYROLL_INBOUND_STORAGE=filesystem is a local development store "
            f"and must not be used in {env!r}. Payroll attachments belong in "
            "R2 anywhere a real tenant can reach.")


def _filesystem_root():
    import os
    import pathlib

    root = pathlib.Path(
        os.environ.get("PAYROLL_INBOUND_STORAGE_DIR")
        or "/tmp/bridgeable-payroll-inbound")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _use_filesystem() -> bool:
    import os

    return (os.environ.get("PAYROLL_INBOUND_STORAGE") or "").lower() == (
        _FILESYSTEM)


def _default_put(key: str, content: bytes, content_type: str) -> None:
    if _use_filesystem():
        _assert_dev_only()
        path = _filesystem_root() / key.replace("/", "__")
        path.write_bytes(content)
        return
    from app.services import legacy_r2_client

    # ⚠️ The return value is a PUBLIC URL and is deliberately dropped.
    legacy_r2_client.upload_bytes(content, key, content_type=content_type)


def _default_get(key: str) -> bytes:
    if _use_filesystem():
        _assert_dev_only()
        return (_filesystem_root() / key.replace("/", "__")).read_bytes()
    from app.services import legacy_r2_client

    return legacy_r2_client.download_bytes(key)


def _default_delete(key: str) -> None:
    if _use_filesystem():
        _assert_dev_only()
        (_filesystem_root() / key.replace("/", "__")).unlink(missing_ok=True)
        return
    from app.services import legacy_r2_client

    legacy_r2_client.delete_object(key)


_put: Callable[[str, bytes, str], None] = _default_put
_get: Callable[[str], bytes] = _default_get
_delete: Callable[[str], None] = _default_delete


def set_backend(put, get, delete) -> None:
    """Test seam — see `inbound_resend.set_transport` for the same reasoning.

    ⚠️ **`delete` IS REQUIRED, AND IT WAS NOT UNTIL A TEST CAUGHT IT.** The
    seam originally covered `put` and `get` only, while `discard` went
    straight to the R2 client — so a suite could swap storage, release an
    attachment, see the row say `released`, and never notice the object was
    still there. A seam covering two of three operations is a seam that lies
    about what it is standing in for. Required rather than optional so no
    caller can keep the hole by omission.
    """
    global _put, _get, _delete
    _put, _get, _delete = put, get, delete


def reset_backend() -> None:
    global _put, _get, _delete
    _put, _get, _delete = _default_put, _default_get, _default_delete


def store(*, tenant_id: str, message_id: str, filename: str,
          content: bytes, content_type: str = "application/octet-stream") -> str:
    """Copy the bytes in and return the key. Raises `StorageUnavailable`."""
    # ⚠️ THE DIGEST IS OF THE PLAINTEXT. It has to answer "is this the same
    # file" across a key rotation, and a ciphertext hash would change when the
    # key did while the file had not.
    digest = sha256(content)
    key = storage_key(tenant_id=tenant_id, message_id=message_id,
                      digest=digest, filename=filename)
    sealed = _fernet().encrypt(content)
    try:
        # ⚠️ A FIXED CONTENT TYPE ON THE OBJECT. What lands in the bucket is
        # ciphertext, and labelling it `application/pdf` would invite
        # something downstream to try to read it as one.
        _put(key, sealed, "application/octet-stream")
    except Exception as exc:
        # ⚠️ Bare, and then RAISED rather than swallowed. `upload_bytes`
        # raises RuntimeError when R2 is unconfigured and botocore's
        # ClientError on a rejected put; both mean the same thing to the door.
        raise StorageUnavailable(str(exc)) from exc
    return key


def fetch(key: str) -> bytes:
    """Read stored bytes back, decrypted. Authenticated; never a public URL."""
    from cryptography.fernet import InvalidToken

    try:
        sealed = _get(key)
    except Exception as exc:
        raise StorageUnavailable(str(exc)) from exc
    try:
        return _fernet().decrypt(sealed)
    except InvalidToken as exc:
        # ⚠️ A ROTATED KEY, NOT A MISSING FILE, AND THE DIFFERENCE MATTERS TO
        # WHOEVER IS LOOKING. The object is there and will not open.
        raise PayrollBytesEncryptionError(
            f"{key} will not decrypt with the current "
            "CREDENTIAL_ENCRYPTION_KEY — the key has changed since it was "
            "stored.") from exc


def discard(key: str) -> None:
    """Delete the stored object. Idempotent — a key already gone is done.

    ⚠️ **IDEMPOTENT ON PURPOSE.** The sweep marks the row released after
    deleting; a crash between the two leaves an object-less key, and the next
    run must finish the job rather than raise on it.
    """
    try:
        _delete(key)
    except Exception as exc:                                   # noqa: BLE001
        # Deleting something that is not there is success.
        logger.info("discarding %s: %s", key, exc)
