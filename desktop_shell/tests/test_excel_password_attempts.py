"""Retry rules for protected workbooks: order, stop at first success, attempt cap, and sanitized failure."""

from __future__ import annotations

import logging

import pytest

from app.core.excel import com_engine
from app.core.excel.excel_errors import (
    ExcelHandlerError,
    WorkbookPasswordRejectedError,
    WorkbookPasswordRequiredError,
)
from app.core.excel.excel_handler import ExcelHandler
from app.core.excel.excel_options import ExcelOpenOptions
from app.core.excel.excel_password_attempts import open_with_candidates
from app.core.security.excel_password_provider import NoPasswordProvider


class RecordingOpener:
    """Accepts only the password it is given; records every attempt in order."""

    def __init__(self, correct: str | None) -> None:
        self.correct = correct
        self.attempts: list[str] = []

    def __call__(self, password: str) -> str:
        self.attempts.append(password)
        if password == self.correct:
            return f"handle-for-{len(self.attempts)}"
        raise WorkbookPasswordRequiredError("rejected", operation="open")


# --- unit level: the retry loop itself -----------------------------------------

def test_tries_candidates_in_order_and_stops_at_first_success() -> None:
    opener = RecordingOpener(correct="second")
    result = open_with_candidates(("first", "second", "third"), opener)
    assert opener.attempts == ["first", "second"]
    assert result == "handle-for-2"


def test_never_tries_beyond_the_candidate_list() -> None:
    opener = RecordingOpener(correct=None)
    with pytest.raises(WorkbookPasswordRejectedError):
        open_with_candidates(("a-value", "b-value"), opener)
    assert opener.attempts == ["a-value", "b-value"]


def test_no_candidates_raises_password_required() -> None:
    with pytest.raises(WorkbookPasswordRequiredError):
        open_with_candidates((), RecordingOpener(correct=None))


def test_non_password_error_stops_immediately_without_more_attempts() -> None:
    attempts: list[str] = []

    def corrupt(password: str) -> str:
        attempts.append(password)
        raise ExcelHandlerError("workbook damaged", operation="open")

    with pytest.raises(ExcelHandlerError):
        open_with_candidates(("first-value", "second-value"), corrupt)
    assert attempts == ["first-value"]


def test_rejected_error_message_is_sanitized() -> None:
    with pytest.raises(WorkbookPasswordRejectedError) as info:
        open_with_candidates(("kept-secret-value",), RecordingOpener(correct=None))
    message = str(info.value)
    assert "Unable to open the protected workbook using the configured passwords." in message
    assert "kept-secret-value" not in message


def test_logs_only_index_never_values(caplog) -> None:
    caplog.set_level(logging.INFO, logger="autohub.excel")
    open_with_candidates(("log-secret-one", "log-secret-two"), RecordingOpener(correct="log-secret-two"))
    assert "credential index: 2" in caplog.text
    assert "log-secret-one" not in caplog.text
    assert "log-secret-two" not in caplog.text


def test_exhausted_log_contains_count_not_values(caplog) -> None:
    caplog.set_level(logging.INFO, logger="autohub.excel")
    with pytest.raises(WorkbookPasswordRejectedError):
        open_with_candidates(("exhaust-secret-value",), RecordingOpener(correct=None))
    assert "exhaust-secret-value" not in caplog.text
    assert "attempts exhausted: 1" in caplog.text


# --- facade level: ExcelHandler with a COM fake that records every attempt --------

class _FakeSheetCollection:
    """Mirrors the COM Worksheets collection: a Count property and 1-based item access."""

    def __init__(self, names: tuple[str, ...]) -> None:
        self._sheets = [type("S", (), {"Name": name})() for name in names]

    @property
    def Count(self) -> int:  # noqa: N802
        return len(self._sheets)

    def Item(self, index: int):  # noqa: N802
        return self._sheets[index - 1]

    def __call__(self, index: int):
        return self.Item(index)

    def __iter__(self):
        return iter(self._sheets)

    def __len__(self) -> int:
        return len(self._sheets)

    def __getitem__(self, index: int):
        return self._sheets[index]


class _FakeBook:
    def __init__(self, app: "_FakeApp") -> None:
        self.Application = app
        self.Name = "book.xlsx"
        self.FullName = "book.xlsx"
        self.Worksheets = _FakeSheetCollection(("REQ",))

    def Close(self, SaveChanges: bool = False) -> None:  # noqa: N802
        pass


class _FakeWorkbooks:
    def __init__(self, app: "_FakeApp") -> None:
        self._app = app

    def Open(self, path: str, **kwargs: object) -> _FakeBook:  # noqa: N802
        self._app.passwords_seen.append(path)
        # Excel only ever receives the decrypted temporary copy, which is unprotected.
        if self._app.protected and "autohub_excel_" not in path and kwargs.get("Password") != self._app.correct:
            # Mirrors the real ComEngine signal: a password error that maps to WorkbookPasswordRequiredError.
            raise RuntimeError("The password is incorrect.")
        return _FakeBook(self._app)


