"""Encrypted workbook flow: decrypt first, Excel only ever receives the temporary decrypted copy.

Covers the six Excel Handler scenarios: unencrypted, correct first password, wrong-then-correct, all wrong,
no configured passwords, and a user Excel session that must stay untouched. COM is recorded, never real, so these
run without Excel; real-Excel behavior is verified separately against an Excel-produced workbook.
"""

from __future__ import annotations

import glob
import os
import tempfile
from pathlib import Path

import pytest

from app.core.excel import com_engine
from app.core.excel.excel_errors import WorkbookPasswordRejectedError, WorkbookPasswordRequiredError
from app.core.excel.excel_handler import ExcelHandler
from app.core.excel.excel_options import ExcelOpenOptions

NO_CONFIG = "This workbook is password protected. Add a password in Settings > Privacy and try again."
ALL_REJECTED = "Unable to open the protected workbook using the configured passwords."


class _Provider:
    def __init__(self, passwords: tuple[str, ...]) -> None:
        self._passwords = passwords

    def get_password_candidates(self) -> tuple[str, ...]:
        return self._passwords


class _Book:
    def __init__(self, full_name: str) -> None:
        self.FullName = full_name
        self.Name = Path(full_name).name
        self.Worksheets = [type("S", (), {"Name": "Sheet1"})()]

    def Close(self, SaveChanges: bool = False) -> None:  # noqa: N802
        pass


class _App:
    """A private Excel.Application. Records each file it is asked to open and every setting it receives."""

    def __init__(self) -> None:
        self.opened_paths: list[str] = []
        self.quit_called = False
        self.Visible = True
        self.DisplayAlerts = True
        self.ScreenUpdating = True
        self.EnableEvents = True
        self.AskToUpdateLinks = True
        self.Workbooks = self

    def Open(self, path: str, **kwargs: object) -> _Book:  # noqa: N802
        self.opened_paths.append(path)
        return _Book(path)

    def Quit(self) -> None:  # noqa: N802
        self.quit_called = True


class _Win32:
    def __init__(self) -> None:
        self.created: list[_App] = []

    def DispatchEx(self, progid: str) -> _App:  # noqa: N802
        app = _App()
        self.created.append(app)
        return app

    def GetActiveObject(self, progid: str):  # noqa: N802
        raise AssertionError("the user's running Excel must never be attached")


class _PyCom:
    def CoInitialize(self) -> None:  # noqa: N802
        pass

    def CoUninitialize(self) -> None:  # noqa: N802
        pass


@pytest.fixture
def com(monkeypatch) -> _Win32:
    win32 = _Win32()
    monkeypatch.setattr(com_engine, "_import_com", lambda: (_PyCom(), win32))
    return win32


def _temp_copies() -> list[str]:
    return glob.glob(os.path.join(tempfile.gettempdir(), "autohub_excel_*"))


def _record_decrypt_attempts(monkeypatch) -> list[object]:
    """Record each password the decrypt step tries, by wrapping the msoffcrypto factory it calls."""
    import msoffcrypto

    from app.core.office import encrypted_office

    attempts: list[object] = []
    real_factory = msoffcrypto.OfficeFile

    def factory(stream):  # noqa: ANN001
        office_file = real_factory(stream)
        real_load_key = office_file.load_key

        def load_key(password=None, **kwargs):  # noqa: ANN001, ANN003
            attempts.append(password)
            return real_load_key(password=password, **kwargs)

        office_file.load_key = load_key
        return office_file

    monkeypatch.setattr(encrypted_office.msoffcrypto, "OfficeFile", factory)
    return attempts


# --- 1. Unencrypted workbook: normal path, no decryption --------------------------------

def test_unencrypted_workbook_takes_normal_path_without_decrypting(make_workbook, com, monkeypatch) -> None:
    attempts = _record_decrypt_attempts(monkeypatch)
    path = make_workbook()
    handler = ExcelHandler.open(path, engine="openpyxl", password_provider=_Provider(("unused-pw",)))
    handler.close()
    assert attempts == [], "an unencrypted workbook must never be decrypted or check passwords"
    assert handler.protected is False


# --- 2. Encrypted + correct first password ------------------------------------------------

def test_correct_first_password_decrypts_then_excel_opens_temp_copy(make_encrypted, com) -> None:
    path, _ = make_encrypted(password="right-pw")
    before = set(_temp_copies())
    handler = ExcelHandler.open(path, engine="com", password_provider=_Provider(("right-pw",)))
    try:
        assert handler.protected is True
        app = com.created[0]
        assert app.Visible is False and app.DisplayAlerts is False
        assert app.opened_paths == [app.opened_paths[0]]
        assert app.opened_paths[0] != str(path), "Excel must never receive the original encrypted workbook"
        assert Path(app.opened_paths[0]).suffix == ".xlsx"
    finally:
        handler.close()
    assert com.created[0].quit_called is True
    assert set(_temp_copies()) - before == set(), "the decrypted temporary copy must be removed after close"


