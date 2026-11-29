"""Helpers for reading password-protected Office workbooks."""
from __future__ import annotations

import io

from autohub.core.office_password import decrypt_office_bytes

DEFAULT_PASSWORD = "hondabosch"


def decrypt_workbook(path: str) -> io.BytesIO:
    """Decrypt a protected Office workbook in memory, using the configured password before AutoHub's shared one."""
    with open(path, "rb") as source:
        data = source.read()
    return io.BytesIO(decrypt_office_bytes(data, (DEFAULT_PASSWORD,)))
