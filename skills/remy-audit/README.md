# remy-audit (Blind Consistency Verification)

remy-audit performs evidence-scoped consistency verification using the available initial plan, change log and actual code. Its independent perspective separates intent sources from the implementation, but does not prove runtime isolation. Audit statuses describe the inspected static scope, not test results, runtime correctness or authorization. It also checks whether the plan covers available goals, preserved behavior and acceptance, without inferring missing requirements from the implementation.

## When to Use

- Before merging code, to verify that implementations match documented intent
- After `/remy-patch` and `/remy-changelog` have completed
- When a task packet from `/remy-plan` is available for three-way verification

## Workflow

### Phase 1: Input Collection

1. **Change log** (required): Reads the log file specified by the user.
2. **Task packet** (optional): If provided, reads `.claude/temp_task/{task_packet_file}` and extracts the initial plan from `sender_payload.plan`.
3. **Source code**: Reads all files referenced in the change log.

### Phase 2: Verification

Verifies the available intent sources, code and log across 9 dimensions:

| Dimension | What is checked |
| :--- | :--- |
| Intent & requirement coverage | List available goals, preserved behavior, scope and acceptance; mark missing items unknown instead of inferring them from code |
| Data flow | Flow matches description; no hidden side effects |
| Data structures | Efficient definitions; no risky type conversions |
| Framework integrity | Decorator/middleware state; no global state pollution |
| API consistency | Signatures match documentation; strict parameter types |
| Pipeline impact | No breakage of existing functionality |
| Ripple effects | 1-level deep import/usage check of modified functions |
| Performance & safety | OOM risks, algorithm complexity |
| Test strategy | Critical path coverage; no mock-only testing |

### Phase 3: Output

Generates two tables:

- **Table 1: Intent vs Implementation** — Triangulates initial plan, change log, and actual code. Reports discrepancies.
- **Table 2: Defensive Audit** — Checks side effects, ripple effects, test strategy, and performance safety.

### Phase 4: Stop

The auditor stops and presents options: Fix / Accept / Investigate.

## Verification Modes

| Mode | Condition | Behavior |
| :--- | :--- | :--- |
| Three-way | Task packet provided | Plan vs. log vs. code |
| Two-way | No task packet | Log vs. code only (plan column marked N/A) |

## Prohibitions

- **Read-only**: The auditor cannot modify code.
- **No assumptions**: If a file cannot be read, the auditor reports it rather than guessing.

## Related Files

| File | Purpose |
| :--- | :--- |
| `SKILL.md` | Protocol definition (loaded by Claude Code) |
| `audit_claim_contract.md` | Compact claim lifecycle and audit-status boundaries |
| `output_schema.json` | Verification depth schema |
