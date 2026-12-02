# AutoHub KoM Info Playbook

## Run

```powershell
cd desktop_shell
python -m pytest tests -k kom -q
```

Sample-backed checks read `data/samples/KoM`. They skip when that folder is missing. Never print or commit
sample content.

## Debugging

| Symptom (message or behavior) | Likely cause | Check |
|---|---|---|
| "This KoM presentation could not be opened." | `PptxHandler.open` failed | `_ReadWorker.run` in `kom_info/pages.py`, then `PptxHandler.open` |
| "This KoM presentation could not be read." | Unexpected exception during `load_kom` | Call `load_kom(path)` directly in a test to get the traceback |
| "Presentation is encrypted; this section could not be verified without the decrypted file." | Encrypted source, `assemble_encrypted` used | Expected for encrypted files. No password is requested. |
| "Section not found in this KoM layout" | Section title or table not matched in this layout | `build_scope`, `slide_evidence`, `detect` (regulations), `is_ems_table`, `is_functions_title` |
| Section shows "Section found, but this layout is not fully supported." | `FOUND_BUT_UNSUPPORTED` | Layout check in the section parser |
| Section shows "This section could not be read." | `SectionStatus.ERROR` | Section parser traceback |
| Section shows `PARTIALLY_PARSED` with no message | `_STATUS_TEXT` has no entry for `PARSED` or `PARTIALLY_PARSED` | Expected today. Add a status text if the UI must explain it. |
| Overview field shows "-" | No reliable candidate, or `VALUE_CONFLICT` | `_pick` in `overview.py`. Check `conflicts` and `alternates` on `OverviewField`. |
| "VALUE_CONFLICT at tier SCOPE_EXPLICIT: no documented rule selects one" | Two different values at the best tier | Expected rule. Do not pick one silently. |
| Milestone or timing text shown as model year | Timing token passed to `scope_candidates` | `_MILESTONE` and `_DECIMAL_MY` in `scope_parser.py` |
| Market or variants always "-" | No production path produces these candidates | Known gap. Confirm with a grep of `build_overview` callers. |
| Basic table merged across block types | Variant matrix, label/value, and raw tables must stay separate | `_basic_tables` in `kom_info/pages.py` |
| EMS table shows empty S or B columns | Columns added without source data | `_ems_table` only includes columns the source carries |
| Regulations not detected | Signal count below `REGULATION_SIGNAL_THRESHOLD` | `regulations.py` `_SIGNALS` and `HEADER_SCAN_ROWS` |
| Search hides a row unexpectedly | Query text not in any cell of that row | `_SectionView` filter in `kom_info/pages.py` |

## Checklist before merging a KoM change

- [ ] Every value keeps source text, slide number, and extraction method.
- [ ] Unresolved values stay explicit (`-` or `NOT_FOUND`). Nothing is inferred.
- [ ] Encrypted sources produce `ENCRYPTED_UNVERIFIED` for every required section.
- [ ] Only Overview tier rules change tier handling. Lower tiers never override higher tiers.
- [ ] `_STATUS_TEXT` covers any new `SectionStatus` value used in the UI.
- [ ] `_ReadWorker` never touches widgets. Progress uses the `STAGES` strings.
- [ ] Synthetic fixtures contain no real content. Sample-backed tests skip without `data/samples/KoM`.
- [ ] `python -m pytest tests -k kom -q` passes from `desktop_shell/`.
