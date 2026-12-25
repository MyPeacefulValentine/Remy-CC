# Inspect State Contract

This contract models post-modification code inspection. It is not a runtime store, correctness proof or permission system. Temporary tests are evidence probes; persistent tests and production fixes belong to other workflows.

## Inspection lifecycle

| From | Event or guard | To | Required output |
| :--- | :--- | :--- | :--- |
| `scope_snapshot` | change scope and baseline are identified | `change_set_mapped` | scoped file/symbol set |
| `change_set_mapped` | callers, dependencies and contract sources are available | `contract_sources_identified` | source and acceptance references |
| `contract_sources_identified` | applicable risk axes are selected | `risk_axes_selected` | boundary/error/state/resource/security axes |
| `risk_axes_selected` | candidate scenarios are generated and deduplicated | `scenarios_adjudicated` | candidates, priority and rationale |
| `scenarios_adjudicated` | source reading or permitted probe is selected | `evidence_collected` | observed result and checked scope |
| `evidence_collected` | each candidate is triaged | `findings_classified` | finding verdict and unresolved premises |
| `findings_classified` | applicable acceptance items are accounted for | `acceptance_assessed` | executed, failed or not-executed checks |
| `acceptance_assessed` | report is written | `report_stopped` | report and remaining unknowns |

A scenario may return from `evidence_collected` to `scenarios_adjudicated` when the observation refutes its premise or shows that another permitted probe is needed. Do not loop after a probe adds no evidence.

## Finding lifecycle

```text
candidate
  → evidence_requested
  → observed
  → triaged
  → confirmed_defect
      | not_reproduced
      | test_or_setup_issue
      | environment_failure
      | inconclusive
```

- `candidate` is a prediction or review concern, not a defect.
- `observed` records an actual source, test or probe observation with scope.
- `triaged` identifies whether the assertion, setup, import, environment or implementation explains the failure.
- `confirmed_defect` requires an independent requirement or contract oracle plus supporting observation within scope.
- `inconclusive` preserves missing evidence; it is not a failure of the implementation by default.

## Boundaries and invariants

- Inspection starts from the change set or an explicit user scope; it does not silently expand to the whole repository.
- Contract sources are separate from implementation behavior; implementation does not define its own expected result.
- Coverage is a diagnostic signal and may identify a gap; it is not a correctness threshold by itself.
- Temporary probes are optional, deterministic, public-interface checks and must be cleaned up. They do not become project tests by default.
- `remy-inspect` does not modify production code. Implementation findings are handed to `/remy-patch`; test or probe defects may be corrected only within the probe scope.
- A passing test subset, a prediction vote or a semantic review does not establish unobserved behavior.
- The report stops with unresolved findings visible; it does not promise that all tests pass or that the code is defect-free.
