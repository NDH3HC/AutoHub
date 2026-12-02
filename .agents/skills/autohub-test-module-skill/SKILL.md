---
name: autohub-test-module-skill
description: >
  Guides work on the AutoHub Test module: the navigation shell that hosts the Excel Handler and PPTX Handler
  test suites (Overview, Suites, Results) and embeds the ECU Info, System Matrix, HW Info, KoM Info, and
  MasterSheet pages. Covers the suite catalogs, default selection and COM gating, the read-only and temp-copy
  safety rules, and the suite registry used for Overview cards. Use when changing `build_test_module`,
  suite catalogs, suite runners, suite pages, Overview cards, or the Test module navigation. Triggers on:
  "Test module", "test suite", "Excel Handler test", "PPTX Handler test", "Run Tests", "Suites page",
  "Results page", "suite_registry", "SuiteCard", "build_test_module", "ExcelHandlerTestSuite",
  "PptxHandlerTestSuite".
languages:
  - Python
category: unit-testing
license: MIT
metadata:
  author: AutoHub
  version: "1.0"
---

# AutoHub Test Module Skill

The Test module is the navigation host for handler test suites and for several feature pages. Suite logic
runs in Qt-free runners (`app/testing/`). Pages only build controls and display results. The module is
built by `build_test_module(navigate)` in `desktop_shell/app/testing/module.py`.

## Key files

| Concern | File |
|---|---|
| Module definition, navigation, page factory (`build_test_module`, `_ecu_info_page`) | `desktop_shell/app/testing/module.py` |
| Suite metadata for Overview cards (`SuiteDefinition`, `SUITES`, `suite_by_id`) | `desktop_shell/app/testing/suite_registry.py` |
| Overview card (`SuiteCard`) | `desktop_shell/app/testing/suite_card.py` |
| Shows the Excel or PPTX page for the active suite (`SuiteSwitcher`) | `desktop_shell/app/testing/suite_switcher.py` |
| Excel catalog, runner, COM check (`CATALOG`, `ExcelHandlerTestSuite`, `com_available`) | `desktop_shell/app/testing/excel_suite.py` |
| Excel models (`ExcelTestCase`, `ExcelTestResult`, `ExcelRunSummary`) | `desktop_shell/app/testing/excel_models.py` |
| Excel pages (`ExcelSession`, `SuitesPage`, `ResultsPage`, `OverviewPage`, `build_test_pages`) | `desktop_shell/app/testing/excel_pages.py` |
| PPTX catalog and runner (`CATALOG`, `DEFAULT_SELECTED`, `PptxHandlerTestSuite`) | `desktop_shell/app/testing/pptx_suite_runner.py` |
| PPTX models (`PptxTestResult`, `PptxRunSummary`, `SlideOption`) | `desktop_shell/app/testing/pptx_test_models.py` |
| PPTX pages (`PptxSession`, `PptxSuitesPage`, `PptxResultsPage`) | `desktop_shell/app/testing/pptx_pages.py` |

## Navigation

`build_test_module` returns a `ModuleDefinition` with key `test` and these entries in order:

| Key | Label | Page |
|---|---|---|
| `overview` | Overview | Suite cards (`OverviewPage` in `excel_pages.py`, `SuiteCard` from `suite_card.py`) |
| `suites` | Suites | `SuiteSwitcher` shows Excel `SuitesPage` or PPTX `PptxSuitesPage` for the active suite |
| `results` | Results | Excel `ResultsPage` or PPTX `PptxResultsPage` |
| `ecu_info` | ECU Info | `_ecu_info_page` (ECU Info overview and variants in one scroll area) |
| `system_matrix` | System Matrix | `SystemMatrixPage` |
| `hw_info` | HW Info | `HwInfoPage` |
| `kom_info` | KoM Info | `KoMInfoPage` |
| `mastersheet` | MasterSheet | `MasterSheetPage` |

`page_factory` routes the five feature keys to their own session objects. Any other key goes to
`build_test_pages(module, entry, session, navigate, pptx_session)`. Each feature session is created once
per `build_test_module` call.

Settings is not an entry in this module. It is a separate registered module with `show_in_app_bar=False`,
opened through More (...) > Settings or Ctrl+, (see the shell skill). Back from Settings returns to the
previous Test page, for example Test > MasterSheet.

## Suite registry

`suite_registry.py` lists two `SuiteDefinition` values (`SUITES`):

