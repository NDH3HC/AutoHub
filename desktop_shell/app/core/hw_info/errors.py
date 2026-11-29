"""Typed HW Info failures. Messages are user-facing and never include passwords, cell values or file paths."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class HwInfoErrorCode(Enum):
    PASSWORD_PROTECTED = "password_protected"
    CORRUPT = "corrupt"
    UNSUPPORTED = "unsupported"
    PASSWORD_REJECTED = "password_rejected"
    UNREADABLE = "unreadable"


class WarningCode(Enum):
    NO_HTML_TABLE = "no_html_table"
    PLAIN_TEXT_FALLBACK = "plain_text_fallback"
    TABLE_PARTIAL = "table_partial"
    TABLE_SPANNED = "table_spanned"
    IDENTIFIER_RECONSTRUCTED = "identifier_reconstructed"
    IDENTIFIER_TRUNCATED = "identifier_truncated"
    ATTACHMENT_UNREADABLE = "attachment_unreadable"
    ATTACHMENT_PASSWORD_PROTECTED = "attachment_password_protected"
    ATTACHMENT_FALLBACK_USED = "attachment_fallback_used"
    ROW_SKIPPED_MISSING_ID = "row_skipped_missing_id"
    INSTRUCTION_SHEET_EXCLUDED = "instruction_sheet_excluded"
    VALUE_PATTERN_MISMATCH = "value_pattern_mismatch"
    NO_HW_DATA = "no_hw_data"


@dataclass(frozen=True, slots=True)
class SourceWarning:
    """A non-fatal issue with a stable code and a short message. Never contains body text or personal data."""

    code: WarningCode
    message: str


PASSWORD_PROTECTED_MESSAGE = (
    "This Excel file or attachment is password-protected. Extract or decrypt it first, then open the decrypted workbook."
)


class HwInfoReadError(Exception):
    """A user-facing reason the source could not be read, with a stable code for the UI and tests."""

    def __init__(self, message: str, code: HwInfoErrorCode = HwInfoErrorCode.UNREADABLE) -> None:
        super().__init__(message)
        self.code = code


class PasswordProtectedWorkbookError(HwInfoReadError):
    """The workbook is encrypted. It is not corrupt; the user must decrypt it first."""

    def __init__(self) -> None:
        super().__init__(PASSWORD_PROTECTED_MESSAGE, HwInfoErrorCode.PASSWORD_PROTECTED)


class CorruptWorkbookError(HwInfoReadError):
    def __init__(self) -> None:
        super().__init__("This workbook is damaged and could not be read.", HwInfoErrorCode.CORRUPT)


class UnsupportedWorkbookError(HwInfoReadError):
    def __init__(self) -> None:
        super().__init__(
            "This file is not a supported Excel workbook (.xlsx or .xlsm).",
            HwInfoErrorCode.UNSUPPORTED,
        )
