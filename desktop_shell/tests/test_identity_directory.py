"""ADSI reader against a fake win32com client. No COM object is created, and no real directory is contacted."""

from __future__ import annotations

import sys

import pytest

from app.identity import directory as directory_module
from app.identity.directory import MAX_PHOTO_BYTES, AdsiDirectoryReader
from app.identity.models import IdentityLookupError, IdentityWarning


class _MissingAttribute(Exception):
    pass


class FakeEntry:
    def __init__(self, values: dict[str, object]) -> None:
        self._values = values

    def Get(self, name: str):  # noqa: N802 - mirrors the ADSI method name
        if name not in self._values:
            raise _MissingAttribute(name)
        return self._values[name]


class FakeInfo:
    UserName = "CN=Jane Doe,OU=Users,DC=corp,DC=example,DC=com"  # noqa: N815
    DomainDNSName = "corp.example.com"  # noqa: N815


class FakeClient:
    def __init__(self, *, entry: FakeEntry | None = None, dispatch_error: Exception | None = None) -> None:
        self.entry = entry or FakeEntry(
            {
                "displayName": "Jane Doe",
                "cn": "Doe, Jane",
                "mail": "jane.doe@example.com",
                "userPrincipalName": "jdoe@corp.example.com",
                "sAMAccountName": "jdoe",
                "company": "Example Auto",
            }
        )
        self.dispatch_error = dispatch_error
        self.object_paths: list[str] = []

    def Dispatch(self, progid: str):  # noqa: N802
        assert progid == "ADSystemInfo"
        if self.dispatch_error is not None:
            raise self.dispatch_error
        return FakeInfo()

    def GetObject(self, path: str):  # noqa: N802
        self.object_paths.append(path)
        return self.entry


def test_read_current_user_maps_profile_attributes(monkeypatch) -> None:
    client = FakeClient()
    monkeypatch.setattr(directory_module, "_win32_client", lambda: client)

    attributes = AdsiDirectoryReader().read_current_user()

    assert attributes.display_name == "Jane Doe"
    assert attributes.common_name == "Doe, Jane"
    assert attributes.mail == "jane.doe@example.com"
    assert attributes.user_principal_name == "jdoe@corp.example.com"
    assert attributes.sam_account_name == "jdoe"
    assert attributes.company == "Example Auto"
    assert attributes.domain_dns_name == "corp.example.com"
    assert client.object_paths == [f"LDAP://{FakeInfo.UserName}"]


def test_missing_attributes_become_none(monkeypatch) -> None:
    client = FakeClient(entry=FakeEntry({"displayName": "Jane"}))
    monkeypatch.setattr(directory_module, "_win32_client", lambda: client)

    attributes = AdsiDirectoryReader().read_current_user()

    assert attributes.display_name == "Jane"
    assert attributes.mail is None
    assert attributes.company is None


def test_dispatch_failure_becomes_directory_unavailable(monkeypatch) -> None:
    client = FakeClient(dispatch_error=OSError("com failure detail"))
    monkeypatch.setattr(directory_module, "_win32_client", lambda: client)

    with pytest.raises(IdentityLookupError) as raised:
        AdsiDirectoryReader().read_current_user()

    assert raised.value.warning is IdentityWarning.DIRECTORY_UNAVAILABLE
    assert "com failure detail" not in str(raised.value)


def test_missing_pywin32_becomes_directory_unavailable(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "win32com.client", None)

    with pytest.raises(IdentityLookupError) as raised:
        AdsiDirectoryReader().read_current_user()

    assert raised.value.warning is IdentityWarning.DIRECTORY_UNAVAILABLE


def test_thumbnail_returns_bytes_within_the_size_limit(monkeypatch) -> None:
    client = FakeClient(entry=FakeEntry({"thumbnailPhoto": b"\x89PNG-small"}))
    monkeypatch.setattr(directory_module, "_win32_client", lambda: client)

    assert AdsiDirectoryReader().read_thumbnail("CN=Jane Doe,DC=corp") == b"\x89PNG-small"


def test_thumbnail_missing_attribute_returns_none(monkeypatch) -> None:
    client = FakeClient(entry=FakeEntry({}))
    monkeypatch.setattr(directory_module, "_win32_client", lambda: client)

    assert AdsiDirectoryReader().read_thumbnail("CN=Jane Doe,DC=corp") is None


def test_thumbnail_over_the_limit_is_dropped(monkeypatch) -> None:
    client = FakeClient(entry=FakeEntry({"thumbnailPhoto": b"x" * (MAX_PHOTO_BYTES + 1)}))
    monkeypatch.setattr(directory_module, "_win32_client", lambda: client)

    assert AdsiDirectoryReader().read_thumbnail("CN=Jane Doe,DC=corp") is None


def test_empty_thumbnail_is_dropped(monkeypatch) -> None:
    client = FakeClient(entry=FakeEntry({"thumbnailPhoto": b""}))
    monkeypatch.setattr(directory_module, "_win32_client", lambda: client)

    assert AdsiDirectoryReader().read_thumbnail("CN=Jane Doe,DC=corp") is None
