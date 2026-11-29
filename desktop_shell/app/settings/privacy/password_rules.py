"""Pure validation for the password manager draft. Qt-free so the rules are testable without a window.

Passwords are kept exactly as typed: Excel passwords may contain spaces, so nothing is trimmed.
Messages never include a password value.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

EMPTY_MESSAGE = "Password cannot be empty."
DUPLICATE_MESSAGE = "This password already exists."


@dataclass(frozen=True, slots=True)
class RowError:
    row: int
    message: str


def validate_draft(passwords: Sequence[str]) -> tuple[RowError, ...]:
    """Return one error per offending row, in row order. Empty input is valid (no passwords configured)."""
    errors: list[RowError] = []
    seen: set[str] = set()
    for index, password in enumerate(passwords):
        if password == "":
            errors.append(RowError(index, EMPTY_MESSAGE))
            continue
        if password in seen:
            errors.append(RowError(index, DUPLICATE_MESSAGE))
            continue
        seen.add(password)
    return tuple(errors)


def move_index(count: int, index: int, direction: int) -> int | None:
    """Return the target index for a move, or None when the move is not allowed."""
    target = index + direction
    if index < 0 or index >= count or target < 0 or target >= count:
        return None
    return target


def can_move_up(index: int) -> bool:
    return index > 0


def can_move_down(index: int, count: int) -> bool:
    return index < count - 1
