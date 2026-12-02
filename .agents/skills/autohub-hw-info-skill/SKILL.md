---
name: autohub-hw-info-skill
description: >
  Guides work on the AutoHub HW Info feature: reads one Excel workbook (.xlsx/.xlsm) or one email (.eml/.msg)
  of Honda hardware mapping data, detects data sheets, maps headers to fields, normalizes identifiers, groups
  records by Honda part number, flags conflicts and duplicates, and shows a summary, filters, search, and
  copy actions. Use when changing HW source reading, header aliases, identifier patterns, dataset merging,
  conflict rules, filters, or the HW Info page. Triggers on: "HW Info", "hardware info", "Honda part number",
  "S Number", "B Number", "customer part number", "0261S", "0261B", "37820", "conflict", "predecessor",
  "HW source", "email HW".
languages:
  - Python
category: unit-testing
license: MIT
metadata:
  author: AutoHub
  version: "1.0"
---

# AutoHub HW Info Skill

HW Info maps Honda part numbers to S and B numbers from one source at a time. The core is Qt-free and
does all grouping, filtering, and copy formatting. The page displays results only.

## Key files

| Concern | File |
|---|---|
| Typed records, conflicts, dataset (`HwInfoRecord`, `HwInfoConflict`, `HwInfoDataset`) | `desktop_shell/app/core/hw_info/models.py` |
| Identifier normalization and patterns (`37820-`, `37805-`, `0261S`, `0261B`) | `desktop_shell/app/core/hw_info/normalize.py` |
| Header aliases and field mapping (`field_for_header`) | `desktop_shell/app/core/hw_info/aliases.py` |
| Sheet classification (`SheetClass`: DATA, INSTRUCTION, UNSUPPORTED, EMPTY) | `desktop_shell/app/core/hw_info/sheet_classifier.py` |
| Excel reading (`read_excel_hw_info`, `read_workbook`, `plain_workbook_bytes`) | `desktop_shell/app/core/hw_info/excel_reader.py` |
| Email reading (`read_email_hw_info`) and body or attachment parsing | `desktop_shell/app/core/hw_info/email_parser.py` |
| Email container reading (`.eml`, `.msg`, `is_encrypted_container`) | `desktop_shell/app/core/hw_info/email_source.py` |
| Record construction and quality (`build_record`, `customer_part_quality`) | `desktop_shell/app/core/hw_info/records.py`, `quality.py` |
| Grouping, duplicates, conflicts (`build_dataset`, `conflicting_keys`) | `desktop_shell/app/core/hw_info/dataset.py` |
| Filters, search, summary, copy text (`HwFilter`, `filtered_rows`, `copy_table`) | `desktop_shell/app/core/hw_info/view.py` |
| Typed errors and warning codes (`HwInfoErrorCode`, `WarningCode`, `SourceWarning`) | `desktop_shell/app/core/hw_info/errors.py` |
| Page, session, worker (UI only) | `desktop_shell/app/hw_info/pages.py` |

## Data flow

1. `HwInfoPage._choose_file` accepts `.xlsx`, `.xlsm`, `.eml`, or `.msg`. The file filter is
   `HW sources (*.xlsx *.xlsm *.eml *.msg)`.
2. `_ReadWorker` runs `read_source(path)` on `QThreadPool`. The function dispatches by suffix:
   - Excel: `read_excel_hw_info(path, candidates)`, then `build_dataset(..., source_type=EXCEL)`.
   - Email: `read_email_hw_info(path, candidates)`, then `build_dataset(..., source_type=EMAIL)`.
   - Other suffixes raise `HwInfoReadError`. Saved passwords come from `_saved_passwords()`.
3. `HwInfoSession.apply(dataset)` replaces `dataset` and emits `loaded`. Only one source is loaded at a
   time. A new file replaces the old dataset.
4. The page calls `filtered_rows(dataset, selected_filter, query)`, then renders the table, summary
   (`summary(dataset)`), and source warning count. `copy_numbers` and `copy_table` produce clipboard text
   from the already filtered rows.

