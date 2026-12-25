# Audit Claim Contract

This contract defines how an audit evaluates claims. It is not a runtime proof system and does not grant merge or execution authority.

## Audit lifecycle

| From | Event or guard | To | Required output or stop condition |
| :--- | :--- | :--- | :--- |
| `intent_sources_collected` | required log and optional packet are read | `source_scope_mapped` | missing requirements remain unknown |
| `source_scope_mapped` | named files and relevant dependencies are read | `claims_checked` | checked source scope and citations |
| `claims_checked` | each material claim is compared with available evidence | `discrepancies_classified` | requirement, observation, inference, recommendation, conflict or unknown |
| `discrepancies_classified` | tables can be populated from cited scope | `tables_emitted` | status remains scoped to inspected evidence |
| `claims_checked` | an observable missing source could change the result | `source_scope_mapped` | re-read only the concrete gap; do not search indefinitely |
| `tables_emitted` | required output is complete | `stopped` | read-only stop; no fix or authorization |

An unavailable or inconclusive observation stays `unknown` or a scoped inference; it does not create a loop by itself.

## Claim roles

- `requirement`: stated by the user, contract or supplied plan; do not infer it from implementation.
- `observation`: directly read or executed within the cited scope.
- `inference`: explanation supported by observations but retaining unresolved premises.
- `recommendation`: an option for the user, not an acceptance condition unless the contract says so.
- `unknown`: missing, conflicting or unexamined evidence.

`Pass`, `Warn` and `Fail` are audit statuses within the inspected evidence scope. They are not runtime test results, LSP results, security clearance, correctness proofs or authorization.

## Stop invariants

- The audit is independent in intent sources and context, not guaranteed to use a separate model, process or checkout.
- A missing plan field is reported as unknown, not reconstructed from the implementation.
- A static observation is not reported as a runtime result.
- A recommendation does not become a merge gate or patch authorization.
- The audit is read-only and stops after its required output.
