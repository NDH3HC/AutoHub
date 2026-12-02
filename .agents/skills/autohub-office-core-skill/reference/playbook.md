# AutoHub Office Core Playbook

Use this file with [SKILL.md](../SKILL.md). Every message quoted here is copied from source.

## Debugging table

| Symptom | Where to look | Check |
|---|---|---|
| Encrypted file opens as "requires a password" with no candidates | `decrypt_with_candidates` in `encrypted_office.py` | Raises `OfficeEncryptionRequired("no candidate password is configured")` when the candidate tuple is empty. Check that the consumer passes the configured passwords. |
| Every configured password is rejected | `decrypt_with_candidates` | `InvalidKeyError` is swallowed per candidate. Exhaustion raises `OfficePasswordRejected("all candidate passwords were rejected")`. Check candidate order and `unique_in_order`. |
| Encrypted file reported as damaged or unsupported | `decrypt_with_candidates` | `FileFormatError`, `DecryptionError`, `OleFileError`, `ValueError`, `KeyError`, `IndexError` become `OfficeFileUnsupported("encrypted file could not be read")`. The Excel wrapper shows "Encrypted workbook could not be read. The file may be damaged or in an unsupported format." |
| Plain file is treated as encrypted, or the reverse | `is_encrypted` | Checks the 8-byte OLE2 magic `D0 CF 11 E0 A1 B1 1A E1`. Returns `False` on `OSError`, so a locked or missing file is treated as plain. |
| Password dialog appears | Any Office open path | This package starts no Office app. A dialog means a COM engine opened the file. Check `com_engine.py` and `powerpoint_com_engine.py`, not this package. |
| "Another AutoHub operation is already writing this file." | `write_lock` in `office_safety.py` | The lock is non-blocking. Another save on the same resolved path is running in this process. Check for a missing `with` block or a second save. |
| "Destination is locked by another program; the original file was kept." | `replace_atomically` | `PermissionError` on `os.replace`. Usually Excel or PowerPoint has the file open. |
| "Destination could not be replaced; the original file was kept." | `replace_atomically` | Other `OSError` on `os.replace`. |
| "Backup could not be created." | `create_backup` | `shutil.copy2` failed. Check the folder permissions. The message does not include the path. |
| "Nothing to back up; the source file does not exist." | `create_backup` | The source path is missing. |
| "Destination file type is not supported for this operation." | `validate_destination` | Suffix not in `allowed_suffixes`. Comparison is case-insensitive. |
| "Destination already exists and overwrite is not allowed." | `validate_destination` | `allow_overwrite` is `False`. |
| "Destination folder does not exist." | `validate_destination` | Parent missing. `temp_path_for` would fail without this check. |
| Temp files left behind in a folder | `temp_path_for` and `remove_quietly` | Temp names look like `.<stem>.<random>.tmp<suffix>`. Check the `finally` block calls `remove_quietly(temp)`. |
| MasterSheet save writes a backup on every save | `_transact_save` in `save_service.py` | `create_backup(source)` runs every time, into the source folder. This is current behavior. |
| "The file was written but could not be re-read to confirm it." | `_PostWriteError` in `save_service.py` | The write succeeded, then the worker's re-read or layout check failed. Report it as written, not as failed. |
| Save UI freezes during the verify stage | `_on_save_finished` / `_refresh_saved_cells` in `mastersheet/pages.py`, `mark_saved` in `document.py` | Heavy work must be in the worker. The UI commit must be O(saved). A full `_render` or an O(workbook) scan on success is a regression. |
| Shared error not shown in a feature | Consumer's `except` clauses | Each consumer maps errors itself. Add the mapping at the consumer boundary, not in this package. |

## Adding an Office consumer (checklist)

1. Import `is_encrypted` and `decrypt_with_candidates` from `app.core.office.encrypted_office`, or from the
   feature's own wrapper if one exists (Excel uses `app/core/excel/encrypted_verifier.py`).
2. Pass candidates as a tuple. Do not log them.
3. Map each `OfficeSecurityError` subclass to the feature's typed error, with user-safe messages.
4. For saves, follow the sequence in `SKILL.md`: `write_lock`, validate, temp file, backup, `replace_atomically`,
   `remove_quietly` in `finally`.
5. Add tests for encrypted open, rejected open, unsupported container, and save-lock behavior.

## Verification checklist

- [ ] `app/core/office/` imports no Qt, Excel, or PowerPoint modules.
- [ ] Candidate passwords and decrypted bytes never appear in logs, messages, or exceptions.
- [ ] `write_lock` is used around every write, and it fails fast when the lock is held.
- [ ] The original destination is replaced only after the temp file is verified.
- [ ] `remove_quietly` receives only temp files created by `temp_path_for`.
- [ ] Each consumer's `except` clauses cover all seven shared error types, or the omission is deliberate.
- [ ] Office core tests pass: `test_excel_protected_open.py`, `test_excel_encrypted_routing.py`,
      `test_excel_password_attempts.py`, `test_pptx_encrypted.py`.
