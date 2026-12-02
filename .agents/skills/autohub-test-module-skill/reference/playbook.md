# AutoHub Test Module Playbook

Use this file with [SKILL.md](../SKILL.md). Every message quoted here is copied from source.

## Debugging table

| Symptom | Where to look | Check |
|---|---|---|
| A COM case runs by default | `_DEFAULT_SELECTED` in `desktop_shell/app/testing/excel_pages.py` | It excludes `destructive` and `requires_com` cases. Check the `ExcelTestCase` flags in `excel_suite.py` `CATALOG`. |
| A PPTX case is unexpectedly off or on | `CATALOG` and `DEFAULT_SELECTED` in `pptx_suite_runner.py` | Only `PptxCase` entries with `default=True` are selected. |
| The source file changed after a write test | `ExcelHandlerTestSuite.run` and `PptxHandlerTestSuite.run` | Write cases must run on a temp copy. Check `_run_write_tests` (Excel) and `_run_write` (PPTX), and that `_cleanup` deletes the temp folder. |
| `ValueError: Unknown Excel test: <id>` | `ExcelHandlerTestSuite._catalog_case` | The selected id is not in the catalog passed to the suite. |
| `ValueError: Unknown PowerPoint test: <id>` | `PptxHandlerTestSuite._case` | The selected id is not in `CATALOG`. |
| "Select an .xlsx or .xlsm workbook." | `ExcelHandlerTestSuite.validate_source` | The suffix is not in `WORKBOOK_EXTENSIONS`. |
| "Workbook file was not found." | `ExcelHandlerTestSuite.validate_source` | The path is not a file. |
| "Select a .pptx or .pptm presentation." | `PptxHandlerTestSuite.validate_source` | The suffix is not in `PRESENTATION_EXTENSIONS`. |
| "Presentation file was not found." | `PptxHandlerTestSuite.validate_source` | The path is not a file. |
| Hidden slides are missing from export | `HIDDEN_SLIDE_NOTE` in `pptx_suite_runner.py` | This is a known backend limit, not a bug. The note is "Hidden-slide inclusion is not supported by the current PowerPoint export backend." |
| A nav entry shows the wrong page | `page_factory` in `module.py` | Feature keys (`ecu_info`, `system_matrix`, `hw_info`, `kom_info`, `mastersheet`) are routed before the fallback to `build_test_pages`. Check the key string matches exactly. |
| Overview card missing for a suite | `SUITES` in `suite_registry.py` | Add the `SuiteDefinition` to `SUITES`, then check `test_overview_layout.py`. |
| Excel COM test fails on a machine without Excel | `com_available()` | It only checks that `win32com.client` imports. The COM tests start Excel themselves, so a failure there is about Excel, not pywin32 alone. |
| Integration test skipped | `AUTOHUB_RUN_COM_TESTS` | The integration tests skip unless the variable is `1`. This is expected in CI. |

## Adding a suite (checklist)

1. Create `app/testing/<name>_suite_runner.py` that calls only the handler layer. It must not import `openpyxl`, `python-pptx`, or `win32com`.
2. Define a catalog with ids, names, group, and flags (`destructive`, `requires_com`, and `default` for PPTX).
3. Run read, write, and COM cases in separate batches. Write cases use a temp copy; the source is read-only.
4. Sanitize every message with the suite's `_sanitize`. No cell values, paths, or secrets.
5. Add the models in `<name>_models.py` (Qt-free).
6. Add the pages in `<name>_pages.py` and wire them through `build_test_pages`.
7. Add a `SuiteDefinition` to `SUITES` in `suite_registry.py`.
8. Add tests next to the existing `test_excel_*.py` and `test_pptx_*.py` files, and run `test_overview_layout.py`.

## Verification checklist

- [ ] No handler-level imports leak into the runner (`openpyxl`, `pptx`, `win32com`).
- [ ] Destructive cases run on a temp copy, and `_cleanup` removes it.
- [ ] Default selection matches the table in `SKILL.md`.
- [ ] Error messages quote the source text exactly. Passwords, paths, and cell values do not appear.
- [ ] `SUITES` and the Overview cards agree.
- [ ] Integration tests stay gated by `AUTOHUB_RUN_COM_TESTS=1` and the `com` marker.
