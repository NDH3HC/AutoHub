---
name: autohub-kom-info-skill
description: >
  Guides work on the AutoHub KoM Info feature: reads one KoM PowerPoint presentation (.pptx/.pptm) and builds
  a document with five sections (Basic Specification, Regulations & Hardware, EMS Components, Functions & ECU
  Variants, Scope), plus an Overview of project, model year, market, displacement, cylinders, and variants.
  Use when changing KoM section parsers, section statuses, Overview tier rules, encrypted presentation
  handling, or the KoM Info page. Triggers on: "KoM", "KoM Info", "kom presentation", "Basic Specification",
  "Scope of Development Work", "EMS components", "Functions and ECU variants", "Overview tier", "KoM pptx",
  "VALUE_CONFLICT".
languages:
  - Python
category: unit-testing
license: MIT
metadata:
  author: AutoHub
  version: "1.0"
---

# AutoHub KoM Info Skill

KoM Info reads one PowerPoint deck and extracts sections into typed models. Each value keeps its source
text, slide number, and extraction method. Unresolved values stay explicit and are never guessed. The core
is Qt-free. The page only displays results.

## Key files

| Concern | File |
|---|---|
| Orchestration and `STAGES` progress strings (`load_kom`, `KoMLoadResult`) | `desktop_shell/app/core/kom/loader.py` |
| Section types, statuses, blocks, field candidates (`SectionType`, `SectionStatus`, `BlockType`, `FieldConfidence`) | `desktop_shell/app/core/kom/models.py` |
| Section outcomes and document assembly (`REQUIRED_SECTIONS`, `assemble_encrypted`, `assemble_readable`) | `desktop_shell/app/core/kom/document.py` |
| Scope parsing and fields (`build_scope`, `scope_parser.py`, `scope_section.py`) | `desktop_shell/app/core/kom/scope_*.py` |
| Basic Specification (`slide_evidence`, `assemble_basic`, `decide_membership`) | `desktop_shell/app/core/kom/basic_*.py` |
| Regulations & Hardware (`detect`, `assemble_regulations`, `regulation_layouts.py`) | `desktop_shell/app/core/kom/regulation*.py` |
| EMS components (`is_ems_table`, `normalize_ems`) | `desktop_shell/app/core/kom/ems_components.py` |
| Functions and ECU variants (`is_functions_title`, `normalize_functions`) | `desktop_shell/app/core/kom/functions_matrix.py` |
| Table shape classification | `desktop_shell/app/core/kom/table_classifier.py` |
| Overview merge (`Tier`, `OverviewCandidate`, `build_overview`, `scope_candidates`) | `desktop_shell/app/core/kom/overview.py` |
| UI, worker, session, section views (`KoMInfoPage`, `_ReadWorker`, `KoMInfoSession`, `_SectionView`) | `desktop_shell/app/kom_info/pages.py` |

## Data flow

1. `KoMInfoPage` opens a file dialog with the filter `KoM presentations (*.pptx *.pptm)`.
2. `_ReadWorker` runs `load_kom(path, progress)` on `QThreadPool`. It emits `finished` with the result or
   `failed` with one of two messages:
   - "This KoM presentation could not be opened." (open failure)
   - "This KoM presentation could not be read." (any other failure)
3. `load_kom` reports these stages in order (`STAGES`):
   "Reading KoM presentation...", "Inspecting slides...", "Reading Scope...",
   "Reading Basic specification...", "Reading regulations...", "Reading EMS components...",
   "Reading ECU variants...", "Assembling KoM information...".
4. `KoMInfoSession.apply` stores the result and emits `loaded`. The page then refreshes Overview, the five
   section tabs, and search.

## Encrypted presentations

- `PptxHandler.open` raising `PresentationPasswordRequiredError` returns `assemble_encrypted(name)` at once.
- Every required section is `ENCRYPTED_UNVERIFIED`. Nothing is inferred, guessed, or marked `NOT_FOUND`.
- No password is requested, guessed, stored, or logged by the KoM core. The encrypted message is:
  "Presentation is encrypted; this section could not be verified without the decrypted file."
