---
name: autohub-shell-skill
description: >
  Guides work on the AutoHub desktop shell (PySide6): frameless main window, title bar with
  history and search, app bar module switcher, navigation panel, content area, keyboard
  shortcuts, theme switching, and module registration. Use when adding or changing a module,
  navigation entry, shell widget, shortcut, or theme, or when writing pytest-qt tests for the
  shell. Triggers on: "AutoHub shell", "main window", "app bar", "navigation panel", "module registry",
  "ModuleDefinition", "NavigationEntry", "shortcut", "theme", "desktop_shell".
languages:
  - Python
category: unit-testing
license: MIT
metadata:
  author: AutoHub
  version: "1.0"
---

# AutoHub Shell Skill

You maintain the reusable desktop shell in `desktop_shell/`. The shell knows nothing about
Excel or business data. It only hosts modules, each of which supplies pages.

## Key files

| Concern | File |
|---|---|
| Entry point, module registration | `desktop_shell/main.py` |
| Frameless window, layout, navigation wiring | `desktop_shell/app/main_window.py` |
| Module and navigation models | `desktop_shell/app/models.py` |
| Ordered module registry | `desktop_shell/app/modules/registry.py` |
| Back/forward history | `desktop_shell/app/navigation_history.py` |
| Title bar (history, centered search, More (...) button, window buttons) | `desktop_shell/app/shell/title_bar.py` |
| More (...) menu with the Settings entry | `desktop_shell/app/shell/more_menu.py` |
| Account button and account flyout (avatar, identity rows, View account) | `desktop_shell/app/shell/account_widgets.py` |
| Account lookup controller (session-scoped, non-blocking) | `desktop_shell/app/identity/account_controller.py` |
| Identity service, resolver, models, view model | `desktop_shell/app/identity/{service,resolver,models,view_model}.py` |
| Windows account names and read-only ADSI reader | `desktop_shell/app/identity/{windows_account,directory}.py` |
| Allowlisted Windows Settings URIs | `desktop_shell/app/core/trusted_uri.py` |
| Module switcher (icons, labels, Ctrl+1..9 hints) | `desktop_shell/app/shell/app_bar.py` |
| Secondary navigation list | `desktop_shell/app/shell/navigation_panel.py` |
| Page host and search forwarding | `desktop_shell/app/shell/content_area.py` |
| Shortcuts | `desktop_shell/app/shell/shortcut_manager.py` |
| Resize on frameless edges | `desktop_shell/app/shell/edge_resizer.py` |
| System tray icon (one icon: Open, Exit) | `desktop_shell/app/shell/tray.py` |
| Close policy, tray restore, explicit exit | `desktop_shell/app/main_window.py` (`closeEvent`, `restore_from_tray`, `request_exit`) |
| Content-open policy | `desktop_shell/app/core/content_open.py` |
| Themes, tokens, QSS, icons | `desktop_shell/app/theme/{manager,tokens,qss,icons}.py` |
| Demo modules and generic overview page | `desktop_shell/app/modules/{demo_modules,pages}.py` |

## Module contract

A feature is a `ModuleDefinition` with:
- `key`, `label`, `icon` (icon names come from `app.theme.icons`)
- `navigation`: a tuple of `NavigationEntry(key, label, icon)`
- `page_factory(module, entry) -> QWidget`, which builds the page for one navigation key
- optional `show_navigation=False` (Settings hides the navigation panel)
- optional `show_in_app_bar` (default `True`; Settings sets `False`)

`show_in_app_bar` is a module-level flag, not a per-page one:
- `True`: `MainWindow` adds the module to the AppBar when it is registered. It takes the next Ctrl+1..9 slot.
- `False`: the module stays registered and routable through `select_module`, `open_settings()`, or history. It has no AppBar button and takes no Ctrl+N slot.

The shell calls `MainWindow.register_module` and `select_module(key)`. Navigation is recorded
as `(module_key, navigation_key)` locations in `NavigationHistory`.

Rules:
1. Register modules in `main.py`. Keep Settings registered last. It has `show_in_app_bar=False`, so it is not an AppBar button.
2. Create feature sessions once per module build, not per navigation. The Test module does this
   for ECU Info, System Matrix, HW Info, KoM Info, and MasterSheet.
3. Search goes through `set_search_query` on pages. `ContentArea` forwards the title bar's
   `searchChanged` signal to the current page.
