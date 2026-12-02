"""Small, UI-independent models used by the shell and registered modules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtWidgets import QWidget


@dataclass(frozen=True, slots=True)
class NavigationEntry:
    key: str
    label: str
    icon: str = "•"
    description: str = ""
    # Empty group keeps the entry in the flat list; non-empty groups render a label above it.
    group: str = ""


PageFactory = Callable[["ModuleDefinition", NavigationEntry], QWidget]


@dataclass(frozen=True, slots=True)
class ModuleDefinition:
    key: str
    label: str
    icon: str
    navigation: tuple[NavigationEntry, ...]
    page_factory: PageFactory | None = None
    show_navigation: bool = True
    show_in_app_bar: bool = True

    def __post_init__(self) -> None:
        if not self.key.strip() or not self.label.strip():
            raise ValueError("A module must have a non-empty key and label.")
        if not self.navigation:
            raise ValueError(f"Module '{self.key}' must define at least one navigation entry.")
        keys = [entry.key for entry in self.navigation]
        if len(keys) != len(set(keys)):
            raise ValueError(f"Module '{self.key}' contains duplicate navigation keys.")
