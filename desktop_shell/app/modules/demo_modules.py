"""Demo modules that exercise the reusable shell; icons are names from app.theme.icons."""

from __future__ import annotations

from app.models import ModuleDefinition, NavigationEntry


def _views(*items: tuple[str, str, str]) -> tuple[NavigationEntry, ...]:
    return tuple(NavigationEntry(key=key, label=label, icon=icon) for key, label, icon in items)


def create_demo_modules() -> tuple[ModuleDefinition, ...]:
    return (
        ModuleDefinition(
            key="home",
            label="Home",
            icon="home",
            navigation=_views(("overview", "Overview", "home"), ("recent", "Recent", "clock"), ("favorites", "Favorites", "star")),
        ),
        ModuleDefinition(
            key="comparison",
            label="Comparison",
            icon="compare",
            navigation=_views(("overview", "Overview", "list"), ("projects", "Projects", "chart"), ("history", "History", "clock")),
        ),
        ModuleDefinition(
            key="webflow",
            label="WebFlow",
            icon="flow",
            navigation=_views(("overview", "Overview", "app"), ("flows", "Flows", "flow"), ("runs", "Runs", "play")),
        ),
    )
