"""Shared fixtures: small temporary workbooks so tests never depend on the real data folder."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

openpyxl = pytest.importorskip("openpyxl")

from tests.mastersheet_isolation import (  # noqa: E402,F401 - autouse guard and MasterSheet copy fixtures
    mastersheet_isolation,
    mastersheet_sample_path,
    writable_mastersheet_copy,
    writable_mastersheet_template_copy,
)


@pytest.fixture(autouse=True)
def fake_native_zorder(monkeypatch):
    """Swaps the Win32 Z-order backend for an in-memory fake so no test moves real windows."""
    from app.shell import always_on_top
    from tests.always_on_top_fakes import FakeNativeZOrder

    fake = FakeNativeZOrder()
    monkeypatch.setattr(always_on_top, "native_zorder", fake)
    return fake


@pytest.fixture
def make_workbook(tmp_path: Path):
    """Build a workbook with a REQ sheet, merged cells, and a formula, and return its path."""

    def _make(name: str = "sample.xlsx", *, duplicate_headers: bool = False) -> Path:
        wb = openpyxl.Workbook()
        req = wb.active
        req.title = "REQ"
        headers = ["Req ID", "Title", "Owner", "Status"]
        if duplicate_headers:
            headers.append("Owner")
        req.append(headers)
        req.append(["REQ-001", "Brake control", "Alice", "Open"])
        req.append(["REQ-002", "Lighting", "Bob", "Closed"])
        req.append([])
        req.append(["REQ-003", "Wipers", "Carol", "Open"])
        req["F2"] = "=COUNTA(A2:A4)"
        req.merge_cells("H1:I1")
        req["H1"] = "Group"
        term = wb.create_sheet("Term")
        term["A1"] = "Term"
        term["B1"] = "Definition"
        path = tmp_path / name
        wb.save(path)
        return path

    return _make


@pytest.fixture
def make_encrypted(tmp_path: Path):
    """A genuinely password-protected .xlsx written by msoffcrypto (no Excel needed). Returns (path, password)."""

    def _make(password: str = "correct-pw", name: str = "protected.xlsx") -> tuple[Path, str]:
        import msoffcrypto

        plain = tmp_path / f"plain-{name}"
        wb = openpyxl.Workbook()
        wb.active["A1"] = "secret value"
        wb.save(plain)
        path = tmp_path / name
        with open(plain, "rb") as source, open(path, "wb") as target:
            msoffcrypto.OfficeFile(source).encrypt(password, target)
        return path, password

    return _make


@pytest.fixture
def make_xlsm(tmp_path: Path):
    """A .xlsm package with a VBA project part, to exercise keep_vba without needing Excel."""

    def _make(name: str = "macro.xlsm") -> Path:
        import zipfile

        wb = openpyxl.Workbook()
        wb.active["A1"] = "value"
        base = tmp_path / "base.xlsx"
        wb.save(base)
        path = tmp_path / name
        with zipfile.ZipFile(base) as src, zipfile.ZipFile(path, "w") as dst:
            for item in src.infolist():
                dst.writestr(item.filename, src.read(item.filename))
            dst.writestr("xl/vbaProject.bin", b"fake-vba-payload")
        return path

    return _make
