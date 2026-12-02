"""Content-open preference persistence and the shared policy API."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSettings

from app.core.content_open import ContentOpenMode, ContentOpenPolicy
from app.settings.store import SettingsStore


def _store(tmp_path, name: str = "content.ini") -> SettingsStore:
    return SettingsStore(QSettings(str(tmp_path / name), QSettings.Format.IniFormat))


def test_default_mode_is_main_window(tmp_path) -> None:
    assert _store(tmp_path).content_open_mode is ContentOpenMode.MAIN_WINDOW


def test_new_window_persists_across_store_instances(tmp_path) -> None:
    _store(tmp_path).content_open_mode = ContentOpenMode.NEW_WINDOW
    assert _store(tmp_path).content_open_mode is ContentOpenMode.NEW_WINDOW


def test_switching_back_to_main_window_persists(tmp_path) -> None:
    store = _store(tmp_path)
    store.content_open_mode = ContentOpenMode.NEW_WINDOW
    store.content_open_mode = ContentOpenMode.MAIN_WINDOW
    assert _store(tmp_path).content_open_mode is ContentOpenMode.MAIN_WINDOW


def test_unknown_stored_value_falls_back_to_main_window(tmp_path) -> None:
    settings = QSettings(str(tmp_path / "bad.ini"), QSettings.Format.IniFormat)
    settings.setValue("general/content_open_mode", "detached-banana")
    assert SettingsStore(settings).content_open_mode is ContentOpenMode.MAIN_WINDOW


def test_policy_reports_current_mode(tmp_path) -> None:
    store = _store(tmp_path)
    policy = ContentOpenPolicy(lambda: store.content_open_mode)
    assert policy.get_content_open_mode() is ContentOpenMode.MAIN_WINDOW
    store.content_open_mode = ContentOpenMode.NEW_WINDOW
    assert policy.get_content_open_mode() is ContentOpenMode.NEW_WINDOW


def test_new_window_is_used_only_by_flows_that_declare_support() -> None:
    policy = ContentOpenPolicy(lambda: ContentOpenMode.NEW_WINDOW)
    assert policy.resolve(supports_new_window=False) is ContentOpenMode.MAIN_WINDOW
    assert policy.resolve(supports_new_window=True) is ContentOpenMode.NEW_WINDOW


def test_main_window_mode_never_detaches() -> None:
    policy = ContentOpenPolicy(lambda: ContentOpenMode.MAIN_WINDOW)
    assert policy.resolve(supports_new_window=True) is ContentOpenMode.MAIN_WINDOW


def test_from_value_maps_only_known_values() -> None:
    assert ContentOpenMode.from_value("new_window") is ContentOpenMode.NEW_WINDOW
    assert ContentOpenMode.from_value(None) is ContentOpenMode.MAIN_WINDOW
