# Test Generation State Contract

This contract models persistent test generation and TDD handoff. It is not a correctness proof, coverage guarantee or implementation permission.

## Lifecycle

| From | Event or guard | To | Required output or stop condition |
| :--- | :--- | :--- | :--- |
| `request_received` | mode and target source are known | `scope_identified` | target files/symbols and change boundary |
| `scope_identified` | test purpose is declared | `purpose_declared` | `characterization`, `conformance` or `tdd` |
| `purpose_declared` | framework and existing tests are mapped | `test_context_mapped` | framework, test directory and coverage map |
| `test_context_mapped` | scenarios have a source and priority | `scenarios_designed` | test plan with oracle type and requirement source |
| `scenarios_designed` | user-approved test write proceeds | `tests_written` | generated paths and conflict decisions |
| `tests_written` | test command runs | `tests_executed` | exit status, output and environment scope |
| `tests_executed` | each failure is classified | `failures_classified` | test, implementation, environment or missing-behavior result |
| `failures_classified` | post-hoc coverage is applicable | `coverage_assessed` | coverage signal and unobserved branches |
| `failures_classified` | TDD or no coverage requested | `report_written` | interpretation and unresolved premises |
| `coverage_assessed` | report and optional packet are written | `report_written` | report path; TDD packet only when applicable |
| `report_written` | outputs are announced | `stopped` | no implementation edit in this Skill |

## Purpose and oracle rules

- `characterization`: records current behavior; a passing test does not establish correctness.
- `conformance`: expected behavior comes from a user requirement, maintained contract or inspected external specification; implementation alone is not an oracle.
- `tdd`: expected behavior comes from the declared interface contract; RED proves only the specified missing behavior, not import, syntax or environment failure.

Every conformance or TDD scenario records its requirement or contract source. An unresolved source remains `unknown`; do not invent an expected result to fill a test template.

## Failure classification

| Observation | Classification | Consequence |
| :--- | :--- | :--- |
| Assertion/setup/import is wrong | `test_defect` | repair the generated test within approved test scope |
| Required behavior is absent under valid setup | `implementation_defect` or `missing_behavior_red` | report for `/remy-patch`; do not edit implementation here |
| Tool, dependency, fixture or environment prevents the check | `environment_failure` | preserve the failure and missing observation |
| Current behavior is observed without a correctness oracle | `characterization_result` | record behavior, not compliance |
| Evidence cannot distinguish the cases | `inconclusive` | retain alternatives and unresolved premises |

## Invariants

- Test files are persistent project changes and require applicable authorization; existing-file conflicts require a user choice.
- Tests target public behavior, not implementation internals, unless the declared purpose explicitly characterizes an internal contract.
- Coverage is a selection signal, not a correctness proof and not a reason to weaken assertions.
- A TDD packet is an evidence handoff to `/remy-patch`, not implementation permission.
- This Skill does not modify production code; implementation changes belong to `/remy-patch`.
