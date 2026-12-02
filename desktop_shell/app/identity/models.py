"""Plain identity values. Qt-free and free of I/O.

Identity values are personal data: their `repr` is redacted so a stray log line or traceback cannot leak them.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


def _redacted_repr(self: object) -> str:
    return f"{type(self).__name__}(redacted)"


class IdentitySource(Enum):
    ACTIVE_DIRECTORY = "active_directory"
    WINDOWS_ACCOUNT = "windows_account"


class IdentityWarning(Enum):
    LOCAL_ACCOUNT = "local_account"
    DIRECTORY_UNAVAILABLE = "directory_unavailable"
    DIRECTORY_TIMEOUT = "directory_timeout"


class IdentityLookupError(Exception):
    """Raised by a directory reader. Carries a warning code only, never identity values."""

    def __init__(self, warning: IdentityWarning) -> None:
        super().__init__(warning.value)
        self.warning = warning


@dataclass(frozen=True, slots=True, repr=False)
class WindowsAccount:
    """Account names of the signed-in Windows user, read without any directory call."""

    username: str | None
    domain: str | None
    is_local: bool
    display_name: str | None = None
    user_principal_name: str | None = None

    __repr__ = _redacted_repr


@dataclass(frozen=True, slots=True, repr=False)
class DirectoryAttributes:
    """Profile attributes read from Active Directory for the current user. Each field may be missing."""

    display_name: str | None = None
    common_name: str | None = None
    mail: str | None = None
    user_principal_name: str | None = None
    sam_account_name: str | None = None
    company: str | None = None
    domain_dns_name: str | None = None
    distinguished_name: str | None = None

    __repr__ = _redacted_repr


@dataclass(frozen=True, slots=True, repr=False)
class CurrentUserIdentity:
    """The resolved identity shown in the account flyout."""

    display_name: str
    source: IdentitySource
    domain: str | None = None
    sam_account_name: str | None = None
    user_principal_name: str | None = None
    mail: str | None = None
    organization: str | None = None
    distinguished_name: str | None = None
    warnings: tuple[IdentityWarning, ...] = ()

    __repr__ = _redacted_repr