# --- 3. Encrypted + wrong first, correct second; third is never tried ------------------------

def test_wrong_first_then_correct_second_stops_and_never_tries_third(make_encrypted, com, monkeypatch) -> None:
    path, _ = make_encrypted(password="right-pw")
    attempts = _record_decrypt_attempts(monkeypatch)
    handler = ExcelHandler.open(
        path,
        engine="com",
        password_provider=_Provider(("wrong_password", "right-pw", "unused_password")),
    )
    handler.close()
    assert attempts == ["wrong_password", "right-pw"], "trying must stop at the first correct password"


# --- 4. Encrypted + all wrong: sanitized failure, no Excel at all -----------------------------

def test_all_passwords_wrong_fails_with_sanitized_message_and_starts_no_excel(make_encrypted, com) -> None:
    path, _ = make_encrypted(password="right-pw")
    before = set(_temp_copies())
    with pytest.raises(WorkbookPasswordRejectedError) as info:
        ExcelHandler.open(path, engine="com", password_provider=_Provider(("alpha-secret", "beta-secret")))
    assert info.value.args[0] == ALL_REJECTED
    assert "alpha-secret" not in str(info.value) and "beta-secret" not in str(info.value)
    assert com.created == [], "Excel must not be created when every password is rejected"
    assert set(_temp_copies()) - before == set()


# --- 5. Encrypted + no configured passwords: fail immediately ----------------------------------

def test_no_configured_passwords_fails_immediately_and_starts_no_excel(make_encrypted, com) -> None:
    path, _ = make_encrypted(password="right-pw")
    with pytest.raises(WorkbookPasswordRequiredError) as info:
        ExcelHandler.open(path, engine="com", password_provider=_Provider(()))
    assert info.value.args[0] == NO_CONFIG
    assert com.created == [], "no Excel.Application may be created without a password"


# --- 6. User's Excel session stays untouched ----------------------------------------------------

def test_user_excel_session_is_never_attached_and_its_settings_are_not_changed(make_encrypted, monkeypatch) -> None:
    path, _ = make_encrypted(password="right-pw")
    user = _App()

    class _Win32WithUser(_Win32):
        def GetActiveObject(self, progid: str):  # noqa: N802
            return user

    win32 = _Win32WithUser()
    monkeypatch.setattr(com_engine, "_import_com", lambda: (_PyCom(), win32))
    handler = ExcelHandler.open(path, engine="com", password_provider=_Provider(("right-pw",)))
    handler.close()
    assert user.opened_paths == [], "the user's Excel must never receive a workbook from AutoHub"
    assert user.quit_called is False
    assert user.Visible is True and user.DisplayAlerts is True, "the user's Excel settings must not change"
    assert len(win32.created) == 1, "AutoHub uses only its own DispatchEx instance"


# --- Secrets stay out of messages and logs ------------------------------------------------------

def test_passwords_never_appear_in_messages_or_logs(make_encrypted, com, caplog) -> None:
    import logging

    caplog.set_level(logging.DEBUG)
    path, _ = make_encrypted(password="right-pw")
    with pytest.raises(WorkbookPasswordRejectedError) as info:
        ExcelHandler.open(path, engine="com", password_provider=_Provider(("zeta-secret-pw",)))
    assert "zeta-secret-pw" not in str(info.value)
    assert "zeta-secret-pw" not in caplog.text


# --- Temporary copy is removed on failure paths too ------------------------------------------

def test_temp_copy_is_removed_when_excel_open_fails(make_encrypted, monkeypatch) -> None:
    path, _ = make_encrypted(password="right-pw")

    class _Failing(_App):
        def Open(self, path: str, **kwargs: object):  # noqa: N802
            raise RuntimeError("Excel refused the file.")

    class _FailingWin32(_Win32):
        def DispatchEx(self, progid: str):  # noqa: N802
            return _Failing()

    monkeypatch.setattr(com_engine, "_import_com", lambda: (_PyCom(), _FailingWin32()))
    before = set(_temp_copies())
    with pytest.raises(Exception):
        ExcelHandler.open(path, engine="com", password_provider=_Provider(("right-pw",)))
    assert set(_temp_copies()) - before == set(), "no decrypted copy may remain after a failed open"
