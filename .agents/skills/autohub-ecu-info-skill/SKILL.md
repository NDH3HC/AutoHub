---
name: autohub-ecu-info-skill
description: >
  Guides work on the AutoHub ECU Info feature: reads the embedded ECU Info Sheet (Factory_event sheet)
  from a CR workbook, decrypts it in memory with saved passwords, parses engine family, groups, and
  variants, then shows Overview and Variants pages with event filtering and TSV copy. Use when changing
  ECU Info parsing, header or label mapping, the variant table, filters, or copy behavior, or when writing
  tests for it. Triggers on: "ECU Info", "Factory_event", "ECU info sheet", "CR workbook", "variant table",
  "engine family", "boot SK", "ECU label", "Part number", "calibration ID", "diagnosis ID".
languages:
  - Python
category: unit-testing
license: MIT
metadata:
  author: AutoHub
  version: "1.0"
---

# AutoHub ECU Info Skill

ECU Info reads one CR workbook and presents its ECU variants. The core is Qt-free. The UI shows
results on two pages (Overview and Variants) inside the Test module.

## Key files

| Concern | File |
|---|---|
| Open CR workbook, decrypt, find embedded `Factory_event` | `desktop_shell/app/core/ecu_info/reader.py` |
| Header detection, group and variant parsing | `desktop_shell/app/core/ecu_info/parser.py` |
| Merged-cell grid with label lookup | `desktop_shell/app/core/ecu_info/grid.py` |
| Flatten, filter, TSV copy (`COLUMNS`, `VariantRow`) | `desktop_shell/app/core/ecu_info/query.py` |
| Models (`EcuInfoSheet`, `EcuGroup`, `EcuVariant`, records) | `desktop_shell/app/core/ecu_info/models.py` |
| User-facing errors (`EcuInfoError`) | `desktop_shell/app/core/ecu_info/errors.py` |
| Session, worker, Overview, Variants pages (UI only) | `desktop_shell/app/ecu_info/pages.py` |

Parser constants: `SHEET_NAME = "factory_event"`, `ENGINE_FAMILY_SHEET = "1) issue cr"`. Labels in
the sheet are matched case-insensitively, after normalization.

## Data flow

1. `EcuInfoSession.load(path, candidates)` starts `_ReadWorker` on `QThreadPool`.
2. `read_ecu_info_sheet`:
   - `_plain_package` returns raw bytes, or decrypts with `encrypted_office.decrypt_with_candidates`
     when the file is OLE2-encrypted. Candidates come from `_saved_passwords()`, which reads
     `build_excel_password_store()` through `ConfiguredPasswordProvider`.
   - `_embedded_workbook_bytes` finds the first `xl/embeddings/*.xlsx|xlsm` that has a
     `factory_event` sheet. It raises if none match.
   - `parse_factory_event` builds `EcuInfoSheet`. The engine family comes from sheet `1) issue cr`.
3. The worker hands the model back to `EcuInfoSession`, which updates `sheet` and `rows` and emits `loaded`.
   Only the pages touch widgets.
4. `flatten` produces `VariantRow` tuples (order of `COLUMNS`). `filter_rows` applies an event
   and text query. `to_tsv` formats rows for clipboard copy.

Error messages are fixed strings. They never include passwords or file contents. They distinguish
"password protected", "no saved password opened it", "not a readable package", and "no embedded
Factory_event sheet".

## Workflow: change parsing or header mapping

1. Edit `HeaderRule` entries and `_map_headers` in `parser.py`. Do not hardcode column letters.
2. If merged cells matter, use `SheetGrid` label lookups rather than raw indices.
3. Keep `reader.py` the only module that opens files. `parser.py` takes a grid, not a path.
4. Add or update a fixture-based test in `desktop_shell/tests/test_ecu_info_sheet.py`. Cover the
   event, group, and variant shape. Add `test_ecu_info_valid_variants.py` cases for new valid variants.
5. Run `python -m pytest tests -k ecu_info -q` from `desktop_shell/`.

## Background job

The CR workbook read runs in one `OfficeJobRunner` job (`_read_operation` in `app/ecu_info/pages.py`). The UI thread
sends the path, shows `Reading CR workbook...`, and disables Open. The worker parses the sheet and returns an
`EcuInfoSheet`. `succeeded` applies it atomically on the UI thread. Failures are `EcuInfoError` messages. A second
Open is ignored while busy. Office rule: see the office-core skill, Background jobs.

## Workflow: change the UI

1. Columns, widths, and left-aligned columns are declared in `app/ecu_info/pages.py`
   (`_COMPACT_WIDTHS`, `_WIDE_COLUMNS`, `_LEFT_COLUMNS`). Keep them in sync with `query.COLUMNS`.
2. Event filter values come from `events(sheet)`, plus the `All events` entry.
3. Copy uses `to_tsv` on the currently filtered rows. Do not format TSV in the page.
4. Run `python -m pytest tests -k "ecu_info_ui or ecu_info_multi_event_ui" -q`.

## Tests

The sample workbooks share one password. Tests read it from the `ECU_INFO_SAMPLE_PASSWORD`
environment variable and skip sample-backed cases when it is unset. The password is injected
directly, so Windows Credential Manager is never touched.

| File | Covers |
|---|---|
| `test_ecu_info_sheet.py` | Reads every sample in `data/samples/EcuInfoSheet`, typed model, boot SK1 to SK3 mapping, container and group fields |
| `test_ecu_info_valid_variants.py` | MP validation, section headings never become events, instruction rows skipped, DAN dummy rows kept |
| `test_ecu_info_multi_event.py` | Multiple events in one sheet: separate titles, own source rows, no value inheritance, event filter order |
| `test_ecu_info_multi_event_ui.py` | Event selector on `ResultsPage` with two events, details panel follows selection |
| `test_ecu_info_ui.py` | `flatten`, search, TSV copy, navigation entry, Overview and Variants page states |

## Reference

See [reference/playbook.md](reference/playbook.md) for debugging steps and the failure table.
