# Workspace Guidance

## Scope and structure
- This workspace is a catalog of agent skills, not a single application. Work primarily in `.agents/skills/` and avoid assuming a shared runtime, language, or application build.
- Before changing a skill, read its `SKILL.md` and follow links to its references; treat that skill's instructions as authoritative for its topic.
- Keep changes scoped to the requested skill. Shared material lives in `.agents/skills/shared/`, evaluation cases in `.agents/skills/evals/`, and maintenance utilities in `.agents/skills/scripts/`.
- `.agents/skills/awesome-copilot/` is a nested project with its own instructions and tooling; preserve its boundaries unless the task specifically targets it.

## Editing skills
- Preserve the existing skill's format and metadata conventions. Keep `SKILL.md` concise and place detailed, topic-specific material in its existing reference files rather than duplicating shared guidance.
- When adding or renaming a skill, check related references and evaluation files for paths and names that also need updates.
- Do not run `rename_skills.py` for a one-off change: it performs catalog-wide directory, index, and evaluation renames.

## Validation
- No workspace-wide application build, test, or lint command is defined.
- After editing skills, run `python .agents/skills/scripts/validate_skills.py` from the workspace root. Review reported warnings as well as errors; the validator checks skill metadata and catalog references.
