# Remy reference

[Home](../README.md) · [User guide](GUIDE.md) · [Reference](REFERENCE.md) · [Testing](TESTING.md) · [中文](REFERENCE_zh.md)

## Commands

| Binary command | Description |
| :--- | :--- |
| `remy-cc sidebar status\|enable\|disable` | Inspect or change the global Session Sidebar registration. Returns JSON. |
| `remy-cc install [--lang en\|zh-CN] [--non-interactive] [--with-session-sidebar]` | Idempotent self-install: deploys the embedded Claude Code artifacts and this binary, merges settings, registers MCP, and migrates a v3 manifest to the v4 contract (schema 4, Rust single owner, `artifact_sha256`, no `hook_mode`) |
| `remy-cc update` | Update from the latest GitHub release. SHA-256 verification is required; provenance verification with the gh CLI is best-effort. The verified installer runs from staging and checks file conflicts before replacing the working installation. A previously running daemon is restarted only after installation succeeds. |
| `remy-cc sync-language` | Run the installed binary to reconcile skill descriptions, the language directive, sidebar runtime and manifest with the saved user language. Global language changes call this automatically. |
| `remy-cc verify` / `remy-cc uninstall [--yes] [--purge-state]` | v4 manifest hash reconciliation and precise removal (project data, user settings entries, and engine state are preserved by default) |
| `remy-cc summary-rebuild\|summary-audit\|summary-vacuum` | Delegated to the deployed Python CLI (Python 3.10+ is a runtime prerequisite) |
| `remy-cc config` | Open the daemon-hosted user settings editor for `~/.claude/remy-config.json`: the daemon is started on demand, the page URL is printed (a browser opens only in a terminal), and repeated calls return the same running page (idempotent). The managed UI subprocess stays up until the daemon stops (stdin-EOF lifecycle); `REMY_CONFIG_UI_IDLE_TIMEOUT` (seconds, default 0 = never; positive values below 15 are raised to that floor) adds an optional idle exit |
| `remy-cc config --path <path>` | Same, for the project settings editor of `<path>/.claude/remy-config.json`; a running editor with a different mode or target is reported as a conflict |
| `remy-cc start\|stop\|restart\|status [--json]` | Control the resident daemon; `status --json` reports jobs plus the scanner provider state (`desired`/`published`/`diagnostic`) and the hosted config UI instance (`ui`: pid/port/mode/target, token-free, `null` when none) |
| `remy-cc logs [--tail N] [--follow]` | Print the daemon log |
| `remy-cc scan --root <dir> --db <path> [...]` | Scan a source tree into a logic index database |
| `remy-cc -V` | Print the binary version |

The rust scanner is the sole production provider. At daemon start, a state database without a published rust row — fresh, or carrying a historical python row — triggers a two-level probe (version handshake plus an embedded micro-corpus scan); only a validated binary is published, and an actual publication schedules one background full rescan per registered project. Validation failure publishes nothing and surfaces a diagnostic in `remy-cc status --json`.

The settings editor manages Remy parameters, the bundled sidebar, shared and project-specific local read directories. Host credentials and native permissions remain in Claude Code settings.

## Model service settings

