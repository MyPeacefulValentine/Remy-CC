# Debug State Contract

This contract models the diagnosis workflow. It is a protocol state machine, not a runtime store, confidence grade or permission system. Evidence states remain separate from workflow verdicts.

## State transitions

| From | Event or guard | To | Required output or stop condition |
| :--- | :--- | :--- | :--- |
| `symptom_captured` | suspect paths or keywords are localized | `suspects_localized` | suspect set and checked scope |
| `suspects_localized` | one possible mechanism is stated | `hypothesis_open` | hypothesis, evidence state and distinguishing probe |
| `hypothesis_open` | permitted probe selected | `probe_selected` | probe purpose and authorization boundary |
| `probe_selected` | observation completed | `probe_observed` | result, scope and missing premises |
| `probe_observed` | result is interpreted | `hypothesis_evaluated` | supported, refuted or inconclusive verdict |
| `hypothesis_evaluated` | counterevidence and budget remain | `hypothesis_open` | exclusion log and incremented budget |
| `hypothesis_evaluated` | evidence blocked or insufficient | `diagnosis_investigate` | missing evidence and `task.mode=investigate` |
| `hypothesis_evaluated` | mechanism supported in scope, confirmed evidence refs exist and no user decision blocks | `diagnosis_write` | proposed change scope; still no permission |
| `diagnosis_investigate` or `diagnosis_write` | report and packet are actually written | `stopped` | summary and packet path; no source edit |

Reaching `DEBUG_MAX_HYPOTHESES` stops autonomous investigation and requires a user choice. A confirmed observation does not by itself confirm causality; a supported mechanism candidate does not authorize a fix.

## Transition guards

- No symptom means no localization; no localization means no hypothesis.
- A probe must be permitted before it runs; a method label does not authorize execution.
- An observation can support or refute a hypothesis but does not establish causality by itself.
- Excluding candidates does not confirm the remainder unless the examined candidate set and exclusions justify it.
- `diagnosis_investigate` must not produce a write packet or a `/remy-patch` execution command.
- `diagnosis_write` does not grant permission; `/remy-patch` rechecks scope, evidence freshness and authorization.

## Output invariants

- The report preserves symptom, observation, hypothesis, evidence state, checked scope, missing evidence and workflow verdict separately.
- `evidence[]` contains only files actually read, with verbatim excerpts and confirmed references for proposed changes.
- A packet is advertised only after the report and packet were actually written.
- The workflow always stops after packet generation; it never edits implementation code.
