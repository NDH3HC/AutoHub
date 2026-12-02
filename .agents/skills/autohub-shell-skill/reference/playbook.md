# AutoHub Shell Playbook

## Run

```powershell
cd desktop_shell
python main.py
python -m pytest tests -k "overview or theme or layout" -q
```

## Debugging

| Symptom | Likely cause | Check |
|---|---|---|
| `ValueError: Register at least one module` | `MainWindow` built with an empty registry | `main.py` registration order and `create_demo_modules()` output |
| `ValueError: Shortcut '...' is already registered` | Same shortcut name registered twice | `ShortcutManager.register` callers |
| Ctrl+N does nothing | A text input has focus | `_text_input_focused()` in `shortcut_manager.py` |
| Module missing from app bar | `register_module` not called, or key duplicated, or `show_in_app_bar=False` | `ModuleRegistry.register`, `AppBar.add_module`, and the module's `show_in_app_bar` |
| Page shows the wrong view | `page_factory` falls through to the default branch | Branch order in `build_test_module` |
| Search text not reaching a page | Page does not implement `set_search_query` | `ContentArea.set_search_query` |
| Back/forward does nothing | Only one location recorded | `NavigationHistory` and `MainWindow._show(record=True)` |
| Window corners look square or clipped | Maximized state not propagated | `MainWindow.changeEvent` and `RoundedRootFrame.set_maximized` |
| Theme colors wrong after switch | Hardcoded color instead of tokens | `theme/tokens.py` and `theme/qss.py` |
| Settings toggles not persisted | `SettingsStore` setter not called | `settings/store.py` (QSettings keys `appbar/*`, `appearance/theme`) |
| Settings missing from the AppBar | Expected: Settings sets `show_in_app_bar=False` | `desktop_shell/app/settings/module.py` |
| More (...) button missing, or a second menu appears | `TitleBar._more` or `MoreMenu` created more than once | `desktop_shell/app/shell/title_bar.py` and `more_menu.py` |
| More > Settings and Ctrl+, behave differently | One path bypasses `open_settings()` | `TitleBar.settingsRequested` wiring and `_connect_signals` in `main_window.py` |
| Ctrl+, does nothing | Settings QAction not added to `MainWindow`, or a duplicate `Ctrl+,` binding exists | `MoreMenu` settings action and `addAction` calls in `main_window.py`; grep for `"Ctrl+,"` |
| Ctrl+Shift+T does nothing, or fires twice | Pin action missing from `MainWindow`, or a second binding for the same key | `MoreMenu.PIN_SHORTCUT` and `_connect_signals` in `main_window.py` |
| Pin check mark out of sync with the window | Menu state set without `set_always_on_top`, or the `alwaysOnTopChanged` connection is missing | `MainWindow.set_always_on_top`, `_connect_signals`, and `TitleBar.set_pinned` |
| Pin indicator visible after unpin, or missing while pinned | `set_pinned` not wired to `alwaysOnTopChanged`, or `unpinRequested` not connected | `_connect_signals` in `main_window.py` and `TitleBar._pin_button` |
| Pin indicator leaves a blank gap or a duplicate pin button appears | Button recreated or inserted more than once instead of `setVisible` | `TitleBar.__init__` (`pinButton`) |
| Whole window flashes or closes/reopens on pin toggle | A Windows pin path calls `setWindowFlags` or `hide`/`show` | `app/shell/always_on_top.py` must use `SetWindowPos` only on Windows |
| Window loses maximized or geometry after pin toggle (non-Windows) | Qt fallback `setWindowFlags` without the restore | `app/shell/always_on_top.py` `_set_qt_flag` |
| Pinned window restores on top while minimized | Flag applied while minimized | `set_always_on_top` skips minimized; `changeEvent` re-applies on restore |
| Back from Settings goes to the wrong page | `_show(record=...)` or `NavigationHistory.visit` de-duplication | `MainWindow.open_settings`, `_restore`, `navigation_history.py` |
| Settings opens on Appearance, Privacy, or a password child instead of General | `open_default()` not reached, or `DEFAULT_SECTION` changed | `MainWindow.open_settings` and `settings/module.py` (`DEFAULT_SECTION`) |
| Ctrl+5 does nothing | Expected while the AppBar has four modules | `_activate_slot` in `shortcut_manager.py` |
| X quits instead of hiding | Keep-running OFF, or no usable tray | `General > System` checkbox; `MainWindow._keep_running_active()` |
| X hides but no tray icon | Tray unavailable, or `refresh_tray()` not run after the preference changed | `TrayController.is_available()` and `on_keep_running_changed` in `main.py` |
| Two tray icons appear | A second `TrayController` was created | Only `MainWindow.__init__` creates one; grep for `TrayController(` |
| Tray Exit hides to tray again | Explicit exit flag not set before `close()` | `MainWindow.request_exit` must set `_explicit_exit` first |
| Tray restore shows a different page | `restore_from_tray` navigated or the window was recreated | It must only call `show`, `raise_`, and `activateWindow` |
| Pin lost after tray restore | Native topmost not reasserted on restore | `MainWindow.restore_from_tray` calls `_reconcile_always_on_top` |
| Account button missing or in the wrong place | `TitleBar` layout order changed | `TitleBar.__init__`: the account button must sit after `moreButton` and before the window buttons |
| Account flyout shows "Windows account" and no directory details | Lookup failed or timed out (expected fallback with a notice) | `identity.directory_failed` or `identity.fallback` in the `autohub.identity` log; `AccountController` timeouts and `_UNAVAILABLE_VIEW` |
| Account flyout never updates after the first open | Lookup ran once and the result was cached (expected) | `AccountController.start()` runs once per session; a second `showEvent` must not start another job |
| Account lookup freezes the UI | Directory call moved off the worker, or `requires_com` dropped | `AccountController` must use `OfficeJobRunner.start(..., requires_com=True)`; `ADSystemInfo` and `GetObject` must run in the job |
| Flyout off-screen or not attached to the window edge | `flyout_position` input wrong, or `show_attached` not used | `flyout_position` in `account_widgets.py` and `AccountFlyout.show_attached` (window geometry, title bar bottom) |
| "View account" does nothing | URI not on the allowlist, or Windows check failed | `shell.uri_refused` or `shell.uri_open_failed` in the log; `core/trusted_uri.py` `_ALLOWED_URIS` |
| Account button stays pressed after the flyout closes | `closed` signal not connected, or `hideEvent` not emitting | `TitleBar._on_account_closed` and `AccountFlyout.hideEvent` |
| Identity values appear in a log or repr | A new log call or dataclass without redaction | Log only event names and warning codes; identity `__repr__` must stay redacted |

