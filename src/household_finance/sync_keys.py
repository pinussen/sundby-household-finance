"""Recover upload-only keys using one private runtime HMAC master key.

The database contains a token hash, a public random nonce and a version. The
master is separate, private installation data and must accompany its backup.
No bank credential or browser session is involved.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import stat

from .sync_schema import SyncError


MASTER_FILENAME = "extension-sync.key"
RECOVERY_VERSION = 1
_TOKEN_PURPOSE = b"household-finance/extension-sync/upload-key/v1\x00"
_CHECK_PURPOSE = b"household-finance/extension-sync/master-check/v1\x00"


def _private(info, *, directory=False):
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    return (expected(info.st_mode) and info.st_uid == os.geteuid()
            and not stat.S_IMODE(info.st_mode) & 0o077
            and (directory or info.st_nlink == 1))


def load_master(runtime_dir: Path | None, *, allow_create: bool) -> bytes:
    """Never replace an existing file, or recreate a lost established master."""
    try:
        if runtime_dir is None or not _private(runtime_dir.stat(), directory=True):
            raise ValueError()
        path = runtime_dir / MASTER_FILENAME
        if allow_create:
            try:
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(secrets.token_bytes(32))
                    handle.flush()
                    os.fsync(handle.fileno())
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as handle:
            if not _private(os.fstat(handle.fileno())):
                raise ValueError()
            master = handle.read(33)
        if len(master) != 32:
            raise ValueError()
        return master
    except (OSError, ValueError, TypeError, AttributeError):
        raise SyncError("SYNC_KEY_UNAVAILABLE", 503) from None


def master_check(master: bytes) -> str:
    return hmac.new(master, _CHECK_PURPOSE, hashlib.sha256).hexdigest()


def derive_token(master: bytes, capability_id: str, nonce: str, version: int) -> str:
    if version != RECOVERY_VERSION or not re.fullmatch(r"[0-9a-f]{64}", nonce or ""):
        raise SyncError("SYNC_KEY_UNAVAILABLE", 503)
    message = _TOKEN_PURPOSE + capability_id.encode("ascii") + b"\x00" + bytes.fromhex(nonce)
    derived = hmac.new(master, message, hashlib.sha256).digest()
    return "hf_sync_" + base64.urlsafe_b64encode(derived).rstrip(b"=").decode("ascii")
