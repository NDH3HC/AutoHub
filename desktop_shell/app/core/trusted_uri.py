"""Opens a fixed allowlist of Windows Settings URIs. Callers pass the constants below, never user-supplied text."""

from __future__ import annotations

import logging
import os
import sys

ACCOUNT_INFO_URI = "ms-settings:yourinfo"
_ALLOWED_URIS = frozenset({ACCOUNT_INFO_URI})

logger = logging.getLogger("autohub.shell")


def open_trusted_uri(uri: str) -> bool:
    if uri not in _ALLOWED_URIS:
        logger.warning("shell.uri_refused")
        return False
    if not _is_windows():
        return False
    try:
        os.startfile(uri)  # type: ignore[attr-defined]  # Windows-only; guarded above
    except OSError:
        logger.info("shell.uri_open_failed")
        return False
    return True


def _is_windows() -> bool:
    return sys.platform == "win32"