Use **LLM Service** in `remy-cc config` to edit user defaults. Check the project endpoint before sending code. Keep TLS verification enabled. See the [summary controls](GUIDE.md#configure-index-summaries) for confirmation modes.

| Variable | Default | Description |
| :--- | :--- | :--- |
| `REMY_LLM_API_KEY` | — | API key; user configuration or process environment only |
| `REMY_LLM_MODEL` | `deepseek-v4-flash` | Model name |
| `REMY_LLM_BASE_URL` | `https://api.deepseek.com/v1/chat/completions` | API endpoint |
| `REMY_LLM_MAX_WORKERS` | `8` | Concurrent threads (range: `1..64`) |
| `REMY_LLM_RETRY_LIMIT` | `8` | Retry count (range: `0..32`; retry delay capped at 60 seconds) |
| `REMY_LLM_TIMEOUT` | `300` | Timeout in seconds (range: `30..3600`) |
| `REMY_LLM_MAX_TOKENS` | `32768` | Response token limit (range: `1024..1048576`) |
| `REMY_LLM_TLS_INSECURE` | `false` | Disable TLS certificate verification for the LLM endpoint (insecure); user configuration or process environment only |

## Workflows

Use only the steps your change needs. For a local graph only, use `remy-cc scan`. The [index skill](../skills/remy-index/README.md) can also send source to a configured model service. To compare an implementation with its plan, keep the task packet from `/remy-plan` and the change log from `/remy-changelog` for `/remy-audit`. A task packet does not grant permission.

1. **`/remy-plan`** — Separate goals, decisions, evidence and acceptance checks. Includes a five-table audit and writes a task packet only when authorized, permitted and unblocked. ([doc](../skills/remy-plan/README.md))
2. **`/remy-patch [packet]`** — Execute the plan or evidence packet within its declared scope, with freshness, recovery and acceptance checks. Standalone requests remain bounded by user approval. ([doc](../skills/remy-patch/README.md))
3. **`/remy-testgen`** — Generate unit tests. Post-hoc mode (default) or TDD mode (generates red test skeletons from plan packets or stubs). Supports effort levels and configurable coverage thresholds. ([doc](../skills/remy-testgen/README.md))
4. **`/remy-inspect`** — Multi-angle defect prediction, test execution, branch coverage, semantic quality audit. Supports effort levels. ([doc](../skills/remy-inspect/README.md))
5. **`/remy-changelog`** — Generate a structured changelog recording what changed and why. ([doc](../skills/remy-changelog/README.md))
6. **`/rewind`** — (Claude Code built-in) Restore conversation context to the pre-modification checkpoint, before a separate review.
7. **`/remy-audit [log] [packet]`** — Verify consistency between plan, changelog, and code. ([doc](../skills/remy-audit/README.md))
8. **`git commit`** — Commit the verified changes.
9. **`/remy-milestone`** — Record a history report and update the project timeline. ([doc](../skills/remy-milestone/README.md))
10. **`/remy-tree`** (optional) — Refresh the project tree snapshot if file structure changed. Hooks normally handle this automatically. ([doc](../skills/remy-tree/README.md))

Without a plan packet, `/remy-audit` compares the log with the code only. The requested scope and approval requirements still apply.

> [!NOTE]
> **TDD (Red-Green-Refactor) vs. Post-hoc Testing**
>
> `/remy-testgen` supports two workflows depending on when tests are written relative to implementation:
>```
> TDD workflow (--tdd):
>   /remy-plan → /remy-testgen --tdd <packet> → /remy-patch <packet> → /remy-inspect
>   (plan → RED tests → GREEN implementation → verify)
>
> Post-hoc workflow (default):
>   /remy-plan → /remy-patch <packet> → /remy-testgen → /remy-inspect
>   (plan → implement → generate tests → verify)
>```
> TDD mode generates failing test skeletons from interface specifications (plan packets or stub functions) and outputs a packet for `/remy-patch`. Post-hoc mode reads existing implementation and generates tests that validate current behavior. Both support effort levels (low/medium/high) and configurable coverage thresholds.

> [!NOTE]
> **Repository Analysis Workflow**
>
> To analyze an external repository with `/remy-insight`:
>```
> 1. Clone the repository (manually, or use /remy-reposcout to assess first)
> 2. cd into the repository and launch Claude Code
> 3. /init                → generate CLAUDE.md
> 4. /remy-index          → generate logic_index.db (model summaries need an API key)
> 5. /clear               → refresh injected context
> 6. /remy-insight [mode] → run analysis (global | focus <topic> | compare <doc>)
>```
> `/remy-reposcout` performs a shallow metadata assessment before cloning. `/remy-insight` performs deep semantic analysis after indexing.

## Skills (User-Invoked)

Skills with `disable-model-invocation: true` must be invoked manually. Each defines its own inputs, outputs, and stop conditions.

Code-task strategy follows goals, contracts and responsibility rather than binary decision grades. `/remy-plan` retains its seven phases, five-category checklist, five tables and existing audit/packet JSON; optional task annotations do not replace visible confirmations or grant permission. `/remy-patch` preserves recovery material and behavioral decision logs. Test generation distinguishes characterization/conformance and missing-behavior failures from environment failures.

| Command | Purpose | Doc (Link) |
| :--- | :--- | :--- |
| `/remy-plan` | Separate goals, decisions, evidence and acceptance before writing code — 5-table audit and structured execution packet | [📖](../skills/remy-plan/README.md) |
| `/remy-patch` | Execute a plan or evidence packet within declared scope, with freshness, recovery and acceptance checks | [📖](../skills/remy-patch/README.md) |
| `/remy-inspect` | Post-change code inspection with evidence-scoped defect candidates, optional temporary probes and test-quality audit | [📖](../skills/remy-inspect/README.md) |
| `/remy-testgen` | Generate persistent unit tests — post-hoc (default) or TDD mode with multi-angle agent analysis | [📖](../skills/remy-testgen/README.md) |
| `/remy-secure` | Security-focused review of branch changes — regex pre-scan + parallel category agents + false-positive filtering | [📖](../skills/remy-secure/README.md) |
| `/remy-changelog` | Create a temporary audit input separating confirmed decisions, proposals and performed checks | [📖](../skills/remy-changelog/README.md) |
| `/remy-audit` | Perform evidence-scoped intent, log and code verification; statuses describe the inspected scope | [📖](../skills/remy-audit/README.md) |
| `/remy-milestone` | Record historical decisions and progress for long-lived or cross-session work | [📖](../skills/remy-milestone/README.md) |
| `/remy-index` | Parse source code to generate semantic summaries and call graph data | [📖](../skills/remy-index/README.md) |
| `/remy-lookup` | Show the saved index overview without rescanning | [📖](../skills/remy-lookup/README.md) |
| `/remy-tree` | Regenerate the project directory snapshot | [📖](../skills/remy-tree/README.md) |
| `/remy-debug` | Diagnosis-only debugging | [📖](../skills/remy-debug/README.md) |
| `/remy-reposcout` | Inspect a GitHub repository in a sandboxed temporary directory | [📖](../skills/remy-reposcout/README.md) |
| `/remy-insight` | Deep multi-agent repository analysis — global, focus, and compare modes with configurable depth | [📖](../skills/remy-insight/README.md) |
| `/remy-ci` | Analyze CI/CD failure logs — compile, link, test, sanitizer, QEMU, style, static analysis, build config | [📖](../skills/remy-ci/README.md) |

## Shared output annotations

Decision-relevant claims use `[✓]`, `[~]`, `[?]`, or `[×]`, with an optional acquired-basis attribute such as `[~｜source code+runtime]`. Question types remain the full-word `[Fact question]` and `[User decision]`; a current inspection/experiment method is added only when useful, without duplicating table columns. Plan, debug, CI diagnosis, and insight reports use these shared semantics. Insight's new finding schemas use `evidence_state`; its renderer keeps explicitly unreviewed legacy JSON display compatibility, not numeric-to-verified conversion.

## Runtime architecture

`remy-cc scan` indexes Python, C/C++, TypeScript and Rust locally. The production scanner is built into the Rust binary. The bundled scanner does not depend on Python tree-sitter packages. The Python summary stage still uses language parsers to extract pending source segments; Rust extraction needs the Python Rust grammar. `struct_scan.py` is a development and comparison tool. The daemon runs background jobs and hosts the settings editor. Hooks and the MCP server share the project SQLite index. The `gh` CLI is needed for `/remy-reposcout` and GitHub Actions mode in `/remy-ci`. Environment activation follows project instructions.

`/remy-patch` uses the packet to scope its work. The pre-tool guard checks selected evidence references, not a per-file allowlist. Native Markdown plans are not automatically converted to task packets.

## Prompts (Static Rules)

| File | Content |
| :--- | :--- |
| `CLAUDE.md` | Protocol entry point. References the shared instructions and sets investigation boundaries |
| `style.md` | Shared authorization, four evidence-state markers, scoped claims and current-state document rules |
| `rules/communication.md` | Wording categories, named-expression restrictions and quotation/technical-context exceptions |
| `rules/reasoning-and-decisions.md` | Structured Question Gate, reasoning checks and independent acceptance boundaries |
| `tools_ref.md` | Technical execution reference. File operation procedures, Git workflow, doc sync rules, GitHub CLI constraints |
| `output-styles/system-architect.md` | Task-scoped engineering explanations and review guidance; retains built-in coding instructions in the full system prompt |

The repository `rules/` directory is install input. A rebuilt installer places its
Markdown files in `~/.claude/rules/` for unconditional native loading; no additional
`@` import is used. Install rules and shared text together, not `style.md` alone.
Splitting files does not reduce loaded context or establish behavioral equivalence.
Loading restrictions such as safe mode still apply; actual session compliance needs
separate verification.

## Hooks (Automated)

| Hook | Trigger | Function |
| :--- | :--- | :--- |
| Protocol Enforcer | Every user message; session restart after compaction | Re-injects concise rules to counteract instruction decay in long conversations and after context compaction |
| Pre-Tool Guard | Before selected tool calls | Preserves input; checks packet references, outside-project write targets and general-purpose agent requests; reports cwd drift without automatically changing directories; auxiliary context does not approve calls |
| Logic Enrichment | Before Read/Grep/Glob | Reads the logic index directly for indexed caller/callee context; coordinates related scan jobs over IPC without waiting for them, and reports observed job freshness when available. A `Read` that declares a usable `limit` narrows the body to the symbols overlapping that span; every other tool and every unusable declaration keeps the file-level overview |
| Dirty File Tracker | After Edit/Write | Submits the modified path to the daemon for a background incremental scan over IPC; failure emits a diagnostic and skips the submission, without a local dirty-queue fallback |
| Automatic file approvals | Permission requests for Edit, Write, Read, Grep and Glob | Approves eligible project records, installed tool reads and explicitly added local read directories. A miss defers to the host rather than denying access. |
| Lifecycle Manager | Session start/end, pre-compaction | Regenerates the project tree snapshot and language directive; triggers full structural scan to refresh symbol line numbers and call graph; idempotently starts the resident daemon at session start (an already-running instance is left untouched; disable via `REMY_DAEMON_AUTOSTART`); records the session root anchor that keeps `.claude/` artifacts in place when the cwd drifts |
| Subagent Language Injector | On subagent start | Injects the configured response language directive into every subagent's context |
| Cwd Guard | On working-directory change | Notifies the user when the cwd drifts away from the anchored session root; artifact writes stay anchored regardless |
| Document Injector | On demand | Injects project tree, logic index, and timeline references into `CLAUDE.md` |

Automatic tree refreshes show at most two levels; `/remy-tree` follows project depth rules. Each generated view is capped at 120,000 UTF-16 code units including line endings. A notice marks omitted entries. Timeline filters apply before this limit; the full history and index remain available separately.

Enrichment answers a `Read` that declares a usable `limit` with the neighborhood of the symbols overlapping that span, and answers everything else at file scope. The span is the one the tool request declares, not the range the host actually read: an unreadable or unusable declaration, an unknown index span, any conflicting definition in the file, an edge caller that matches no symbol, or more than 32 overlapping names each fall back to the file-level overview and say so. A usable span with no resolved neighbors keeps its own explanation instead of borrowing another symbol's relations or the import fallback, which stays reserved for files whose raw relations are empty. Its complete `additionalContext`, including the wrapper, the range summary, freshness observations, and omission notices, is limited to 4,000 Unicode scalar values. The existing project-size tiers, per-direction entry caps, and signature-prefix limit remain; import fallback uses the same display cap without limiting related-job coordination. Stable index ordering is not task-relevance ranking.

Relationships retain their index provenance categories, including mixed, missing, and unknown evidence; synthesized `via` hints may be omitted with an explicit notice. These labels are navigation aids, not source or runtime verification. Truncated output does not claim a complete neighbor list; an oversized identifier is omitted rather than presented as a usable partial path.

The relationship body is read from one SQLite snapshot after job coordination. IPC freshness describes the related files observed for this request, not all daemon jobs or an atomic snapshot shared with the body. If the initial daemon connection fails, the body is still attempted; errors after connection retain the diagnostic/no-output path. Output is context only: the hook states no permission decision, so the host keeps its own permission flow for the Read. Enrichment produces output only for a target inside the request's `cwd`. An empty body and freshness produce no output.

## MCP queries

[Trace a caller or an import](../remy-src/MCP_README.md) · [All 13 tools and parameters](MCP_TOOLS.md) · [Server and freshness checks](MCP_DEVELOPMENT.md)

The MCP server reads the project index. The overview can exist without a live connection. Use `remy-cc verify` to check registration. The **MCP Queries** group controls query settings. Check the [model request and cache conditions](MCP_TOOLS.md#query_navigate) before using `query_navigate`.

## Development and testing

See [docs/TESTING.md](TESTING.md) for pinned development dependencies, local verification commands, parser-backend coverage, and CI scope.

### Third-party test fixture

`tests/fixtures/tee_canary/` contains a minimal source fixture derived from [OpenTrustee tee_tee_os_framework](https://gitee.com/openharmony-sig/tee_tee_os_framework) at commit `b11ffb19d83da42047cc0b5cbfbbfb95ba3304f4`.

The fixture is used only for offline parser and call-graph regression tests. It remains licensed under MulanPSL-2.0 and is not covered by Remy's MIT license. Its license copy, source revision, and file-level Git blob hashes are recorded in the fixture directory.
