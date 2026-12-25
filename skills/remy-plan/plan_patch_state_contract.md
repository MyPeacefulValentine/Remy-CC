# Plan–Patch State Contract

This is a compact protocol model, not a runtime state store, confidence grade or permission system. A state is entered only when its condition is observed or explicitly decided; an unknown premise remains unknown.

## Plan transitions

| From | Event or guard | To | Required output or stop condition |
| :--- | :--- | :--- | :--- |
| `request_received` | decision-relevant sources are inspected | `context_saturated` | definitions, callers and state relations; not every dependency claimed known |
| `context_saturated` | goal, preserved behavior and scope are confirmed | `requirements_confirmed` | inferred motives remain separate |
| `requirements_confirmed` | user-owned choices are settled | `decisions_resolved` | decisions affecting proposal, acceptance or authorization |
| `requirements_confirmed` | correction changes required evidence | `context_saturated` | recheck the changed premise |
| `decisions_resolved` | blocking premises are verified, retained as unknown or removed by scope | `assumptions_reviewed` | unresolved blockers remain visible |
| `assumptions_reviewed` | applicable main and exception behavior is confirmed | `scenarios_confirmed` | scenario confirmation or covering approval |
| `scenarios_confirmed` | current definitions still cover targets | `plan_aligned` | freshness account for every target |
| `plan_aligned` | authorized packet is actually written with no blocker | `packet_emitted` | writing succeeds; this does not authorize execution |
| `packet_emitted` | handoff, revision or cancellation is reported | `stopped` | planning never edits implementation code |

A decision-level deviation or a changed premise returns to the earliest affected state; wording-only corrections do not create a new plan state.

## Patch transitions

| From | Event or guard | To | Required output or stop condition |
| :--- | :--- | :--- | :--- |
| `request_received` | packet supplied and read | `packet_loaded` | declared scope, evidence and constraints extracted; not permission |
| `request_received` | no packet but user-approved scope exists | `standalone_bounded` | missing packet checks do not widen scope |
| `packet_loaded` or `standalone_bounded` | definitions, callers, signatures and conditional framework checks inspected | `discovery_complete` | decision-relevant discovery recorded |
| `discovery_complete` | H1/H2/H3 clear and no new user decision blocks | `ready_to_edit` | edit may begin |
| `ready_to_edit` | one writer pre-reads and caches a target | `editing` | concurrent changes remain a stop condition |
| `editing` | owned edits finish | `validation` | planned checks are classified with scope and reason |
| `validation` | declared acceptance scope is accounted for | `completed_with_scope` | only checked scope is reported complete |
| any edit state | H1/H2/H3, unknown effect, unresolved decision or unapproved rollback | `stopped` | report the condition; do not continue or claim completion |

## Transitions that must stop

- Any H1 scope overflow, H2 stale plan or H3 constraint conflict stops the affected edit.
- An unresolved user decision, blocking unknown, unknown effect or unapproved rollback stops the affected phase.
- A packet, report, recommendation or audit status never grants permission by itself.
- A passing subset never upgrades omitted checks or unobserved behavior to complete.

## Field mapping

`fixed_constraint` records a settled user decision; `rationale` records its basis; `assumptions` records unresolved premises; `analysis` records strategy and risks; `proposed_changes[]` records packet scope; `evidence[]` records files actually read; `verification_plan` records planned checks, not results.
