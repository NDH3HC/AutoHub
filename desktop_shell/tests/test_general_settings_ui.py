"""Settings > General: System card, content-open selector, reconciled auto-start, and static search labels."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QSettings
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QMessageBox, QPushButton, QRadioButton

from app.core.autostart import VALUE_NAME, AutoStartError, AutoStartService
from app.core.content_open import ContentOpenMode
from app.settings.module import build_settings_module, general_search_entries
from app.settings.pages import GeneralPage, SettingsPage
from app.settings.controls import ContentOpenSelector
from app.settings.store import SettingsStore


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("A non-GUI QCoreApplication already exists in this process; run this file on its own.")
    return existing or QApplication([])


class _Backend:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.write_error: Exception | None = None

    def read(self, name: str) -> str | None:
        return self.values.get(name)

    def write(self, name: str, command: str) -> None:
        if self.write_error is not None:
            raise self.write_error
        self.values[name] = command

    def delete(self, name: str) -> None:
        self.values.pop(name, None)


@pytest.fixture
def store(tmp_path) -> SettingsStore:
    return SettingsStore(QSettings(str(tmp_path / "general.ini"), QSettings.Format.IniFormat))


@pytest.fixture
def exe(tmp_path: Path) -> Path:
    path = tmp_path / "AutoHub.exe"
    path.write_bytes(b"MZ")
    return path


@pytest.fixture
def no_dialog_exec(monkeypatch):
    calls: list[str] = []

    def fail(name: str):
        def guard(*_args, **_kwargs):
            calls.append(name)
            raise AssertionError(f"{name} must not be used by General settings")

        return guard

    for name in ("question", "information", "warning", "critical", "about"):
        monkeypatch.setattr(QMessageBox, name, fail(f"QMessageBox.{name}"))
    monkeypatch.setattr(QDialog, "exec", fail("QDialog.exec"))
    return calls


def _page(qapp, store, autostart=None, on_keep=None) -> GeneralPage:
    page = GeneralPage(None, store=store, autostart=autostart, on_keep_running_changed=on_keep)
    page.show()
    qapp.processEvents()
    return page


def _check(page: GeneralPage, text: str) -> QCheckBox:
    for box in page.findChildren(QCheckBox):
        if box.text() == text:
            return box
    raise AssertionError(f"checkbox '{text}' not found")


def _radio(page: GeneralPage, text: str) -> QRadioButton:
    for button in page.findChildren(QRadioButton):
        if button.text() == text:
            return button
    raise AssertionError(f"radio '{text}' not found")


# --- layout and labels ----------------------------------------------------------------

def test_system_card_has_both_checkboxes(qapp, store) -> None:
    page = _page(qapp, store)
    assert _check(page, "Auto-start AutoHub") is not None
    assert _check(page, "On close, keep the application running") is not None


def test_content_open_card_has_main_and_new_window_options(qapp, store) -> None:
    page = _page(qapp, store)
    assert page.findChild(ContentOpenSelector) is not None
    assert _radio(page, "Main window") is not None
    assert _radio(page, "New window") is not None


def test_only_one_content_open_option_is_selected(qapp, store) -> None:
    page = _page(qapp, store)
    main, new = _radio(page, "Main window"), _radio(page, "New window")
    new.click()
    qapp.processEvents()
    assert (main.isChecked(), new.isChecked()) == (False, True)
    main.click()
    qapp.processEvents()
    assert (main.isChecked(), new.isChecked()) == (True, False)


def test_content_open_default_is_main_window(qapp, store) -> None:
    page = _page(qapp, store)
    assert _radio(page, "Main window").isChecked()
    assert not _radio(page, "New window").isChecked()
    assert store.content_open_mode is ContentOpenMode.MAIN_WINDOW


def test_selecting_new_window_persists_preference(qapp, store) -> None:
    page = _page(qapp, store)
    _radio(page, "New window").click()
    qapp.processEvents()
    assert store.content_open_mode is ContentOpenMode.NEW_WINDOW


def test_keep_running_checkbox_persists_and_notifies(qapp, store) -> None:
    seen: list[bool] = []
    page = _page(qapp, store, on_keep=seen.append)
    box = _check(page, "On close, keep the application running")
    box.click()
    qapp.processEvents()
    assert store.keep_running_on_close is True
    assert seen == [True]


def test_toggling_general_settings_opens_no_modal(qapp, store, no_dialog_exec) -> None:
    before = {w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog)}
    page = _page(qapp, store)
    _check(page, "On close, keep the application running").click()
    _radio(page, "New window").click()
    qapp.processEvents()
    after = {w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog)}
    assert after == before
    assert QApplication.activeModalWidget() is None
    assert no_dialog_exec == []


# --- auto-start reflects the real state ------------------------------------------------

def test_auto_start_checkbox_follows_os_registration(qapp, store, exe) -> None:
    backend = _Backend()
    backend.values[VALUE_NAME] = f'"{exe}"'
    page = _page(qapp, store, autostart=AutoStartService(backend, exe))
    assert _check(page, "Auto-start AutoHub").isChecked()
    assert store.auto_start is True


def test_stored_enabled_without_os_entry_is_corrected_and_explained(qapp, store, exe) -> None:
    store.auto_start = True
    backend = _Backend()
    page = _page(qapp, store, autostart=AutoStartService(backend, exe))

    assert not _check(page, "Auto-start AutoHub").isChecked()
    assert store.auto_start is False
    assert "Windows startup entry is missing" in page._notice.text()
    assert page._notice.isVisible()


def test_auto_start_click_writes_registration(qapp, store, exe) -> None:
    backend = _Backend()
    page = _page(qapp, store, autostart=AutoStartService(backend, exe))
    _check(page, "Auto-start AutoHub").click()
    qapp.processEvents()
    assert backend.values == {VALUE_NAME: f'"{exe}"'}
    assert store.auto_start is True


def test_auto_start_error_maps_to_message_and_reverts_checkbox(qapp, store, exe, no_dialog_exec) -> None:
    backend = _Backend()
    backend.write_error = AutoStartError("The Windows startup setting could not be saved.")
    page = _page(qapp, store, autostart=AutoStartService(backend, exe))

    _check(page, "Auto-start AutoHub").click()
    qapp.processEvents()

    assert not _check(page, "Auto-start AutoHub").isChecked()
    assert page._notice.text() == "The Windows startup setting could not be saved."
    assert store.auto_start is False
    assert no_dialog_exec == []


def test_unsupported_platform_disables_auto_start_without_crashing(qapp, store) -> None:
    page = _page(qapp, store, autostart=AutoStartService.unsupported())
    box = _check(page, "Auto-start AutoHub")
    assert not box.isChecked()
    assert not box.isEnabled()
    assert "installed AutoHub app" in page._notice.text()


# --- search and settings routing ------------------------------------------------------

@pytest.mark.parametrize(
    "label",
    [
        "Auto-start AutoHub",
        "On close, keep the application running",
        "Opening content in AutoHub windows",
        "Main window",
        "New window",
    ],
)
def test_search_index_contains_static_general_labels(label) -> None:
    assert label in {entry.label for entry in general_search_entries()}
    assert all(entry.page == "general" for entry in general_search_entries())


def test_settings_search_finds_general_items_and_routes_to_general(qapp, tmp_path, store) -> None:
    from app.models import ModuleDefinition

    module = build_settings_module(store, lambda _v: None, lambda _v: None)
    assert isinstance(module, ModuleDefinition)
    page = module.page_factory(module, module.navigation[0])
    assert isinstance(page, SettingsPage)
    page.show()
    qapp.processEvents()

    page.sidebar._search.setText("New window")
    qapp.processEvents()
    results = [b for b in page.sidebar.findChildren(QPushButton) if b.objectName() == "settingsSearchResult"]
    assert [b.text() for b in results] == ["New window"]

    page.show_section("appearance")
    results[0].click()
    qapp.processEvents()
    assert page._current == "general"