4. Shortcuts are registered by name. Duplicate names raise `ValueError`. Ctrl+1..9 select the AppBar module
   in that position and are ignored while a `QLineEdit` or `QTextEdit` has focus. A slot past the last AppBar
   module does nothing, and slots are not reassigned to fill a hidden module's place. Ctrl+5 is a no-op while
   the AppBar has four modules. Ctrl+, opens Settings through `open_settings()` and is not blocked by text focus.
5. Theme changes go through `ThemeManager.apply(app, name)`. Never hardcode colors. Read them from
   `ThemeManager.tokens(...)` or the QSS in `theme/qss.py`.
6. `MainWindow` raises `ValueError` when no module is registered.

## Settings entry and the More menu

Settings is a registered module with `show_navigation=False` and `show_in_app_bar=False`. It is hidden
from the AppBar, not removed from the registry. Two entry points share one route:

```text
TitleBar: [pinButton] [moreButton] [other controls]
├─ pinButton (pin glyph in accent colour, 32 px, hidden unless always-on-top is on; tooltip
│  "Unpin window (Ctrl+Shift+T)", accessible name "Unpin window") → emits unpinRequested → MainWindow.set_always_on_top(False)
└─ moreButton ("More options", ellipsis icon, 32 px)
   └─ MoreMenu (one QMenu instance, target width 270 px or the content size hint if wider; `open_below()` computes the final position with
      `anchored_menu_position()` before one `popup()`: centre aligned under the button, 4 px gap below,
      clamped to the button's screen `availableGeometry()`, flipped above when there is no room below)
      ├─ Pin window on top (checkable, Ctrl+Shift+T, pin icon that turns accent while pinned)
      │  └─ MainWindow.toggle_always_on_top()
      └─ Settings action (gear icon, Ctrl+,)
         └─ MainWindow.open_settings()
```

- `open_settings()` is the only Settings navigation. Do not add a second implementation. It returns early
  when Settings is already current; otherwise it calls `_show("settings", None, record=True)` and then
  `SettingsPage.open_default()`, so every external entry lands on General.
- External Settings entry: More > Settings, Ctrl+,, and `MainWindow.open_settings()` all land on General.
  Internal Settings navigation (General, Appearance, Privacy) is user-driven and is not reset.
  Back returns to the previous shell module and page through `NavigationHistory`; Settings sections are
  not recorded there.
- Ctrl+, is a native `QAction` shortcut on the Settings action, added to `MainWindow` as well as the menu,
  because a QAction shortcut inside a closed QMenu is inactive. Do not also register `Ctrl+,` with
  `ShortcutManager`: a key bound twice is ambiguous and neither binding fires.
- Ctrl+Shift+T is a native `QAction` shortcut on the pin action, added to `MainWindow` the same way. It
  is not in `ShortcutManager`.
- The pin action and its shortcut both call `MainWindow.toggle_always_on_top()`. This is the single toggle
  path. `MainWindow` is the only owner of the pin state. `set_always_on_top(enabled)` returns early when the
  value is unchanged, otherwise it stores the state, emits `alwaysOnTopChanged(bool)`, and applies the flag
  only when the window is not minimized.
- `alwaysOnTopChanged` drives `TitleBar.set_pinned`, which checks the More action and shows or hides the
  pin button. `TitleBar` and `MoreMenu` hold no pin state of their own; do not add `_pinned` flags to them.
- The pin button sits before More, is hidden with `setVisible`, and is never recreated, so hiding it leaves
  no blank gap. Clicking it unpins and hides it at once. Its hover uses the subtle history-button style.
- Windows: the pin changes only the Z-order of the existing HWND. `app/shell/always_on_top.py` calls
  `user32.SetWindowPos` with `HWND_TOPMOST` or `HWND_NOTOPMOST` and `SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE`.
  It never calls `setWindowFlags`, `hide`, `show`, `setGeometry`, or `activateWindow` for the pin, so the window
  stays visible and the handle is not recreated. A failed call raises `AlwaysOnTopError`; the logical state and
  the pin indicator keep their previous values.
- Other platforms: the Qt `Qt.WindowStaysOnTopHint` fallback. `setWindowFlags` recreates the native handle, so that path
  captures visibility, maximized state, and `normalGeometry()` and restores them afterwards.
- Tests replace the native backend with `tests/always_on_top_fakes.py` through an autouse fixture in `tests/conftest.py`.
  Use `is_window_always_on_top(window)`, not `windowFlags()`, to read the pin state.
  first and restores them afterwards. A `changeEvent` restore from minimized re-applies the pending flag.
