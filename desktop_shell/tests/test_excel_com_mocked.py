"""Mocked COM tests: lifecycle, ownership, settings restore, cleanup on failure, and macro/recalc dispatch.

No Excel or pywin32 is required; a fake win32com module is injected so cleanup rules are checked in isolation.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.excel import com_engine
from app.core.excel.com_engine import ComEngine
from app.core.excel.excel_errors import (
    ExcelComUnavailableError,
    ExcelHandlerError,
    MacroExecutionError,
    WorkbookNotFoundError,
)
from app.core.excel.excel_handler import ExcelHandler
from app.core.excel.excel_models import ExcelEngineType
from app.core.excel.excel_options import ExcelOpenOptions


class FakeWorkbook:
    def __init__(self, path: str, app: "FakeApp") -> None:
        self.FullName = path
        self.Name = Path(path).name
        self.Application = app
        self.closed = False
        self.saved_as: list[tuple[str, int]] = []
        self.Worksheets = _FakeSheets(
            [
                _FakeSheet(
                    "REQ",
                    [
                        ["Req ID", "Title", "Owner", "Status"],
                        ["REQ-001", "Brake control", "Alice", "Open"],
                        ["REQ-002", "Lighting", "Bob", "Closed"],
                        [],
                        ["REQ-003", "Wipers", "Carol", "Open"],
                    ],
                ),
                _FakeSheet("Term", [["Term", "Definition"]]),
            ]
        )

    def Close(self, SaveChanges: bool = False) -> None:  # noqa: N802
        self.closed = True

    def SaveAs(self, path: str, FileFormat: int = 51) -> None:  # noqa: N802
        self.saved_as.append((path, FileFormat))
        Path(path).write_bytes(_minimal_xlsx())


class _FakeRange:
    """A COM Range over a 2-D grid: .Value is a tuple of row tuples, or a scalar for one cell."""

    def __init__(self, grid: list[list[Any]], first_row: int, first_col: int, address: str) -> None:
        self._grid = grid
        self._first_row = first_row
        self._first_col = first_col
        self._address = address

    @property
    def Value(self) -> Any:  # noqa: N802
        rows = [list(row) for row in self._grid]
        if len(rows) == 1 and len(rows[0]) == 1:
            return rows[0][0]
        return tuple(tuple(row) for row in rows)


class _FakeSheet:
    """Mirrors a COM worksheet: Name, Visible, UsedRange, and Range(address) over a grid of values."""

    def __init__(self, name: str, grid: list[list[Any]]) -> None:
        self.Name = name
        self.Visible = -1
        self._grid = grid
        used_cols = max((len(row) for row in grid), default=0)
        self.UsedRange = SimpleNamespace(
            Row=1,
            Column=1,
            Rows=SimpleNamespace(Count=len(grid)),
            Columns=SimpleNamespace(Count=used_cols),
        )

    def Range(self, address: str) -> _FakeRange:  # noqa: N802
        from app.core.excel.excel_utils import parse_range

        cell_range = parse_range(address)
        rows = [
            [
                self._grid[r - 1][c - 1] if r - 1 < len(self._grid) and c - 1 < len(self._grid[r - 1]) else None
                for c in range(cell_range.min_column, cell_range.max_column + 1)
            ]
            for r in range(cell_range.min_row, cell_range.max_row + 1)
        ]
        return _FakeRange(rows, cell_range.min_row, cell_range.min_column, address)


class _FakeSheets:
    """Mirrors the COM Worksheets collection: 1-based index access, Count, and lookup by name."""

    def __init__(self, sheets: list[_FakeSheet]) -> None:
        self._sheets = sheets
        self.Count = len(sheets)

    def __call__(self, key: int | str) -> _FakeSheet:
        if isinstance(key, int):
            return self._sheets[key - 1]
        for sheet in self._sheets:
            if sheet.Name == key:
                return sheet
        raise KeyError(key)

    def __iter__(self):
        return iter(self._sheets)


class FakeApp:
    def __init__(self) -> None:
        self.Visible = True
        self.DisplayAlerts = True
        self.ScreenUpdating = True
        self.EnableEvents = True
        self.AskToUpdateLinks = True
        self.Calculation = -4105
        self.quit_called = False
        self.calculate_calls = 0
        self.full_rebuild_calls = 0
        self.ran: list[str] = []
        self.Workbooks = _FakeWorkbooks(self)

    def Quit(self) -> None:  # noqa: N802
        self.quit_called = True

    def Calculate(self) -> None:
        self.calculate_calls += 1

    def CalculateFullRebuild(self) -> None:  # noqa: N802
        self.full_rebuild_calls += 1

    def Run(self, name: str) -> None:  # noqa: N802
        self.ran.append(name)


class _FakeWorkbooks(list):
    def __init__(self, app: FakeApp) -> None:
        super().__init__()
        self._app = app

    def Open(self, path: str, **kwargs: Any) -> FakeWorkbook:  # noqa: N802
        book = FakeWorkbook(path, self._app)
        self.append(book)
        return book


def _minimal_xlsx() -> bytes:
    import io

    import openpyxl

    buffer = io.BytesIO()
    wb = openpyxl.Workbook()
    wb.save(buffer)
    return buffer.getvalue()


class FakeWin32:
    def __init__(self, *, existing: FakeApp | None = None, fail_dispatch: bool = False) -> None:
        self.existing = existing
        self.fail_dispatch = fail_dispatch
        self.created: list[FakeApp] = []

    def DispatchEx(self, progid: str) -> FakeApp:  # noqa: N802
        if self.fail_dispatch:
            raise OSError("Excel not installed")
        app = FakeApp()
        self.created.append(app)
        return app

    def GetActiveObject(self, progid: str) -> FakeApp:  # noqa: N802
        if self.existing is None:
            raise OSError("no running Excel")
        return self.existing


class FakePythonCom:
    def __init__(self) -> None:
        self.initialized = 0
        self.uninitialized = 0

    def CoInitialize(self) -> None:  # noqa: N802
        self.initialized += 1

    def CoUninitialize(self) -> None:  # noqa: N802
        self.uninitialized += 1


@pytest.fixture
def fake_com(monkeypatch):
    state = {"win32": FakeWin32(), "pythoncom": FakePythonCom()}

    def _import() -> tuple[Any, Any]:
        return state["pythoncom"], state["win32"]

    monkeypatch.setattr(com_engine, "_import_com", _import)
    return state


@pytest.fixture
def workbook_file(tmp_path: Path) -> Path:
    path = tmp_path / "book.xlsx"
    path.write_bytes(_minimal_xlsx())
    return path


def _engine(path: Path, **options: Any) -> ComEngine:
    return ComEngine(path, ExcelOpenOptions(engine=ExcelEngineType.COM, **options), lambda: False)


def test_com_unavailable_raises_clear_typed_error(monkeypatch, workbook_file: Path) -> None:
    def _missing() -> tuple[Any, Any]:
        raise ExcelComUnavailableError("COM engine requires pywin32", operation="com_init")

    monkeypatch.setattr(com_engine, "_import_com", _missing)
    with pytest.raises(ExcelComUnavailableError):
        with _engine(workbook_file):
            pass


def test_excel_application_is_created_and_owned(fake_com, workbook_file: Path) -> None:
    engine = _engine(workbook_file)
    with engine:
        engine.open()
        assert engine.owns_application is True
        app = fake_com["win32"].created[0]
    assert app.quit_called is True


def test_existing_user_instance_is_never_quit(fake_com, workbook_file: Path) -> None:
    user_app = FakeApp()
    fake_com["win32"] = FakeWin32(existing=user_app)
    engine = _engine(workbook_file, use_existing_excel_instance=True)
    with engine:
        engine.open()
        assert engine.owns_application is False
    assert user_app.quit_called is False


def test_com_initialize_and_uninitialize_are_paired(fake_com, workbook_file: Path) -> None:
    with _engine(workbook_file) as engine:
        engine.open()
    assert fake_com["pythoncom"].initialized == 1
    assert fake_com["pythoncom"].uninitialized == 1


def test_excel_settings_are_restored_before_release(fake_com, workbook_file: Path) -> None:
    with _engine(workbook_file) as engine:
        engine.open()
        app = fake_com["win32"].created[0]
        assert app.DisplayAlerts is False
        assert app.ScreenUpdating is False
        assert app.EnableEvents is False
    assert app.DisplayAlerts is True
    assert app.ScreenUpdating is True
    assert app.EnableEvents is True
    assert app.AskToUpdateLinks is True


def test_cleanup_runs_when_body_raises(fake_com, workbook_file: Path) -> None:
    with pytest.raises(RuntimeError):
        with _engine(workbook_file) as engine:
            engine.open()
            app = fake_com["win32"].created[0]
            raise RuntimeError("boom")
    assert app.quit_called is True
    assert fake_com["pythoncom"].uninitialized == 1


def test_failed_open_quits_owned_app_and_uninitializes(fake_com, workbook_file: Path, monkeypatch) -> None:
    class BrokenApp(FakeApp):
        def __init__(self) -> None:
            super().__init__()
            self.Workbooks = _ExplodingWorkbooks()

    class _ExplodingWorkbooks:
        def Open(self, *args: Any, **kwargs: Any) -> None:  # noqa: N802
            raise OSError("cannot open")

    fake_com["win32"].DispatchEx = lambda progid: _track(fake_com, BrokenApp())  # type: ignore[method-assign]
    with pytest.raises(ExcelHandlerError):
        with _engine(workbook_file) as engine:
            engine.open()
    assert fake_com["win32"].created[0].quit_called is True
    assert fake_com["pythoncom"].uninitialized == 1


def _track(state: dict[str, Any], app: FakeApp) -> FakeApp:
    state["win32"].created.append(app)
    return app


def test_recalculate_calls_application_calculate(fake_com, workbook_file: Path) -> None:
    with _engine(workbook_file) as engine:
        engine.open()
        engine.recalculate()
        app = fake_com["win32"].created[0]
    assert app.calculate_calls == 1
    assert app.full_rebuild_calls == 0


def test_full_rebuild_when_requested(fake_com, workbook_file: Path) -> None:
    with _engine(workbook_file) as engine:
        engine.open()
        engine.recalculate(full_rebuild=True)
        app = fake_com["win32"].created[0]
    assert app.full_rebuild_calls == 1


def test_macro_runs_only_for_xlsm(fake_com, workbook_file: Path) -> None:
    with _engine(workbook_file) as engine:
        engine.open()
        with pytest.raises(MacroExecutionError):
            engine.run_macro("Module1.Run")


def test_macro_invocation_is_qualified_and_recorded(fake_com, tmp_path: Path) -> None:
    path = tmp_path / "macro.xlsm"
    path.write_bytes(_minimal_xlsx())
    with _engine(path) as engine:
        engine.open()
        engine.run_macro("Refresh")
        app = fake_com["win32"].created[0]
    assert app.ran == ["'macro.xlsm'!Refresh"]


def test_macro_failure_is_translated_and_cleanup_still_runs(fake_com, tmp_path: Path) -> None:
    path = tmp_path / "macro.xlsm"
    path.write_bytes(_minimal_xlsx())

    class FailingApp(FakeApp):
        def Run(self, name: str) -> None:  # noqa: N802
            raise RuntimeError("macro crashed")

    fake_com["win32"].DispatchEx = lambda progid: _track(fake_com, FailingApp())  # type: ignore[method-assign]
    with pytest.raises(MacroExecutionError) as info:
        with _engine(path) as engine:
            engine.open()
            engine.run_macro("Refresh")
    assert isinstance(info.value.__cause__, RuntimeError)
    assert fake_com["win32"].created[0].quit_called is True


def test_missing_workbook_is_reported_before_excel_starts(fake_com, tmp_path: Path) -> None:
    with pytest.raises(WorkbookNotFoundError):
        with _engine(tmp_path / "missing.xlsx") as engine:
            engine.open()
    assert fake_com["win32"].created == []


def test_facade_recalculate_requires_com_session(workbook_file: Path) -> None:
    handler = ExcelHandler.open(workbook_file)
    try:
        with pytest.raises(ExcelComUnavailableError):
            handler.recalculate()
    finally:
        handler.close()


def test_facade_routes_recalculate_to_com_engine(fake_com, workbook_file: Path) -> None:
    handler = ExcelHandler.open(workbook_file, engine="com")
    try:
        handler.recalculate()
        app = fake_com["win32"].created[0]
        assert app.calculate_calls == 1
    finally:
        handler.close()
    assert app.quit_called is True


def test_facade_generic_reads_work_on_com_session(fake_com, workbook_file: Path) -> None:
    handler = ExcelHandler.open(workbook_file, engine="com")
    try:
        assert handler.read_cell("REQ", "A2") == "REQ-001"
        assert handler.read_range("REQ", "A1:B2") == (("Req ID", "Title"), ("REQ-001", "Brake control"))
        assert [sheet.name for sheet in handler.list_sheets()] == ["REQ", "Term"]
        assert handler.has_sheet("Term") is True
    finally:
        handler.close()


def test_auto_selects_com_only_for_recalculation(fake_com, workbook_file: Path) -> None:
    handler = ExcelHandler.open(workbook_file, options=ExcelOpenOptions(recalculate=True))
    try:
        assert handler.engine is ExcelEngineType.COM
    finally:
        handler.close()


def test_auto_stays_openpyxl_for_normal_reads(workbook_file: Path) -> None:
    handler = ExcelHandler.open(workbook_file)
    try:
        assert handler.engine is ExcelEngineType.OPENPYXL
    finally:
        handler.close()
