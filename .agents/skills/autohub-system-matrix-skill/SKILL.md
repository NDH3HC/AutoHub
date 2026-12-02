---
name: autohub-system-matrix-skill
description: >
  Guides work on the AutoHub System Matrix feature: finds the single embedded System Matrix workbook
  inside a CR workbook (Attachments sheet, matrix and ECUID sheets), parses variants, options, sections,
  metadata, and ECU IDs, resolves per-variant selections, and shows a variant picker with general info and
  section values. Use when changing System Matrix parsing, option detection, section resolution, metadata
  labels, the variant view, or the System Matrix page. Triggers on: "System Matrix", "システムマトリクス",
  "ECUID matrix", "Attachments sheet", "variant view", "section value", "COND header", "SectionOption",
  "resolve_section".
languages:
  - Python
category: unit-testing
license: MIT
metadata:
  author: AutoHub
  version: "1.0"
---

# AutoHub System Matrix Skill

System Matrix reads the System Matrix workbook embedded in a CR workbook. It shows, for a chosen variant,
which section options are selected. Parsing is Qt-free. The page only displays results.

## Key files

| Concern | File |
|---|---|
| Find and read the embedded System Matrix | `desktop_shell/app/core/system_matrix/reader.py` |
| Sheet name detection, variants, items, sections, metadata, ECU IDs | `desktop_shell/app/core/system_matrix/parser.py` |
| Per-variant selection resolution | `desktop_shell/app/core/system_matrix/parser.py` (`resolve_section`) |
| Models (`MatrixVariant`, `MatrixItem`, `SystemMatrixSection`, `SectionValue`, `EcuIdVariant`, `SystemMatrixWorkbook`) | `desktop_shell/app/core/system_matrix/models.py` |
| Variant view (general fields, section values for one variant) | `desktop_shell/app/core/system_matrix/variant_view.py` |
| Errors (`SystemMatrixError`, user-facing) | `desktop_shell/app/core/system_matrix/errors.py` |
| Session, worker, page (UI only) | `desktop_shell/app/system_matrix/pages.py` |

Shared grid helper: `desktop_shell/app/core/ecu_info/grid.py` (`SheetGrid`), reused from ECU Info.

## Data flow

1. `read_system_matrix(path, candidates, cr_name=None)`:
   - `_plain_package` decrypts in memory with the candidates when needed.
   - `_select_embedded` requires an `Attachments` sheet. It then finds exactly one embedded
     `xl/embeddings/*.xlsx|xlsm` that has both a matrix sheet (`parser.is_matrix_sheet`) and an ECUID
     sheet (`parser.is_ecuid_sheet`). Zero matches or several matches raise `SystemMatrixError`.
   - The parser runs `parse_matrix`, `parse_ecuid`, `parse_sections`, and `parse_metadata`, and
     returns the models. `resolve_section` computes one section's value for one variant on demand.
   - If no item has a usable option, a warning is added to `SystemMatrixWorkbook.warnings`. The page
     then omits the Option column and shows a note in the summary.
   - `cr_name` defaults to the CR file name.
2. `SystemMatrixSession` holds `workbook`, and `loaded` notifies the page.
3. `build_variant_view(workbook, index)` returns `VariantView` (general fields and the section values
   for one variant). The variant picker selects the index.

## Parsing rules that must hold

- Labels live in columns A to F (`_MATRIX_LABEL_COLUMNS`). Variant data starts after them.
- Options come from a column whose label-block header is exactly `COND` (`_OPTION_HEADER = "cond"`), with
  codes matching `_OPTION_CODE` (`^[A-Z0-9]{1,3}$`). Option is reported only where that header is found and
  unambiguous. Elsewhere it is `None`. Never guess. Sample fact: only the `.xlsm` workbooks carry this header.
- A selection is a cell whose value is in `SELECTION_MARKERS` (currently only `O`). Other values, such as
  `NY`, part numbers, or codes, are raw data, not selections.
- Auxiliary codes (`_AUX_CODE`) are 1 to 3 digits.
- Section colour is not used. A section is identified by its name. The section code is metadata.
- Metadata labels in the header are Japanese (`量産部番`, `試作部番`, `仕向け`, `代表国`). Keep them as
  Unicode escapes in tests.
- `resolve_section` returns `selected_values` with every confirmed selection in row order. It is empty when
  nothing is confirmed. Option cells with no value show the placeholder `-` (`_OPTION_PLACEHOLDER`) on the page.

## Workflow: change parsing

1. Add a synthetic in-memory case first (`SystemMatrixSection` and `SectionOption` shapes are in
   `models.py`). Then add or update a sample-backed case if the change depends on real data.
2. Keep `parser.py` pure: it takes a `SheetGrid` and returns models. Do not open files there.
3. Update the matching test file (see table below). Expected counts must come from the samples,
   not assumptions.
4. Run `python -m pytest tests -k system_matrix -q` from `desktop_shell/`.

## Workflow: change the page

1. The page exposes the open button, a search box (`QLineEdit`), a variant picker (`QComboBox`), a
   table of matrix items with an Option column only when the workbook has one, and an inline
   `QProgressBar` (object name `suiteProgress`) shown while reading.
2. Search matches section text through `_section_haystack`. Keep the haystack logic in one helper.
3. Reading runs in `_ReadWorker`. Widgets are updated only in the session or page slots.

## Background job

The CR read runs in one `OfficeJobRunner` job (`_read_operation` in `app/system_matrix/pages.py`): workbook read,
embedded-workbook extraction, parsing, and ECUID matrix all run on the worker. The page only checks for cancellation
before the read starts, since the reader is a single blocking call. Any temporary extraction file is owned by the
reader, not the page. The UI thread only applies the finished `SystemMatrixWorkbook`. Office rule: see the office-core skill, Background jobs.

## Tests

The six CR workbooks in `data/samples/SystemMatrix` share the ECU Info password. Sample-backed cases
skip unless `ECU_INFO_SAMPLE_PASSWORD` is set. Synthetic cases always run.

| File | Covers |
|---|---|
| `test_system_matrix_metadata.py` | Header and footer metadata labels from the six samples |
| `test_system_matrix_parser.py` | Variants, items, option presence (`None` when unreliable), read errors |
| `test_system_matrix_resolution.py` | `resolve_section` for selected, unselected, and multi-selected values |
| `test_system_matrix_sections.py` | Section counts on samples and on synthetic layouts |
| `test_system_matrix_variant_view.py` | `build_variant_view` general fields and section values |
| `test_system_matrix_ui.py` | Navigation entry and page behavior (in-memory tests need no password) |

## Reference

See [reference/playbook.md](reference/playbook.md) for debugging steps and the failure table.
