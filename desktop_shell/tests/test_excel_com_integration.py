"""Optional real Microsoft Excel integration tests. Skipped unless explicitly enabled on a machine with Excel.

Enable with:  set AUTOHUB_RUN_COM_TESTS=1   (requires Microsoft Excel and pywin32)
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.com

_ENABLED = os.environ.get("AUTOHUB_RUN_COM_TESTS") == "1"


def _excel_process_count() -> int:
    output = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq EXCEL.EXE", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return sum(1 for line in output.splitlines() if "EXCEL.EXE" in line.upper())


@pytest.mark.skipif(not _ENABLED, reason="set AUTOHUB_RUN_COM_TESTS=1 to run real Excel integration tests")
def test_com_recalculate_and_no_orphan_excel_process(make_workbook) -> None:
    pytest.importorskip("win32com.client")
    from app.core.excel.excel_handler import ExcelHandler
    from app.core.excel.excel_options import ExcelOpenOptions

    before = _excel_process_count()
    path: Path = make_workbook()
    handler = ExcelHandler.open(path, options=ExcelOpenOptions(recalculate=True))
    try:
        handler.recalculate()
    finally:
        handler.close()
    after = _excel_process_count()
    # AutoHub owns the instance it created, so it must quit that instance and leave no extra EXCEL.EXE behind.
    assert after <= before


@pytest.mark.skipif(not _ENABLED, reason="set AUTOHUB_RUN_COM_TESTS=1 to run real Excel integration tests")
def test_com_does_not_quit_user_owned_excel(make_workbook) -> None:
    pytest.importorskip("win32com.client")
    import win32com.client as win32

    try:
        user_app = win32.GetActiveObject("Excel.Application")
    except Exception:
        pytest.skip("no user-owned Excel instance is running; start Excel and rerun")

    from app.core.excel.excel_handler import ExcelHandler
    from app.core.excel.excel_options import ExcelOpenOptions

    path: Path = make_workbook()
    handler = ExcelHandler.open(path, options=ExcelOpenOptions(recalculate=True, use_existing_excel_instance=True))
    handler.close()
    # The user's instance must still answer after AutoHub's session ends.
    assert user_app.Name is not None
