"""Trusted URI helper: only the fixed account-info URI opens, and only on Windows."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from app.core import trusted_uri
from app.core.trusted_uri import ACCOUNT_INFO_URI, open_trusted_uri


@pytest.fixture
def opened(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(trusted_uri, "_is_windows", lambda: True)
    monkeypatch.setattr(os, "startfile", lambda uri: calls.append(uri), raising=False)
    return calls


def test_allowlisted_account_uri_opens_on_windows(opened) -> None:
    assert open_trusted_uri(ACCOUNT_INFO_URI) is True
    assert opened == [ACCOUNT_INFO_URI]
    assert ACCOUNT_INFO_URI == "ms-settings:yourinfo"


@pytest.mark.parametrize(
    "uri",
    ["ms-settings:privacy", "https://example.com", "file:///C:/Windows/System32/calc.exe", "", "ms-settings:yourinfo;calc"],
)
def test_any_other_uri_is_refused(opened, uri: str) -> None:
    assert open_trusted_uri(uri) is False
    assert opened == []


def test_off_windows_nothing_is_opened(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(trusted_uri, "_is_windows", lambda: False)
    monkeypatch.setattr(os, "startfile", lambda uri: calls.append(uri), raising=False)

    assert open_trusted_uri(ACCOUNT_INFO_URI) is False
    assert calls == []


def test_shell_failure_returns_false(monkeypatch) -> None:
    def fail(_uri: str) -> None:
        raise OSError("no handler")

    monkeypatch.setattr(trusted_uri, "_is_windows", lambda: True)
    monkeypatch.setattr(os, "startfile", fail, raising=False)

    assert open_trusted_uri(ACCOUNT_INFO_URI) is False
