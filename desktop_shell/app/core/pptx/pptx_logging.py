"""Sanitized PowerPoint logging: operation, engine, reason, timing, and counts only; never content or secrets."""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("autohub.pptx")


def safe_file_name(path: Path | str | None) -> str:
    """Only the file name is logged, never the full folder path."""
    if path is None:
        return "<none>"
    return Path(path).name
