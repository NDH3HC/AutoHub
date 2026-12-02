# AutoHub System Matrix Playbook

## Run

```powershell
cd desktop_shell
python -m pytest tests -k system_matrix -q
```

Set `ECU_INFO_SAMPLE_PASSWORD` to run sample-backed cases against `data/samples/SystemMatrix/`.
Without it, those cases skip and only synthetic cases run.

## Debugging

| Symptom (message or behavior) | Likely cause | Check |
|---|---|---|
| "The CR workbook has no Attachments sheet, so no embedded System Matrix was found." | Workbook has no `Attachments` sheet | Sheet names via `openpyxl` in read-only mode |
| "No embedded System Matrix workbook was found in this CR workbook." | No embedded part has both a matrix sheet and an ECUID sheet | `_embedded_candidates`, `_is_system_matrix`, `is_matrix_sheet`, `is_ecuid_sheet` |
| "The embedded System Matrix workbook is corrupt and could not be opened." | Embedded bytes are not a valid workbook | Extract `xl/embeddings/*` and open it directly |
| "This CR workbook is password protected..." or "None of the saved workbook passwords..." | Encrypted file, no matching saved password | Settings > Privacy > Excel workbook passwords, and `_plain_package` |
| "no variant columns were found in the System Matrix sheet" | `_find_variant_header` cannot locate the header row within `_HEADER_SEARCH_ROWS` | Header row position and label columns (`_MATRIX_LABEL_COLUMNS`) |
| "no category column..." or "no description column..." | Label block moved, or header text changed | `_category_column`, `_description_column` |
| Option column missing, warning shown | No reliable `COND` header, so `option` is `None` | Header row for exact `cond` text. Only `.xlsm` samples carry it. |
| Option values look like part numbers or codes | Code matched a non-selection value | `_OPTION_CODE` and `SELECTION_MARKERS` |
| Section shows no selected values for a variant | Selection marker is not `O`, or wrong variant index | `resolve_section` and the index passed to `build_variant_view` |
| Section appears twice or with the wrong code | Section name and code parsed from the wrong column | `_section_name_column`, `_section_code`, `_aux_code` |
| Metadata field empty | Label not in `_HEADER_METADATA_LABELS` or variant_view mapping | `parse_metadata` and the label list in `variant_view.py` |
| Search misses a section | Haystack built from wrong fields | `_section_haystack` in `system_matrix/pages.py` |
| Page does not update after open | Worker result not delivered, or progress left visible | `_ReadWorker`, `SystemMatrixSession.loaded`, `suiteProgress` |

## Checklist before merging a System Matrix change

- [ ] Parsing stays in `parser.py` and takes a `SheetGrid`. No file access there.
- [ ] Option is `None` wherever the COND header is not found. No guessed values.
- [ ] Only `SELECTION_MARKERS` count as selections. Multi-selections are all kept.
- [ ] Japanese metadata labels are written as Unicode escapes in tests.
- [ ] Error text contains no passwords and no cell content.
- [ ] Sample-backed expected counts were measured from the workbooks, not assumed.
- [ ] `python -m pytest tests -k system_matrix -q` passes from `desktop_shell/`.
