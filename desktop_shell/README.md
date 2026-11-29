# Studio Workspace shell

A small frameless PySide6 desktop shell with a reusable title bar, module app bar, contextual navigation, pluggable content pages, and centralized dark/light themes. The bundled Home, Comparison, WebFlow, Test, and Settings modules are UI-only examples.

## Run

Install Python 3.10+ and the dependencies, then launch from this directory:

```powershell
python -m pip install -r requirements.txt
python main.py
```

## Layout

- `app/shell/` — title bar, search box, app bar, navigation panel, and content host.
- `app/modules/` — the module registry, metadata-only demo modules, and reusable landing page.
- `app/theme/` — global QSS palettes and `ThemeManager`.
- `app/models.py` — module and navigation metadata contracts.
- `main.py` — app bootstrap and initial module registration.

## Add a module

Create a `ModuleDefinition` with at least one `NavigationEntry`, then register it before showing the window:

```python
from app.models import ModuleDefinition, NavigationEntry

window.register_module(
    ModuleDefinition(
        key="reports",
        label="Reports",
        icon="▤",
        navigation=(
            NavigationEntry("overview", "Overview", "▤", "Review report summaries."),
            NavigationEntry("exports", "Exports", "⇩", "Manage generated exports."),
        ),
    )
)
```

The shell automatically adds the module to the app bar and builds its navigation. To render a custom page, pass `page_factory=lambda module, entry: YourPage(module, entry)` to `ModuleDefinition`; the factory should return a `QWidget`. Otherwise, the generic `ModulePage` is used.

The search box filters the active generic overview cards. A custom page can optionally implement `set_search_query(query: str)`; the content host calls it whenever the search text changes or that page becomes active.
