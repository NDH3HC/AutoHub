---
name: autohub-mastersheet-skill
description: >
  Guides work on the AutoHub MasterSheet feature: opens one MasterSheet .xlsx workbook, shows dynamic columns
  and REQ/IMPL/CMP rows, edits REQ cells with validation and dirty-state tracking, and saves through a
  byte-preserving OOXML package writer with a verified candidate, a backup, and external-change protection.
  Use when changing the reader, document edit rules, value normalization, the package or cell writer, the
  output verifier, the save service, or the MasterSheet page. Triggers on: "MasterSheet", "REQ row",
  "IMPL row", "CMP row", "dirty cell", "Save As MasterSheet", "OPEN_CHANGED_DURING_READ", "package_writer",
  "output_verifier", "patch cell", "MERGED_CONTINUATION_READ_ONLY".
languages:
  - Python
category: unit-testing
license: MIT
metadata:
  author: AutoHub
  version: "1.0"
---

# AutoHub MasterSheet Skill

MasterSheet opens one workbook, shows its records, lets the user edit allowed cells, and saves. Save
changes only the worksheet XML (and `sharedStrings.xml` when a new string is needed). Every other package
part must stay byte-identical. The core has no Qt. The page only shows results and runs file jobs on a pool
thread.

## Key files

| Concern | File |
|---|---|
| Sheet alias and header normalization (`find_master_sheet`, `normalize_header`, `find_leaf_row`, `HeaderLayout`) | `desktop_shell/app/core/mastersheet/detection.py` |
| Read-once snapshot (`read_master_sheet`, `WorkbookSnapshot`, `MasterSheetReadError`, openpyxl) | `desktop_shell/app/core/mastersheet/reader.py` |
| Models (`RowType`, `ValueType`, `MasterSheetColumn`, `MasterSheetCell`, `column_letter`) | `desktop_shell/app/core/mastersheet/models.py` |
| Editable document and edit rules (`MasterSheetDocument`, `EditResult`, `CellState`, `ERR_CONTINUATION`) | `desktop_shell/app/core/mastersheet/document.py` |
| Input normalization per value type (`normalize_edit`, `ValueResult`) | `desktop_shell/app/core/mastersheet/values.py` |
| Change-set validation and cell patch plan (`validate_change_set`, `PatchPlan`, `_check_value`) | `desktop_shell/app/core/mastersheet/writer.py` |
| Shared strings edit (`SharedStringsEdit`, `text_element`) | `desktop_shell/app/core/mastersheet/shared_strings.py` |
| Package patching and part comparison (`build_patched_package`, `read_package`, `PackageWriteError`) | `desktop_shell/app/core/mastersheet/package_writer.py` |
| Candidate verification (`verify_candidate`, `OutputVerificationError`) | `desktop_shell/app/core/mastersheet/output_verifier.py` |
| Source fingerprint (`fingerprint_file`, `fingerprint_bytes`, `is_unchanged`) | `desktop_shell/app/core/mastersheet/source_guard.py` |
| Open, Save, Save As (`open_session`, `MasterSheetSession`, `SaveResult`, `SessionOpenError`) | `desktop_shell/app/core/mastersheet/save_service.py` |
| Record grouping (REQ, IMPL, COMPARISON, `group_records`) | `desktop_shell/app/core/mastersheet/detection.py` |
| Page and worker (`MasterSheetPage`, `_Worker`, `_OPEN_FILTER`) | `desktop_shell/app/mastersheet/pages.py` |
| Pure view model (`CellView`, `RowView`, `header_text`) | `desktop_shell/app/mastersheet/view_model.py` |

Shared Excel and Office helpers used here: `app/core/excel/ooxml_safety.py`, `ooxml_package.py`,
`ooxml_dates.py`, and `app/core/office/office_errors.py` (`OfficeFileLocked`, `OfficeSaveError`).

## Data flow

1. The page opens a file (filter `MasterSheet workbook (*.xlsx)`). `_Worker` calls `open_session(path)` on
   a pool thread.
2. `open_session` reads the bytes once, reads the snapshot with `read_master_sheet`, and fingerprints the
   file before and after the read. A change during the read raises `SessionOpenError` with code
   `OPEN_CHANGED_DURING_READ`.
