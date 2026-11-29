"""Back and forward stacks for shell navigation locations."""

from __future__ import annotations

from typing import Generic, TypeVar

T = TypeVar("T")


class NavigationHistory(Generic[T]):
    def __init__(self) -> None:
        self._current: T | None = None
        self._back: list[T] = []
        self._forward: list[T] = []

    @property
    def can_go_back(self) -> bool:
        return bool(self._back)

    @property
    def can_go_forward(self) -> bool:
        return bool(self._forward)

    def visit(self, item: T) -> None:
        if item == self._current:
            return
        if self._current is not None:
            self._back.append(self._current)
        self._current = item
        self._forward.clear()

    def back(self) -> T | None:
        if not self._back or self._current is None:
            return None
        self._forward.append(self._current)
        self._current = self._back.pop()
        return self._current

    def forward(self) -> T | None:
        if not self._forward or self._current is None:
            return None
        self._back.append(self._current)
        self._current = self._forward.pop()
        return self._current
