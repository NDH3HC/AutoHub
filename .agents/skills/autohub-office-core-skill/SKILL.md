---
name: autohub-office-core-skill
description: >
  Guides work on the AutoHub Office core package (app/core/office): in-memory decryption of password-protected
  Office files with ordered candidate passwords, the shared Office error types, and the save-safety helpers
  (per-file write locks, timestamped backups, temp-file replacement). Use when changing how encrypted workbooks
  or presentations are opened, adding an Office consumer, or touching save or backup behavior shared by Excel,
  PowerPoint, ECU Info, HW Info, System Matrix, and MasterSheet. Triggers on: "office core", "encrypted office",
  "decrypt_with_candidates", "msoffcrypto", "password rejected", "office_safety", "write_lock", "create_backup",
  "replace_atomically", "OfficeFileLocked", "OfficeSaveError".
languages:
  - Python
category: unit-testing
license: MIT
metadata:
  author: AutoHub
  version: "1.0"
---

# AutoHub Office Core Skill

`app/core/office/` holds Office-generic security. It is Qt-free and does not know about Excel or PowerPoint
types. The Excel and PowerPoint handlers, and the readers and save service that depend on them, map the shared
errors to their own typed errors at their boundary. Keep the package generic. Do not import feature modules here.

## Key files

| Concern | File |
|---|---|
| Package docstring | `desktop_shell/app/core/office/__init__.py` |
| Shared error types | `desktop_shell/app/core/office/office_errors.py` |
| Encryption check, candidate order, in-memory decryption | `desktop_shell/app/core/office/encrypted_office.py` |
| Write locks, backups, destination checks, temp files, replacement | `desktop_shell/app/core/office/office_safety.py` |
| Background job runner (QThreadPool, typed signals, duplicate guard, stale-result drop) | `desktop_shell/app/jobs/office_job.py` |

## Background jobs

**Rule: heavy Office I/O and parsing must never run on the Qt UI thread.** Reading, parsing, saving, verifying, and
embedded-file extraction run in an `OfficeJobRunner` job on `QThreadPool.globalInstance()`.

```
UI thread
  -> validate path, collect immutable input (Path, snapshot)
  -> OfficeJobRunner.start(operation, stage=..., failure_message=...)
worker thread
  -> operation(ctx): ctx.stage(...), ctx.check_cancelled(), returns a typed result or raises
UI thread (queued signals)
  -> started / stageChanged / succeeded(result) / failed(error) / cancelled / finished
  -> render, enable controls, show errors
```

| API | Behavior |
|---|---|
| `OfficeJobRunner(owner)` | One active job per owner. Its signals are parented to the owner. |
| `start(op, *, stage, failure_message, requires_com=False)` | Returns `False` and starts nothing while a job is active (duplicate-click guard). Emits `started` synchronously. |
| `OfficeJobContext` | `stage(text)`, `check_cancelled()`, `wait_for_cancel(timeout)`, `cancel_requested`. |
| `OfficeJobFailure(message)` | The only exception text shown to the user. Any other exception becomes `failure_message`, and only its type is logged. |
| `finished` | Emitted before `succeeded`/`failed`/`cancelled`, so the owner can start again from the result slot. |
| `invalidate()` | Cancels and drops the active job. Its late result is never delivered. Owner destruction does the same silently. |
| `cancel_all_office_jobs()` / `shutdown_office_jobs(timeout_ms)` | Used on explicit Exit only. Cancels, then waits a bounded time. Hide-to-tray keeps jobs running. |

- **Stale results.** A job that was `invalidate()`d or whose owner was destroyed never delivers its result. MasterSheet
  also keeps a generation counter: a result is applied only when the generation and the open session still match.
- **Workers never touch widgets.** Pass plain immutable inputs (`Path`, `snapshot_session` copies, parser options).
  Return typed models. Never pass a `QWidget`, or a live document, into an operation.
- **COM.** `requires_com=True` wraps the operation in `com_initialized()`, which calls `CoInitialize` on the worker and
  always `CoUninitialize` in `finally`. Never create a COM object on the UI thread and reuse it in a worker. Create and
  release COM objects inside the same job. The shared readers currently use openpyxl, python-pptx, and ZIP. The
  account lookup in `app/identity/account_controller.py` is the only current `requires_com=True` consumer: it reads
  ADSI (`ADSystemInfo`, `LDAP://` `GetObject`) inside the job, and its UI-thread QTimer invalidates the job when the
  bound expires.