3. The page shows the editor. Columns come from detection, with REQ records as rows. Reference, IMPL, CMP
   rows and structural columns stay in the model only.
4. An edit goes through `MasterSheetDocument` and `normalize_edit`. A rejected edit changes nothing and
   returns the reason. An accepted edit marks the cell dirty.
5. Save builds a patched package in a temp file next to the destination (`_candidate`). Then
   `verify_candidate` re-reads it and checks it cell by cell. Only after verification is the result adopted.
   Save As builds from the in-memory original bytes and never writes the source.

## Edit rules

- `MasterSheetDocument._rejection` decides what is editable. Only REQ rows are editable. Header, empty,
  template, and example rows are read-only. Formula and hyperlink cells are read-only.
- Merged continuation cells are read-only. The rejection code is `MERGED_CONTINUATION_READ_ONLY`, and the
  reason names the origin cell.
- Template placeholder text is rejected: "This is template placeholder text, not a value."
- Number cells require a number. Date cells require a true date.
- Date-format placeholder text (`yyyy/mm/dd`, `yyyymm/dd`, `yyyy/mm`) is rejected by `normalize_edit`. The same
  set is defined twice: `PLACEHOLDER_TEXTS` in `values.py` and in `reader.py` (see the playbook).
- Non-finite floats are rejected at save time: "NaN and infinity cannot be written." (`writer.py`). They are
  not rejected by `normalize_edit` (known gap).

### Cell edit UI path (verified)

The table's default item editor holds typing locally. One user commit (Enter or focus out) produces one
`itemChanged`. Keystrokes never reach the document.

Commit once, then:

1. `MasterSheetPage._on_item_changed` runs once per commit and calls `MasterSheetViewModel.edit` once.
2. `MasterSheetDocument.edit` validates one value and updates one `CellState`. Row, cell and column lookups are O(1)
   (`_lookup_indexes`, reset when a verified Save replaces the model).
3. The dirty index and the invalid index are updated for that one address (`_track`, `_invalid`).
   `dirty_count`, `is_dirty` and `has_invalid` read those sets and never scan cells.
4. `_refresh_item` updates the one edited item (text, dirty brush, tooltip) inside `QSignalBlocker`, so the item's
   own `itemChanged` does not re-enter the handler.
5. `_reveal_edited_row` runs only when a search is active and re-tests only the edited row (`row_matches`).
   An empty search does no filter work.
6. `_update_edit_state` updates the Modified count and the buttons once.

Prohibited on the edit path:

- a full `_render()` after a cell edit
- a full document dirty or invalid scan
- a per-keystroke document commit, or a per-keystroke `itemChanged` handler
- `resizeColumnsToContents`, `resizeRowsToContents` or any column auto-resize on edit
- a worker job per cell edit (edits stay on the UI thread)
- a `matching_rows` or `rows()` call on edit

Rejected edits show the cell-specific reason, keep the stored value, and never rebuild the grid.

## Save error codes

`NOTHING_TO_SAVE`, `SOURCE_CHANGED`, `SAME_AS_SOURCE`, `DESTINATION_EXISTS`, `DESTINATION_INVALID`,
`FILE_LOCKED`, `SAVE_FAILED`. Lower layers add `PACKAGE_INVALID`, `UNEXPECTED_PART_CHANGE`,
`UNSUPPORTED_SOURCE_TYPE`, `STALE_STATE`, `NOT_DIRTY`, and `BAD_VALUE` (`writer.py`).

Source-changed message: "The file changed on disk after it was opened. Your changes were not saved. Use Save
As to keep them in a new file, or reopen the workbook to review the external change."

## Page messages

- Read failure shown by the page: "This MasterSheet could not be read." (`pages.py`). Known gap: a specific
  `SessionOpenError` reason is lost when `read_master_sheet` raises `MasterSheetReadError`, because
  `open_session` does not catch it.
- Empty-state text before a file opens: "No MasterSheet open. Open a MasterSheet .xlsx file."

## Background jobs

Open and Save / Save As run as `OfficeJobRunner` jobs. The page keeps a generation counter, bumped on each applied open
and on discard, so a stale result is dropped.