class _FakeApp:
    def __init__(self, correct: str | None, protected: bool) -> None:
        self.correct = correct
        self.protected = protected
        self.quit_called = False
        self.passwords_seen: list[object] = []
        self.Visible = True
        self.DisplayAlerts = True
        self.ScreenUpdating = True
        self.EnableEvents = True
        self.AskToUpdateLinks = True
        self.Workbooks = _FakeWorkbooks(self)

    def Quit(self) -> None:  # noqa: N802
        self.quit_called = True


class _FakeWin32:
    def __init__(self, correct: str | None, protected: bool) -> None:
        self.correct = correct
        self.protected = protected
        self.apps: list[_FakeApp] = []

    def DispatchEx(self, progid: str) -> _FakeApp:  # noqa: N802
        app = _FakeApp(self.correct, self.protected)
        self.apps.append(app)
        return app

    def GetActiveObject(self, progid: str) -> None:  # noqa: N802
        raise OSError("no running Excel")


class _FakePythonCom:
    def CoInitialize(self) -> None:  # noqa: N802
        pass

    def CoUninitialize(self) -> None:  # noqa: N802
        pass


class _Provider:
    def __init__(self, passwords: tuple[str, ...]) -> None:
        self._passwords = passwords
        self.calls = 0

    def get_password_candidates(self) -> tuple[str, ...]:
        self.calls += 1
        return self._passwords


def _sequence(win32: _FakeWin32) -> list[object]:
    """Every password seen by Excel, in order; None is the unauthenticated protection probe."""
    return [pw for app in win32.apps for pw in app.passwords_seen]


@pytest.fixture
def protected_book(make_encrypted):
    path, _ = make_encrypted(password="second-pw")
    return path


@pytest.fixture
def fake_com(monkeypatch):
    def _install(correct: str | None, protected: bool) -> _FakeWin32:
        win32 = _FakeWin32(correct, protected)
        monkeypatch.setattr(com_engine, "_import_com", lambda: (_FakePythonCom(), win32))
        return win32

    return _install


def test_unprotected_workbook_never_consults_password_provider(fake_com, tmp_path) -> None:
    plain = tmp_path / "plain.xlsx"
    plain.write_bytes(b"PK\x03\x04" + b"\x00" * 24)
    fake_com(correct=None, protected=False)
    provider = _Provider(("unused-value",))
    handler = ExcelHandler.open(plain, engine="com", password_provider=provider)
    handler.close()
    assert provider.calls == 0


def test_protected_open_stops_at_second_candidate_and_releases_failed_session(fake_com, protected_book) -> None:
    win32 = fake_com(correct="second-pw", protected=True)
    provider = _Provider(("first-pw", "second-pw", "third-pw"))
    handler = ExcelHandler.open(protected_book, engine="com", password_provider=provider)
    try:
        assert handler.engine.value == "com"
    finally:
        handler.close()
    assert all("autohub_excel_" in opened for opened in _sequence(win32)), "Excel receives only the decrypted temp copy"
    assert all(app.quit_called for app in win32.apps), "the private instance is quit after use"


def test_all_configured_passwords_rejected_raises_sanitized_error(fake_com, protected_book) -> None:
    win32 = fake_com(correct="never-matches", protected=True)
    provider = _Provider(("rejected-one", "rejected-two"))
    with pytest.raises(WorkbookPasswordRejectedError) as info:
        ExcelHandler.open(protected_book, engine="com", password_provider=provider)
    assert _sequence(win32) == [], "no password is rejected by Excel; all are rejected in memory first"
    message = str(info.value)
    assert "rejected-one" not in message and "rejected-two" not in message


def test_protected_without_configured_passwords_raises_required(fake_com, protected_book) -> None:
    fake_com(correct="anything", protected=True)
    with pytest.raises(WorkbookPasswordRequiredError):
        ExcelHandler.open(protected_book, engine="com", password_provider=NoPasswordProvider())


def test_explicit_operation_password_is_tried_first_and_not_persisted(fake_com, protected_book) -> None:
    win32 = fake_com(correct="second-pw", protected=True)
    provider = _Provider(("second-pw",))
    options = ExcelOpenOptions(password="explicit-pw", engine="com")
    handler = ExcelHandler.open(protected_book, options=options, engine="com", password_provider=provider)
    handler.close()
    assert all("autohub_excel_" in opened for opened in _sequence(win32)), "Excel receives only the decrypted temp copy"
    assert provider.calls == 1
