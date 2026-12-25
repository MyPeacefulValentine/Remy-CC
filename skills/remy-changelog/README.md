# remy-changelog (Change Log Generation)

remy-changelog generates a temporary structured audit input recording modifications, confirmed decisions, proposals, systemic impact and performed checks. The changelog serves as an audit source for `/remy-audit`; it does not grant permission or prove that a change is correct.

## When to Use

- When an independent audit or cross-context handoff needs a temporary change record
- Before running `/remy-audit`, which requires a changelog as input
- Do not treat it as a required step for every small modification

## Workflow

### Phase 1: Input Analysis

Inspects both `git diff --cached` and `git diff` to capture the reported changeset. Staged and unstaged state are recorded separately; staging does not prove completion.

### Phase 2: Context Construction

Builds a context dict matching `output_schema.json`, containing:

- Task ID and status
- Q&A pairs (questions asked and decisions made during the session)
- Per-file modification details (summary, reason, data flow role, ripple effects, line-level logic explanation)
- Systemic impact (data flow, functional hierarchy, framework, API consistency, performance)
- Verification status (tests passed, manual checks)

### Phase 3: Rendering

Uses `render.save_changelog(project_root, context)` to generate the changelog via Jinja2 template (or string formatting fallback) and save it to `.claude/temp_log/`.

## Output Format

Changelogs are saved as `.claude/temp_log/_temp_{task_id}_{timestamp}.md`. Language follows the loaded `language.md` directive.

## Content Standards

1. **Completeness**: No summarizing or omitting technical details.
2. **Negative knowledge**: Document refuted hypotheses and failed attempts.
3. **Objective style**: Formal indicative sentences. No adjectives, adverbs, or metaphors.
4. **Epistemic humility**: Use "Implemented" or "Attempted" for unverified changes, not "Fixed" or "Solved".

## Related Files

| File | Purpose |
| :--- | :--- |
| `SKILL.md` | Protocol definition (loaded by Claude Code) |
| `changelog_record_contract.md` | Compact record lifecycle and role invariants |
| `output_schema.json` | Context dict structure definition |
| `render.py` | Template rendering helper (Jinja2 with fallback) |
| `templates/changelog.md.j2` | Jinja2 template for changelog output |
