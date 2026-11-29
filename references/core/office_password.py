"""Office file password used for protected Excel, PowerPoint and Word files.

The password is kept in memory only, and is set from the encrypted Administrator settings after the
administrator unlocks the tab. Until then callers use their built-in passwords only.
"""
from __future__ import annotations

import io
from typing import Sequence

import msoffcrypto


class OfficePassword:
    """The configured Office file password for the running application."""

    def __init__(self) -> None:
        self._password = ""

    @property
    def configured(self) -> bool:
        return bool(self._password)

    def set_password(self, password: str) -> None:
        self._password = password

    def clear(self) -> None:
        self._password = ""

    def candidates(self, defaults: Sequence[str]) -> tuple[str, ...]:
        """Configured password first, then the built-in `defaults`, without duplicates."""
        ordered = (self._password, *defaults) if self._password else tuple(defaults)
        return tuple(dict.fromkeys(ordered))


OFFICE_PASSWORD = OfficePassword()


def decrypt_office_bytes(data: bytes, defaults: Sequence[str]) -> bytes:
    """Decrypted file content, trying the configured password before `defaults`.

    Raises the last key error when no candidate opens the file.
    """
    error: Exception | None = None
    for password in OFFICE_PASSWORD.candidates(defaults):
        office_file = msoffcrypto.OfficeFile(io.BytesIO(data))
        output = io.BytesIO()
        try:
            office_file.load_key(password=password)
            office_file.decrypt(output)
        except msoffcrypto.exceptions.InvalidKeyError as failure:
            error = failure
            continue
        return output.getvalue()
    raise error or ValueError("No Office file password is available.")
