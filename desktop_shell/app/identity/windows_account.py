"""Reads the signed-in Windows account names. Never prompts, never writes, and never leaves the process.

`read_local_account` uses environment variables only, so it is safe on the UI thread.
`read_windows_account` adds the display name and UPN through GetUserNameExW for domain accounts only.
"""

from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import replace

from app.identity.models import WindowsAccount

_NAME_DISPLAY = 3
_NAME_USER_PRINCIPAL = 8
_BUFFER_CHARS = 1024


def read_local_account() -> WindowsAccount:
    username = _clean(os.environ.get("USERNAME"))
    domain = _clean(os.environ.get("USERDOMAIN"))
    computer = _clean(os.environ.get("COMPUTERNAME"))
    is_local = domain is None or computer is None or domain.lower() == computer.lower()
    return WindowsAccount(username=username, domain=domain, is_local=is_local)


def read_windows_account() -> WindowsAccount:
    base = read_local_account()
    if base.is_local or sys.platform != "win32":
        return base
    return replace(
        base,
        display_name=_extended_name(_NAME_DISPLAY),
        user_principal_name=_extended_name(_NAME_USER_PRINCIPAL),
    )


def _extended_name(name_format: int) -> str | None:
    try:
        secur32 = ctypes.WinDLL("secur32")
        buffer = ctypes.create_unicode_buffer(_BUFFER_CHARS)
        size = ctypes.c_ulong(_BUFFER_CHARS)
        ok = secur32.GetUserNameExW(name_format, buffer, ctypes.byref(size))
    except (OSError, AttributeError):
        return None
    if not ok:
        return None
    return _clean(buffer.value)


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None
