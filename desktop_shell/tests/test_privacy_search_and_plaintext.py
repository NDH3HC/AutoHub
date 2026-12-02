"""Settings search entries, draft plaintext exposure, and index-based validation messages."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from app.settings.privacy.password_draft import DraftRow
from app.settings.privacy.password_rules import validate_draft


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("A non-GUI QCoreApplication already exists in this process; run this file on its own.")
    return existing or QApplication([])


def test_draft_row_repr_does_not_include_password_text() -> None:
    row = DraftRow("cred-1", "very-secret-value")
    assert "very-secret-value" not in repr(row)
    assert "cred-1" in repr(row)


def test_duplicate_message_names_positions_without_values() -> None:
    errors = validate_draft(["alpha", "beta", "alpha"])
    assert [(error.row, error.message) for error in errors] == [(2, "Password 3 matches Password 1.")]
    assert "alpha" not in errors[0].message


def test_empty_message_uses_one_based_position() -> None:
    errors = validate_draft(["alpha", ""])
    assert errors[0].message == "Password 2 cannot be empty."


@pytest.fixture
def sidebar(qapp):
    from app.settings.pages import SettingsSidebar
    from app.settings.module import privacy_search_entries

    widget = SettingsSidebar("general")
    widget.add_item("general", "General", "general")
    widget.add_item("privacy", "Privacy", "lock")
    widget.add_search_entries(privacy_search_entries())
    yield widget
    widget.deleteLater()


def test_search_labels_match_visible_card_and_page_titles() -> None:
    from app.settings.module import privacy_search_entries
    from app.settings.privacy.privacy_page import CARD_TITLE, POWERPOINT_CARD_TEXT

    entries = {(entry.label, entry.page, entry.target) for entry in privacy_search_entries()}
    assert entries == {
        ("Privacy", "privacy", ""),
        (CARD_TITLE, "privacy", "excel"),
        (POWERPOINT_CARD_TEXT.title, "privacy", "powerpoint"),
    }
    assert CARD_TITLE == "Excel workbook passwords"
    assert POWERPOINT_CARD_TEXT.title == "PowerPoint presentation passwords"
    assert POWERPOINT_CARD_TEXT.manager.title == POWERPOINT_CARD_TEXT.title


def test_search_lists_matching_privacy_destinations(sidebar, qapp) -> None:
    sidebar._search.setText("password")
    qapp.processEvents()
    labels = [
        sidebar._results_layout.itemAt(i).widget().text()
        for i in range(sidebar._results_layout.count())
        if sidebar._results_layout.itemAt(i).widget() is not None
    ]
    assert labels == [
        "Excel workbook passwords",
        "PowerPoint presentation passwords",
    ]


def test_search_does_not_match_values_or_emit_on_text_change(sidebar, qapp) -> None:
    emitted: list[object] = []
    sidebar.searchResultSelected.connect(emitted.append)
    sidebar._search.setText("secret")
    qapp.processEvents()
    assert sidebar._results_layout.count() == 0
    assert emitted == []


def test_clicking_a_search_result_emits_its_entry(sidebar, qapp) -> None:
    emitted: list[object] = []
    sidebar.searchResultSelected.connect(emitted.append)
    sidebar._search.setText("powerpoint")
    qapp.processEvents()
    button = sidebar._results_layout.itemAt(0).widget()
    button.click()
    assert [entry.target for entry in emitted] == ["powerpoint"]
