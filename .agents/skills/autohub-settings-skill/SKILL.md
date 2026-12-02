---
name: autohub-settings-skill
description: >
  Guides work on the AutoHub Settings module: General and Appearance pages, the QSettings-backed
  SettingsStore, and the Privacy page that manages ordered Excel and PowerPoint workbook passwords in the
  Windows Credential Manager. Use when changing a setting, adding a Settings page or search entry,
  or touching password storage, password order, or the password manager dialog. Triggers on: "settings",
  "appearance", "privacy", "workbook password", "credential store", "password manager", "QSettings",
  "ConfiguredPasswordProvider", "SettingsStore".
languages:
  - Python
category: unit-testing
license: MIT
metadata:
  author: AutoHub
  version: "1.0"
---

# AutoHub Settings Skill

Settings is a shell module with `show_navigation=False` and `show_in_app_bar=False`. It is hidden from the AppBar but stays registered. Its pages sit in a sidebar. Secrets never go in
QSettings or logs. Only an opaque ID order list is stored there.

## Key files

| Concern | File |
|---|---|
| Module definition, search entries | `desktop_shell/app/settings/module.py` |
| More (...) menu with the Settings item | `desktop_shell/app/shell/more_menu.py` |
| Settings route (`open_settings`), Ctrl+, shortcut | `desktop_shell/app/main_window.py` |
| Sidebar, page host, General, Appearance | `desktop_shell/app/settings/pages.py` |
| Toggle, theme selector, cards, rows | `desktop_shell/app/settings/controls.py` |
| Preferences (QSettings keys) | `desktop_shell/app/settings/store.py` |
| General page: System card, content-open card | `desktop_shell/app/settings/pages.py` (`GeneralPage`) |
| Content-open radio selector | `desktop_shell/app/settings/controls.py` (`ContentOpenSelector`) |
| Windows per-user startup entry | `desktop_shell/app/core/autostart.py` |
| Content-open mode and policy | `desktop_shell/app/core/content_open.py` |
| Privacy page (one card per Office kind) | `desktop_shell/app/settings/privacy/privacy_page.py` |
| Lazy construction of Privacy | `desktop_shell/app/settings/privacy/lazy_privacy.py` |
| Password manager dialog | `desktop_shell/app/settings/privacy/excel_password_manager.py` |
| Draft load and commit | `desktop_shell/app/settings/privacy/password_draft.py` |
| Draft validation and move rules | `desktop_shell/app/settings/privacy/password_rules.py` |
| Store construction | `desktop_shell/app/settings/privacy/credentials.py` |
| Credential CRUD and order | `desktop_shell/app/core/security/credential_store.py` |
| Windows backend and QSettings order store | `desktop_shell/app/core/security/credential_backends.py` |
| Candidate providers for Office readers | `desktop_shell/app/core/security/excel_password_provider.py` |

## Preferences

`SettingsStore` wraps `QSettings`:

| Property | QSettings key | Default |
|---|---|---|
| `theme` | `appearance/theme` | `dark` (values: `system`, `light`, `dark`) |
| `show_app_names` | `appbar/show_names` | `False` |
| `auto_collapse_app_bar` | `appbar/auto_collapse` | `False` |
| `auto_start` | `general/auto_start` | `False` (last applied value; the Run entry is authoritative) |
| `keep_running_on_close` | `general/keep_running_on_close` | `False` |
| `keep_running_notice_shown` | `general/keep_running_notice_shown` | `False` (one-time tray tip) |
| `content_open_mode` | `general/content_open_mode` | `main_window` (values: `main_window`, `new_window`) |

Setting an unknown theme raises `ValueError`. Reading an unknown stored theme falls back to `dark`.

## General > System and content opening

- **System card:** `Auto-start AutoHub` and `On close, keep the application running`. Both checkboxes
  apply immediately. There is no Save button.
- **Auto-start source of truth:** the per-user Run value `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\AutoHub`.
  No admin rights and no HKLM writes. `AutoStartService` writes only that one value and never reads or
  deletes other Run values. On open, `GeneralPage` reads the OS state, corrects the stored preference when
  it disagrees, and shows a notice. The checkbox never shows Checked while the entry is missing.
- **Packaged only:** `AutoStartService.for_current_process()` is supported only when `sys.frozen` is set. From
  source (python.exe or pytest) the service is unsupported, the checkbox is disabled, and no entry is written.
  `validate_launch_target` also rejects python, pythonw, py, pyw, and pytest executables.
- **Content opening card:** a two-option `ContentOpenSelector` with mutually exclusive `Main window` and
  `New window` radio buttons. The default is `Main window`.
