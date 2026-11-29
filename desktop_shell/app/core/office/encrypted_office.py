"""Office-generic encryption detection and in-memory decryption with ordered candidates.

No Office application is started here, so no native password dialog can appear. Candidates and
decrypted bytes are never logged or placed in an exception.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Iterable
from pathlib import Path

import msoffcrypto
from msoffcrypto.exceptions import DecryptionError, FileFormatError, InvalidKeyError
from olefile.olefile import OleFileError

from app.core.office.office_errors import (
    OfficeEncryptionRequired,
    OfficeFileUnreadable,
    OfficeFileUnsupported,
    OfficeOperationCancelled,
    OfficePasswordRejected,
)

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def is_encrypted(path: Path) -> bool:
    """Encrypted OOXML files are OLE2 containers; plain Office packages are ZIP files."""
    try:
        with path.open("rb") as handle:
            return handle.read(len(_OLE2_MAGIC)) == _OLE2_MAGIC
    except OSError:
        return False


def unique_in_order(values: Iterable[str]) -> tuple[str, ...]:
    """Drop exact duplicates while keeping the first occurrence of each value."""
    return tuple(dict.fromkeys(values))


def decrypt_with_candidates(
    path: Path,
    candidates: Iterable[str],
    *,
    is_cancelled: Callable[[], bool] | None = None,
    on_attempt: Callable[[int, int], None] | None = None,
    on_rejected: Callable[[], None] | None = None,
) -> bytes:
    """Return the decrypted package bytes for the first candidate that opens the file.

    Candidates are tried once each, in order, and the loop stops at the first success.
    Raises OfficeEncryptionRequired when there are no candidates, OfficePasswordRejected when none
    opens the file, and OfficeFileUnsupported for a damaged or unsupported container.
    `on_attempt(index, total)` and `on_rejected()` receive no password value.
    """
    unique = unique_in_order(candidates)
    if not unique:
        raise OfficeEncryptionRequired("no candidate password is configured")
    try:
        data = path.read_bytes()
    except OSError as error:
        raise OfficeFileUnreadable("file could not be read") from error
    cancelled = is_cancelled or (lambda: False)
    for index, password in enumerate(unique, start=1):
        if cancelled():
            raise OfficeOperationCancelled("operation was cancelled")
        if on_attempt is not None:
            on_attempt(index, len(unique))
        output = io.BytesIO()
        try:
            office_file = msoffcrypto.OfficeFile(io.BytesIO(data))
            office_file.load_key(password=password)
            office_file.decrypt(output)
        except InvalidKeyError:
            if on_rejected is not None:
                on_rejected()
            continue
        except (FileFormatError, DecryptionError, OleFileError, ValueError, KeyError, IndexError) as error:
            raise OfficeFileUnsupported("encrypted file could not be read") from error
        return output.getvalue()
    raise OfficePasswordRejected("all candidate passwords were rejected")
