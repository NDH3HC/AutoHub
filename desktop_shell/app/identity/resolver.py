"""Pure mapping from Windows and directory values to one identity, using fixed field priorities."""

from __future__ import annotations

from collections.abc import Iterable

from app.identity.models import (
    CurrentUserIdentity,
    DirectoryAttributes,
    IdentitySource,
    IdentityWarning,
    WindowsAccount,
)

_FALLBACK_DISPLAY_NAME = "Windows account"


def resolve_identity(
    account: WindowsAccount,
    directory: DirectoryAttributes | None = None,
    warnings: Iterable[IdentityWarning] = (),
) -> CurrentUserIdentity:
    """Priorities: directory name, then Windows display name, then the account name.

    Email is the directory `mail`, then a UPN-shaped value from either source.
    The organization label is the directory company, then the AD domain, then the local machine name.
    """
    directory_source = directory is not None
    sam = _clean(directory.sam_account_name) if directory else None
    sam = sam or _clean(account.username)

    upn = _email_like(directory.user_principal_name) if directory else None
    upn = upn or _email_like(account.user_principal_name)

    mail = (_email_like(directory.mail) if directory else None) or upn

    display_name = (
        (_clean(directory.display_name) or _clean(directory.common_name)) if directory else None
    ) or _clean(account.display_name) or sam or _FALLBACK_DISPLAY_NAME

    domain = _clean(account.domain)
    organization = None
    if not account.is_local:
        organization = (
            (_clean(directory.company) or _clean(directory.domain_dns_name)) if directory else None
        ) or domain

    all_warnings = tuple(dict.fromkeys(warnings))
    if account.is_local and IdentityWarning.LOCAL_ACCOUNT not in all_warnings:
        all_warnings = (*all_warnings, IdentityWarning.LOCAL_ACCOUNT)

    return CurrentUserIdentity(
        display_name=display_name,
        source=IdentitySource.ACTIVE_DIRECTORY if directory_source else IdentitySource.WINDOWS_ACCOUNT,
        domain=domain,
        sam_account_name=sam,
        user_principal_name=upn,
        mail=mail,
        organization=organization,
        distinguished_name=_clean(directory.distinguished_name) if directory else None,
        warnings=all_warnings,
    )


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None


def _email_like(value: str | None) -> str | None:
    text = _clean(value)
    if text is None or "@" not in text or any(ch.isspace() for ch in text):
        return None
    return text
