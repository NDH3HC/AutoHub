"""Auto-engine routing for encrypted workbooks: detection, engine selection, and the password paths."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.excel import com_engine
from app.core.excel.excel_errors import WorkbookPasswordRequiredError
from app.core.excel.excel_handler import ExcelHandler, _is_encrypted_package, _select_engine
from app.core.excel.excel_models import ExcelEngineType
from app.core.excel.excel_options import ExcelOpenOptions
from app.core.security.excel_password_provider import NoPasswordProvider
from app.testing.excel_models import ExcelTestParams, ExcelTestStatus
from app.testing.excel_suite import ExcelHandlerTestSuite
from tests.test_excel_password_attempts import _FakePythonCom, _FakeWin32, _Provider, _sequence

OLE2_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 24


@pytest.fixture
def fake_com(monkeypatch):
    def _install(correct: str | None, protected: bool) -> _FakeWin32:
        win32 = _FakeWin32(correct, protected)
        monkeypatch.setattr(com_engine, "_import_com", lambda: (_FakePythonCom(), win32))
        return win32

    return _install


@pytest.fixture
def encrypted_path(make_encrypted) -> Path:
    path, _ = make_encrypted(password="second-pw")
    return path


@pytest.fixture
def bare_ole2_path(tmp_path: Path) -> Path:
    path = tmp_path / "ole2-header.xlsx"
    path.write_bytes(OLE2_HEADER)
    return path


# --- detection --------------------------------------------------------------------

def test_ole2_container_is_detected_as_encrypted(bare_ole2_path) -> None:
    assert _is_encrypted_package(bare_ole2_path) is True


def test_zip_workbook_is_not_detected_as_encrypted(make_workbook) -> None:
    assert _is_encrypted_package(make_workbook()) is False


def test_missing_file_is_not_detected_as_encrypted(tmp_path) -> None:
    assert _is_encrypted_package(tmp_path / "missing.xlsx") is False


# --- engine selection -----------------------------------------------------------

def test_auto_plain_workbook_stays_on_openpyxl() -> None:
    engine, reason = _select_engine(ExcelOpenOptions(engine=ExcelEngineType.AUTO))
    assert engine is ExcelEngineType.OPENPYXL
    assert reason == "default for read and normal cell edits"


def test_auto_encrypted_workbook_with_passwords_routes_to_com() -> None:
    engine, reason = _select_engine(
        ExcelOpenOptions(engine=ExcelEngineType.AUTO), encrypted=True, has_passwords=True
    )
    assert engine is ExcelEngineType.COM
    assert reason == "encrypted workbook with configured passwords"


def test_auto_encrypted_workbook_without_passwords_routes_to_com() -> None:
    engine, reason = _select_engine(
        ExcelOpenOptions(engine=ExcelEngineType.AUTO), encrypted=True, has_passwords=False
    )
    assert engine is ExcelEngineType.COM
    assert reason == "encrypted workbook without passwords"


def test_explicit_openpyxl_is_not_rerouted_for_encrypted_workbook() -> None:
    engine, reason = _select_engine(
        ExcelOpenOptions(engine=ExcelEngineType.OPENPYXL), encrypted=True, has_passwords=True
    )
    assert engine is ExcelEngineType.OPENPYXL
    assert reason == "explicitly requested"


# --- through ExcelHandler.open -----------------------------------------------------

def test_auto_open_of_encrypted_workbook_opens_with_configured_password(encrypted_path, fake_com) -> None:
    win32 = fake_com(correct="second-pw", protected=True)
    provider = _Provider(("first-pw", "second-pw"))
    handler = ExcelHandler.open(encrypted_path, password_provider=provider)
    try:
        assert handler.engine is ExcelEngineType.COM
        assert handler.protected is True
    finally:
        handler.close()
    assert all("autohub_excel_" in opened for opened in _sequence(win32)), "Excel receives only the decrypted temp copy"


def test_auto_open_of_encrypted_workbook_without_passwords_requires_one(encrypted_path, fake_com) -> None:
    fake_com(correct="unused", protected=True)
    with pytest.raises(WorkbookPasswordRequiredError):
        ExcelHandler.open(encrypted_path, password_provider=NoPasswordProvider())


def test_auto_open_of_plain_workbook_never_reads_passwords(make_workbook) -> None:
    path = make_workbook()
    provider = _Provider(("unused-value",))
    handler = ExcelHandler.open(path, password_provider=provider)
    handler.close()
    assert provider.calls == 0
    assert handler.protected is False


# --- Test module messages ----------------------------------------------------------

def _open_result(path, provider):
    suite = ExcelHandlerTestSuite(password_provider=provider)
    summary = suite.run(
        path,
        ("open",),
        ExcelTestParams(),
        progress=lambda _info: None,
        is_cancelled=lambda: False,
    )
    return summary.results[0]


def test_suite_reports_protected_open_success_with_configured_password(encrypted_path, fake_com) -> None:
    fake_com(correct="second-pw", protected=True)
    result = _open_result(encrypted_path, _Provider(("first-pw", "second-pw")))
    assert result.engine == "com"
    assert result.status is ExcelTestStatus.PASSED
    assert result.message == "Protected workbook opened successfully."


def test_suite_reports_rejected_when_no_configured_password_matches(encrypted_path, fake_com) -> None:
    fake_com(correct="never-configured", protected=True)
    result = _open_result(encrypted_path, _Provider(("wrong-one", "wrong-two")))
    assert result.status is ExcelTestStatus.FAILED
    assert result.message == "All configured workbook passwords were rejected."
    assert "first-pw" not in result.message
    assert "second-pw" not in result.message
