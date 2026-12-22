<p align="center">
  <img src="remy-assets/logo.svg" width="200" alt="Remy">
</p>

<h1 align="center">Remy</h1>

<p align="center">
  <b>The engineering constraint layer for <a href="https://docs.anthropic.com/en/docs/claude-code">Claude Code</a> —</b><br>
  rule injection, tool interception, dependency tracking, persistent context, and structured workflows to keep long sessions under control.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>&nbsp;
  <img src="https://img.shields.io/badge/Claude_Code-≥2.1.139-blueviolet" alt="Claude Code ≥2.1.139">&nbsp;
  <img src="https://img.shields.io/badge/Python-3.10+-green.svg" alt="Python 3.10+">
</p>

<p align="center">
  <a href="README_zh.md">中文</a>&nbsp;|&nbsp;<b>English</b>
</p>

---

## ❓ What is Remy?

In large projects — especially when using less capable models — Claude Code can suffer from **AI hallucination** or **context rot**. Although Claude Code provides commands like `/compact` to balance task continuity with context window limits, they tend to lose structural details such as function signatures and interfaces, and cannot persistently preserve development records or project architecture.

Remy addresses these limitations by adding a layer of **automated enforcement** and **structured workflows** on top of Claude Code. It also extracts project **file structure, semantic indexes, and call relationships**, persistently **records development history**, and injects them into Claude Code's context to enable continuous context awareness and dependency tracking. **Specifically, Remy provides:**

- **Behavioral reminders** — Short rules are injected on user messages and after compaction. Injection is observable; improved long-context compliance requires separate behavioral validation.
- **Dependency-aware code changes** — A semantic logic index with function-level call graph data (Python AST, C/C++/TypeScript/Rust tree-sitter) lets the system trace upstream callers and downstream dependencies before code is modified. The index extracts class inheritance and synthesizes dynamic dispatch edges. Summaries are organized in three layers — symbol, file, and cluster — with child changes propagated to parents only when an LLM judges the change semantically meaningful at the upper layer.
- **Automated context maintenance** — The project file tree, semantic code index, and session history update themselves through lifecycle hooks. `CLAUDE.md` references are kept in sync by the document injector. The structural index keeps `struct_scan.py` as its stable CLI/import entry point, with schema, migration, and scanner responsibilities in separate modules.
- **Composable verification pipeline** — Architecture review → code modification → test verification → changelog → context rewind → three-way auditing, chained through JSON task packets in `.claude/temp_task/`. Each step is independent; use what fits the task complexity.
- **Cross-session memory** — The milestone system writes structured history reports to a timeline index. New sessions load a filtered view, providing continuity without flooding the context window.
- **Project-specific execution** — Tool inputs and file targets are preserved. Naming and runtime setup follow project instructions; the global hook does not run environment scripts or activate Conda/Mamba.

<p align="center">
  <img src="remy-assets/banner_preview.png" width="700" alt="Remy startup banner">
</p>

---

## ✨ Core Features

### Design Principles

Remy does not pursue full automation or multi-agent orchestration. Non-read-only skills require manual invocation and block at key decision points for user confirmation. The rationale: when agents pass summaries between each other, structural details like function signatures and type constraints are easily lost. Keeping the human in the development loop preserves control over change intent and scope at every stage.

### Architecture

The system is built on four coordinated layers:

- **System prompts** (`CLAUDE.md`, `style.md`, output styles) define engineering principles, communication constraints, and prohibited behaviors. They form the static behavioral baseline, loaded at session start.
- **Runtime hooks** fire automatically on Claude Code events — before every tool call, on every user message, and at session lifecycle boundaries. They inject short reminders using event context, check selected packet/path/agent conditions, enrich file reads, and maintain project snapshots. Auxiliary hooks do not approve tool calls; runtime enforcement and model-followed instructions have different boundaries.
- **MCP server** (`remy-cc mcp`, hosted by the Rust binary; the Python oracle lives at `remy-src/index_mcp_server.py` for development-time differential testing) is a stdio-based Model Context Protocol server launched automatically at session start. It exposes 13 code intelligence query tools (`query_symbol`, `query_symbol_summary`, `query_file_summary`, `query_callers`, `query_callees`, `query_impact`, `query_patterns`, `query_search`, `query_flow`, `query_cluster_summary`, `query_cluster_files`, `query_navigate`, `query_dependencies`), giving Claude direct access to the semantic code graph without subprocess overhead. The injection system always renders the MCP Minimal view: index statistics, a cluster map, and a short query entry, with details queried on demand when the session is connected.
- **Skills** are slash commands (`/remy-plan`, `/remy-patch`, `/remy-audit`, etc.) that you invoke manually to execute structured, multi-step development tasks. Each skill defines its own workflow with explicit inputs, outputs, and stop conditions.

