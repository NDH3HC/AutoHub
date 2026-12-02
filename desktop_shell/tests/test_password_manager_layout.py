"""Layout guards for the in-page password manager: compact top-to-bottom flow, bounded field width, and aligned rows.

Geometry checks use loose relative bounds rather than exact pixel values, so they hold across styles and DPI.
Uses in-memory credential stores, so no real Windows credentials are touched.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QPoint
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget

from app.core.security.credential_store import ExcelPasswordCredentialStore
from app.settings.privacy.excel_password_manager import (
    INDEX_WIDTH,
    PASSWORD_CONTENT_MAX_WIDTH,
    PASSWORD_FIELD_MAX_WIDTH,
    PASSWORD_FIELD_MIN_WIDTH,
    REMOVE_WIDTH,
    ExcelPasswordManager,
    PasswordRow,
)


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("A non-GUI QCoreApplication already exists in this process; run this file on its own.")
    return existing or QApplication([])


class MemoryBackend:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def write(self, target: str, secret: str) -> None:
        self.data[target] = secret

    def read(self, target: str) -> str | None:
        return self.data.get(target)

    def delete(self, target: str) -> None:
        self.data.pop(target, None)


class MemoryOrder:
    def __init__(self) -> None:
        self.ids: list[str] = []

    def load_ids(self) -> list[str]:
        return list(self.ids)

    def save_ids(self, ids) -> None:  # noqa: ANN001
        self.ids = list(ids)


def _store() -> ExcelPasswordCredentialStore:
    return ExcelPasswordCredentialStore(MemoryBackend(), MemoryOrder())


_HOSTS: list[QWidget] = []


@pytest.fixture(autouse=True)
def _close_hosts(qapp):
    yield
    for host in _HOSTS:
        host.close()
        host.deleteLater()
    _HOSTS.clear()
    qapp.processEvents()


def _manager(qapp, *, width: int = 1200, height: int = 900, rows: int = 0) -> ExcelPasswordManager:
    host = QWidget()
    _HOSTS.append(host)  # keep the host alive for the test; the teardown fixture closes it
    host.resize(width, height)
    manager = ExcelPasswordManager(_store(), host)
    manager.setGeometry(0, 0, width, height)
    for _ in range(rows):
        manager._add.click()
    host.show()
    qapp.processEvents()
    return manager


def _pos(widget: QWidget, root: QWidget) -> QPoint:
    return widget.mapTo(root, QPoint(0, 0))


def _rows(manager: ExcelPasswordManager) -> list[PasswordRow]:
    return sorted(manager.findChildren(PasswordRow), key=lambda row: row.y())


def _top_levels() -> set[QWidget]:
    return set(QApplication.topLevelWidgets())


def test_manager_is_embedded_not_a_window(qapp):
    before = _top_levels()
    manager = _manager(qapp, rows=2)
    assert manager.isWindow() is False
    assert manager.window() is manager.parentWidget()
    assert not (_top_levels() - before - {manager.window()})
    manager.window().close()


def test_actions_follow_the_list_instead_of_sitting_at_page_bottom(qapp):
    manager = _manager(qapp, rows=2)
    save_y = _pos(manager._save, manager).y()
    assert save_y < manager.height() // 2, "Save should sit under the short list, not at the page bottom"
    manager.close()


def test_add_button_sits_below_the_list_and_actions_below_add(qapp):
    manager = _manager(qapp, rows=3)
    rows = _rows(manager)
    last_row_bottom = _pos(rows[-1], manager).y() + rows[-1].height()
    add_y = _pos(manager._add, manager).y()
    assert add_y >= last_row_bottom
    assert _pos(manager._cancel, manager).y() >= add_y + manager._add.height() - 1
    save_center = _pos(manager._save, manager).y() + manager._save.height() / 2
    cancel_center = _pos(manager._cancel, manager).y() + manager._cancel.height() / 2
    assert abs(save_center - cancel_center) <= 2, "Cancel and Save should share one row (their heights may differ by a pixel)"
    manager.close()


def test_content_column_is_capped_and_left_aligned(qapp):
    manager = _manager(qapp, width=1600, rows=1)
    column = manager.findChild(QWidget, "passwordColumn")
    assert column is not None
    assert column.maximumWidth() == PASSWORD_CONTENT_MAX_WIDTH
    assert column.width() <= PASSWORD_CONTENT_MAX_WIDTH
    assert _pos(column, manager).x() < 100
    manager.close()


def test_field_width_is_bounded_and_aligned_across_rows(qapp):
    manager = _manager(qapp, rows=3)
    rows = _rows(manager)
    starts = {_pos(row.edit, manager).x() for row in rows}
    widths = {row.edit.width() for row in rows}
    assert len(starts) == 1, "password fields should start at the same x"
    assert len(widths) == 1, "password fields should share one width"
    field = rows[0].edit.width()
    assert PASSWORD_FIELD_MIN_WIDTH <= field <= PASSWORD_FIELD_MAX_WIDTH
    manager.close()


def test_index_and_remove_have_fixed_widths(qapp):
    manager = _manager(qapp, rows=2)
    for row in _rows(manager):
        assert row._index_label.width() == INDEX_WIDTH
        assert row._remove.width() == REMOVE_WIDTH
        assert row._reveal.width() == 28 and row._up.width() == 28 and row._down.width() == 28
    manager.close()


def test_add_button_aligns_with_field_start(qapp):
    manager = _manager(qapp, rows=1)
    row = _rows(manager)[0]
    add_x = _pos(manager._add, manager).x()
    field_x = _pos(row.edit, manager).x()
    assert abs(add_x - field_x) <= 2
    manager.close()


def test_rows_keep_natural_height_and_leftover_space_stays_below(qapp):
    manager = _manager(qapp, rows=2)
    rows = _rows(manager)
    row_height = rows[0].height()
    assert rows[1].height() == row_height
    assert rows[0].sizePolicy().verticalPolicy() == QSizePolicy.Policy.Maximum
    assert rows[1].y() - (rows[0].y() + rows[0].height()) <= 12
    manager.close()


def test_many_rows_scroll_inside_the_list_area(qapp):
    manager = _manager(qapp, height=700, rows=30)
    scroll = manager._scroll
    assert scroll.verticalScrollBar().maximum() > 0
    assert scroll.height() < 700
    manager.close()


def test_sizing_is_stable_with_no_rows(qapp):
    manager = _manager(qapp, rows=0)
    assert manager._empty.isVisibleTo(manager)
    assert _pos(manager._save, manager).y() < manager.height() // 2
    manager.close()
