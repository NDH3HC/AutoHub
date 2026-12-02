"""Read-only ADSI lookup of the current user, through the signed-in Windows credentials.

Call these methods only from a worker that initialises COM (`OfficeJobRunner(requires_com=True)`).
pywin32 offers no per-call timeout, so the account controller bounds the wait instead.
"""

from __future__ import annotations

import importlib
from typing import Any

from app.identity.models import DirectoryAttributes, IdentityLookupError, IdentityWarning

PROFILE_ATTRIBUTES = ("displayName", "cn", "mail", "userPrincipalName", "sAMAccountName", "company")
PHOTO_ATTRIBUTE = "thumbnailPhoto"
MAX_PHOTO_BYTES = 256 * 1024


class AdsiDirectoryReader:
    """Implements the directory reader protocol. Never raises anything other than IdentityLookupError."""

    def read_current_user(self) -> DirectoryAttributes:
        client = _win32_client()
        try:
            info = client.Dispatch("ADSystemInfo")
            distinguished_name = _clean(str(info.UserName))
            dns_name = _clean(str(info.DomainDNSName))
            if distinguished_name is None:
                raise IdentityLookupError(IdentityWarning.DIRECTORY_UNAVAILABLE)
            entry = client.GetObject(f"LDAP://{distinguished_name}")
        except IdentityLookupError:
            raise
        except Exception as error:  # COM and OS errors carry no user-safe detail; keep only the type name
            raise IdentityLookupError(IdentityWarning.DIRECTORY_UNAVAILABLE) from error

        values = {name: _attribute(entry, name) for name in PROFILE_ATTRIBUTES}
        return DirectoryAttributes(
            display_name=values["displayName"],
            common_name=values["cn"],
            mail=values["mail"],
            user_principal_name=values["userPrincipalName"],
            sam_account_name=values["sAMAccountName"],
            company=values["company"],
            domain_dns_name=dns_name,
            distinguished_name=distinguished_name,
        )

    def read_thumbnail(self, distinguished_name: str) -> bytes | None:
        """Returns the user's thumbnail bytes, or None when the attribute is missing or too large."""
        client = _win32_client()
        try:
            entry = client.GetObject(f"LDAP://{distinguished_name}")
            raw = entry.Get(PHOTO_ATTRIBUTE)
            data = bytes(raw)
        except Exception:  # missing attribute or COM error: no photo, no detail kept
            return None
        if not 0 < len(data) <= MAX_PHOTO_BYTES:
            return None
        return data


def _win32_client() -> Any:
    try:
        return importlib.import_module("win32com.client")
    except ImportError as error:
        raise IdentityLookupError(IdentityWarning.DIRECTORY_UNAVAILABLE) from error


def _attribute(entry: Any, name: str) -> str | None:
    try:
        value = entry.Get(name)
    except Exception:  # attribute not set for this user
        return None
    if value is None:
        return None
    return _clean(str(value))


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None
