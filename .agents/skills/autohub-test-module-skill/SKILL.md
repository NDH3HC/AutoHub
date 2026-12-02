---
name: autohub-test-module-skill
description: >
  Guides work on the AutoHub Test module: Overview and the Project Data pages (ECU Info, System Matrix,
  HW Info, KoM Info, MasterSheet). Handler verification is automated only; the Test module has no Suites,
  Results, or Handler Test UI. Covers the handler suite catalogs and runners that the automated tests use,
  the read-only and temp-copy safety rules, and the Overview contract. Use when changing `build_test_module`,
  Overview cards, the Project Data navigation, or the handler suite runners. Triggers on: "Test module",
  "Overview", "Project Data", "build_test_module", "ExcelHandlerTestSuite", "PptxHandlerTestSuite",
  "excel_suite", "pptx_suite_runner".
languages:
  - Python
category: unit-testing
license: MIT
metadata:
  author: AutoHub
  version: "1.0"
---

# AutoHub Test Module Skill

The Test module is the navigation host for Overview and the Project Data feature pages. Handlers are
infrastructure: they are verified through automated tests (handler, unit, regression, and COM), not through an
end-user Handler Test page. Suite logic runs in Qt-free runners (`app/testing/`) that only the automated tests
call. The module is built by `build_test_module(navigate)` in `desktop_shell/app/testing/module.py`.

## Key files

| Concern | File |
|---|---|
| Module definition, navigation, page factory (`build_test_module`, `_ecu_info_page`) | `desktop_shell/app/testing/module.py` |
| Overview page, Project Data cards, status (`OverviewPage`, `_NavCard`, `_project_status`, `build_test_pages`) | `desktop_shell/app/testing/excel_pages.py` |
| Excel catalog, runner, COM check (`CATALOG`, `ExcelHandlerTestSuite`, `com_available`) | `desktop_shell/app/testing/excel_suite.py` |
| Excel models (`ExcelTestCase`, `ExcelTestResult`, `ExcelRunSummary`) | `desktop_shell/app/testing/excel_models.py` |
| PPTX catalog and runner (`CATALOG`, `DEFAULT_SELECTED`, `PptxHandlerTestSuite`) | `desktop_shell/app/testing/pptx_suite_runner.py` |
| PPTX models (`PptxTestResult`, `PptxRunSummary`, `SlideOption`) | `desktop_shell/app/testing/pptx_test_models.py` |

## Navigation

`build_test_module` returns a `ModuleDefinition` with key `test` (AppBar label "Test"). Overview has no group
heading. The five Project Data entries share one `Project Data` heading:

```text
Test
├─ Overview                     (overview)
└─ PROJECT DATA
   ├─ ECU Info                  (ecu_info)
   ├─ System Matrix             (system_matrix)
   ├─ HW Info                   (hw_info)
   ├─ KoM Info                  (kom_info)
   └─ MasterSheet               (mastersheet)
```

| Key | Group | Label | Page |
|---|---|---|---|
| `overview` | (none) | Overview | `OverviewPage` in `excel_pages.py` (status and Project Data cards only) |
| `ecu_info` | Project Data | ECU Info | `_ecu_info_page` (ECU Info overview and variants in one scroll area) |
| `system_matrix` | Project Data | System Matrix | `SystemMatrixPage` |
| `hw_info` | Project Data | HW Info | `HwInfoPage` |
| `kom_info` | Project Data | KoM Info | `KoMInfoPage` |
| `mastersheet` | Project Data | MasterSheet | `MasterSheetPage` |

Rules for this contract:

- Route IDs (`overview`, `ecu_info`, `system_matrix`, `hw_info`, `kom_info`, `mastersheet`) are stable. Only
  group, label, and order may change. `NavigationHistory` and deep links depend on them.
- `NavigationEntry.group` is optional. An empty group keeps an entry in the flat list with no heading. Do not
  add a group heading for a single item.
- The only group heading is `PROJECT DATA`. It is a `QLabel` (`navGroupLabel`) with the normal cursor. It is
  not clickable.
- `Test` appears once in the AppBar. The feature pages are not AppBar items.
- Opening Test restores the last child page the shell remembers, as it does for every module. The first
  open lands on Overview. Do not change this without updating the Settings tests that depend on it.