- Persistence: session-only, by decision. `SettingsStore` backs the Settings page, and a pin that restores
  on launch with no matching Settings control could leave the window stuck on top. Revisit only if a
  Settings control for it is added.
- The pin item has no icon. A checkable action with an icon draws a frame, not a check mark.
- Back restores the previous `(module_key, navigation_key)` through `NavigationHistory`. `_restore` uses
  `record=False`, so Back does not add an entry. Examples:
  - Test > ECU Info, then More > Settings, then Back returns to Test > ECU Info.
  - Test > MasterSheet, then Ctrl+, , then Back returns to Test > MasterSheet.
- `ContentArea` caches pages per module and navigation entry, so reopening Settings reuses the same page.
- While Settings is shown, no AppBar button is selected. `AppBar.select_module` clears the selection for
  keys that are not in the bar.

## Account button and flyout

The title bar has a circular account button between More (...) and the window buttons. It is
`AccountButton` (objectName `accountButton`, 32 px, tooltip "Account", accessible name "Open account
information", pointing-hand cursor, StrongFocus). It toggles `AccountFlyout`, a `Qt.Popup` (width 320 px, 16 px
padding) that shows the avatar, organization, display name, email, DOMAIN\username, and a "View account" link.

- The flyout is attached with `AccountFlyout.show_attached(title_bar, window)`, which computes the position
  with `flyout_position()` before `show()`. X is the MainWindow right edge (`window.geometry().right() + 1 - width`),
  so the flyout's right border overlays the window's 1 px border. Y is the title bar's global bottom minus
  `window_border_width`, so the flyout's top border overlays the title bar's bottom line (no gap). Both axes clamp
  to `screen().availableGeometry()`. The position does not depend on the Account button, `QCursor`, or Pin state.
  Rows with no value are hidden. The account row is hidden when it repeats the email. Single-line values elide to
  the flyout width with the full value in the tooltip.
- The account button and More are mutually exclusive: opening one closes the other. Escape and outside click
  dismiss the flyout. `hideEvent` emits `closed`, which clears the button's open state.
- "View account" closes the flyout and calls `open_trusted_uri(ACCOUNT_INFO_URI)`, which opens only
  `ms-settings:yourinfo`. Any other URI is refused and logged as `shell.uri_refused`.
- Identity is read-only and comes from `WindowsCurrentUserIdentityService`, injected through
  `MainWindow(identity_source=...)`. `main.py` passes the real service. Tests pass a fake, so they never touch AD.
- `AccountController` shows the local Windows account at once, with no directory call. On the first `showEvent`
  it starts one background lookup through `OfficeJobRunner(requires_com=True)`. The result is cached for the
  session. The lookup has a 15 s bound and the photo has 10 s. A timeout invalidates the job and applies the
  local fallback with a notice. A late result is dropped. A photo is requested only when a distinguished name exists.
- Privacy: no groups, manager, phone, token, or password are read. Identity dataclasses have a redacted `repr`.
  Logs carry only event names and warning codes (logger `autohub.identity`). Nothing is written to QSettings,
  and no photo is saved to disk.
- The account button is never a substitute for sign-out or switch-account. Those are out of scope.

## Keep-running, tray, and exit

When General > `On close, keep the application running` is ON, `MainWindow.closeEvent` owns the close policy:

```text
closeEvent(event)
├─ explicit exit (_explicit_exit) OR keep-running OFF OR no usable tray
│  └─ hide tray icon, event.accept()        -> normal shutdown
└─ otherwise
   └─ event.ignore(), hide(), on_hidden_to_tray()   -> MainWindow stays in memory; process keeps running
```

- The rule lives only in `MainWindow.closeEvent`. Pages and modules do not intercept close.
- `_keep_running_active()` requires a usable tray. Without one, the close exits normally so the app is never
  left with no way back.
- `TrayController` (`app/shell/tray.py`) owns the single `QSystemTrayIcon`, created once in `MainWindow.__init__`
  when `tray_icon` is passed. `refresh_tray()` shows or hides that same icon. Nothing creates a second icon.
- A left click or double click on the icon calls `restore_from_tray()`. It clears the minimized bit, calls
  `show()`, `raise_()`, and `activateWindow()`. The same window is reused, so module, page, history, geometry,
  and pin state survive.
- The tray context menu has `Open` and `Quit AutoHub`, separated by one line. Quit calls `request_exit()`, which sets
  `_explicit_exit` before `close()`. `closeEvent` then accepts the close, so the explicit path never reaches
  the hide-to-tray branch.
