"""Pure validation for the password manager draft. Qt-free so the rules are testable without a window.

Passwords are kept exactly as typed: Excel passwords may contain spaces, so nothing is trimmed.
Messages never include a password value.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

def empty_message(position: int) -> str:
    """`position` is 1-based, matching the row number shown in the editor."""
    return f"Password {position} cannot be empty."


def duplicate_message(position: int, first: int) -> str:
    return f"Password {position} matches Password {first}."


@dataclass(frozen=True, slots=True)
class RowError:
    row: int
    message: str


def validate_draft(passwords: Sequence[str]) -> tuple[RowError, ...]:
    """Return one error per offending row, in row order. Empty input is valid (no passwords configured)."""
    errors: list[RowError] = []
    first_seen: dict[str, int] = {}
    for index, password in enumerate(passwords):
        if password == "":
            errors.append(RowError(index, empty_message(index + 1)))
            continue
        if password in first_seen:
            errors.append(RowError(index, duplicate_message(index + 1, first_seen[password] + 1)))
            continue
        first_seen[password] = index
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
