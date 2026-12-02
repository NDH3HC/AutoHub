# AutoHub Settings Playbook

## Run

```powershell
cd desktop_shell
python -m pytest tests -k "credential or privacy or password" -q
```

## Debugging

| Symptom | Likely cause | Check |
|---|---|---|
| Theme resets to dark on every launch | Store key missing or value not in `THEMES` | `SettingsStore.theme` and QSettings `appearance/theme` |
| Show names or auto-collapse ignored | Callback not wired, or value not saved | `build_settings_module` callbacks and `MainWindow.set_show_app_names` |
| Saved Excel passwords not used on open | Order list and credential IDs out of sync | `ExcelPasswordCredentialStore.list_excel_passwords` and `_require_known` |
| `CredentialStoreError` on reorder | Submitted IDs are not the exact stored set | Caller passes a subset or stale list (`reorder_excel_passwords`) |
| `CredentialStoreError` on add | Password empty, not text, or longer than 1024 characters | `_validate_secret` |
| Add succeeds but list is unchanged | Order save failed after the secret was written | `add_excel_password` rolls back the secret; check the order store |
| Password manager shows stale rows | Draft not reloaded after commit | `load_draft` and `commit_draft` in `password_draft.py` |
| Move up or down disabled incorrectly | Index or count off by one | `move_index`, `can_move_up`, `can_move_down` in `password_rules.py` |
| Privacy page slow to open | Built eagerly | Wrap the page in `LazyPrivacyPage` |
| Search does not find a Privacy item | Search entry missing | `privacy_search_entries()` derives from `CARD_TITLE` and `POWERPOINT_CARD_TEXT.title` |
| Windows Credential Manager errors | Not Windows, or pywin32 missing | `WindowsCredentialBackend.__init__` and the import guard |
| Settings missing from the AppBar | Expected: `show_in_app_bar=False` | `desktop_shell/app/settings/module.py` |
| More (...) and Ctrl+, open different pages | One path bypasses `open_settings()` | `TitleBar.settingsRequested` wiring and the `settings` shortcut in `main_window.py` |
| Back from Settings goes to the wrong page | Settings opened without recording history | `MainWindow.open_settings` (must call `_show(..., record=True)`) |
| Leaving Settings with unsaved Privacy changes shows no prompt | Known limitation: the shell has no global leave hook | Page-level guard in `settings/privacy/privacy_page.py` |
| Settings opens on Appearance, Privacy, or a password child instead of General | `open_default()` not reached, or `DEFAULT_SECTION` changed | `MainWindow.open_settings` and `settings/module.py` (`DEFAULT_SECTION`) |
| Settings stays on a Privacy child after external entry | Dirty child guard refused the switch (expected) | `SettingsPage.show_section` and `PrivacyPage.prepare_leave`; do not force it |
| Auto-start checked but the app does not start at sign-in | Run value missing or points to another path | `reg query HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v AutoHub`; `AutoStartService.is_enabled()` |
| Auto-start checkbox disabled | Running from source, so the service is unsupported | Expected. Test with the packaged build |
| Auto-start notice says the entry is missing | Stored preference disagreed with the OS on open | Expected correction. Re-enable to rewrite the entry |
| Auto-start write fails with a message | HKCU write denied by policy | Message comes from `AutoStartError`; no elevation is attempted |
| `New window` does not change where content opens | No flow declares detached support | Expected. See `ContentOpenPolicy.resolve` |
| Keep-running ON but X quits AutoHub | Tray unavailable, so the close falls back to normal | `TrayController.is_available()`; see the shell playbook |

## Checklist before merging a settings change

- [ ] No password text appears in logs, exceptions, UI status, or QSettings.
- [ ] Only the ID order list is stored in QSettings.
- [ ] Tests use `MemoryBackend` and `MemoryOrder` fakes, not the real Credential Manager.
- [ ] Targets keep the `AutoHub/ExcelHandler/` and `AutoHub/PptxHandler/` prefixes.
- [ ] Settings stays `show_in_app_bar=False`; More (...) and Ctrl+, both route through `open_settings()`.
- [ ] Auto-start writes only the `AutoHub` value under `HKCU` Run. No HKLM, no elevation, no Scheduled Task.
- [ ] Dev or pytest executables are never registered (`validate_launch_target`).
- [ ] Search indexes static labels only.
- [ ] `python -m pytest tests -q` passes from `desktop_shell/`.