## Rules that must hold

- Identifiers are strings. Leading zeros, `-NN` suffixes, and hyphens are data. Never convert to numbers.
- Patterns: Honda `^37820-`, customer `^37805-`, S `^0261S`, B `^0261B` (see `normalize.py`).
- Grouping key is the normalized Honda part number (`comparison_key`). Nothing else.
- The `B` base ignores a trailing `-NN` suffix when comparing (`_SUFFIX` in `dataset.py`).
- Duplicates merge only when the S and B pairs agree. Otherwise the group is a conflict:
  every record is kept and none is overwritten. The warning text names the number of pairs.
- A missing S or B is never filled from another row.
- `HwFilter.CONFLICTS` shows records whose Honda key is in `conflicting_keys(dataset)`.
- "Complete" means both S and B are present. "Missing S" and "Missing B" are the reverse checks.
- Email sources: body HTML tables are read first, then plain text. Excel attachments are used when the body
  has no table, or to complete rows whose S or B is missing. Each fill adds an `ATTACHMENT_FALLBACK_USED`
  warning. Attachment problems produce `SourceWarning` entries with a `WarningCode`, not exceptions.
- Password-protected input raises `PasswordProtectedWorkbookError`. The message asks the user to decrypt
  first. Passwords and cell values are never included in messages.

## Workflow: add or change a header alias

1. Edit the alias list in `aliases.py`. Honor `_EXCLUDED_HEADER_MARKERS` (for example "contents check").
2. Short aliases belong in `_EXACT_ONLY` (for example `mp`, `market`, `remark`). They must match exactly.
3. Add a synthetic header case in `test_hw_info_core.py`. Add a sample-backed check in
   `test_hw_info_sources.py` only if it depends on real data.
4. Run `python -m pytest tests -k hw_info -q` from `desktop_shell/`.

## Workflow: change conflict or merge logic

1. Change `build_dataset` in `dataset.py`. Keep it pure.
2. Keep the rule: never overwrite a mapping. Keep every conflicting record.
3. Update the warning text only if tests assert it. Check `test_hw_info_warnings_ui.py`.

## Workflow: change the page

1. Columns: `_COLUMNS` in `hw_info/pages.py` and `view._COLUMNS` must match. Widths are in `_COLUMN_WIDTHS`.
2. Source warnings show as a count label with a tooltip listing every message.
3. Keep copy logic in `view.py`, not in the page.

## Background job

The source read (`read_source` in `app/hw_info/pages.py`) runs in one `OfficeJobRunner` job. It covers Excel and MSG/EML
reading, HTML and plain-text table parsing, attachments, and dataset merge and conflict analysis. The worker only reads
files the user selected and never queries a live mailbox. The page shows `Reading Excel workbook...` or
`Reading email...` as stage text. Finer stages are not emitted yet. The UI applies the finished `HwInfoDataset`. Office rule: see the office-core skill, Background jobs.

## Tests

| File | Covers |
|---|---|
| `test_hw_info_core.py` | Normalization, comparison key, patterns, header aliases, record building, duplicates, conflicts, view. Synthetic only. |
| `test_hw_info_sources.py` | Excel and email reading, attachment fallback, malformed or unsupported input. Samples need `ECU_INFO_SAMPLE_PASSWORD`. |
| `test_hw_info_remaining.py` | Current workbook (sample-backed, skipped without the password), sheet classification, container classification, email warnings, truncated identifiers, logging. |
| `test_hw_info_ui.py` | Navigation, loading state, summary, search, filter, copy. Synthetic datasets. |
| `test_hw_info_warnings_ui.py` | Source warnings, password-protected sources, failed loads. |

The `data/samples/HwInfomation` samples share the ECU Info password. Set `ECU_INFO_SAMPLE_PASSWORD` to
run sample-backed cases. Without it, they skip.

## Reference

See [reference/playbook.md](reference/playbook.md) for debugging steps and the failure table.
