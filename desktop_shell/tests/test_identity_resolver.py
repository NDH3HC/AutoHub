"""Identity resolution rules, view strings, and redacted reprs. Pure Python: no Qt, no AD, no COM."""

from __future__ import annotations

from app.identity.models import (
    CurrentUserIdentity,
    DirectoryAttributes,
    IdentitySource,
    IdentityWarning,
    WindowsAccount,
)
from app.identity.resolver import resolve_identity
from app.identity.view_model import account_label, build_account_view, initials_for

DOMAIN_ACCOUNT = WindowsAccount(
    username="jdoe",
    domain="CORP",
    is_local=False,
    display_name="Jane Doe (Windows)",
    user_principal_name="jdoe@corp.example.com",
)
LOCAL_ACCOUNT = WindowsAccount(username="builder", domain="PC-01", is_local=True)


def test_directory_values_win_over_windows_values() -> None:
    directory = DirectoryAttributes(
        display_name="Jane Doe",
        mail="jane.doe@example.com",
        sam_account_name="jdoe",
        company="Example Auto",
        domain_dns_name="corp.example.com",
    )

    identity = resolve_identity(DOMAIN_ACCOUNT, directory)

    assert identity.display_name == "Jane Doe"
    assert identity.mail == "jane.doe@example.com"
    assert identity.organization == "Example Auto"
    assert identity.source is IdentitySource.ACTIVE_DIRECTORY
    assert identity.warnings == ()


def test_display_name_falls_back_to_cn_then_windows_name_then_account_name() -> None:
    with_cn = resolve_identity(DOMAIN_ACCOUNT, DirectoryAttributes(common_name="Doe, Jane"))
    assert with_cn.display_name == "Doe, Jane"

    windows_only = resolve_identity(DOMAIN_ACCOUNT, None)
    assert windows_only.display_name == "Jane Doe (Windows)"
    assert windows_only.source is IdentitySource.WINDOWS_ACCOUNT

    bare = resolve_identity(WindowsAccount(username="jdoe", domain="CORP", is_local=False))
    assert bare.display_name == "jdoe"

    nameless = resolve_identity(WindowsAccount(username=None, domain=None, is_local=True))
    assert nameless.display_name == "Windows account"


def test_organization_uses_domain_when_directory_has_no_company() -> None:
    identity = resolve_identity(DOMAIN_ACCOUNT, DirectoryAttributes(display_name="Jane"))

    assert identity.organization == "CORP"


def test_local_account_has_no_organization_and_gets_local_warning() -> None:
    identity = resolve_identity(LOCAL_ACCOUNT, None)

    assert identity.organization is None
    assert identity.domain == "PC-01"
    assert IdentityWarning.LOCAL_ACCOUNT in identity.warnings


def test_email_falls_back_to_upn_when_directory_mail_is_missing() -> None:
    identity = resolve_identity(DOMAIN_ACCOUNT, DirectoryAttributes(display_name="Jane"))

    assert identity.mail == "jdoe@corp.example.com"


def test_values_without_at_sign_or_with_spaces_are_not_treated_as_email() -> None:
    directory = DirectoryAttributes(mail="not an address", user_principal_name="jdoe")
    identity = resolve_identity(WindowsAccount(username="jdoe", domain="CORP", is_local=False), directory)

    assert identity.mail is None
    assert identity.user_principal_name is None


def test_duplicate_warnings_are_collapsed_in_order() -> None:
    warnings = (IdentityWarning.DIRECTORY_TIMEOUT, IdentityWarning.DIRECTORY_TIMEOUT)

    identity = resolve_identity(DOMAIN_ACCOUNT, None, warnings)

    assert identity.warnings == (IdentityWarning.DIRECTORY_TIMEOUT,)


def test_account_label_prefers_domain_and_user_then_upn_then_bare_name() -> None:
    full = CurrentUserIdentity(display_name="Jane", source=IdentitySource.WINDOWS_ACCOUNT, domain="CORP", sam_account_name="jdoe")
    assert account_label(full) == "CORP\\jdoe"

    upn_only = CurrentUserIdentity(display_name="Jane", source=IdentitySource.WINDOWS_ACCOUNT, user_principal_name="j@x.com")
    assert account_label(upn_only) == "j@x.com"

    bare = CurrentUserIdentity(display_name="Jane", source=IdentitySource.WINDOWS_ACCOUNT, sam_account_name="jdoe")
    assert account_label(bare) == "jdoe"


def test_initials_use_first_and_last_word_and_handle_single_names() -> None:
    assert initials_for("Jane Doe") == "JD"
    assert initials_for("jane.q.doe") == "JD"
    assert initials_for("Cher") == "CH"
    assert initials_for("   ") == ""


def test_view_carries_notice_text_for_directory_fallback_only() -> None:
    fallback = resolve_identity(DOMAIN_ACCOUNT, None, (IdentityWarning.DIRECTORY_UNAVAILABLE,))
    timed_out = resolve_identity(DOMAIN_ACCOUNT, None, (IdentityWarning.DIRECTORY_TIMEOUT,))
    clean = resolve_identity(DOMAIN_ACCOUNT, DirectoryAttributes(display_name="Jane"))

    assert "unavailable" in (build_account_view(fallback).notice or "")
    assert "timed out" in (build_account_view(timed_out).notice or "")
    assert build_account_view(clean).notice is None


def test_identity_and_view_reprs_hide_personal_values() -> None:
    identity = resolve_identity(DOMAIN_ACCOUNT, DirectoryAttributes(mail="jane.doe@example.com", display_name="Jane Doe"))
    view = build_account_view(identity)
    account = DOMAIN_ACCOUNT
    directory = DirectoryAttributes(mail="jane.doe@example.com", distinguished_name="CN=Jane Doe,DC=corp")

    for value in (identity, view, account, directory):
        text = repr(value)
        assert "jane" not in text.lower()
        assert "jdoe" not in text.lower()
        assert "example.com" not in text
        assert "redacted" in text.lower()
