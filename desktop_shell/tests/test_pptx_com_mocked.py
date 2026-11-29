"""Mocked PowerPoint COM tests: lifecycle, ownership, export, macros, and cleanup. No PowerPoint is started.

A fake win32com/pythoncom pair is injected through the engine's import hook, so every cleanup rule is checked
in isolation. The real-PowerPoint round trip lives in test_pptx_com_integration.py and is opt-in.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.core.pptx import powerpoint_com_engine as com
from app.core.pptx.pptx_errors import (
    MacroExecutionError,
    PowerPointComUnavailableError,
    PowerPointEncryptedSourceError,
    PowerPointExportError,
    PresentationNotFoundError,
    PptxHandlerError,
    PptxOperationCancelled,
    SlideNotFoundError,
    UnsupportedPresentationError,
)
from app.core.pptx.powerpoint_com_engine import PowerPointComEngine

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPG_BYTES = b"\xff\xd8\xff" + b"\x00" * 16
PDF_BYTES = b"%PDF-1.7\n" + b"\x00" * 16
OLE2_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64


class FakePresentation:
    def __init__(self, path: str) -> None:
        self.Name = Path(path).name
        self.closed = False
        self.saved: list[tuple[str, int]] = []
        self.Slides = _FakeSlides(3)

    def Close(self) -> None:  # noqa: N802
        self.closed = True

    def SaveAs(self, path: str, file_format: int = 0) -> None:  # noqa: N802
        self.saved.append((path, file_format))
        if file_format == com.PP_SAVE_AS_PDF:
            Path(path).write_bytes(PDF_BYTES)


class _FakeSlides:
    def __init__(self, count: int) -> None:
        self.Count = count
        self._items = {number: _FakeSlide() for number in range(1, count + 1)}

    def __call__(self, index: int) -> "_FakeSlide":
        return self._items[index]


class _FakeSlide:
    def Export(self, path: str, fmt: str, *args: int) -> None:  # noqa: N802
        Path(path).write_bytes(PNG_BYTES if fmt == "png" else JPG_BYTES)


class _FakePresentations:
    def __init__(self) -> None:
        self.opened: list[dict[str, Any]] = []
        self.items: list[FakePresentation] = []

    def Open(self, path: str, **kwargs: Any) -> FakePresentation:  # noqa: N802
        self.opened.append({"path": path, **kwargs})
        presentation = FakePresentation(path)
        self.items.append(presentation)
        return presentation


class FakeApp:
    """Stores the real COM property names, so tests assert exactly what the engine sets."""

    def __init__(self) -> None:
        self.Visible: Any = True
        self.DisplayAlerts: Any = 2
        self.Presentations = _FakePresentations()
        self.quit_called = False
        self.ran: list[str] = []

    def Quit(self) -> None:  # noqa: N802
        self.quit_called = True

    def Run(self, name: str) -> None:  # noqa: N802
        self.ran.append(name)


class FakeWin32:
    def __init__(self, *, available: bool = True, user_app: FakeApp | None = None) -> None:
        self.available = available
        self.user_app = user_app
        self.created: list[FakeApp] = []
        self.dispatch_calls = 0

    def DispatchEx(self, progid: str) -> FakeApp:  # noqa: N802
        self.dispatch_calls += 1
        if not self.available:
            raise OSError("class not registered")
        app = FakeApp()
        self.created.append(app)
        return app

    def GetActiveObject(self, progid: str) -> FakeApp:  # noqa: N802
        if self.user_app is None:
            raise OSError("no running instance")
        return self.user_app


class FakePythonCom:
    def __init__(self) -> None:
        self.initialized = 0
        self.uninitialized = 0

    def CoInitialize(self) -> None:  # noqa: N802
        self.initialized += 1

    def CoUninitialize(self) -> None:  # noqa: N802
        self.uninitialized += 1


@pytest.fixture
def com_state(monkeypatch):
    state: dict[str, Any] = {"win32": FakeWin32(), "pythoncom": FakePythonCom(), "missing": False}

    def _import() -> tuple[Any, Any]:
        if state["missing"]:
            raise PowerPointComUnavailableError("pywin32 missing", operation="com_init")
        return state["pythoncom"], state["win32"]

    monkeypatch.setattr(com, "_import_com", _import)
    return state


@pytest.fixture
def deck(tmp_path: Path) -> Path:
    path = tmp_path / "deck.pptx"
    path.write_bytes(b"PK\x03\x04" + b"\x00" * 64)
    return path


@pytest.fixture
def pptm(tmp_path: Path) -> Path:
    path = tmp_path / "macros.pptm"
    path.write_bytes(b"PK\x03\x04" + b"\x00" * 64)
    return path


def _balanced(state: dict[str, Any]) -> bool:
    return state["pythoncom"].initialized == state["pythoncom"].uninitialized


# --- availability and ownership --------------------------------------------------------

def test_com_unavailable_is_reported_as_typed_error(com_state, deck) -> None:
    com_state["missing"] = True
    with pytest.raises(PowerPointComUnavailableError):
        PowerPointComEngine(deck).start()


def test_powerpoint_not_installed_unwinds_com(com_state, deck) -> None:
    com_state["win32"] = FakeWin32(available=False)
    with pytest.raises(PowerPointComUnavailableError):
        PowerPointComEngine(deck).start()
    assert _balanced(com_state), "COM must be uninitialized after a failed start"


def test_private_application_is_created_and_owned(com_state, deck) -> None:
    engine = PowerPointComEngine(deck)
    engine.start()
    try:
        assert engine.owns_application is True
        assert com_state["win32"].dispatch_calls == 1
    finally:
        engine.release()


def test_user_owned_application_is_never_quit(com_state, deck) -> None:
    user_app = FakeApp()
    com_state["win32"] = FakeWin32(user_app=user_app)
    engine = PowerPointComEngine(deck, use_existing_instance=True)
    engine.start()
    assert engine.owns_application is False
    engine.release()
    assert user_app.quit_called is False, "a user-owned PowerPoint session must never be closed"


def test_owned_application_has_alerts_off_and_visibility_is_never_set(com_state, deck) -> None:
    with PowerPointComEngine(deck):
        app = com_state["win32"].created[0]
        assert app.DisplayAlerts == com.PP_ALERTS_NONE
        assert app.Visible is True, "PowerPoint refuses Application.Visible=False; the engine must not set it"


def test_user_owned_application_settings_are_not_changed(com_state, deck) -> None:
    user_app = FakeApp()
    user_app.Visible = True
    com_state["win32"] = FakeWin32(user_app=user_app)
    engine = PowerPointComEngine(deck, use_existing_instance=True)
    engine.start()
    try:
        assert user_app.Visible is True, "settings of a user-owned instance must not be modified"
        assert user_app.DisplayAlerts == 2
    finally:
        engine.release()


# --- open, close, and the encrypted-source guard --------------------------------------

def test_open_uses_readonly_no_window_and_no_untitled(com_state, deck) -> None:
    with PowerPointComEngine(deck) as engine:
        engine.open()
        call = com_state["win32"].created[0].Presentations.opened[0]
    assert call["ReadOnly"] is True
    assert call["WithWindow"] is False
    assert call["Untitled"] is False


def test_open_rejects_missing_file_before_touching_powerpoint(com_state, tmp_path) -> None:
    with PowerPointComEngine(tmp_path / "missing.pptx") as engine:
        with pytest.raises(PresentationNotFoundError):
            engine.open()
        assert com_state["win32"].created[0].Presentations.opened == []


def test_open_rejects_unsupported_extension(com_state, tmp_path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("x")
    with PowerPointComEngine(path) as engine:
        with pytest.raises(UnsupportedPresentationError):
            engine.open()


def test_encrypted_original_is_refused_before_powerpoint_opens_it(com_state, tmp_path) -> None:
    encrypted = tmp_path / "secret.pptx"
    encrypted.write_bytes(OLE2_HEADER)
    with PowerPointComEngine(encrypted) as engine:
        with pytest.raises(PowerPointEncryptedSourceError):
            engine.open()
        assert com_state["win32"].created[0].Presentations.opened == [], (
            "PowerPoint must never be asked to open an encrypted file, which would show a password dialog"
        )


def test_close_presentation_closes_only_the_one_opened(com_state, deck) -> None:
    with PowerPointComEngine(deck) as engine:
        engine.open()
        opened = com_state["win32"].created[0].Presentations.items[0]
        engine.close_presentation()
        assert opened.closed is True


# --- exports ----------------------------------------------------------------------------

def test_pdf_export_invokes_native_save_and_verifies_output(com_state, deck, tmp_path) -> None:
    out = tmp_path / "out" / "deck.pdf"
    out.parent.mkdir()
    with PowerPointComEngine(deck) as engine:
        engine.open()
        result = engine.export_pdf(out)
        saved = com_state["win32"].created[0].Presentations.items[0].saved
    assert result == out
    assert saved == [(str(out.resolve()), com.PP_SAVE_AS_PDF)]
    assert out.read_bytes().startswith(b"%PDF")


def test_pdf_export_requires_pdf_extension(com_state, deck, tmp_path) -> None:
    with PowerPointComEngine(deck) as engine:
        engine.open()
        with pytest.raises(PowerPointExportError):
            engine.export_pdf(tmp_path / "wrong.txt")


def test_pdf_export_failure_is_typed_and_leaves_no_output(com_state, deck, tmp_path, monkeypatch) -> None:
    def refuse(self, path, file_format=0):  # noqa: ANN001
        raise OSError("export refused")

    monkeypatch.setattr(FakePresentation, "SaveAs", refuse)
    with PowerPointComEngine(deck) as engine:
        engine.open()
        with pytest.raises(PowerPointExportError):
            engine.export_pdf(tmp_path / "deck.pdf")
    assert not (tmp_path / "deck.pdf").exists()


def test_pdf_export_with_invalid_output_is_not_reported_as_success(com_state, deck, tmp_path, monkeypatch) -> None:
    def write_garbage(self, path, file_format=0):  # noqa: ANN001
        Path(path).write_bytes(b"not a pdf at all")

    monkeypatch.setattr(FakePresentation, "SaveAs", write_garbage)
    with PowerPointComEngine(deck) as engine:
        engine.open()
        with pytest.raises(PowerPointExportError):
            engine.export_pdf(tmp_path / "bad.pdf")


def test_image_export_returns_ordered_paths(com_state, deck, tmp_path) -> None:
    out = tmp_path / "images"
    with PowerPointComEngine(deck) as engine:
        engine.open()
        paths = engine.export_slide_images(out, image_format="png")
    assert [p.name for p in paths] == ["deck_slide_001.png", "deck_slide_002.png", "deck_slide_003.png"]
    assert all(p.read_bytes().startswith(b"\x89PNG") for p in paths)


def test_image_export_selected_slides_only(com_state, deck, tmp_path) -> None:
    with PowerPointComEngine(deck) as engine:
        engine.open()
        paths = engine.export_slide_images(tmp_path / "some", image_format="png", slides=[3, 1])
    assert [p.name for p in paths] == ["deck_slide_001.png", "deck_slide_003.png"]


def test_image_export_rejects_out_of_range_slide(com_state, deck, tmp_path) -> None:
    with PowerPointComEngine(deck) as engine:
        engine.open()
        with pytest.raises(SlideNotFoundError):
            engine.export_slide_images(tmp_path / "x", slides=[9])


def test_image_export_rejects_unsupported_format(com_state, deck, tmp_path) -> None:
    with PowerPointComEngine(deck) as engine:
        engine.open()
        with pytest.raises(PowerPointExportError):
            engine.export_slide_images(tmp_path / "x", image_format="gif")


def test_image_export_stops_when_cancelled_between_slides(com_state, deck, tmp_path) -> None:
    calls = {"n": 0}

    def cancel_after_first() -> bool:
        calls["n"] += 1
        return calls["n"] > 3

    with PowerPointComEngine(deck, is_cancelled=cancel_after_first) as engine:
        engine.open()
        with pytest.raises(PptxOperationCancelled):
            engine.export_slide_images(tmp_path / "cancel", image_format="png")


# --- macros ----------------------------------------------------------------------------

def test_macro_is_not_run_unless_explicitly_allowed(com_state, pptm) -> None:
    with PowerPointComEngine(pptm) as engine:
        engine.open()
        with pytest.raises(MacroExecutionError):
            engine.run_macro("Refresh", allowed=False)
        assert com_state["win32"].created[0].ran == []


def test_macro_runs_only_for_pptm_when_allowed(com_state, pptm) -> None:
    with PowerPointComEngine(pptm) as engine:
        engine.open()
        engine.run_macro("Refresh", allowed=True)
        assert com_state["win32"].created[0].ran == ["'macros.pptm'!Refresh"]


def test_macro_refused_for_pptx(com_state, deck) -> None:
    with PowerPointComEngine(deck) as engine:
        engine.open()
        with pytest.raises(MacroExecutionError):
            engine.run_macro("Refresh", allowed=True)


def test_macro_failure_is_typed(com_state, pptm, monkeypatch) -> None:
    def refuse(self, name):  # noqa: ANN001
        raise OSError("macro error")

    monkeypatch.setattr(FakeApp, "Run", refuse)
    with PowerPointComEngine(pptm) as engine:
        engine.open()
        with pytest.raises(MacroExecutionError):
            engine.run_macro("Refresh", allowed=True)


# --- cleanup on every path ---------------------------------------------------------------

def test_cleanup_quits_owned_app_and_balances_com_after_success(com_state, deck) -> None:
    with PowerPointComEngine(deck) as engine:
        engine.open()
    assert com_state["win32"].created[0].quit_called is True
    assert _balanced(com_state)
    assert com_state["pythoncom"].initialized == 1


def test_cleanup_runs_when_the_body_raises(com_state, deck) -> None:
    with pytest.raises(RuntimeError):
        with PowerPointComEngine(deck) as engine:
            engine.open()
            raise RuntimeError("body failure")
    assert com_state["win32"].created[0].quit_called is True
    assert _balanced(com_state)


def test_cleanup_runs_when_open_fails(com_state, deck, monkeypatch) -> None:
    def refuse(self, path, **kwargs):  # noqa: ANN001, ANN003
        raise OSError("open refused")

    monkeypatch.setattr(_FakePresentations, "Open", refuse)
    with pytest.raises(PptxHandlerError):
        with PowerPointComEngine(deck) as engine:
            engine.open()
    assert com_state["win32"].created[0].quit_called is True
    assert _balanced(com_state)


def test_cleanup_runs_when_export_is_cancelled(com_state, deck, tmp_path) -> None:
    with pytest.raises(PptxOperationCancelled):
        with PowerPointComEngine(deck, is_cancelled=lambda: False) as engine:
            engine.open()
            engine._is_cancelled = lambda: True
            engine.export_pdf(tmp_path / "x.pdf")
    assert com_state["win32"].created[0].quit_called is True
    assert _balanced(com_state)


def test_release_is_idempotent(com_state, deck) -> None:
    engine = PowerPointComEngine(deck)
    engine.start()
    engine.release()
    engine.release()
    assert com_state["pythoncom"].initialized == 1
    assert _balanced(com_state)


def test_quit_failure_does_not_mask_com_uninitialize(com_state, deck, monkeypatch) -> None:
    def refuse(self):  # noqa: ANN001
        raise OSError("quit refused")

    monkeypatch.setattr(FakeApp, "Quit", refuse)
    engine = PowerPointComEngine(deck)
    engine.start()
    engine.release()
    assert _balanced(com_state)