These layers are coupled by design. Hooks maintain the context that skills depend on — file tree, semantic code index, and session history are all updated automatically through lifecycle events. The MCP server and hooks share the SQLite database (`logic_index.db`) with WAL-mode concurrency. Skills produce artifacts (task packets, changelogs, audit reports) that hooks validate at tool-call time. For example, `/remy-patch` uses a packet's proposed changes as its workflow scope, while `pre_tool_guard` checks selected evidence references, not a per-file authorization allowlist. Native Markdown plans do not automatically become packets. Existing whole-tool allow rules remain; neither packet presence nor permission allowance proves user authorization.

### Prompts (Static Rules)

| File | Content |
| :--- | :--- |
| `CLAUDE.md` | Protocol entry point. References other prompt files, declares anti-hallucination rules, lists core skills manifest, injects dynamic context (project tree, logic index, timeline) |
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

### Hooks (Automated)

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

The relationship body is read from one SQLite snapshot after job coordination. IPC freshness describes the related files observed for this request, not all daemon jobs or an atomic snapshot shared with the body. If the initial daemon connection fails, the body is still attempted; errors after connection retain the diagnostic/no-output path. Output is context only: the hook states no permission decision, so the host keeps its own permission flow for the Read. Enrichment produces output only for a target inside the request's `cwd`, where the host already reads without a prompt. An empty body and freshness produce no output.

### MCP Server [📖](remy-src/MCP_README.md)

The `remy-index` MCP server exposes 13 query tools over the Model Context Protocol, giving Claude direct access to the code intelligence graph without subprocess overhead:

| Tool | Purpose |
| :--- | :--- |
| `query_symbol` | Find symbol definitions by name — location, type, signature, layer |
| `query_symbol_summary` | Get symbol-level summary and docstring |
| `query_file_summary` | Get file-level semantic summary (role, key symbols, layer) |
| `query_callers` | BFS upstream callers (supports `include_ambiguous` and `static_only`) |
| `query_callees` | BFS downstream callees |
| `query_impact` | Full impact analysis for modified files (equivalent to `impact.py` CLI) |
| `query_patterns` | Query event/callback registration patterns |
| `query_search` | Structured symbol search with all/any/phrase matching, language/type/path filters, and edit-distance fallback |
| `query_flow` | Find call paths among named symbols via bidirectional BFS |
| `query_cluster_summary` | Per-cluster semantic summary (short / full) and metadata |
| `query_cluster_files` | List a cluster's member files with layer; optional inline short summaries |
| `query_navigate` | Intent-driven navigation across cluster → file → symbol with relevance scoring |
| `query_dependencies` | File-level import/include relations (up/down/both) — pure import dependencies the call graph does not express |

The server computes a shared **index staleness warning at MCP process startup**, using stored `source_commit` versus git HEAD, tracked dirty-file counts when commits match, or struct_hash sampling when commit comparison is unavailable. The warning is reused for the process lifetime, not recomputed on each query; results starting with `Error:` are returned without that prefix. No warning does not prove current index consistency, and edits after startup do not automatically produce a new warning.

The server is registered in `~/.claude.json` during installation and launched automatically by Claude Code at session start. Queries use short-lived SQLite connections opened with read/write flags and WAL; ordinary fact/graph/search queries do not write indexed records. `query_navigate` returns a parseable cache hit directly; on a cache miss with candidates and a configured API key, it may send the intent and candidate index information to the configured model service. Without a key it uses heuristics. A parseable nonempty model ranking attempts a `judge_cache` write; write failure does not establish that the ranking was saved. Configure via the "MCP Server" group in `remy-cc config` and the shared model-service settings.