- `excel_handler`: title "Excel Handler", engine description "openpyxl + Excel COM".
- `pptx_handler`: title "PPTX Handler", engine description "python-pptx + PowerPoint COM".

`suite_by_id(suite_id)` returns one definition and raises `StopIteration` when the id is unknown.

## Excel suite catalog

`CATALOG` in `excel_suite.py` has 12 cases in three groups:

- Basic operations (read-only): `open`, `list_sheets`, `info`, `read_range`, `find_headers`.
- Write operations (`destructive=True`): `write_value`, `save_as`, `atomic_save`, `backup`.
- COM operations (`requires_com=True`): `com_connection`, `recalculate`, `full_rebuild`.

`ExcelHandlerTestSuite.run` splits selected cases into three batches: read, write, and COM. Each batch has
its own runner. `_DEFAULT_SELECTED` in `excel_pages.py` contains only cases that are neither destructive nor
COM. `com_available()` only checks that `win32com.client` imports. Excel is started by the COM tests.

## PPTX suite catalog

`CATALOG` in `pptx_suite_runner.py` has 16 cases:

- Basic operations (read-only): `pptx_open`, `pptx_info`, `pptx_list_slides`, `pptx_titles`, `pptx_text`
  (default selected), and `pptx_shapes`, `pptx_tables`, `pptx_notes` (not default).
- Write operations (`destructive=True`): `pptx_replace_text`, `pptx_add_slide`, `pptx_save_as`,
  `pptx_atomic_save`, `pptx_backup`.
- PowerPoint COM operations (`requires_com=True`): `pptx_com_connection`, `pptx_export_pdf`,
  `pptx_export_images`.

`DEFAULT_SELECTED` is the set of cases with `default=True`. The hidden-slide note is
"Hidden-slide inclusion is not supported by the current PowerPoint export backend."

## Safety rules

- The source is opened read-only. Write cases run on a temporary copy, deleted after the run.
- Each run owns its temp folder. Nothing is shared between runs.
- Export cases write to the user's output directory when one is given, otherwise to a temporary folder
  that is removed after the run.
- The Excel runner calls `ExcelHandler` and its helpers only. It must never import `openpyxl` or
  `win32com` directly. The PPTX runner calls `PptxHandler` only. It must never import `python-pptx` or
  `win32com` directly.
- Excel password candidates come from `ExcelPasswordProvider` (`_configured_provider`). PPTX candidates
  come from `password_candidates` (`_configured_passwords`). Passwords are never shown in results.
- Messages are sanitized (`_sanitize`). Results carry no cell values, paths, or secrets.

## Tests

Run from `desktop_shell/`. Run the files you changed, for example:

```powershell
python -m pytest tests/test_pptx_ui.py tests/test_excel_suite.py -q
```

| File | Covers (from file docstring or imports) |
|---|---|
| `test_excel_suite.py` | Excel suite run and results |
| `test_excel_worksheet_selector.py` | One sheet list drives the combo, the run, and the file change |
| `test_excel_password_attempts.py` | Protected-open retry order, first success, sanitized failure (COM fake) |
| `test_excel_worker.py` | Excel job runs off the UI thread, reports progress, honors cancellation |
| `test_excel_com_integration.py` | Real Excel; marked `com`; skipped unless `AUTOHUB_RUN_COM_TESTS=1` |
| `test_pptx_ui.py` | Overview, Suites, slide selector, Results, keyboard routing, Privacy |
| `test_pptx_theme.py` | Light and Dark theme for the PPTX Overview card and Privacy icons |
| `test_pptx_com_integration.py` | Real PowerPoint; marked `com`; Windows only; skipped unless `AUTOHUB_RUN_COM_TESTS=1` |
| `test_overview_layout.py` | Overview layout built from `SUITES` |
| `test_ecu_info_ui.py`, `test_hw_info_ui.py`, `test_kom_info_ui.py`, `test_mastersheet_ui.py`, `test_system_matrix_ui.py` | Feature pages reached through `build_test_module` |

The other `test_excel_*.py` and `test_pptx_*.py` files cover engine, encryption, and COM behavior. Read the
file's docstring before you assume its scope.

The `com` marker is declared in `pytest.ini` as "requires Microsoft Excel and pywin32 (optional integration
test)". Integration tests are also gated by `AUTOHUB_RUN_COM_TESTS=1`. Run them only on Windows with Office
installed.

See [reference/playbook.md](reference/playbook.md) for debugging steps and the failure table.
