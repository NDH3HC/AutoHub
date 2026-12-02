# AutoHub HW Info Playbook

## Run

```powershell
cd desktop_shell
python -m pytest tests -k hw_info -q
```

Sample-backed cases in `data/samples/HwInfomation/` need `ECU_INFO_SAMPLE_PASSWORD`. Without it they skip.

## Debugging

| Symptom (message or behavior) | Likely cause | Check |
|---|---|---|
| "This Excel file or attachment is password-protected..." | Encrypted workbook, or attachment, and no matching saved password | Settings > Privacy > Excel workbook passwords, `plain_workbook_bytes`, `_saved_passwords()` |
| "This workbook is damaged and could not be read." | Corrupt zip or invalid OOXML | `read_workbook` and `classify_container` |
| "This file is not a supported Excel workbook (.xlsx or .xlsm)." | Wrong suffix or non-zip data | `UnsupportedWorkbookError` raised from `read_excel_hw_info` |
| "Unsupported file type. Choose an Excel workbook..." | Suffix outside `.xlsx`, `.xlsm`, `.eml`, `.msg` | `read_source` in `hw_info/pages.py` |
| "The email file could not be opened." | `.eml` parse failure | `read_eml` in `email_source.py` |
| "The Outlook message could not be opened." | `.msg` parse failure | `read_msg` in `email_source.py`, OLE streams |
| "Unsupported email file type." | Email reader called with another suffix | `read_email` |
| "No HW table was found in the email body or its Excel attachments." | No HTML table, no plain-text table, no attachment rows | `parse_html_tables`, `parse_plain_text_table`, `_records_from_attachments` |
| "The HW source could not be read." | Unexpected exception in `_ReadWorker` (caught broadly) | Run `read_source` directly in a test to get the traceback |
| Sheet skipped silently | Classified as INSTRUCTION, UNSUPPORTED, or EMPTY | `classify_sheet`, `has_instruction_name`, `_valid_row_count` |
| Header not recognized | Alias missing, or excluded by marker | `field_for_header`, `_alias_hit`, `_EXCLUDED_HEADER_MARKERS`, `_EXACT_ONLY` |
| Short header matches wrong column | Substring match on `mp`, `market`, `remark`, and similar | Keep these in `_EXACT_ONLY` |
| Identifier loses leading zeros or suffix | Value was converted to number | `clean_identifier`, cell values read in `parse_grid` (`excel_reader.py`) |
| Identifier flagged truncated | Customer number matches the visibly truncated pattern | `customer_part_quality` in `quality.py` (`_VISIBLY_TRUNCATED`) |
| Row missing in table | Row has no usable Honda part number, so it is dropped | `build_record` in `records.py`. `WarningCode.ROW_SKIPPED_MISSING_ID` exists, but grep found no emitter in core, so do not rely on it. |
| Records merged unexpectedly | Same Honda key with the same S/B pair | `build_dataset` and `_merged` |
| Warning "Conflict: ... maps to N different S/B pairs." | Honda key maps to multiple S/B pairs | Expected. Check the source rows. Records are kept, not overwritten. |
| "B Number differs only by suffix across sources; merged." | Same base, different `-NN` suffix | `_SUFFIX` and `_mapping` |
| Conflicts filter empty but conflicts exist | Key compared differently | `comparison_key` vs `conflicting_keys` |
| Search misses a record | Haystack missing a field, or term not in any field | `_haystack` in `view.py` |
| Copy lines contain `-` for numbers | Expected for table copy. `copy_numbers` skips blanks instead. | `display_value` vs `copy_numbers` |
| Page stuck in reading state | Failure path not clearing state | `_on_read_failed` must call `_set_reading(False)` and clear `_worker` |

## Checklist before merging an HW Info change

- [ ] Identifiers stay strings. Leading zeros and suffixes are preserved.
- [ ] `build_dataset` never overwrites a mapping. Conflicts keep every record.
- [ ] A missing S or B is never filled from another row, except from an email attachment that has the same Honda key.
- [ ] Errors and warnings contain no passwords, cell values, or body text.
- [ ] `view.py` returns the rows and text. The page does not format copy output.
- [ ] Synthetic fixtures contain no personal data.
- [ ] `python -m pytest tests -k hw_info -q` passes from `desktop_shell/`.
