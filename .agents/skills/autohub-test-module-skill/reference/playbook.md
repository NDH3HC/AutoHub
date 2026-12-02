# AutoHub Test Module Playbook

Use this file with [SKILL.md](../SKILL.md). Every message quoted here is copied from source.

## Debugging table

| Symptom | Where to look | Check |
|---|---|---|
| A COM case runs by default | `ExcelTestCase` flags in `desktop_shell/app/testing/excel_suite.py` `CATALOG` | Default selection is a test-runner concern. It excludes `destructive` and `requires_com` cases. Check the flags. |
| A PPTX case is unexpectedly off or on | `CATALOG` and `DEFAULT_SELECTED` in `pptx_suite_runner.py` | Only `PptxCase` entries with `default=True` are selected. |
| The source file changed after a write test | `ExcelHandlerTestSuite.run` and `PptxHandlerTestSuite.run` | Write cases must run on a temp copy. Check `_run_write_tests` (Excel) and `_run_write` (PPTX), and that `_cleanup` deletes the temp folder. |
| `ValueError: Unknown Excel test: <id>` | `ExcelHandlerTestSuite._catalog_case` | The selected id is not in the catalog passed to the suite. |
| `ValueError: Unknown PowerPoint test: <id>` | `PptxHandlerTestSuite._case` | The selected id is not in `CATALOG`. |
| "Select an .xlsx or .xlsm workbook." | `ExcelHandlerTestSuite.validate_source` | The suffix is not in `WORKBOOK_EXTENSIONS`. |
| "Workbook file was not found." | `ExcelHandlerTestSuite.validate_source` | The path is not a file. |
| "Select a .pptx or .pptm presentation." | `PptxHandlerTestSuite.validate_source` | The suffix is not in `PRESENTATION_EXTENSIONS`. |
| "Presentation file was not found." | `PptxHandlerTestSuite.validate_source` | The path is not a file. |
| Hidden slides are missing from export | `HIDDEN_SLIDE_NOTE` in `pptx_suite_runner.py` | This is a known backend limit, not a bug. The note is "Hidden-slide inclusion is not supported by the current PowerPoint export backend." |
| A nav entry shows the wrong page | `page_factory` in `module.py` | Feature keys (`ecu_info`, `system_matrix`, `hw_info`, `kom_info`, `mastersheet`) are routed before the fallback to `build_test_pages`, which returns Overview. Check the key string matches exactly. |
| PROJECT DATA heading missing from secondary navigation | `NavigationEntry.group` empty on a Project Data entry, or `NavigationPanel.set_module` not rebuilt | Check `group="Project Data"` on each Project Data entry in `module.py`. The heading is `QLabel#navGroupLabel`. |
| A Verification or Suites/Results entry reappears | A navigation entry or card was re-added to `module.py` or `OverviewPage` | Verification UI was removed. Handler verification is automated only. Remove the entry; do not add a manual page. |
| A group heading is clickable or shows a hand cursor | A heading was given a click handler or cursor | Headings must stay plain `QLabel`s with the normal cursor. Only `NavigationItem` and cards are clickable. |
| Route ID changed after regrouping | `NavigationEntry.key` edited | Keys are stable. Change only `group`, `label`, or order. Check `test_route_ids_and_labels_are_unchanged`. |
| Overview status says Loaded after a failed load | Status read from a session that was not updated on failure | Status reads `sheet`, `workbook`, `dataset`, `result`, and the MasterSheet view-model flags. Check that the owning page only calls `apply` on success. |
| Overview status is stale | `refresh_status` not called | It runs when the Overview is built and on `showEvent`. Check the `ProjectSessions` references in `module.py`. |
| Overview starts an Office job | A card or status path calls a runner | Overview must not call `OfficeJobRunner.start`. Only feature pages start jobs. |
| Overview cards stretch past the content cap | `_OVERVIEW_MAX_WIDTH` removed from `body` | `OverviewPage.__init__` caps the body at `_OVERVIEW_MAX_WIDTH` (1200 px). |
| Verification grid has three columns on a wide window | `max_columns` not passed to `SuiteCardGrid` | Overview grids pass `max_columns=_OVERVIEW_MAX_COLUMNS`. The default of 3 stays for other callers. |
| A handler-debug card or `Open Suite` button reappears on Overview | `OverviewPage` in `excel_pages.py` | Handler verification is automated only. Remove the card; do not add a manual handler page. |
| Child-page header appears twice | A wrapper adds a title above the existing page header | Child pages keep their own `_header`. Overview must not wrap them. |
| Full suite stalls with no output | Combined run in one process; shared stylesheet in `ThemeManager.apply` | Each file passes alone. Use `-o faulthandler_timeout=45` to see the blocked stack. Run files in bounded groups. |
| Excel COM test fails on a machine without Excel | `com_available()` | It only checks that `win32com.client` imports. The COM tests start Excel themselves, so a failure there is about Excel, not pywin32 alone. |
| Integration test skipped | `AUTOHUB_RUN_COM_TESTS` | The integration tests skip unless the variable is `1`. This is expected in CI. |

## Adding a suite (checklist)

1. Create `app/testing/<name>_suite_runner.py` that calls only the handler layer. It must not import `openpyxl`, `python-pptx`, or `win32com`.
2. Define a catalog with ids, names, group, and flags (`destructive`, `requires_com`, and `default` for PPTX).
3. Run read, write, and COM cases in separate batches. Write cases use a temp copy; the source is read-only.
4. Sanitize every message with the suite's `_sanitize`. No cell values, paths, or secrets.
5. Add the models in `<name>_models.py` (Qt-free).
6. Do not add a UI page for the suite. Handlers are infrastructure, verified through automated tests only.
7. Add tests next to the existing `test_excel_*.py` and `test_pptx_*.py` files.

## Verification checklist

- [ ] No handler-level imports leak into the runner (`openpyxl`, `pptx`, `win32com`).
- [ ] Destructive cases run on a temp copy, and `_cleanup` removes it.
- [ ] Default selection matches the table in `SKILL.md`.
- [ ] Error messages quote the source text exactly. Passwords, paths, and cell values do not appear.
- [ ] Overview shows only Project Data cards and status. No Verification section or handler UI exists.
- [ ] Integration tests stay gated by `AUTOHUB_RUN_COM_TESTS=1` and the `com` marker.
