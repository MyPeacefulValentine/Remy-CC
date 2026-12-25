# remy-inspect (Post-Modification Code Inspection)

remy-inspect inspects changed code for evidence-scoped defect candidates, acceptance gaps and test-quality risks. It may use existing tests or optional temporary probes to collect evidence, but it does not modify production code, create persistent tests or treat coverage as a correctness proof. Implementation findings go to `/remy-patch`.

Supports multi-angle defect prediction and semantic test quality audit via parallel agents, inspired by the `/code-review` multi-perspective pattern.

## When to Use

- After `/remy-patch`, when inspecting changed behavior before recording a changelog
- When scanning modified code for defect candidates, state interactions or acceptance gaps
- When assessing whether existing or temporary probe tests provide meaningful evidence

## Usage

```
/remy-inspect [effort] [target_files_or_functions...]
```

### Effort Levels

| Level | Prediction Angles | Audit Angles | Agents | Description |
| :--- | :--- | :--- | :--- | :--- |
| `low` | 0 | 0 (regex only) | 0 | Fast mode, no agents. Same as pre-v2 behavior. |
| `medium` (default) | 2 | 1 | 3 | Input boundary + error path prediction; coverage gap audit. |
| `high` | 3 | 3 | 6 | Adds state/interaction prediction; assertion strength + test isolation audit. |

## Workflow

### Phase 1: Scope Identification

Determines what changed via `git diff` or user-specified targets. Builds a change set of modified/added functions, classes, and methods.

### Phase 2: Test Discovery

Loads detection rules from `frameworks.json` to identify the project's test framework (pytest, jest, go test, etc.). Maps each changed symbol to existing test files via grep.

### Phase 3: Defect Prediction (medium/high only)

Spawns parallel agents to independently analyze the changed code from different perspectives:

- **Angle A — Input Boundary**: Identifies edge-case inputs (null, empty, overflow, type confusion) that may trigger incorrect behavior.
- **Angle B — Error Path**: Identifies untested exception handlers, fallback logic, and I/O failure paths.
- **Angle C — State/Interaction** (high only): Identifies concurrency risks, implicit preconditions, and partial-failure scenarios.

Each agent outputs up to 6 structured failure scenarios. Results are merged, deduplicated, and sorted by priority. The scenario list drives targeted test generation in Phase 4.

### Phase 4: Evidence Collection and Optional Temporary Probes

Creates a temporary probe only when a candidate needs an executable observation or the user explicitly requests one. Missing existing coverage alone does not require test generation. Probes test public interfaces, remain deterministic, use one assertion per behavior and are cleaned up after inspection.

### Phase 5: Evidence and Finding Triage

Runs existing tests or permitted temporary probes and classifies observations as confirmed defect, not reproduced, test/setup issue, environment failure or inconclusive. It never edits production code; implementation findings are handed to `/remy-patch`. Candidate confirmations are observations, not calibrated prediction accuracy.

### Phase 6: Coverage Assessment

Measures branch coverage of changed functions when the tool is available or static analysis is useful. Coverage identifies unobserved paths; it is a diagnostic signal, not a correctness proof or an automatic requirement to create tests.

### Phase 7: Quality Audit (Two Layers)

**Layer 1 — Regex Anti-Patterns** (always): Scans test files for patterns in `anti_patterns.json` (tautological assertions, mock-only testing, etc.).

**Layer 2 — Semantic Audit** (medium/high): Parallel agents evaluate test quality:

- **Angle A — Coverage Gap**: Detects tests that pass but fail to verify meaningful behavior (name-assertion mismatch, type-only checks, side-effect blindness).
- **Angle B — Assertion Strength** (high only): Detects assertions too weak to catch realistic bugs.
- **Angle C — Test Isolation** (high only): Detects hidden inter-test dependencies that cause non-deterministic failures.

Results from both layers are merged and deduplicated. Critical findings block passage.

### Phase 8: Cleanup

Deletes all temporary test files created in Phase 4.

### Phase 9: Report

Saves a structured report to `.claude/temp_inspect/report_{timestamp}.md` including observed candidate confirmations, semantic audit findings, and the standard coverage/results summary.

## Configuration

| Variable | Default | Description |
| :--- | :--- | :--- |
| `POST_VERIFY_MAX_RETRIES` | `-1` (unlimited) | Maximum probe/triage iterations. `-1` = no limit. |
| `POST_VERIFY_EFFORT` | `medium` | Fallback effort level when not specified as argument. |

## File Structure

| File / Directory | Purpose |
| :--- | :--- |
| `SKILL.md` | Protocol definition (loaded by Claude Code) |
| `inspect_state_contract.md` | Inspection lifecycle and finding-state contract |
| `frameworks.json` | Test framework detection rules (user-extensible) |
| `anti_patterns.json` | Assertion anti-pattern rules (user-extensible) |
| `prompts/` | Agent prompt templates for prediction and audit angles |
| `schemas/` | JSON schemas defining agent output format |
| `templates/` | Jinja2 templates for temporary test generation and reports |
| `render.py` | Template rendering helper (Jinja2 with fallback) |