- **Progress.** Show an indeterminate bar (range 0, 0). Do not invent percentages. Stage text is re-emitted only when it
  changes, so repeated `ctx.stage` calls do not flood the event queue.
- **Cancellation limits.** Cancel works only at checkpoints between stages or rows. A blocking library call cannot be
  interrupted, so the job ends after it returns. MasterSheet Save cancels only before the backup is created. Once the
  atomic replace starts, the save runs to completion.
- **Exit.** `request_exit` calls `shutdown_office_jobs(3000)`. A worker stuck in a non-cooperative call does not block
  process exit past that bound.
- **Dialogs and passwords.** Workers never open modal dialogs. A missing password returns a typed failure, and the page
  restarts through its normal flow.
- **MasterSheet save split.** `snapshot_session` copies the document state on the UI thread. `run_save` /
  `run_save_as` run the verified file transaction on that copy and return a `SaveOutcome`. `commit(session, outcome)`
  applies `mark_saved` on the UI thread only. The sync `save` / `save_as` wrap the same transaction, so their behavior
  is unchanged.

## Shared errors

All errors derive from `OfficeSecurityError`. Messages never include a password or file content.

| Class | Meaning |
|---|---|
| `OfficeEncryptionRequired` | Encrypted file, and no candidate password was supplied |
| `OfficePasswordRejected` | Every candidate was tried, and none opened the file |
| `OfficeFileUnsupported` | Encrypted container is damaged, malformed, or unsupported |
| `OfficeFileUnreadable` | The file could not be read from disk |
| `OfficeOperationCancelled` | The caller cancelled before an attempt started |
| `OfficeSaveError` | Saving failed; the original destination was preserved |
| `OfficeFileLocked` | Locked by another program, or by another AutoHub operation |

## Encrypted reading

- `is_encrypted(path)` compares the first 8 bytes with the OLE2 magic. Encrypted OOXML is an OLE2 container.
  Plain Office packages are ZIP files. On `OSError` it returns `False`.
- `unique_in_order(values)` removes exact duplicates and keeps the first occurrence.
- `decrypt_with_candidates(path, candidates, *, is_cancelled=None, on_attempt=None, on_rejected=None)`:
  1. Raises `OfficeEncryptionRequired("no candidate password is configured")` when no candidate is given.
  2. Reads the file bytes once. A read failure raises `OfficeFileUnreadable("file could not be read")`.
  3. For each unique candidate, in order: checks `is_cancelled`, calls `on_attempt(index, total)`, then runs
     `msoffcrypto.OfficeFile(...).load_key(password=...)` and `decrypt(output)` in memory.
  4. `InvalidKeyError` calls `on_rejected()` and moves to the next candidate.
  5. `FileFormatError`, `DecryptionError`, `OleFileError`, `ValueError`, `KeyError`, or `IndexError` raises
     `OfficeFileUnsupported("encrypted file could not be read")`.
  6. Exhaustion raises `OfficePasswordRejected("all candidate passwords were rejected")`.
- No Office application is started, so no native password dialog can appear.
- Candidates and decrypted bytes are never logged or placed in an exception.

## Save safety

The module docstring rule: the original destination is never removed before a verified temp file replaces it.

| Helper | Behavior |
|---|---|
| `write_lock(path)` | Per-path, in-process lock. Non-blocking. If held, raises `OfficeFileLocked("Another AutoHub operation is already writing this file.")` |
| `create_backup(source, backup_dir=None)` | `shutil.copy2` to `<stem>.backup_<YYYYmmdd_HHMMSS_ffffff><suffix>` in `backup_dir` or the source folder. Creates the directory if missing. Raises `OfficeSaveError` on failure |
| `validate_destination(dest, *, allowed_suffixes, allow_overwrite)` | Checks suffix (case-insensitive), existing file when overwrite is off, and that the parent exists |
| `temp_path_for(dest)` | `tempfile.mkstemp` in the destination folder, so `os.replace` stays on one volume. The descriptor is closed |
| `replace_atomically(temp, dest)` | `os.replace`. `PermissionError` raises `OfficeFileLocked("Destination is locked by another program; the original file was kept.")`. Other `OSError` raises `OfficeSaveError("Destination could not be replaced; the original file was kept.")` |
| `remove_quietly(temp)` | Unlinks with `missing_ok=True`, ignores `OSError`. Pass only temp files this module created |

