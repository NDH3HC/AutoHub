"""Office-generic failures for encrypted-file handling. Messages never include a password or file content."""

from __future__ import annotations


class OfficeSecurityError(Exception):
    """Base class for Office encryption failures; callers map these to their own typed errors."""


class OfficeEncryptionRequired(OfficeSecurityError):
    """The file is encrypted and no candidate password was supplied."""


class OfficePasswordRejected(OfficeSecurityError):
    """Every candidate was tried and none decrypted the file."""


class OfficeFileUnsupported(OfficeSecurityError):
    """The encrypted container is damaged, malformed, or in an unsupported format."""


class OfficeFileUnreadable(OfficeSecurityError):
    """The file could not be read from disk."""


class OfficeOperationCancelled(OfficeSecurityError):
    """The caller cancelled before a decryption attempt started."""


class OfficeSaveError(OfficeSecurityError):
    """Saving failed; the original destination file is preserved."""


class OfficeFileLocked(OfficeSecurityError):
    """The file is locked by another program or another AutoHub operation."""