The context injection system always renders **MCP Minimal mode**, without checking MCP connection state: file/symbol/cluster counts, the index timestamp from database `meta.last_updated` (`Unknown` when absent, not the view generation time), then a cluster map with `label (name)` locators and currently usable short summaries or localized placeholders. A short `query_symbol` / `query_search` / `query_dependencies` entry follows the map and applies only to sessions already connected to MCP. Server instructions and tool descriptions carry the detailed query guidance and side-effect boundaries; index summaries and inferred relationships help locate code, but implementation verification requires reading source. No context-size, token-saving, or model-behavior benefit is claimed without measurement.

### Skills (User-Invoked)

Skills with `disable-model-invocation: true` must be invoked manually. Each defines its own inputs, outputs, and stop conditions.

Code-task strategy follows goals, contracts and responsibility rather than binary decision grades. `/remy-plan` retains its seven phases, five-category checklist, five tables and existing audit/packet JSON; optional task annotations do not replace visible confirmations or grant permission. `/remy-patch` preserves recovery material and behavioral decision logs. Test generation distinguishes characterization/conformance and missing-behavior failures from environment failures.

| Command | Purpose | Doc (Link) |
| :--- | :--- | :--- |
| `/remy-plan` | Deep analysis and planning before writing code — 5-table audit with assumption manifest, scenario probes, and verification plan | [📖](skills/remy-plan/README.md) |
| `/remy-patch` | Apply code changes with dependency tracing, discovery checkpoint, and decision logging | [📖](skills/remy-patch/README.md) |
| `/remy-inspect` | Multi-angle defect prediction + test execution + semantic quality audit (effort: low/medium/high) | [📖](skills/remy-inspect/README.md) |
| `/remy-testgen` | Generate persistent unit tests — post-hoc (default) or TDD mode with multi-angle agent analysis | [📖](skills/remy-testgen/README.md) |
| `/remy-secure` | Security-focused review of branch changes — regex pre-scan + parallel category agents + false-positive filtering | [📖](skills/remy-secure/README.md) |
| `/remy-changelog` | Generate a structured changelog recording modifications and impact | [📖](skills/remy-changelog/README.md) |
| `/remy-audit` | Verify consistency between plan, changelog, and actual code | [📖](skills/remy-audit/README.md) |
| `/remy-milestone` | Generate a history report and update the project timeline | [📖](skills/remy-milestone/README.md) |
| `/remy-index` | Parse source code to generate semantic summaries and call graph data | [📖](skills/remy-index/README.md) |
| `/remy-lookup` | Display the current logic index | [📖](skills/remy-lookup/README.md) |
| `/remy-tree` | Regenerate the project directory snapshot | [📖](skills/remy-tree/README.md) |
| `/remy-debug` | Diagnosis-only debugging | [📖](skills/remy-debug/README.md) |
| `/remy-reposcout` | Inspect a GitHub repository in a sandboxed temporary directory | [📖](skills/remy-reposcout/README.md) |
| `/remy-insight` | Deep multi-agent repository analysis — global, focus, and compare modes with configurable depth | [📖](skills/remy-insight/README.md) |
| `/remy-ci` | Analyze CI/CD failure logs — compile, link, test, sanitizer, QEMU, style, static analysis, build config | [📖](skills/remy-ci/README.md) |

### Shared output annotations

Decision-relevant claims use `[✓]`, `[~]`, `[?]`, or `[×]`, with an optional acquired-basis attribute such as `[~｜source code+runtime]`. Question types remain the full-word `[Fact question]` and `[User decision]`; a current inspection/experiment method is added only when useful, without duplicating table columns. Plan, debug, CI diagnosis, and insight reports use these shared semantics. Insight's new finding schemas use `evidence_state`; its renderer keeps explicitly unreviewed legacy JSON display compatibility, not numeric-to-verified conversion.