- The tray tip appears once: `main.py` checks `keep_running_notice_shown`, shows the notice, and stores the flag.
- Auto-start is configured in Settings, not here. See the settings skill.
- Office background jobs follow the lifecycle above. Hide-to-tray leaves them running. `request_exit()` calls
  `shutdown_office_jobs(3000)`, which cancels at checkpoints and waits a bounded time, so a blocked Office call cannot
  hold the process open. See the office-core skill, Background jobs.

## Known limitations

- The shell does not intercept leaving Settings. A dirty Privacy child page is protected only by its own
  page-level guard in `settings/privacy/privacy_page.py`. The More menu and Ctrl+, do not change this.
- Back restores the location only. The shell captures no other state; the restored page is the cached widget
  instance in whatever state it was left.
- Qt lazily creates hidden popup containers, for example for the Appearance theme combo box. They are hidden
  and are not Settings windows. The tests check visible top-level windows only.
- Outside-click and More-while-open dismissal depend on native popup grabs that the offscreen Qt platform does
  not simulate. They are manual Windows checks (see the playbook). Do not replace `QMenu` with a fake popup to
  automate them.
- The tray is not reliably available offscreen. `test_main_window_keep_running.py` forces `TrayController.is_available`
  on or off. Real tray visibility, balloon tips, and sign-in behavior are manual Windows checks.
- Account flyout outside-click dismissal and focus return after Escape are manual Windows checks. The offscreen tests
  do not simulate popup grabs.
- ADSI calls have no per-call timeout. The controller bounds the lookup, so a stalled directory leaves the local view in place.
- Long single-line values in the flyout are elided (ElideRight) with the full value in the tooltip. The notice still wraps. Profile photo comes only from `thumbnailPhoto`.
- Avatar colors are re-rendered only when the flyout is shown, so a theme change applies on next open.
- `desktop_shell/app/shell/more_menu.py` keeps a private `_themed_icon` that duplicates `theme.icons.themed_icon`. It is left in place on purpose.
- `ContentOpenMode.NEW_WINDOW` is stored and reported, but no content flow routes to a separate window yet.
  Do not claim new-window support until a flow calls `ContentOpenPolicy.resolve(supports_new_window=True)` and
  has its own tests.

## Workflow: add a navigation entry to an existing module

1. Add a `NavigationEntry` in the module definition.
2. Handle its key in `page_factory`. Do not fall through to the wrong page.
3. Add a test that checks the key resolves to the expected widget type. Follow the Qt setup in
   `desktop_shell/tests/test_overview_layout.py` (module-scoped `qapp` fixture, `page.show()`,
   `qapp.processEvents()`).
4. Run `python -m pytest tests -k overview -q` from `desktop_shell/` (`pytest.ini` lives there).

## Workflow: add a new module

1. Create `app/<feature>/module.py` with `build_<feature>_module(...)` returning a `ModuleDefinition`.
2. Register it in `main.py` with `registry.register(...)`.
3. Use existing icons. Add a new icon only in `theme/icons.py`.
4. Add a window-level test that builds `MainWindow` with the registry and asserts the module
   appears in the app bar. For `show_in_app_bar=False`, assert it is absent from the AppBar and still routable.

## Testing notes

- `desktop_shell/tests/test_settings_more_menu.py` covers the More menu, `open_settings()`, Ctrl+, , Back restore,
  the Ctrl+5 no-op, and the Settings AppBar exclusion, using the real `MainWindow`.

- `desktop_shell/tests/conftest.py` provides `make_workbook` and `make_encrypted` (temporary
  workbooks). It does not provide Qt fixtures; each Qt test creates its own `QApplication`.
- `main.py` registers demo modules first, then Test, then Settings. Keep that order.
- `test_main_window_keep_running.py` covers close policy, restore, explicit exit, the single tray icon,
  repeated cycles, page identity, and Pin synchronization.
- Account tests: `test_identity_resolver.py`, `test_identity_service.py`, `test_identity_directory.py` (ADSI with a
  monkeypatched `_win32_client`), `test_account_controller.py` (fake source, bounded waits), `test_trusted_uri.py`,
  and `test_account_ui.py` (button, flyout rows, Escape, window-edge flyout geometry, title bar order, one lookup on show).
  None of them use real AD.
- Outside-click and More-toggle dismissal are not automated. Check them manually on Windows (see the playbook).

## Reference

See [reference/playbook.md](reference/playbook.md) for debugging steps and the failure table.