- The Overview cards and the secondary navigation both call the same `navigate(module_key, entry_key)`
  route, so they open the same cached page instance.

### Overview contract

- Overview is navigation and status only. It reads the in-memory sessions (`EcuInfoSession.sheet`,
  `SystemMatrixSession.workbook`, `HwInfoSession.dataset`, `KoMInfoSession.result`, and the MasterSheet
  view model flags). It never reparses a workbook or PPTX, starts an Office job, or changes job state.
- Status shows Loaded or Not loaded for each feature. MasterSheet shows Modified when it has unsaved cells.
- Project Data cards are whole-card click targets with accessible names `Open <label>`. Overview has no
  Verification section, no Suites or Results card, and no handler test information.
- The Overview content is capped at 1200 px and uses two columns on wide windows and one column on narrow
  windows.
- Child pages keep their own headers and logic. Overview does not wrap them in another title layer.

`page_factory` routes the five feature keys to their own session objects. Any other key goes to
`build_test_pages(module, entry, navigate, project)`, which returns Overview. Each feature session is created
once per `build_test_module` call.

Settings is not an entry in this module. It is a separate registered module with `show_in_app_bar=False`,
opened through More (...) > Settings or Ctrl+, (see the shell skill). Back from Settings returns to the
previous Test page, for example Test > MasterSheet.

## Excel suite catalog

`CATALOG` in `excel_suite.py` has 12 cases in three groups:

- Basic operations (read-only): `open`, `list_sheets`, `info`, `read_range`, `find_headers`.
- Write operations (`destructive=True`): `write_value`, `save_as`, `atomic_save`, `backup`.
- COM operations (`requires_com=True`): `com_connection`, `recalculate`, `full_rebuild`.

`ExcelHandlerTestSuite.run` splits selected cases into three batches: read, write, and COM. Each batch has
its own runner. `com_available()` only checks that `win32com.client` imports. Excel is started by the COM tests.
The automated tests call these runners directly; no UI route exposes them.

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
- Excel password candidates come from `ExcelPasswordProvider`. PPTX candidates come from
  `password_candidates`. Passwords are never shown in results.
- Messages are sanitized (`_sanitize`). Results carry no cell values, paths, or secrets.

## Tests

Run from `desktop_shell/`. Run the files you changed, for example:

```powershell
python -m pytest tests/test_pptx_ui.py tests/test_excel_suite.py -q
```

| File | Covers (from file docstring or imports) |
|---|---|
| `test_excel_suite.py` | Excel suite run and results, including worksheet-name reporting |
| `test_excel_password_attempts.py` | Protected-open retry order, first success, sanitized failure (COM fake) |
| `test_excel_worker.py` | Excel job runs off the UI thread, reports progress, honors cancellation |
| `test_excel_com_integration.py` | Real Excel; marked `com`; skipped unless `AUTOHUB_RUN_COM_TESTS=1` |
| `test_pptx_ui.py` | Privacy page: PowerPoint password cards, rows, order, store separation |
| `test_pptx_theme.py` | Light and Dark theme for the Overview card and Privacy icons |
| `test_pptx_com_integration.py` | Real PowerPoint; marked `com`; Windows only; skipped unless `AUTOHUB_RUN_COM_TESTS=1` |
| `test_overview_layout.py` | Overview card grid: columns, equal widths, wrap, and rebuild on width change |
| `test_test_workspace_navigation.py` | Overview then PROJECT DATA navigation, one AppBar item, Overview cards and status, cursors, wide and narrow layout, back/forward, single-job guard, no Verification UI |
| `test_ecu_info_ui.py`, `test_hw_info_ui.py`, `test_kom_info_ui.py`, `test_mastersheet_ui.py`, `test_system_matrix_ui.py` | Feature pages reached through `build_test_module` |

The other `test_excel_*.py` and `test_pptx_*.py` files cover engine, encryption, and COM behavior. Read the
file's docstring before you assume its scope.

The `com` marker is declared in `pytest.ini` as "requires Microsoft Excel and pywin32 (optional integration
test)". Integration tests are also gated by `AUTOHUB_RUN_COM_TESTS=1`. Run them only on Windows with Office
installed.

See [reference/playbook.md](reference/playbook.md) for debugging steps and the failure table.