### Permissions

Use `remy-cc config` for user defaults and `remy-cc config --path <project-root>` for a project. Permissions shows who asks for approval. Project mode offers three examples (read source, edit outside the project, update the project tree) and a custom path check. Project switches can inherit, turn on or turn off. Any off value in the environment, user or project settings wins; the project cannot override an upstream veto. The master switch pauses all automatic approvals, including additional directories. Save ordinary preferences explicitly. The sidebar and directory list save separately and are not changed by a general reset.

- **Let Remy approve selected files** (`REMY_PERMISSION_GATE`) controls only Remy approvals, not the outside-write, agent or packet checks. It neither guarantees a prompt nor overrides host permissions. Expand **Customize automatic approvals** for the two categories below.
- `REMY_PERMISSION_ARTIFACTS` covers named project artifacts, not every `temp_` prefix. Only JSON and `.active_packet` qualify for write exceptions in `.claude/temp_task/`; do not put scripts there. The OS temp root and arbitrary project memories no longer receive blanket approval.
- `REMY_PERMISSION_SUITE_READ` covers reads of `skills/`, `hooks/` and `output-styles/` under the user's `.claude` directory.

`plans/` is an ordinary directory. Neither its name nor a Markdown extension grants access. The retired preview setting `REMY_PERMISSION_PLANS` has no effect; independent host rules are unchanged.

**Check a file operation** simulates Remy path decisions from saved settings, relative to the selected project. It runs no tool and does not model packets, native rules, plugins or shell commands. It is not an OS sandbox. Hooks prefer the host's `CLAUDE_PROJECT_DIR`, then the session anchor, then the event working directory. Relative tool paths always resolve against the event working directory.

#### Which projects can read a directory?

| Goal | Where | Scope |
| --- | --- | --- |
| Share a public SDK | User settings → Shared read-only directories → Add shared folder | All current and future projects for this user; initially empty |
| Exclude one project | Project → Shared read-only directories → Pause here | Other projects are unaffected. Resume to inherit again. Re-adding the same shared path retains the pause. |
| Add project-specific material | Project → Read in this project only | A local grant, not a checkout setting |
| Review or revoke | User settings → Project grants → expand a project → Revoke | Removes only that grant, even for a moved project. No project files are deleted. |

These grants apply only to `Read/Grep/Glob` with a matching host `CLAUDE_PROJECT_DIR`. They do not grant writes or enforce OS isolation. Choose dedicated directories safe to read in full. Directory searches do not enforce per-file isolation. Use existing absolute local directories, not drive roots, home directories, redirected links or overlapping shared folders. Shared and direct grants are independent: pausing inheritance does not remove an explicit project grant, and revoking one grant does not prevent other approvals. Check the path in project settings to see which source matches.

Directory changes are confirmed and saved separately. Shared grants live in `<Remy root>/policies/shared.json`. Project grants and pauses live in `<Remy root>/policies/projects/<canonical-root-digest>.json`. The root defaults to `~/.remy-cc`; custom installs use an absolute `REMY_CC_HOME`. Use consistent roots for the host, installer and daemon. The shared list and each direct project list have separate limits of 32 entries. Re-register a moved project.

General resets preserve permission switches, directory grants and sidebar registration. Restoring inheritance removes only selected project overrides. A stale page cannot overwrite newer settings. Copy your draft and refresh on conflict. Do not use the user settings file as a project target.

Fresh installs add only scoped suite rules, not whole-tool `allow` entries. Upgrades and reinstalls preserve native rules without restoring revoked grants or clearing broad grants made by earlier releases. Review native grants in the host. Modified managed code and missing managed hook registrations still block replacement.

### Development and testing

See [docs/TESTING.md](docs/TESTING.md) for pinned development dependencies, local verification commands, parser-backend coverage, and CI scope.

#### Third-party test fixture

