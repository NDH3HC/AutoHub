"""Edge hit-testing that restores native resizing for a frameless window."""

from __future__ import annotations

from PySide6.QtCore import QChildEvent, QEvent, QObject, Qt
from PySide6.QtGui import QCursor, QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget

from app.theme.tokens import METRICS


def _cursor_for(edges: Qt.Edge) -> Qt.CursorShape | None:
    horizontal = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
    vertical = bool(edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
    if horizontal and vertical:
        same_diagonal = bool(edges & Qt.Edge.LeftEdge) == bool(edges & Qt.Edge.TopEdge)
        return Qt.CursorShape.SizeFDiagCursor if same_diagonal else Qt.CursorShape.SizeBDiagCursor
    if horizontal:
        return Qt.CursorShape.SizeHorCursor
    if vertical:
        return Qt.CursorShape.SizeVerCursor
    return None


class EdgeResizer(QObject):
    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        app = QApplication.instance()
        if app is None:
            raise RuntimeError("EdgeResizer requires a running QApplication.")
        self._window = window
        self._cursor_is_custom = False
        window.setMouseTracking(True)
        for child in window.findChildren(QWidget):
            child.setMouseTracking(True)
        app.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not isinstance(watched, QWidget) or watched.window() is not self._window:
            return False
        if event.type() == QEvent.Type.ChildAdded and isinstance(event, QChildEvent):
            if isinstance(event.child(), QWidget):
                event.child().setMouseTracking(True)
            return False
        if self._window.isMaximized():
            return False
        if event.type() == QEvent.Type.MouseMove:
            self._update_cursor(self._edges_at_cursor())
        elif (
            event.type() == QEvent.Type.MouseButtonPress
            and isinstance(event, QMouseEvent)
            and event.button() == Qt.MouseButton.LeftButton
        ):
            edges = self._edges_at_cursor()
            handle = self._window.windowHandle()
            if edges and handle is not None:
                handle.startSystemResize(edges)
                return True
        return False

    def _edges_at_cursor(self) -> Qt.Edge:
        position = self._window.mapFromGlobal(QCursor.pos())
        rect = self._window.rect()
        margin = METRICS.resize_margin
        edges = Qt.Edge(0)
        if position.x() <= margin:
            edges |= Qt.Edge.LeftEdge
        elif position.x() >= rect.width() - margin:
            edges |= Qt.Edge.RightEdge
        if position.y() <= margin:
            edges |= Qt.Edge.TopEdge
        elif position.y() >= rect.height() - margin:
            edges |= Qt.Edge.BottomEdge
        return edges

    def _update_cursor(self, edges: Qt.Edge) -> None:
        shape = _cursor_for(edges)
        if shape is None:
            if self._cursor_is_custom:
                self._window.unsetCursor()
                self._cursor_is_custom = False
            return
        self._window.setCursor(shape)
        self._cursor_is_custom = True
