# Change Log Record Contract

The change log is a temporary audit input. It records what the session observed and decided; it does not grant permission or prove that an implementation is correct.

## Record lifecycle

| From | Event or guard | To | Required output or stop condition |
| :--- | :--- | :--- | :--- |
| `git_scope_captured` | staged and unstaged scope is reconstructed | `context_built` | file state and reported range |
| `git_scope_captured` | scope cannot be reconstructed | `incomplete_record` | missing Git evidence; do not emit a complete-looking log |
| `context_built` | decisions, changes and checks are classified | `roles_classified` | confirmed, proposal/unknown, observed or performed roles |
| `roles_classified` | context renders successfully | `log_rendered` | temporary audit input written |
| `log_rendered` | user supplies the log to audit | `handed_to_audit` | audit input only; no permission effect |

A failed or incomplete state remains visible; it is not silently promoted by rendering.

## Record roles

- `confirmed_decision`: a user decision or an existing contract that was actually established.
- `proposal_or_unknown`: a suggested option or unresolved premise; never label it consensus or final decision.
- `observed_change`: a file or behavior change directly identified in the reported scope.
- `performed_verification`: a test or manual check actually run or observed, with its scope and result.
- `planned_check`: an intended future check; it does not belong in `tests_passed` or `manual_checks`.

Inspect both staged and unstaged changes when they are within the report scope, and preserve their state separately. Staging is not completion evidence.

## Output invariants

- Q&A records preserve whether a decision was confirmed or only proposed.
- File and systemic descriptions cite inspected sources and retain unresolved premises.
- Verification lists contain performed checks only.
- Failed attempts and refuted hypotheses are retained as historical evidence.
- The rendered log is an input to `/remy-audit`; it is not a permission record or an execution result.
