# Milestone History Contract

A milestone is historical evidence and a cross-session handoff, not a current instruction, authorization or proof that an effect remains valid.

## Record lifecycle

| From | Event or guard | To | Required output or stop condition |
| :--- | :--- | :--- | :--- |
| `scope_captured` | current scope and evidence are identified | `draft_created` | report target and source scope |
| `draft_created` | report content is filled | `report_filled` | decisions, checks, risks and unknowns recorded |
| `report_filled` | saved content matches the applicable report contract | `report_checked` | report is checked before timeline use |
| `report_checked` | timeline update succeeds | `timeline_synced` | timeline agrees with the checked report |
| `timeline_synced` | injector regenerates the view | `view_injected` | injected view is a discovery aid, not current authority |
| `report_filled` | placeholder or missing evidence remains | `draft_incomplete` | do not present as a complete handoff |
| `report_checked` | timeline update fails | `sync_failed` | report and timeline may disagree; do not claim synchronization |
| any historical state | later decision or guide supersedes it | `superseded` | retain history; do not inject as current guidance |

`historical_only` is the interpretation of a preserved record, not a permission or current requirement.

## Record invariants

- Every decision is labeled by source, scope and evidence when those affect later work.
- Timeline summaries are discovery aids; they do not override current user decisions or current source code.
- A generated file or timeline row is not a durable recovery copy until the saved content is checked.
- Historical reports and current guides have different responsibilities: update current guides instead of appending obsolete rules to history.
- Use this Skill for long-lived work, cross-session handoff or an explicitly requested milestone; `/compact` alone does not require it.
