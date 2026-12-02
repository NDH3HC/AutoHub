"""Identity service fallbacks: every directory failure becomes a warning, never an exception, and never a log leak."""

from __future__ import annotations

import logging

import pytest

from app.identity.models import (
    DirectoryAttributes,
    IdentityLookupError,
    IdentitySource,
    IdentityWarning,
    WindowsAccount,
)
from app.identity.service import WindowsCurrentUserIdentityService

DOMAIN_ACCOUNT = WindowsAccount(username="jdoe", domain="CORP", is_local=False, display_name="Jane Doe")
LOCAL_ACCOUNT = WindowsAccount(username="builder", domain="PC-01", is_local=True)
SECRET_TEXT = "secret-ad-detail-do-not-log"


class FakeDirectory:
    """Stands in for ADSI. Each call returns or raises the configured outcome and records the call."""

    def __init__(self, *, attributes=None, error=None, thumbnail=None, thumbnail_error=None) -> None:
        self.attributes = attributes or DirectoryAttributes(
            display_name="Jane Doe",
            mail="jane@example.com",
            distinguished_name="CN=Jane Doe,DC=corp,DC=example,DC=com",
        )
        self.error = error
        self.thumbnail_value = thumbnail
        self.thumbnail_error = thumbnail_error
        self.read_calls = 0
        self.thumbnail_calls: list[str] = []

    def read_current_user(self) -> DirectoryAttributes:
        self.read_calls += 1
        if self.error is not None:
            raise self.error
        return self.attributes

    def read_thumbnail(self, distinguished_name: str) -> bytes | None:
        self.thumbnail_calls.append(distinguished_name)
        if self.thumbnail_error is not None:
            raise self.thumbnail_error
        return self.thumbnail_value


def _service(directory: FakeDirectory, account: WindowsAccount = DOMAIN_ACCOUNT) -> WindowsCurrentUserIdentityService:
    return WindowsCurrentUserIdentityService(
        directory,
        local_account=lambda: LOCAL_ACCOUNT,
        windows_account=lambda: account,
    )


def test_lookup_returns_directory_identity_when_directory_succeeds() -> None:
    directory = FakeDirectory()

    identity = _service(directory).lookup()

    assert directory.read_calls == 1
    assert identity.source is IdentitySource.ACTIVE_DIRECTORY
    assert identity.display_name == "Jane Doe"
    assert identity.warnings == ()


def test_local_account_never_calls_the_directory() -> None:
    directory = FakeDirectory()

    identity = _service(directory, LOCAL_ACCOUNT).lookup()

    assert directory.read_calls == 0
    assert IdentityWarning.LOCAL_ACCOUNT in identity.warnings
    assert identity.organization is None


def test_lookup_error_from_directory_maps_to_its_warning() -> None:
    directory = FakeDirectory(error=IdentityLookupError(IdentityWarning.DIRECTORY_UNAVAILABLE))

    identity = _service(directory).lookup()

    assert identity.source is IdentitySource.WINDOWS_ACCOUNT
    assert identity.warnings == (IdentityWarning.DIRECTORY_UNAVAILABLE,)
    assert identity.display_name == "Jane Doe"


def test_timeout_error_maps_to_directory_timeout_warning() -> None:
    directory = FakeDirectory(error=TimeoutError())

    identity = _service(directory).lookup()

    assert identity.warnings == (IdentityWarning.DIRECTORY_TIMEOUT,)


def test_unexpected_exception_maps_to_unavailable_and_logs_only_the_type(caplog) -> None:
    directory = FakeDirectory(error=RuntimeError(SECRET_TEXT))

    with caplog.at_level(logging.INFO, logger="autohub.identity"):
        identity = _service(directory).lookup()

    assert identity.warnings == (IdentityWarning.DIRECTORY_UNAVAILABLE,)
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "RuntimeError" in logged
    assert SECRET_TEXT not in logged
    assert "Jane" not in logged


def test_successful_lookup_logs_source_only_not_identity_values(caplog) -> None:
    with caplog.at_level(logging.INFO, logger="autohub.identity"):
        _service(FakeDirectory()).lookup()

    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "identity.loaded" in logged
    assert "Jane" not in logged
    assert "jane@example.com" not in logged


def test_local_identity_reads_environment_values_without_directory() -> None:
    directory = FakeDirectory()

    identity = _service(directory).local_identity((IdentityWarning.DIRECTORY_TIMEOUT,))

    assert directory.read_calls == 0
    assert identity.sam_account_name == "builder"
    assert IdentityWarning.DIRECTORY_TIMEOUT in identity.warnings


def test_thumbnail_is_skipped_without_distinguished_name() -> None:
    directory = FakeDirectory(thumbnail=b"photo")
    identity = _service(directory, LOCAL_ACCOUNT).local_identity()

    assert _service(directory).thumbnail(identity) is None
    assert directory.thumbnail_calls == []


def test_thumbnail_bytes_are_returned_for_the_users_distinguished_name() -> None:
    directory = FakeDirectory(thumbnail=b"photo-bytes")
    identity = _service(directory).lookup()

    assert _service(directory).thumbnail(identity) == b"photo-bytes"
    assert directory.thumbnail_calls == [identity.distinguished_name]


def test_thumbnail_failure_is_a_missing_photo_not_an_error(caplog) -> None:
    directory = FakeDirectory(thumbnail_error=OSError(SECRET_TEXT))
    identity = _service(directory).lookup()

    with caplog.at_level(logging.INFO, logger="autohub.identity"):
        assert _service(directory).thumbnail(identity) is None

    assert SECRET_TEXT not in " ".join(record.getMessage() for record in caplog.records)


@pytest.mark.parametrize("error", [IdentityLookupError(IdentityWarning.DIRECTORY_UNAVAILABLE), ValueError("x")])
def test_lookup_never_raises(error: Exception) -> None:
    directory = FakeDirectory(error=error)

    identity = _service(directory).lookup()

    assert identity.display_name
