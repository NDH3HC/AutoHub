"""Line icons painted with QPainter so their color follows the active theme."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

GRID_SIZE = 24.0
Shape = tuple[Any, ...]


def _star_points() -> tuple[tuple[float, float], ...]:
    points: list[tuple[float, float]] = []
    for index in range(11):
        radius = 9.0 if index % 2 == 0 else 4.0
        angle = -math.pi / 2 + index * math.pi / 5
        points.append((12 + radius * math.cos(angle), 12 + radius * math.sin(angle)))
    return tuple(points)


_STAR = _star_points()

SHAPES: dict[str, tuple[Shape, ...]] = {
    "app": (("poly", ((12, 3), (21, 12), (12, 21), (3, 12), (12, 3))),),
    "sidebar": (("rect", 3, 4, 18, 16), ("line", (9, 4), (9, 20))),
    "back": (("poly", ((15, 5), (8, 12), (15, 19))),),
    "forward": (("poly", ((9, 5), (16, 12), (9, 19))),),
    "minimize": (("line", (5, 12), (19, 12)),),
    "maximize": (("rect", 5, 5, 14, 14),),
    "restore": (("rect", 8, 4, 12, 12), ("rect", 4, 8, 12, 12)),
    "close": (("line", (6, 6), (18, 18)), ("line", (18, 6), (6, 18))),
    "search": (("circle", 10.5, 10.5, 6), ("line", (15, 15), (20, 20))),
    "more": (("circle", 5, 12, 1), ("circle", 12, 12, 1), ("circle", 19, 12, 1)),
    "home": (("poly", ((4, 11), (12, 4), (20, 11))), ("poly", ((6, 10), (6, 20), (18, 20), (18, 10)))),
    "compare": (
        ("line", (4, 8), (20, 8)),
        ("poly", ((16, 4), (20, 8), (16, 12))),
        ("line", (20, 16), (4, 16)),
        ("poly", ((8, 12), (4, 16), (8, 20))),
    ),
    "flow": (
        ("circle", 5, 6, 2.5),
        ("circle", 19, 6, 2.5),
        ("circle", 12, 18, 2.5),
        ("line", (7.5, 6), (16.5, 6)),
        ("line", (6, 8), (10.5, 15.5)),
        ("line", (18, 8), (13.5, 15.5)),
    ),
    "test": (("circle", 12, 12, 9), ("poly", ((7.5, 12), (10.5, 15), (16.5, 9)))),
    "settings": (("circle", 12, 12, 3.5), ("circle", 12, 12, 8)),
    "general": (("line", (4, 7), (20, 7)), ("circle", 9, 7, 2), ("line", (4, 17), (20, 17)), ("circle", 15, 17, 2)),
    "theme": (("circle", 12, 12, 8), ("poly", ((12, 4), (12, 20), (12, 4))),),
    "appbar": (("rect", 4, 4, 6, 6), ("rect", 14, 4, 6, 6), ("rect", 4, 14, 6, 6), ("rect", 14, 14, 6, 6)),
    "bell": (("poly", ((6, 16), (6, 10), (12, 5), (18, 10), (18, 16), (6, 16))), ("line", (4, 16), (20, 16))),
    "lock": (("rect", 6, 11, 12, 9), ("poly", ((8, 11), (8, 8), (16, 8), (16, 11)))),
    "eye": (("poly", ((2, 12), (7, 6), (17, 6), (22, 12), (17, 18), (7, 18), (2, 12))), ("circle", 12, 12, 3)),
    "arrow_up": (("line", (12, 19), (12, 5)), ("poly", ((6, 11), (12, 5), (18, 11)))),
    "arrow_down": (("line", (12, 5), (12, 19)), ("poly", ((6, 13), (12, 19), (18, 13)))),
    "device": (("rect", 4, 5, 16, 11), ("line", (8, 20), (16, 20))),
    "phone": (("rect", 7, 3, 10, 18),),
    "file": (("poly", ((7, 3), (14, 3), (18, 7), (18, 21), (7, 21), (7, 3))),),
    "shield": (("poly", ((12, 3), (19, 6), (19, 12), (12, 21), (5, 12), (5, 6), (12, 3))),),
    "mic": (("rect", 9, 3, 6, 11), ("poly", ((6, 11), (6, 13), (18, 13), (18, 11)))),
    "face": (("circle", 12, 12, 9), ("circle", 9, 10, 1), ("circle", 15, 10, 1)),
    "clock": (("circle", 12, 12, 9), ("poly", ((12, 7), (12, 12), (15, 14)))),
    "star": (("poly", _STAR),),
    "pin": (("poly", ((9, 3), (15, 3), (15, 11), (18, 14), (6, 14), (9, 11), (9, 3))), ("line", (12, 14), (12, 21))),
    "list": (
        ("line", (8, 7), (20, 7)),
        ("line", (8, 12), (20, 12)),
        ("line", (8, 17), (20, 17)),
        ("circle", 4.5, 7, 0.8),
        ("circle", 4.5, 12, 0.8),
        ("circle", 4.5, 17, 0.8),
    ),
    "play": (("poly", ((8, 5), (19, 12), (8, 19), (8, 5))),),
    "chart": (("line", (6, 18), (6, 12)), ("line", (12, 18), (12, 6)), ("line", (18, 18), (18, 10))),
    "info": (("circle", 12, 12, 9), ("line", (12, 11), (12, 17)), ("circle", 12, 7.5, 0.6)),
    "fallback": (("rect", 4, 4, 16, 16),),
    "account": (
        ("circle", 12, 8, 4),
        ("poly", ((5, 20), (5, 17), (8, 13.5), (16, 13.5), (19, 17), (19, 20))),
    ),
    "external": (
        ("poly", ((14, 4), (20, 4), (20, 10))),
        ("line", (20, 4), (11, 13)),
        ("poly", ((17, 14), (17, 20), (4, 20), (4, 7), (10, 7))),
    ),
}


def draw_icon(painter: QPainter, rect: QRectF, name: str, color: QColor) -> None:
    scale = min(rect.width(), rect.height()) / GRID_SIZE
    left = rect.left() + (rect.width() - GRID_SIZE * scale) / 2
    top = rect.top() + (rect.height() - GRID_SIZE * scale) / 2

    def at(x: float, y: float) -> QPointF:
        return QPointF(left + x * scale, top + y * scale)

    pen = QPen(color, max(1.0, 2.0 * scale))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for shape in SHAPES.get(name, SHAPES["fallback"]):
        _draw_shape(painter, shape, at, scale)
    painter.restore()


def themed_icon(name: str, color: QColor, size: int = 16) -> QIcon:
    """Renders a named line icon into a QIcon for menus and buttons that take a QIcon."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    draw_icon(painter, QRectF(0, 0, size, size), name, color)
    painter.end()
    return QIcon(pixmap)


def _draw_shape(
    painter: QPainter,
    shape: Shape,
    at: Callable[[float, float], QPointF],
    scale: float,
) -> None:
    kind, *args = shape
    if kind == "line":
        painter.drawLine(at(*args[0]), at(*args[1]))
    elif kind == "poly":
        points = args[0]
        path = QPainterPath(at(*points[0]))
        for x, y in points[1:]:
            path.lineTo(at(x, y))
        painter.drawPath(path)
    elif kind == "rect":
        x, y, width, height = args
        painter.drawRect(QRectF(at(x, y), at(x + width, y + height)))
    elif kind == "circle":
        x, y, radius = args
        painter.drawEllipse(at(x, y), radius * scale, radius * scale)