## Manual Windows smoke checks

These cannot run in offscreen Qt, which does not simulate native popup grabs. Run them on Windows
from `desktop_shell/` with `python main.py`:

1. Click the More (...) button. The menu opens below it with "Pin window on top" (Ctrl+Shift+T) and
   "Settings" (Ctrl+,). The menu is about 300 px wide, rows are 36-40 px high, and hover is subtle.
2. Click outside the menu. It closes.
3. Click More (...), then click More (...) again while the menu is open. It closes, and no second or
   stuck menu remains.
4. Click More (...), then Settings. Settings opens and the menu closes.
5. Pin ON: AutoHub stays above another app. Pin OFF: normal stacking returns.
6. Resize, toggle the pin twice, and check the geometry is stable. Maximize, toggle the pin, and check it
   stays maximized.
7. Minimize, choose the pin, then restore. The pin applies on restore.
8. Ctrl+Shift+T and Ctrl+, work from the keyboard.

Pin indicator checks:

A. Initial state: no pin indicator is visible in the title bar.
B. Enable the pin from More: the pin indicator appears before More, and the More item is checked.
C. Z-order: with another app in front, AutoHub stays above it while the pin is on.
D. Quick unpin: click the pin indicator. AutoHub returns to normal stacking, the indicator hides, and
   the window does not move or lose focus unexpectedly.
E. More sync after unpin: reopen More. The pin item is unchecked.
F. Ctrl+Shift+T on and off: the indicator and the More item stay in sync both ways.
G. Geometry: after several toggles, size and position are stable, and the title bar has no gap where the
   indicator hides.
H. Maximized: maximize, pin, then unpin with the indicator. The window stays maximized.

Width and row height depend on Segoe UI and cannot be checked offscreen; offscreen tests only assert minimums.
Do not replace `QMenu` with a fake popup to automate these checks.

## Manual Windows checks for the account flyout

Run from `desktop_shell/` on a domain-joined Windows machine, and once on a local account:

A. The account button is a circle between More and the window buttons, about 32 px, with a tooltip "Account".
B. Tab to the button and press Enter or Space. The flyout opens at the window's right edge under the title bar and the view-link receives focus.
C. Click outside the flyout. It closes. Click the button again to reopen it.
D. Press Escape in the flyout. It closes, and focus returns to the button.
E. Click More while the flyout is open. The flyout closes and More opens. Open the flyout while More is open. More closes.
F. Domain account: organization, display name, email, and DOMAIN\username show. Account rows do not repeat the email.
G. Local account: the notice states that directory details are unavailable. No blank rows appear.
H. Click "View account". Windows Settings opens on the "Your info" page.
I. Restart and reopen: the first open is local-first and updates to directory values after the lookup. No second lookup occurs.
J. Long email with no spaces: confirm whether it clips. This is a known limitation.

## Manual Windows checks for keep-running and tray

Run from `desktop_shell/` with the packaged build (`sys.frozen`) where auto-start is involved:

A. Keep-running ON, click X: the window disappears, the process and tray icon stay, and the first close shows
   the tip once.
B. Click the tray icon: the same window returns on the same page, with the same history and pin state.
C. Repeat close and restore 5 times: one tray icon, one window, and no duplicated pages.
D. Tray > Quit AutoHub: the process ends and the tray icon disappears.
E. Keep-running OFF, click X: the app exits normally.
F. Pin ON, close to tray, restore: still pinned, and the title-bar pin indicator matches.
G. Restart AutoHub: the keep-running and content-open preferences persist.

## Checklist before merging a shell change

- [ ] Module key, navigation keys, and icon names exist and are unique.
- [ ] No feature imports from another feature's pages.
- [ ] New shortcuts go through `ShortcutManager` with a unique name.
- [ ] Theme colors come from tokens.
- [ ] Settings stays `show_in_app_bar=False`; More (...) and Ctrl+, both call `open_settings()`.
- [ ] Pin-on-top changes go through `MainWindow.toggle_always_on_top()`; the pin is not persisted.
- [ ] Account lookup stays on the worker, is bounded, and logs only event names and warning codes.
- [ ] Identity values never reach QSettings, the repo, or a log line.
- [ ] Close policy stays in `MainWindow.closeEvent`; explicit exit sets `_explicit_exit` before `close()`.
- [ ] The tray icon is created only once, in `MainWindow.__init__`.
- [ ] `python -m pytest tests -q` passes from `desktop_shell/`.
