"""Ordered registry for modules available in the application shell."""

from __future__ import annotations

from app.models import ModuleDefinition


class ModuleRegistry:
    def __init__(self) -> None:
        self._modules: dict[str, ModuleDefinition] = {}

    def register(self, module: ModuleDefinition) -> None:
        if module.key in self._modules:
            raise ValueError(f"Module '{module.key}' is already registered.")
        self._modules[module.key] = module

    def get(self, key: str) -> ModuleDefinition:
        try:
            return self._modules[key]
        except KeyError as error:
            raise KeyError(f"No module registered with key '{key}'.") from error

    def all(self) -> tuple[ModuleDefinition, ...]:
        return tuple(self._modules.values())

    def __contains__(self, key: str) -> bool:
        return key in self._modules

    def __len__(self) -> int:
        return len(self._modules)
