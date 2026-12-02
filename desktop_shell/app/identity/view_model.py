"""Turns a resolved identity into the strings and initials the flyout shows. Qt-free."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.identity.models import CurrentUserIdentity, IdentityWarning

_NOTICES: dict[IdentityWarning, str] = {
    IdentityWarning.DIRECTORY_UNAVAILABLE: "Directory details are unavailable. Showing Windows account details.",
    IdentityWarning.DIRECTORY_TIMEOUT: "Directory lookup timed out. Showing Windows account details.",
}
_SPLIT_NAME = re.compile(r"[\s._\-]+")


@dataclass(frozen=True, slots=True, repr=False)
class AccountView:
    display_name: str
    initials: str
    mail: str | None
    account: str | None
    organization: str | None
    notice: str | None

    def __repr__(self) -> str:
        return "AccountView(redacted)"


def build_account_view(identity: CurrentUserIdentity) -> AccountView:
    notice = None
    for warning in identity.warnings:
        if warning in _NOTICES:
            notice = _NOTICES[warning]
            break
    return AccountView(
        display_name=identity.display_name,
        initials=initials_for(identity.display_name),
        mail=identity.mail,
        account=account_label(identity),
        organization=identity.organization,
        notice=notice,
    )


def account_label(identity: CurrentUserIdentity) -> str | None:
    """DOMAIN\\username when both are known, otherwise the UPN or the bare account name."""
    if identity.domain and identity.sam_account_name:
        return f"{identity.domain}\\{identity.sam_account_name}"
    return identity.user_principal_name or identity.sam_account_name


def initials_for(name: str) -> str:
    parts = [part for part in _SPLIT_NAME.split(name.strip()) if part]
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()
