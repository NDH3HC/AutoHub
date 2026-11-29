"""Session unlock for the Administrator tab. The password check is supplied by the Administrator store."""
from __future__ import annotations

from typing import Callable

from autohub.core.administrator_store import ADMINISTRATOR


class AdminAccess:
    """Unlock state for one application session; nothing is persisted here."""

    def __init__(self, verifier: Callable[[str], bool]):
        self._verifier = verifier
        self._unlocked = False

    @property
    def unlocked(self) -> bool:
        return self._unlocked

    def unlock(self, password: str) -> bool:
        if not self._unlocked:
            self._unlocked = bool(self._verifier(password))
        return self._unlocked

    def lock(self) -> None:
        self._unlocked = False


SESSION_ADMIN_ACCESS = AdminAccess(ADMINISTRATOR.unlock)