`tests/fixtures/tee_canary/` contains a minimal source fixture derived from [OpenTrustee tee_tee_os_framework](https://gitee.com/openharmony-sig/tee_tee_os_framework) at commit `b11ffb19d83da42047cc0b5cbfbbfb95ba3304f4`.

The fixture is used only for offline parser and call-graph regression tests. It remains licensed under MulanPSL-2.0 and is not covered by Remy's MIT license. Its license copy, source revision, and file-level Git blob hashes are recorded in the fixture directory.

### Development Cycle

A full development cycle follows this sequence. Not every step is required for every change — scale to the task complexity.

0. **`/remy-index`** (**initialization**): Generate the semantic code index for your project (requires LLM API configured during installation). After the first full scan, subsequent invocations update incrementally. ([doc](skills/remy-index/README.md))
1. **`/remy-plan`** — Review architecture risks. Resolve ambiguities. 5-table audit with verification plan. Outputs a task packet. ([doc](skills/remy-plan/README.md))
2. **`/remy-patch [packet]`** — Apply changes with dependency tracing. Optionally constrained by the task packet. ([doc](skills/remy-patch/README.md))
3. **`/remy-testgen`** — Generate unit tests. Post-hoc mode (default) or TDD mode (generates red test skeletons from plan packets or stubs). Supports effort levels and configurable coverage thresholds. ([doc](skills/remy-testgen/README.md))
4. **`/remy-inspect`** — Multi-angle defect prediction, test execution, branch coverage, semantic quality audit. Supports effort levels. ([doc](skills/remy-inspect/README.md))
5. **`/remy-changelog`** — Generate a structured changelog recording what changed and why. ([doc](skills/remy-changelog/README.md))
6. **`/rewind`** — (Claude Code built-in) Restore conversation context to the pre-modification checkpoint, removing implementation bias.
7. **`/remy-audit [log] [packet]`** — Verify consistency between plan, changelog, and code. ([doc](skills/remy-audit/README.md))
8. **`bash (git commit)`** — Commit the verified changes.
9. **`/remy-milestone`** — Record a history report and update the project timeline. ([doc](skills/remy-milestone/README.md))
10. **`/remy-tree`** (optional) — Refresh the project tree snapshot if file structure changed. Hooks normally handle this automatically. ([doc](skills/remy-tree/README.md))

For small, low-risk changes, steps 3–6 can be skipped.

> [!NOTE]
> **Plan → Modify → Audit and Three-Way Verification**
>
> Three skills can be chained via JSON task packets in `.claude/temp_task/`:
>```
>/remy-plan                          → writes task packet
>  └→ /remy-patch <packet>           → uses packet as change boundary
>        └→ /remy-audit <log> <packet>  → three-way verification (plan vs. log vs. code)
>```
> Each step is independent. Skipping `/remy-plan` removes the boundary constraints on `/remy-patch` and reduces `/remy-audit` to a two-way check (log vs. code only).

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
> 4. /remy-index          → generate logic_index.db (requires LLM API)
> 5. /clear               → refresh injected context
> 6. /remy-insight [mode] → run analysis (global | focus <topic> | compare <doc>)
>```
> `/remy-reposcout` performs a shallow metadata assessment before cloning. `/remy-insight` performs deep semantic analysis after indexing.

---

## 🚀 Quick Start

### Requirements

| Requirement | Purpose |
| :--- | :--- |
| Claude Code CLI ≥ 2.1.139 | Event hooks and skill invocation |
| Python 3.10+ | Hook scripts, skills, and the delegated config/summary commands (runtime prerequisite, not an install prerequisite) |
| OpenAI-compatible LLM API | Semantic summarization for `/remy-index` |
| Conda or Mamba (optional) | Use through project-specific environment instructions; not automatically initialized by the global hook |
| `gh` CLI (optional) | Required by `/remy-reposcout` and `/remy-ci` GitHub Actions mode |
| tree-sitter Python packages (optional) | Higher-precision C/C++/TypeScript parsing, Rust parsing (required, no fallback), and call graph extraction |

Language is configured through `REMY_LANG` in `~/.claude/remy-config.json` or through `remy-cc config`.

### Installation

Remy supports one-line install scripts:

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/MyPeacefulValentine/Remy-CC/main/install.sh | sh

# Windows (PowerShell)
irm https://raw.githubusercontent.com/MyPeacefulValentine/Remy-CC/main/install.ps1 | iex
```

Or download the release asset for your platform from the [releases page](https://github.com/MyPeacefulValentine/Remy-CC/releases/latest), check it against its `.sha256` companion, and run the binary directly:

```bash
remy-cc install                  # English (default)
remy-cc install --lang zh-CN     # Simplified Chinese
```

A source build works the same way: `cargo build --release --manifest-path remy-cc/Cargo.toml`, then run `remy-cc/target/release/remy-cc install`. When running a local bootstrap script, `sh install.sh --with-session-sidebar` or `./install.ps1 -WithSessionSidebar` opts in at install time (requires a 2.4.0+ release).

The installer:
- Deploys the embedded Claude Code artifacts (hooks, skills, output styles, root protocol files, and the delegated Python CLI) under `~/.claude/`, and copies itself into `~/.remy-cc/bin/`
- Records every managed file as a root identifier (`claude` or `remy`), a root-relative path, and a SHA-256 digest in the v4 manifest at `~/.remy-cc/install/manifest.json`; `artifact_sha256` is optional metadata, `null` when not supplied; it is not proof of download verification
- Migrates an install.py-era (v3) installation in place: the old manifest is read once as migration input, obsolete files — the retired Python shim included — are removed by manifest diff, and the v3 manifest is deleted after commit
- Registers `hook dirty` and `hook enrich` and the remy-index MCP server (`~/.claude.json`) against the absolute binary path
- Merges managed hooks, permissions and defaults into `~/.claude/settings.json`. The sidebar's directory is registered only on opt-in.
- Runs with idempotent-rerun semantics: no journal, recovery direction is forward — rerunning the installer after an interruption converges to the same state
- Prompts for language and PATH registration in interactive mode and points at `remy-cc config` for API configuration; `--non-interactive` skips prompts and falls back to the deployed configuration

**Upgrading from a v1.x installation (pre-2.0, install.py era):** when the preflight finds files it does not own — deployments of the old installer, or your own files sharing a managed path — the installer lists every conflicting path instead of overwriting. If the old install manifest (`~/.claude/.installer_manifest.json`) is present and readable, it offers to clean up the legacy installation first: files byte-identical to the old records are deleted (stale `settings.json` hook entries pointing at removed scripts go with them), anything unverifiable is kept and reported, and the old manifest is renamed to `.bak`. Remaining conflicts can then be backed up as `.bak` and overwritten — each step asks `[y/N]` and defaults to No; refusing exits with the full list and guidance, changing nothing. Non-interactive runs never modify conflicting files: they report and exit.

A normal uninstall retains local policies. Reinstalling in the same root can reactivate them. `--purge-state` removes the entire selected Remy state root, including policies, logs and other engine state. Check that `REMY_CC_HOME` is dedicated to Remy and keep project indexes outside it.

### Session Sidebar (Preview, off by default)

Remy 2.4.0 bundles the [session navigation mod](mods/session-sidebar/README.md) under `~/.remy-cc/mods/session-sidebar`. It is **not registered by default**. Use `remy-cc install --with-session-sidebar` on first install, or use the global `remy-cc config` switch or the following commands later:

```bash
remy-cc sidebar status
remy-cc sidebar enable
remy-cc sidebar disable
```

Restart Claude Code after changing the switch. In a compatible fullscreen terminal, open the navigation pane to browse requests in the current branch since the latest compaction. The mod reads the current local transcript on open and on refresh while the pane is open. It does not send the transcript to a model or maintain a separate history cache. The installer binds the detected Python 3.10+ interpreter and the installation language. The development build was exercised with Claude Code 2.1.352; the suite's minimum version does not guarantee support for mod hooks.

Enabling appends the managed path to `env.CLAUDE_CODE_PLUGIN_DIRS` in user settings. Disable or uninstall removes only the claimed entry. Reinstall and update retain an active registration. If an existing copy is configured, keep it or remove its registration yourself before opting in; do not load both. `status` reports the installation and registration, not the state of a running terminal.

### Binary command surface

Since v2.0.0 the `remy-cc` binary is the only installer (`install.py` is retired); the bootstrap scripts download the release asset, enforce its sha256 checksum, and hand over to it:

| Binary command | Description |
| :--- | :--- |
| `remy-cc sidebar status\|enable\|disable` | Inspect or change the global Session Sidebar registration. Returns JSON. |
| `remy-cc install [--lang en\|zh-CN] [--non-interactive] [--with-session-sidebar]` | Idempotent self-install: deploys the embedded Claude Code artifacts and this binary, merges settings, registers MCP, and migrates a v3 manifest to the v4 contract (schema 4, Rust single owner, `artifact_sha256`, no `hook_mode`) |
| `remy-cc update` | Update from the latest GitHub release. SHA-256 verification is required; provenance verification with the gh CLI is best-effort. The verified installer runs from staging and checks file conflicts before replacing the working installation. A previously running daemon is restarted only after installation succeeds. |
| `remy-cc sync-language` | Run the installed binary to reconcile skill descriptions, the language directive, sidebar runtime and manifest with the saved user language. Global language changes call this automatically. |
| `remy-cc verify` / `remy-cc uninstall [--yes] [--purge-state]` | v4 manifest hash reconciliation and precise removal (project data, user settings entries, and engine state are preserved by default) |
| `remy-cc restart` / `remy-cc logs [--tail N] [--follow]` | systemctl-style daemon restart (equals start when stopped); daemon log access |
| `remy-cc summary-rebuild\|summary-audit\|summary-vacuum` | Delegated to the deployed Python CLI (Python 3.10+ is a runtime prerequisite) |

The updater in v2.4.0 replaces the executable before running the installer. To adopt the new ordering from v2.4.0, use the release bootstrap or run `install --non-interactive` directly from the verified new executable before replacing the installed executable. If a daemon was running, run `remy-cc restart` after that installation succeeds.

Exit code `3` from `install` or the new `update` means deployment completed but configuration did not. Review the reported file, preserve any edits, then run the installed `remy-cc install --non-interactive`. Restart a previously running daemon with `remy-cc restart`, then run `remy-cc verify`. Verification includes the MCP command and arguments. A same-version update does not repair configuration. See the [2.4.1 notes](docs/releases/v2.4.1.md).

### CLI & Configuration

After installation, the `remy-cc` command is available system-wide:

| Command | Description |
| :--- | :--- |
| `remy-cc config` | Open the daemon-hosted user settings editor for `~/.claude/remy-config.json`: the daemon is started on demand, the page URL is printed (a browser opens only in a terminal), and repeated calls return the same running page (idempotent). The managed UI subprocess stays up until the daemon stops (stdin-EOF lifecycle); `REMY_CONFIG_UI_IDLE_TIMEOUT` (seconds, default 0 = never; positive values below 15 are raised to that floor) adds an optional idle exit |
| `remy-cc config --path <path>` | Same, for the project settings editor of `<path>/.claude/remy-config.json`; a running editor with a different mode or target is reported as a conflict |
| `remy-cc start\|stop\|restart\|status [--json]` | Control the resident daemon; `status --json` reports jobs plus the scanner provider state (`desired`/`published`/`diagnostic`) and the hosted config UI instance (`ui`: pid/port/mode/target, token-free, `null` when none) |
| `remy-cc logs [--tail N] [--follow]` | Print the daemon log |
| `remy-cc scan --root <dir> --db <path> [...]` | Scan a source tree into a logic index database |
| `remy-cc -V` | Print the binary version |

The rust scanner is the sole production provider. At daemon start, a state database without a published rust row — fresh, or carrying a historical python row — triggers a two-level probe (version handshake plus an embedded micro-corpus scan); only a validated binary is published, and an actual publication schedules one background full rescan per registered project. Validation failure publishes nothing and surfaces a diagnostic in `remy-cc status --json`.

The settings editor manages Remy parameters, the bundled sidebar, shared and project-specific local read directories. Host credentials and native permissions remain in Claude Code settings.

---

## 🔗 Friends

Thanks for the support and feedback from the community at **[LINUX DO](https://linux.do/)**.