- Open: `_open_operation` runs `open_session` on the worker. The page applies the session on the UI thread.
- Save: the UI thread calls `snapshot_session` and passes the copy to `run_save`. The worker runs the verified
  transaction: fingerprint check, candidate build and verify, backup, atomic replace, re-read. It returns a
  `SaveOutcome`. The UI thread calls `commit`, which runs `mark_saved` only on a verified write and only when the session
  is still the open one.
- Save transaction order is unchanged. Cancel is honoured only before the backup. Once the atomic replace starts, the save
  runs to completion. A failed Save keeps its backup. A cleanup failure is a warning and does not roll back.
- The sync `save` / `save_as` wrap the same transaction, so tests and tools behave as before.
- Office rule: see the office-core skill, Background jobs.

### Save ownership (verified)

The MasterSheet Save worker owns:

- targeted OOXML write and package comparison
- ZIP integrity and decompressed part checks
- reopen verification of the written file, including the editable layout check
- hashing and the new source fingerprint
- backup cleanup

The UI thread owns only:

- the generation and session check
- `mark_saved` for the saved coordinates (O(saved cells))
- a targeted refresh of the saved cells, with one status and one button update
- status and button state

Rules that follow from this:

- The worker receives a `snapshot_session` copy that holds only dirty cell states. It never receives the live document.
- The worker returns one `SaveOutcome` with the saved coordinates and their re-read values and display text.
- The document tracks dirty addresses in an index, so `dirty_count`, `is_dirty`, and `dirty_cells` are O(dirty).
- A successful Save does not rebuild the table. `_render` runs only on failure. A saved cell that is not in the current
  table (for example, when a search hides it) is skipped by the targeted refresh.
- Stage text is emitted once per transition: `Writing MasterSheet...`, `Verifying workbook...`, `Finalizing Save...`.

## Tests

Tests run from `desktop_shell/`:

```powershell
python -m pytest tests -k mastersheet -q
```

| File | Covers |
|---|---|
| `test_mastersheet_detection.py` | Detection on the real template, 6SAY and 62XS workbooks (read-only) |
| `test_mastersheet_reader.py` | Reader on real workbooks, copied to a temp folder first |
| `test_mastersheet_records.py` | REQ, IMPL, COMPARISON grouping on real and synthetic data |
| `test_mastersheet_editor_rows.py` | Editor rows: one row per REQ record |
| `test_mastersheet_column_display.py` | Visible columns in source order, with edit rules unchanged |
| `test_mastersheet_document.py` | Edit rules and dirty state |
| `test_mastersheet_merged.py` | Merged metadata and continuation rejection |
| `test_mastersheet_merged_roundtrip.py` | Synthetic merged round trip |
| `test_mastersheet_roundtrip.py` | Real-sample edit, Save, reopen, cell comparison |
| `test_mastersheet_writer.py` | Validation-first, splice-only, byte-preserving cell patcher |
| `test_mastersheet_writer_cells.py` | Attribute preservation, source-type gate, shared strings, date system |
| `test_mastersheet_package_writer.py` | Only expected parts change; the source is never modified |
| `test_mastersheet_save.py` | Guarded Save, Save As, external-change protection, `mark_saved` only on success |
| `test_mastersheet_ui.py` | Open, read-only rules, edit, save, Save As, search, leave guard |
| `test_mastersheet_edit_responsiveness.py` | One commit: one edit, no render, no resize, one-cell state, O(1) counters, search |
| `test_mastersheet_save_operation_counts.py` | Save commit writes only saved cells; no full render on success |
| `test_mastersheet_save_responsiveness.py` | Save worker thread placement and UI responsiveness while verifying |
| `test_mastersheet_hidden_refresh.py` | Saved cells hidden by search: model clean, visible text and style correct |

Sample-backed tests use `data/samples/MasterSheet` and copy each workbook to a temp folder before reading.
Repository samples and templates are READ ONLY. Any test that saves, backs up, round-trips, or patches a package
must first copy the workbook to `tmp_path` (`writable_mastersheet_copy`, `writable_mastersheet_template_copy`).
The isolation guard in `tests/mastersheet_isolation.py` enforces this for every `test_mastersheet*` file.

See [reference/playbook.md](reference/playbook.md) for debugging steps and the failure table.
