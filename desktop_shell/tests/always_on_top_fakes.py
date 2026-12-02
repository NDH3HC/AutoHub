"""In-memory stand-in for the native Z-order backend, so tests never call real SetWindowPos."""

from __future__ import annotations

from app.shell.always_on_top import AlwaysOnTopError


class FakeNativeZOrder:
    def __init__(self) -> None:
        self.topmost: dict[int, bool] = {}
        self.calls: list[tuple[int, bool]] = []
        self.fail_next = False

    def set_topmost(self, hwnd: int, enabled: bool) -> None:
        self.calls.append((hwnd, enabled))
        if self.fail_next:
            self.fail_next = False
            raise AlwaysOnTopError("fake native failure")
        self.topmost[hwnd] = enabled

    def is_topmost(self, hwnd: int) -> bool:
        return self.topmost.get(hwnd, False)
