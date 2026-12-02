# AutoHub ECU Info Playbook

## Run

```powershell
cd desktop_shell
python -m pytest tests -k ecu_info -q
```

Sample workbooks live in `data/samples/EcuInfoSheet/`. Tests that need them skip when absent.

## Debugging

| Symptom | Likely cause | Check |
|---|---|---|
| "This CR workbook is password protected" | Encrypted file and no saved password matches | Settings > Privacy > Excel workbook passwords |
| "None of the saved workbook passwords opened this CR workbook." | Wrong saved passwords or wrong order | `ConfiguredPasswordProvider` order, `_saved_passwords()` |
| "No embedded ECU Info Sheet with a Factory_event sheet was found" | Sheet renamed, or the embedded part is not in `xl/embeddings/` | List `namelist()` of the package and sheet names |
| "The CR workbook is not a readable Excel package." | Corrupt zip, or wrong file type | Confirm `.xlsx` or `.xlsm` and that the file opens in Excel |
| Engine family blank | `1) issue cr` sheet missing or label moved | `read_engine_family` and `_ENGINE_FAMILY_LABEL` |
| Variant row missing | MP fails `is_valid_mp`, or row is an instruction row | `_VALID_MP` pattern and `test_ecu_info_valid_variants.py` |
| Section heading shows as an event | Event-name rule not applied | `parse_factory_event` section title handling |
| Second event copies values from the first | Group head row or cell scan not reset per event | `_group` in `parser.py` and `test_ecu_info_multi_event.py` |
| Event filter has duplicate or wrong order | `events()` dedup or order | `query.events` |
| Copied TSV has wrong columns | `COLUMNS` and `VariantRow.cells()` out of sync | `query.py` |
| UI does not update after reading | Worker result not delivered to session, or `loaded` not connected | `_ReadWorker`, `EcuInfoSession.loaded`, `ResultsPage` |
| Long text cut off in table | Width map not set for the column | `_COMPACT_WIDTHS` and `_WIDE_COLUMNS` in `ecu_info/pages.py` |

## Checklist before merging an ECU Info change

- [ ] `reader.py` is still the only file that opens the workbook.
- [ ] `parser.py` takes a `SheetGrid`, not a path.
- [ ] Error text is fixed and contains no password or cell content.
- [ ] `COLUMNS`, `VariantRow.cells()`, and the table headers agree.
- [ ] Tests for `data/samples/EcuInfoSheet` still pass.
- [ ] `python -m pytest tests -k ecu_info -q` passes from `desktop_shell/`.