Save sequence used by the MasterSheet save service (`save_service.py`):

1. Refuse if nothing is dirty. Enter `write_lock(source)`.
2. Check the source fingerprint is unchanged. Build and verify the candidate in a temp file. On any failure,
   remove the temp file and re-raise.
3. Check the fingerprint again. Call `create_backup(source)`. Check the fingerprint a third time.
4. `replace_atomically(temp, source)`, then `remove_quietly(temp)` in `finally`.
5. Re-read the written file. If that fails, report that it was written but not confirmed, with the backup path.

## Consumers

| Consumer | Uses |
|---|---|
| `app/core/excel/encrypted_verifier.py` | `is_encrypted`, `decrypt_with_candidates`; maps to `WorkbookPasswordRequiredError`, `WorkbookPasswordRejectedError`, `UnsupportedWorkbookError`, `ExcelOperationCancelled`. Logs "Trying configured Excel credential %d of %d." and "Credential rejected." |
| `app/core/excel/excel_handler.py` | Imports `decrypt_with_candidates`, `is_encrypted` from `encrypted_verifier`; uses `excel_safety` for backup and save |
| `app/core/excel/excel_safety.py` | Wraps `write_lock` (maps to `WorkbookLockedError`), `create_backup`, `validate_destination`, `replace_atomically`, `remove_quietly`, and keeps Excel messages |
| `app/core/excel/com_engine.py` | Imports the Excel `is_encrypted` wrapper as `_is_encrypted`; skips attaching to an open workbook when the file is encrypted |
| `app/core/pptx/pptx_handler.py` | Calls `encrypted_office` directly; maps to `PresentationPasswordRequiredError`, `PresentationPasswordRejectedError`, `UnsupportedPresentationError`, `PresentationNotFoundError` (for unreadable files), `PptxOperationCancelled` |
| `app/core/pptx/powerpoint_com_engine.py` | Uses `is_encrypted` to choose the open path |
| `app/core/ecu_info/reader.py` | `is_encrypted`, `decrypt_with_candidates` |
| `app/core/hw_info/excel_reader.py` | `is_encrypted`, `decrypt_with_candidates` |
| `app/core/system_matrix/reader.py` | `is_encrypted`, `decrypt_with_candidates` |
| `app/core/mastersheet/save_service.py` | `write_lock`, `create_backup`, `validate_destination`, `temp_path_for`, `replace_atomically`, `remove_quietly`; maps `OfficeFileLocked` to `FILE_LOCKED` and `OfficeSaveError` to `SAVE_FAILED` |
| `app/identity/account_controller.py` | `OfficeJobRunner(requires_com=True)` for the one-per-session ADSI lookup and photo read; the identity service maps failures to `IdentityLookupError` and never raises into the UI. It is not an Office file consumer. |

Each consumer has its own `except` clauses. The mapping is not identical across consumers, so read the local
`except` block before assuming a message. For example, Excel maps `OfficeFileUnreadable` to
`UnsupportedWorkbookError`, while PowerPoint maps it to `PresentationNotFoundError`.

## Rules for changes

- Keep `app/core/office/` free of Qt, Excel, and PowerPoint imports.
- Add a new shared error as a subclass of `OfficeSecurityError`. Map it at each consumer boundary, and extend
  the consumer tests.
- Never pass a user path to `remove_quietly`. Never log candidates or decrypted bytes.
- Keep `write_lock` non-blocking. A second writer must fail fast, not wait.
- Keep the replace-after-verify order. Do not delete the destination before `replace_atomically`.
- `write_lock` only serializes writes inside one process. It does not protect against other processes.

## Tests

- `desktop_shell/tests/test_excel_protected_open.py`: protected workbook open path.
- `desktop_shell/tests/test_excel_encrypted_routing.py`: routing of encrypted workbooks.
- `desktop_shell/tests/test_excel_password_attempts.py`: candidate attempts; uses a COM fake and monkeypatches `_import_com`.
- `desktop_shell/tests/test_pptx_encrypted.py`: spies on `decrypt_with_candidates`.

Run from `desktop_shell/` with `python -m pytest`. Sample-backed tests skip when the sample folder or
`ECU_INFO_SAMPLE_PASSWORD` is absent. COM integration tests are marked `com` and also need `AUTOHUB_RUN_COM_TESTS=1`.

## Playbook

See [playbook](reference/playbook.md) for the debugging table and checklist.