- The section label shown for this status is: "This KoM presentation is encrypted, so this section could not be verified."

## Section statuses

`SectionStatus` values: `PARSED`, `PARTIALLY_PARSED`, `NOT_FOUND`, `FOUND_BUT_UNSUPPORTED`,
`ENCRYPTED_UNVERIFIED`, `ERROR`.

Status text on the page (`_STATUS_TEXT`) covers only `NOT_FOUND`, `ENCRYPTED_UNVERIFIED`,
`FOUND_BUT_UNSUPPORTED`, and `ERROR`. There is no entry for `PARSED` or `PARTIALLY_PARSED`.

Section outcome rules in `loader.py`:
- Scope, Basic: `NOT_FOUND` gets the message "Section not found in this KoM layout".
- EMS: no tables means `NOT_FOUND`. Tables with no components means `PARTIALLY_PARSED`.
- Functions: no matrices means `NOT_FOUND`. A matrix with variants and cells means `PARSED`.
  Otherwise `PARTIALLY_PARSED`.

## Overview tiers

`overview.py` merges candidates into `_OVERVIEW_FIELDS`: project, model_year, market, displacement,
cylinders, variants.

- A lower tier never overrides a higher tier. Scope candidates map to `SCOPE_EXPLICIT` (confidence
  `EXPLICIT`) or `SCOPE_SEMANTIC`.
- Two different values at the same best tier produce `VALUE_CONFLICT`. All candidates are kept and the
  field shows "-" on the page.
- No reliable candidate means the field is left unresolved with the reason "no reliable candidate; left
  unresolved".
- Milestones and timing tokens never become model years (`scope_candidates`).
- `Tier` values: `SCOPE_EXPLICIT` = 1, `SCOPE_SEMANTIC` = 2, `BASIC` = 3, `REGULATIONS` = 4, `OTHER` = 5, `FILENAME` = 6.
- Known gap: `Tier.BASIC`, `Tier.REGULATIONS`, `Tier.OTHER`, and `Tier.FILENAME` are not produced by the
  current `scope_candidates` path, so only Scope tiers feed Overview. Confirm with a grep of `Tier.` before
  relying on the other tiers.

## Background job

The whole KoM load (`load_kom` through `_read_operation` in `app/kom_info/pages.py`) runs in one `OfficeJobRunner` job.
The loader's stage callback is forwarded as stage text, and each stage is a cancel checkpoint. Cancel stops between
stages and keeps the previously loaded result on screen. The UI applies the finished `KoMLoadResult`. A failed load keeps
the prior valid document. Office rule: see the office-core skill, Background jobs.

## Tests

| File | Covers |
|---|---|
| `test_kom_document.py` | Section statuses, encrypted handling, partial results, Scope conflict, Market |
| `test_kom_overview.py` | Overview priority, same-tier conflicts, alternates, provenance, milestones, unresolved values |
| `test_kom_basic_fields.py` | Basic specification normalization: variant matrix, label/value blocks, units, blanks, merges, provenance |
| `test_kom_basic_membership.py` | Basic membership: INCLUDED, EXCLUDED, AMBIGUOUS with evidence |
| `test_kom_basic_result.py` | Basic section status rules, block wiring, raw preservation, timing exclusion |
| `test_kom_detailed_reader.py` | Detailed PPTX reader: merged-cell origins, grouped-shape recursion, existing handler APIs |
| `test_kom_ems.py` | EMS layouts, partial rows, unknown columns, identifiers, S/B rules |
| `test_kom_functions.py` | Functions titles, multi-row and merged headers, repeated labels |
| `test_kom_regulations.py` | Regulation detection, both layouts, signal threshold |
| `test_kom_info_ui.py` | Navigation, loading, summary, section switching, search, warnings, failure retention |

Synthetic decks are built in a temporary folder or from in-memory tables. Sample-backed checks use
`data/samples/KoM` and skip when that folder is missing. They must never print or commit sample content.
Run tests from `desktop_shell/`:

```powershell
python -m pytest tests -k kom -q
```

## Reference

See [reference/playbook.md](reference/playbook.md) for debugging steps and the failure table.
