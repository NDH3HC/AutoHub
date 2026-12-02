# AutoHub MasterSheet Playbook

## Run

```powershell
cd desktop_shell
python -m pytest tests -k mastersheet -q
```

If a combined run is interrupted (a `KeyboardInterrupt` was observed in an earlier session, cause not found),
run the files one at a time:

```powershell
python -m pytest tests/test_mastersheet_writer.py -q
python -m pytest tests/test_mastersheet_save.py -q
```

## Debugging

| Symptom (message or behavior) | Likely cause | Check |
|---|---|---|
| "This MasterSheet could not be read." | Any non-`SessionOpenError` exception in `open_session`, including `MasterSheetReadError` | `open_session` (`save_service.py`) does not catch `MasterSheetReadError`. The page uses its fallback text (`pages.py`). |
| "The workbook could not be read." | `OSError` on stat, read, or fingerprint | `open_session` raises `UNREADABLE_FILE` |
| "The workbook changed while it was being opened. Open it again." | Fingerprint differs before and after the read | `OPEN_CHANGED_DURING_READ`; `source_guard.py` |
| "The file changed on disk after it was opened. Your changes were not saved. ..." | Source changed after open | `SOURCE_CHANGED`; `_source_unchanged` in `save_service.py` |
| "Only request (REQ) rows can be edited." | Row type not REQ | `_rejection` in `document.py` (`ROW_NOT_EDITABLE`) |
| "Template and example rows are read-only." | Template or example row | `_rejection` in `document.py` |
| "This row is a header or empty row." | Header or empty row | `_rejection` in `document.py` |
| "This cell is not part of the MasterSheet table." | Coordinate outside the table | `_rejection` in `document.py` (`CELL_NOT_FOUND`) |
| "Formula cells are read-only." | Formula cell | `_rejection` in `document.py` (`FORMULA_CELL`) |
| "Hyperlink cells are read-only." | Hyperlink cell | `_rejection` in `document.py` (`HYPERLINK_CELL`) |
| "This cell is part of a merged range; edit <origin> instead." | Merged continuation | `MERGED_CONTINUATION_READ_ONLY` in `_rejection` (`document.py`) |
| "This cell cannot be edited." | Reason used by `revert` when the cell has no state | `revert` in `document.py` |
| "This is template placeholder text, not a value." | Placeholder text entered | `normalize_edit` in `values.py` (`PLACEHOLDER`) |
| "A number is required." / "A true date is required." | Wrong type in `writer._check_value` | `writer.py` |
| "NaN and infinity cannot be written." | Non-finite float reached the writer | Known gap: `normalize_edit` does not reject NaN or infinity. The rejection happens only at save. |
| "This edit does not belong to the loaded document." / "The cell coordinate does not match the loaded cell." | Edit state from another document or stale coordinates | `STALE_STATE` in `writer._validate_cell` |
| "The cell is not marked as changed." | Save asked to write a clean cell | `NOT_DIRTY` in `writer.py` |
| "The workbook contains an unsafe part name." | Unsafe ZIP entry | `_check_name` in `package_writer.py` (`UNSAFE_PART_NAME`) |
| "The workbook is not a readable OOXML package." | ZIP read failure | `read_package` in `package_writer.py` (`PACKAGE_INVALID`) |
| `UNEXPECTED_PART_CHANGE` | A part other than the worksheet or `sharedStrings.xml` differs | `build_patched_package` and `PackageComparison`; never widen the allowed part list to hide it |
| `OutputVerificationError` during Save | Candidate does not match the document cell by cell | `verify_candidate` in `output_verifier.py`. The temp file must be removed. |
| Save fails with a locked file | `OfficeFileLocked` | `save_service.py` maps it to `FILE_LOCKED` (`ERR_FILE_LOCKED`); the class is in `app/core/office/office_errors.py` |
| Dirty cell not highlighted | Dirty flag not set or view not refreshed | `CellState.dirty` and `CellView` in `view_model.py` |
| Placeholder text rejected on read | `PLACEHOLDER_TEXTS` in `reader.py` | Two copies exist (see below) |

## Backup lifecycle

Backup is transaction safety only. It is not a user-facing archive.

- Successful Save: create a temporary backup, complete the save, verify the output, then delete only that Save's backup.
- Failed Save: retain the backup for recovery. The result reports its path.
- Backup cleanup failure after a successful Save: Save remains successful. `SaveResult.cleanup_warning` carries a non-blocking message, and `_report_save` shows it in the page status. The saved workbook is not rolled back.
- Save As to a new file creates no backup. Save As overwrite follows the same rule as Save.
- Cleanup removes only the path the Save created (`_cleanup_backup`). Never delete by wildcard, since older `*_backup_*` files are unrelated.
- Tests: repository samples and templates are read-only. Write-capable tests use `tmp_path` copies. Lifecycle coverage is in `tests/test_mastersheet_backup_lifecycle.py`.

## Known gaps (verified in source)

1. `normalize_edit` in `values.py` has no finiteness check. The writer catches NaN and infinity at save
   (`writer.py`). Fix at input time only with a test and a user-facing message.
2. `open_session` does not catch `MasterSheetReadError`. The page shows only its generic message, so the
   specific reason is lost. Fix only with a test that asserts the page text.
3. `PLACEHOLDER_TEXTS = frozenset({"yyyy/mm/dd", "yyyymm/dd", "yyyy/mm"})` is defined in both `reader.py`
   and `values.py`. Keep them in sync until one source is used.

Do not change these without user approval. Record any fix in the PR description.

## Checklist before merging a MasterSheet change

- [ ] Only the worksheet and `sharedStrings.xml` may differ in a saved package.
- [ ] Repository samples and templates are READ ONLY. Any test invoking Save, Save As, round-trip, backup, package writer, or atomic replacement must first copy the workbook to pytest `tmp_path` (use `writable_mastersheet_copy` or `writable_mastersheet_template_copy` from `tests/mastersheet_isolation.py`).
- [ ] The autouse guard in `tests/mastersheet_isolation.py` fails any MasterSheet test that writes into `data/samples` or `data/templates`, changes a repository workbook, or leaves a new file or backup there.
- [ ] Every save path verifies the candidate before the destination is changed.
- [ ] `mark_saved` runs only after a successful save.
- [ ] Merged continuation cells stay read-only.
- [ ] Reference, IMPL, and CMP rows stay out of the editor, and their values are not editable.
- [ ] Error codes and messages are user-safe. No passwords, paths in logs, or raw cell content are printed.
- [ ] MasterSheet does not read the credential store. Do not add password handling without a design change.
- [ ] `python -m pytest tests -k mastersheet -q` passes from `desktop_shell/`.