- **Policy:** `ContentOpenPolicy` (`app/core/content_open.py`) exposes `get_content_open_mode()` and
  `resolve(supports_new_window=...)`. `NEW_WINDOW` is returned only when a flow declares detached support.
  **No flow declares it yet, so `New window` is stored and reported but does not change any routing.** Add a
  real consumer before claiming new-window behavior.
- Search indexes only the five static labels in `general_search_entries()`. Never add setting values, paths,
  or registry data to the index.

## Password model

- Two stores share one class, `ExcelPasswordCredentialStore`, with different target prefixes:
  - Excel: `AutoHub/ExcelHandler/WorkbookPassword/`
  - PowerPoint: `AutoHub/PptxHandler/PresentationPassword/`
- Each password is one credential entry with a random hex ID. The order is a separate list of IDs.
- Order is user-defined. `reorder_excel_passwords` requires the exact same set of IDs.
- Validation: non-empty text, at most 1024 characters (`MAX_PASSWORD_LENGTH`).
- Errors are `CredentialStoreError` with messages that never include a password, length, or target.
- `ConfiguredPasswordProvider.get_password_candidates()` returns the ordered passwords for the readers.
  It fails loudly on an unreadable entry. `NoPasswordProvider` returns nothing.
- The ECU Info, System Matrix, and HW Info pages build their candidates from
  `build_excel_password_store()`. On `CredentialStoreError` or `ImportError` they continue with no
  candidates. The Excel test suite (`excel_pages.py`) also uses the provider. MasterSheet does not.

## Opening Settings

External entry (More > Settings, Ctrl+,, `MainWindow.open_settings()`) always opens **General**. The
Settings page instance is reused. `SettingsPage.open_default()` changes only the section, through
`show_section`, so a dirty Privacy child keeps its guard and stays open. `DEFAULT_SECTION` in
`app/settings/module.py` is the single source of the default.

- Internal navigation (General, Appearance, Privacy, search results) is user-driven and is not forced back to General.
- Back returns to the previous shell page. Settings sections are not recorded in `NavigationHistory`.

Users reach Settings in two ways. Both call `MainWindow.open_settings()`, so there is one route:

- More (...) button in the title bar, then the Settings item (`MoreMenu`).
- Ctrl+, (the `settings` shortcut).

`open_settings()` returns early when Settings is already current. Otherwise it records Settings as the new
location in `NavigationHistory`. The previous page moves onto the back stack, so Back returns to it. Do not add
a second route to Settings.

The shell does not intercept leaving Settings. A dirty Privacy child page is protected only by its own
page-level guard. The More menu and Ctrl+, do not change this. See the shell skill for the full architecture.

## Workflow: add a Settings page

1. Build the widget in `pages.py` or a new module, and subclass `QWidget`.
2. Register it in `build_settings_module` with `page.register_settings_page(key, title, icon, widget)`.
3. Add `SearchEntry` values through `register_search_entries` so search can find it.
4. If the page is heavy or needs credentials, wrap it in `LazyPrivacyPage` so the backend builds on
   first show.
5. Add a test next to the existing `test_privacy_*` or `test_password_manager_*` tests.

## Workflow: change password behavior

1. Put pure rules (validation, move, drafts) in `password_rules.py` or `password_draft.py`. Keep them Qt-free.
2. Keep the store API as the only write path. Do not write to the backend or QSettings from the UI.
3. Never log candidate values. Error text must stay generic.
4. Run `python -m pytest tests -k "credential or privacy or password" -q` from `desktop_shell/`.

## Testing notes

- `test_credential_store.py` uses in-memory fake backends and order stores. It must not touch the real
  Windows Credential Manager.
- `test_privacy_guards.py` checks the no-leak rules (status shows counts only).
- Layout and theme checks for the password manager live in `test_password_manager_layout.py` and
  `test_password_manager_theme.py`.

- `test_settings_more_menu.py` covers the More-menu entry, the `open_settings()` route, Ctrl+, , Back restore,
  and the Settings AppBar exclusion. It uses the real `MainWindow` and an in-memory Privacy store.
- `test_autostart_service.py` uses a fake Run-value backend and a fake `winreg`. It never touches the real
  startup configuration.
- `test_general_settings_ui.py` covers the System card, the content-open selector, reconciliation, error
  mapping, and static search labels.
- `test_content_open_policy.py` covers persistence and the policy API.
- Outside-click and More-toggle dismissal are manual Windows checks (see the shell playbook).

## Reference

See [reference/playbook.md](reference/playbook.md) for debugging steps and the failure table.
