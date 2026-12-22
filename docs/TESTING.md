# Testing

## 2.4.1 candidate validation

Run from the workspace root, replacing placeholders with trusted binary paths:

```text
python -I -B Remy-CC/tests/release_install_probe.py --binary <2.4.1>
python -I -B Remy-CC/tests/release_install_probe.py --binary <2.4.1> --upgrade-from <2.4.0> --managed-ui
```

The upgrade baseline must be a stable release at least 2.3.2 and strictly older than the candidate. Same-version installs are reinstalls. The default probe starts no daemon. `--managed-ui` additionally starts and stops an isolated daemon in a custom temporary root, uses the CLI and loopback UI, and checks language sync, project identity, shared pauses and the deployed read hook. No remote release download, real settings or transcripts are used.

Saves require a GET `revision` checked under lock; conflicts return 409. Project inheritance uses explicit `inherit_keys`, not an old page’s complete `overrides` list. Resets retain permission preferences. Directory mutations use revisions instead of the entire previous list. Handler and browser tests cover concurrent tabs, user/project aliases, large-list revocation and exit during writes. Install checks include legacy language line endings, protection of user changes, incomplete configuration (exit 3), MCP repair and verification, and the distinction between normal uninstall and purge.

## Optional Session Sidebar (2.4.0)

From the workspace root, run `claude plugin validate Remy-CC/mods/session-sidebar` and `claude plugin test Remy-CC/mods/session-sidebar` on a compatible development host. Run `python -I -B Remy-CC/mods/session-sidebar/inventory_test.py` with synthetic transcripts only. The host test runner checks the returned trees and callbacks, not actual terminal paint.

After building, run `python -I Remy-CC/tests/release_install_probe.py --binary <release-binary>`; add `--upgrade-from <trusted-baseline-binary>` for an upgrade rehearsal from v2.3.2 or later. The two binaries must have different contents. The rehearsal runs the candidate installer from outside the install root, confirms a locally modified managed hook is named and the old installation file contents are unchanged, then restores that synthetic file and retries. This tests the staged installer, not GitHub downloads or daemon restart. The probe uses fresh temporary roots, not your installed settings. It checks default-off installation, the runtime allowlist and hashes, the deployed UI adapter calling the installed CLI, repeated activation, language changes, registration preservation across reinstall, disable, opt-in and uninstall. Rust tests cover conflicting personal plugins, missing Python and file drift. An enabled v4 manifest adds `settings_claim.sidebar` for one path bound to the owning Claude settings file; old manifests without it claim no registration. If an enabled bundle needs replacement, the path is temporarily detached to keep new sessions from loading a partial update. After an interrupted replacement, rerun installation with `--with-session-sidebar` to restore it. The registration is written after ownership and removed before relinquishing ownership. After an interrupted change inspect `sidebar status` and `verify`, then explicitly enable or disable as intended. Tests do not load a real user's transcript.

## Environment

Remy-CC supports Python 3.10 or newer. Install the pinned development tools with:

```bash
python -m pip install -r requirements-dev.txt
```

This file pins pytest, Pyright, the MCP SDK required by `tests/test_freshness.py`, and the direct jsonschema/Jinja2 dependencies used by the insight contract and dual-renderer tests.

Install the optional high-precision parser packages with:

```bash
python -m pip install -r requirements-tree-sitter.txt
```

## MCP Minimal view and metadata contracts

Run these targeted checks from the workspace root (the directory containing
`Remy-CC/`), using the existing development dependencies:

```bash
python -m pytest Remy-CC/tests/test_injector.py Remy-CC/tests/test_mcp_minimal.py -q -p no:cacheprovider
cargo build --release --workspace --offline --manifest-path Remy-CC/remy-cc/Cargo.toml
python -m pytest Remy-CC/tests/test_mcp_rust_parity.py -k "metadata_contract or tool_listing or byte_parity or byte_groups_leave_db_unchanged" -q -p no:cacheprovider
```

The Python checks use temporary SQLite fixtures to verify zh-CN/en statistics,
cluster-map-before-query-entry ordering, the three short entries, locators,
usable short summaries and localized placeholders. They cover fixed database
`meta.last_updated` and missing-value `Unknown`, the stale-summary barrier and
fallback to older usable versions, hint-only early returns for missing or
malformed-JSON templates, and existing missing/empty database and rendering
error behavior. Do not run the real workspace injector to manufacture results.

The Rust metadata checks are
`test_server_instructions_metadata_contract` (actual
`initialize.instructions`) and `test_navigate_description_metadata_contract`
(actual `tools/list` description). The selection also preserves the 13-tool
listing, byte-parity groups, and database snapshot hash checks. Review input
schemas against the unchanged baseline definitions and diff; an `object` type
check alone is not full schema-compatibility evidence. The temporary fixture
prewarms a synthetic navigation cache, but this selection does not execute
`query_navigate` or make model/network requests, use real credentials, install,
restart, or touch real deployment directories. The Python server remains a
development-time rendering oracle, not the production host.

Metadata acceptance requires a release binary built from the changed source.
Missing dependencies, missing/stale binaries, and skipped checks are acceptance
blockers, not passes; report them without automatically installing anything.
These commands document the acceptance procedure, not results from this change.
Passing text/rendering checks would not establish token savings, performance,
or model-behavior improvements.

## Verification baseline

The repository baseline before P0.1a/P0.1b implementation contained 454 collected tests. The P0.6 function-pointer pattern correction verification collected 512 passing tests on 2026-08-01.

```bash
python -m pytest tests -q -p no:cacheprovider
pyright -p pyrightconfig.json
python -m pytest tests/test_struct_scan.py tests/test_enrichment_hook.py tests/test_index_state.py -q -p no:cacheprovider
python -m pytest tests/test_migration_ladder.py -q -p no:cacheprovider
python -m pytest tests/test_synthesizers.py tests/test_c_fnptr_dispatch.py -q -p no:cacheprovider
python -m pytest tests/test_struct_scan.py tests/test_fts_three_layer.py -q -p no:cacheprovider
python -m pytest tests/test_tee_canary.py -q -p no:cacheprovider
PYTHONPATH=. python -m eval.cli retrieval-baseline --help
PYTHONPATH=. python -m eval.cli retrieval-baseline --tasks eval/tasks/retrieval_baseline/p1_1.json --save
python tests/tee_project_canary.py tests/fixtures/tee_canary --fixture --backend regex --scope product
# With requirements-tree-sitter.txt installed:
python tests/tee_project_canary.py tests/fixtures/tee_canary --fixture --backend tree-sitter --scope product
```

CI runs the full suite on Python 3.10 without tree-sitter and Python 3.12 with the pinned tree-sitter packages. Both jobs run the fixed public TEE fixture canary with their available parser backend. A Windows Python 3.12 job executes the process-lock and dirty-queue tests. Both arms of the Rust job install the pinned tree-sitter packages and run `tests/test_scanner_core_diff.py`, the cross-implementation diff suite (per-language fixture corpora, a mixed-language project, and the Python failure mapping; skipped without a cargo binary or tree-sitter).

## P1.1 deterministic retrieval baseline

`eval/tasks/retrieval_baseline/p1_1.json` declares a synthetic schema 10.0.0
fixture and reviewed candidate-level truth. The baseline records each FTS, LIKE,
and fuzzy channel, the public fallback output, Recall@1/5/10, MRR, no-result
metrics, database/WAL sizes, and all latency samples. Each measurement uses three
warmups and thirty recorded iterations. Timing values are observations, not pass
thresholds.

Timestamped raw records under `eval/results/` remain ignored by Git. Updating
`eval/baselines/p1_1.json` requires the explicit `--update-snapshot` option after
review. The command records Git commit, schema, Python version, platform, and the
synthetic parser configuration. When `--navigate-db` is supplied, it also records
cluster/file counts and prompt characters without calling an LLM or writing
`judge_cache`.

## P1.2 query semantics and filters

Run the format 1.1.0 task set and the unchanged P1.1 compatibility comparison:

```bash
PYTHONPATH=. python -m eval.cli retrieval-baseline --tasks eval/tasks/retrieval_baseline/p1_2.json --update-snapshot eval/baselines/p1_2.json
PYTHONPATH=. python -m eval.cli retrieval-baseline --tasks eval/tasks/retrieval_baseline/p1_1.json --compare-baseline eval/baselines/p1_1.json --comparison-output eval/baselines/p1_2_compat.json
```

The P1.2 record covers all/any/phrase matching, language/type/path SQL filters,
input and channel errors, insertion-order-independent LIKE/fuzzy results, and
the final fuzzy limit for same-name symbols. Both runs retain three warmups and
thirty measured iterations. The P1.2 fixture remains on schema 10.0.0.

## P1.3 candidate union

`query_search` builds exact, prefix, and BM25 candidates independently, merges
them by `node_ref` while keeping every matching source with its per-source
rank, orders the union by the deterministic priority (exact, then prefix, then
BM25, then per-source rank, name, file, and line), and truncates only after
the merge. Fuzzy runs when all three deterministic channels are empty. A
SQLite error in any channel still returns an `Error:` result without partial
degradation. Each result keeps the previous location line unchanged and adds
indented `sources` / `priority` and `sig` / `summary` lines. Exact matching
uses a registered Python `casefold` SQL function because SQLite `NOCASE` and
`lower()` fold ASCII only. The schema stays at 11.0.0; no migration is
required.

Run the union task set and the compatibility comparisons:

```bash
PYTHONPATH=. python -m eval.cli retrieval-baseline --tasks eval/tasks/retrieval_baseline/p1_3.json --update-snapshot eval/baselines/p1_3.json
PYTHONPATH=. python -m eval.cli retrieval-baseline --tasks eval/tasks/retrieval_baseline/p1_1.json --compare-baseline eval/baselines/p1_1.json --comparison-output eval/baselines/p1_3_compat.json
PYTHONPATH=. python -m eval.cli retrieval-baseline --tasks eval/tasks/retrieval_baseline/p1_2.json --compare-baseline eval/baselines/p1_2.json
```

`p1_3.json` reuses the P1.1 fixture and its sixteen query strings with
union-semantics expectations derived by hand before implementation. The
`summary_name_conflict` task asserts that the name candidate
`encrypt_session_tokens` enters the public result at rank one through the
prefix channel while the summary candidate `persist_blob` remains in the
union. Recorded runs keep the four channel candidate lists, the merged result
with sources and priority, Recall@1/5/10, MRR, latency samples, and database
sizes. The `expected_channel` values in `p1_1.json` and `p1_2.json` record the
previous channel semantics; mismatches against them are the intended channel
reorganization, not defects.

## P1.4 intent navigation candidate reduction

`query_navigate` no longer writes every cluster and file summary into the LLM
prompt. The intent is tokenized and reuses the P1.3 deterministic channels
with `any` semantics for symbol candidates (single-word intents additionally
try the fuzzy channel when all deterministic channels are empty), while
file/cluster candidates come from a weighted BM25 query over the projection
rows. Each layer is capped by `REMY_NAVIGATE_CANDIDATE_CLUSTERS/FILES/SYMBOLS`
(defaults 5/10/10); summaries are read only for selected candidates. When the
lexical candidate set is empty the query degrades to a cluster-only prompt
(`source=llm-cluster-only`); without an LLM the merged candidates are emitted
in deterministic order (`source=heuristic`), or `No matches` when the
candidate set is empty. The cache key is a hash of the normalized intent,
`top_k`, the candidate `(node_ref, content_hash)` sequence, and the prompt
template version, stored in the existing `judge_cache`; summary writes
unrelated to the candidates no longer invalidate the cache, and `top_k` is
part of the key. The schema stays at 11.0.0. In the same change index
summaries become English-only: `run.py` fixes the summary language to
English, cluster tags use the en set, and the `SUMMARY_ZH_LENGTH_FACTOR`
registry field is removed (the key in existing config files no longer
activates and round-trips as an unknown field); existing Chinese summaries
are replaced only on regeneration or `remy-cc summary-rebuild`.

Run the P1.4 task set (tasks reuse p1_3 verbatim to verify the
`query_search` contract does not regress; the navigation block carries
English/Chinese/mixed intents):

```bash
PYTHONPATH=. python -m eval.cli retrieval-baseline --tasks eval/tasks/retrieval_baseline/p1_4.json --navigate-db .claude/logic_index.db --update-snapshot eval/baselines/p1_4.json
```

Navigation records use a same-database dual measurement: the corpus view
(cluster/file counts, files with summaries, `corpus_chars` — the character
size of the full-corpus prompt equivalent) and the candidate view (per-layer
candidate counts, `prompt_chars`, `fallback_reason`, and the content-identity
cache key). Acceptance asserts `prompt_chars < corpus_chars` and a candidate
total within the quota sum; Chinese intents record
`fallback_reason=lexical_empty` (unicode61 keeps contiguous CJK as a single
token, so lexical channels return empty sets against both Chinese and English
corpora, confirmed by audit probes). The 1346-character measurement in the
p1_1 baseline reflects a corpus scope that has since drifted (zero files had
summaries then) and is not a comparison reference.

## A1.1 run.py responsibility split

`llm_client.py` (class `LlmClient`: HTTP transport, capped exponential retry,
circuit breaker on 401/403/429, truncation detection, error classification)
and `propagation.py` (force-recompute checks, counter resets, candidate
collection, child-change payloads, parent rewrite, propagation pass) are
extracted from `run.py`. `run.py` keeps `LogicIndexer` as the orchestration
and CLI entry: arguments, output statuses, exit codes `0 / 2 / 1`, the
`success / partial / failed` aggregation rule, and dirty confirmation are
unchanged. The default LLM channels in `index_mcp_navigate.py` and `cli.py`
construct `LlmClient` directly (one instance per call; the breaker does not
persist across calls, matching prior behavior).

```
python -m pytest Remy-CC/tests/test_llm_client.py Remy-CC/tests/test_propagation.py -v
```

Equivalence was verified by a one-shot probe, not a permanent golden test:
the pre-split tree (`git archive HEAD`) and the post-split tree ran
`LogicIndexer.run()` on an identical fixture without an API key, and the
dumps of `files`, `symbols`, `summary_versions`, `retrieval_documents`,
`node_change_counters` plus all `RunResult` fields compared byte-for-byte
identical (timestamp columns excluded). Importing `llm_client` performs no
network I/O and creates no files; the pre-split `import run` baseline was
0.068 s (recorded only, no threshold).

In the same release the injection system converges on the MCP minimal view:
`generate_logic_tree_view` renders it unconditionally, the scope-selector
chain (`logic_scope_ui.py`, `remy-cc logic-scope`, selection files) is
removed, five injection env fields are dropped (registry 55 fields,
injection group 8), and stale keys in existing user configs round-trip
without activation. The installer installs the `mcp` package unconditionally
and aborts when pip fails or Python is older than 3.10. Verification has two
independent entry points that must agree on this contract: `install.py
--verify` (source checkout) and `cli.py::cmd_verify_runtime` behind
`remy-cc verify` (installed shim). Both report a missing `mcp` package as an
error and exit 1, and both require Python 3.10. (Historical since R4.4
Packet C: both v3 entry points retired; `remy-cc verify` is the single
entry, and the `mcp`-package probe retired with them — its production
consumer left the deployment set with the Python MCP server in R4.1.)

## query_impact rendering and counting

`_format_impact_result` labels each depth level with distinct file paths, so a
file that contributes several matched symbols is printed once instead of once
per symbol. The per-level `file(s)` and `symbol(s)` counts and the
`files affected` total are computed over the whole level. Previously the file
set accumulated over a `REMY_MCP_RESULT_LIMIT` prefix while the symbol totals
used the full list, so the two numbers in the summary line came from different
samples; `REMY_MCP_RESULT_LIMIT` no longer applies to this tool. Level labels
are capped at five files and the remainder is reported as `+N more file(s)`.

```
python -m pytest Remy-CC/tests/test_mcp_graph.py -k Impact -v
```

`TestQueryImpactRendering` covers label de-duplication, the per-level counts,
identical output across two result limits, the file total under a limit smaller
than the level's symbol count, the truncation marker, and its absence when every
file is shown.

## Summary invalidation scope

Summaries are invalidated only when structural identity changes.
`scanner.scan_file` marks a symbol summary `stale` when its hash changes; it
marks a file summary `stale` only when the file's symbol set changes
(`old_symbol_refs != new_symbol_refs`); `_detect_clusters` marks a cluster
summary `stale` only when the cluster's member set changes. Previously
`scan_file` marked the file summary `stale` unconditionally for every rescanned
existing file and cascaded to the cluster through
`mark_node_and_ancestors_stale`. Because
`summarizer._bump_parent_counter_if_applicable` skips the increment when the
parent summary is `stale` or absent, parents never entered
`collect_propagation_candidates` and `judge_propagation` was unreachable on the
content-change path. That function is removed; both call sites now use
`mark_current_summary_stale`.

```
python -m pytest Remy-CC/tests/test_struct_scan.py -k SummaryInvalidationScope -v
python -m pytest Remy-CC/tests/test_summary_versions.py -k ParentCounterBump -v
```

`TestSummaryInvalidationScope` drives real scans and covers: a body-only edit
keeps the file and cluster summaries usable, adding or removing a symbol
invalidates the file summary, and a body-only edit still invalidates the symbol
summary. Its assertions query the latest `summary_versions` row directly rather
than going through the module under test via `select_current_summary`.
`TestParentCounterBumpOnWrite` gains two cases: a `stale` parent summary does
not bump the counter, and the `stale` barrier blocks an older `ok` version — the
latter takes a different branch in `select_current_summary` than "parent has no
summary row at all".

One-shot verification on this repository's own index: before the change a scan
printed six zeros in `PROPAGATION_RESULT` and rebuilt 20 file and 4 cluster
summaries unconditionally; after the change a scan printed
`file_skip=1 cluster_propagate=1 cluster_skip=1`, added three LLM judgment rows
to `judge_cache`, sent only the 3 files whose symbol sets changed through
bootstrap, and reported 0 pending clusters. The two scans saw different change
counts (20 versus 3), so the call counts are not a cost comparison.

## Summary rewrite cost gating

`summarizer.write_summary_version` compares the incoming payload against the
immediately previous version's payload — the greatest version below the one being
written, regardless of that version's status — and skips the parent
`child_change_count` increment when they are equal. The row is still inserted and
`refresh_node` still runs, so versions stay monotonic and the projection stays
current. A missing predecessor, or one whose `summary` is NULL
(`status='pending'`), counts as a change.
`propagation.build_child_changes_payload` uses the same definition of "previous
version", so a predecessor already marked `stale` serves as the comparison
baseline instead of yielding `old_summary: null`. `run_propagation_pass` zeroes
the counter when `child_changes` is empty; `propagate=false` still keeps the
counter accumulating toward `REMY_FORCE_RECOMPUTE_THRESHOLD_PRIMARY`.

```
python -m pytest Remy-CC/tests/test_summary_versions.py -k "ParentCounterBump or PromptExampleFieldContract" -v
python -m pytest Remy-CC/tests/test_propagation.py -k "BuildChildChanges or RunPropagationPass" -v
python -m pytest Remy-CC/tests/test_llm_judge.py -k PromptExampleFieldContract -v
```

`TestParentCounterBumpOnWrite` covers identical payload no-bump, differing
payload still bumps, version still increments when the bump is skipped, payload
equality across differing key order, a `pending` predecessor bumping again, a
`stale` predecessor with identical text not bumping, and the same gating on the
file-to-cluster edge. `TestBuildChildChanges` covers a `stale` predecessor used
as baseline, identical text across a `stale` predecessor returning an empty list,
and a `pending` predecessor yielding `old_summary: null`.
`TestPromptExampleFieldContract` (in both `test_summary_versions.py` and
`test_llm_judge.py`) parses the example payloads out of `summarize_file.md`,
`summarize_cluster.md` and `judge_propagation.md` and asserts their key sets are
subsets of what `_file_input`, `_cluster_input` and `build_prompt` actually emit.
All three templates previously documented field names that no caller passed.

Measurements on this repository's index that determined the comparison semantics:
all 57 stored version transitions have a predecessor whose status is `stale`
(symbol 34/34, file 18/18, cluster 4/4), because `scan_file` marks the current
summary `stale` before the rewrite. Restricting the lookup to
`status IN ('ok','oversized_warn')` therefore matches nothing — 0/57. Comparing
against the immediately previous version regardless of status matches 11/34 at
symbol level and 0/18 and 0/5 at file and cluster level, so the saving exists
only on the symbol-to-file edge.

Alpha normalization of symbol hashes was measured and rejected. Across the 39
commit pairs in the last 40 commits, 5473 symbol comparisons produced 426 that
the current hash treats as changed. Re-normalizing both sides through
`ast.unparse` matched 0 of those 426, and additionally rewriting local variables
and parameters to positional placeholders also matched 0. Controls confirm the
probe: a pure local rename, a parameter rename, a quote-style change and a
redundant-parens change were each detected, and a genuine `+1`-to-`+2` change was
not. `_calculate_symbol_hash` already strips all whitespace and `_strip_comments`
(replaced by `LanguageParser.symbol_hash_input` in R3.0a) already removes
comments, so no formatting-only class of change reaches the hash.

## P1.2.1 scan scope and parser cache identity

Schema 11.0.0 adds `parser_contract_version`, `parser_backend`, and
`parser_environment` to each `files` row. The 10.0.0 to 11.0.0 migration keeps
source hashes and structure facts, writes empty parser identities for legacy
rows, and lets the next scan replace each identity only after that file parses
successfully.

Incremental scan tests verify that configuration exclusions remove existing
facts and retrieval documents, excluded dirty paths are acknowledged, parser
contract or backend changes reparse only affected files, failed reparses keep
old facts and identities, and normalized incremental state matches a fresh full
scan. The TEE canary report includes the distinct parser cache identities stored
in the database for both regex and tree-sitter runs.

```bash
python -m pytest tests/test_struct_scan.py tests/test_migration_ladder.py tests/test_tee_canary.py -q -p no:cacheprovider
```

## P1.2.2 independent Remy configuration

Python runtime Remy settings use `~/.claude/remy-config.json` with optional
project overrides in `<project>/.claude/remy-config.json`. Tests cover source
precedence, strict schema/type validation, secret redaction, project-secret
rejection, companion locking, atomic replacement, one-time migration backups,
sentinel rejection, and simulated CC Switch rewrites of `settings.json`.

```bash
python -m pytest tests/test_remy_config.py tests/test_install_manifest.py tests/test_cli_manifest.py -q -p no:cacheprovider
```

The Windows CI job runs both `test_remy_config.py` and `test_index_state.py`.
P1.2.1 schema 11, parser identities, exclusions, and incremental/full-state
comparisons remain in the full regression suite.

## P1.2.3 Config UI behavior

The UI-A stage separates server configuration from unsaved drafts and defines
`reset_mode` as `none`, `non_secret`, or `all`. Tests verify sparse updates,
project overrides, secret preservation and explicit removal, unknown-field
preservation, invalid and mixed reset rejection, post-save refresh outcomes,
active-request cleanup, explicit shutdown, and disabled-control guards.
The Node tests execute the payload, actual-difference, and save-outcome state
functions extracted from `config_ui.html`.

```bash
python -m pytest tests/test_remy_config.py tests/test_config_ui.py -q -p no:cacheprovider
python -m pytest tests -q -p no:cacheprovider
pyright -p pyrightconfig.json
python -m compileall -q remy-src tests
# Optional browser verification:
python -m pip install -r requirements-browser.txt
python -m playwright install --with-deps chromium
python -m pytest browser_tests -q -p no:cacheprovider --browser chromium --tracing off --video off --screenshot off
```

UI-B1 adds an in-memory LLM endpoint test in global mode. The browser sends the
current API-key action, endpoint, and model to the local Python server without
saving them. The server issues one minimal chat-completions request with a
15-second timeout, no retries, default TLS verification, a 64 KiB local request
limit, and a 1 MiB upstream response limit. Redirects are not followed because
urllib otherwise preserves Authorization on redirected requests.

All POST routes require exact Host and Origin values, JSON content type, and a
process-scoped 256-bit session token. Each HTML response gets an independent
128-bit script nonce. Dynamic HTML and JSON responses use `no-store`,
`no-referrer`, and `nosniff`; HTML also applies a nonce CSP that denies framing,
forms, external scripts, and non-same-origin connections. Tests use unique fake
secrets and local fake services, reject real external requests, and assert that
secrets do not enter GET/test responses, errors, logs, or browser artifacts.
Playwright runs in a separate Ubuntu Chromium job and does not produce traces,
videos, or screenshots. The local server does not shut down when browser
heartbeats stop because browsers may suspend background tabs. It remains active
until the page Exit button calls `/api/shutdown` or the terminal receives
`Ctrl+C`; closing or minimizing the browser alone does not end the process.
JavaScript and Python strings cannot be proven erased
from process memory; the implementation only avoids persistence, limits copies,
and releases temporary payload references while preserving unsaved drafts.

The validated UI-A baseline is 604 passing tests with no Pyright errors or
warnings. A local Edge 151 run also verified that the initial Save button is
disabled, its disabled style is visible, and an unchanged Save attempt does not
produce an unsaved-changes prompt on exit. Browser automation, API endpoint
connectivity testing, responsive layout, motion, and accessibility remain in
the B1/B2 stages.

UI-B2-A restructures the configuration information architecture. The registry
declares bilingual labels, optional paired units, an `advanced` flag, and a
four-value `restart_scope` (`immediate` / `next_index` / `next_session` /
`next_mcp_launch`) for every field. The eight display groups are
`llm_api / index_generation / injection / mcp / summary / timeline / permissions / system`
with field counts 8/12/8/9/13/2/3/9 (64 total, schema 1.0.0).
The page separates the `#remy-host` header (title, mode, language, exit) from
the `#config-page` content (search, group navigation, fields, sticky action
bar). Desktop uses a group sidebar; narrow screens use a drawer.
Nine fields are common; the rest fold into per-group advanced sections,
and modified or pending-restore fields stay pinned. Search runs locally with
normalized Unicode-lowercase substring matching over keys, bilingual labels,
descriptions, and group names, keeps registry order, locks matched groups
expanded, and returns focus to the search box on Escape or clear. Global
single-field restore uses the new strict `/api/save` `remove_keys` contract:
a duplicate, unknown, secret, project-mode, or reset-mixed request returns
HTTP 400 with unchanged file bytes. Project restore uses explicit `inherit_keys` and revision checks. The B1 connection test moved to an LLM-group-level control with its
request, security, and lifecycle contracts unchanged.

The validated B2-A baseline is 648 passing tests in the full suite (six new:
registry metadata and FieldSpec validation in `test_remy_config.py`;
`remove_keys` acceptance/rejection, GET metadata, and the search/state/restore
Node functions in `test_config_ui.py`) plus 8 Playwright Chromium tests (four
new: desktop search/navigation/advanced folding at 1280×800, the group select
at 390×844, the single-field restore round trip including edit-cancels-restore,
and saving a modified field hidden by an active search). The registry test
asserts the exact field-to-group assignment for all 58 fields and the
documented `restart_scope` values of representative consumers. Both Pyright
runs report zero errors and zero warnings.

## Call-edge resolution: form downgrade and import supplements

Schema 12.0.0 adds `call_form` to `edges` (`name` / `attribute`, default `name`)
and `import_bindings` to `files` (import bindings the parser could not map to a
project file, as a JSON list). The Python parser distinguishes `ast.Name` from
`ast.Attribute` calls and collects unresolved import bindings; the C/C++ and
TypeScript parsers are unchanged and keep both defaults. The 11.0.0 to 12.0.0
migration adds the columns idempotently; on ladders starting before `edges`
existed the handler skips that ALTER and `SCHEMA_SQL` later creates the table
with the new column in place.

`_resolve_call_edges` derives two data sets from all stored `import_bindings`
on every postprocess pass, in memory and independent of file scan order: a
unique path-suffix match of the module name against indexed Python files
(`pkg/mod.py` or `pkg/mod/__init__.py`; multiple hits are inconclusive) becomes
an import-layer supplement, and a miss (stdlib modules short-circuit via
`sys.stdlib_module_names`) marks the bound names as external. A bare-name
callee found in the external set skips the global fallback. Attribute calls
resolved at the import or global layer are downgraded to `speculative`;
same-file hits are exempt, so `self.method()` calls stay `definite`. Downgraded
single-candidate edges are not written to `edge_candidates`.

```
python -m pytest Remy-CC/tests/test_struct_scan.py -k ResolveCallEdges -v
python -m pytest Remy-CC/tests/test_migration_ladder.py -k v11_to_v12 -v
```

Verification record (2026-08-08, both implementations full-scanning the same
97-file corpus):

- Provenance distribution: definite 1366→1706, probable 1543→101, speculative
  223→1322, unresolved 4854→4857. The same-name false edge from
  `test_mcp_minimal.py` to `patch_descriptions.py::patch` went from `probable`
  to unbound.
- Pyright full-graph ground truth (one `LspClient` session from `eval/gen_gt.py`
  harvesting 93 files, 708 callers, 1521 in-project edges in 47.8 s with zero
  errors; a one-off probe per the A1.1 precedent, no permanent harness):
  static-only precision (definite+probable) 0.712→0.919; all-resolved precision
  0.691→0.693 and recall 0.951→0.952. 109 true attribute-form calls (e.g.
  `remy_config.load_config`) moved into `speculative` under the downgrade rule
  while keeping the correct target. The remaining `probable` layer (40
  GT-decidable bare-name global single candidates) measured 0.025 precision.
- No query-layer changes: the flow labels `call [name-match]` and
  `call [speculative resolution]` and their tests predate this work (commit
  `ad687885`), and the `static_only` filter `IN ('definite','probable')` is
  unchanged, so downgraded edges drop out of static-only output automatically.
- TEE canary: both fixture backends and their fixed assertions show no
  regression; `call_form` stays at the `name` default for C/C++ edges.

## Public TEE canary

The committed fixture comes from `openharmony-sig/tee_tee_os_framework` commit `b11ffb19d83da42047cc0b5cbfbbfb95ba3304f4` under MulanPSL-2.0. Its manifest records each copied file's Git blob SHA. The fixture retains the upstream license and source headers. CI does not access the network.

The tree-sitter run asserts known symbols, a direct `handle_ns_cmd -> dispatch_ns_cmd` edge, and the inferred `dispatch_ns_global_cmd -> need_load_app` edge. The regex fallback does not extract direct C call edges; it still asserts symbols, function-pointer facts, and the inferred edge.

Run the fixed full project locally from a Git checkout at the recorded commit:

```bash
python tests/tee_project_canary.py /path/to/tee_tee_os_framework --backend tree-sitter --scope product --output tee-product.json
python tests/tee_project_canary.py /path/to/tee_tee_os_framework --backend tree-sitter --scope full-tree --output tee-full-tree.json
python tests/tee_project_canary.py /path/to/tee_tee_os_framework --backend regex --scope product --output tee-regex.json
```

The full-project command rejects non-Git directories and revisions other than the recorded commit. It archives the committed tree into a system temporary directory before scanning, so it does not create a database in the input checkout. The JSON report contains the parser backend, scope, source revision, scan status, file/symbol/pattern/direct-edge/inferred-edge/function-pointer-edge counts, pattern counts by type, all file-and-type pattern sources, elapsed seconds, database bytes, and WAL bytes. The manifest can declare forbidden pattern facts for the fixed revision; P0.6 uses this to reject `c_fnptr_register` entries for the `pic1080s`, `pic1440s`, and `back_png` byte arrays. Timing and storage fields are observations, not pass/fail thresholds.

## PreToolUse guard

`hooks/pre_tool_guard.py` preserves tool inputs and emits selected packet denials,
outside-project write requests, general-purpose agent requests, and auxiliary
context. It does not execute environment setup or approve auxiliary operations.

```
python -m pytest Remy-CC/tests/test_pre_tool_guard.py -v
```

Pure helpers are exercised in-process through an `importlib` load of the hook
module. The `main()` decision matrix is exercised by piping a JSON payload to the
script through `subprocess` and parsing `hookSpecificOutput`. The subprocess
environment overrides `HOME` / `USERPROFILE` to a temporary directory and sets
`REMY_LANG=en`, so no test reads the developer's real `remy-config.json`.
Assertions target `permissionDecision`, `updatedInput` and `additionalContext`
only — never message wording — so they hold under either language.

Coverage includes unchanged Bash/PowerShell inputs, absence of implicit environment
execution and auxiliary `allow`, Plan/Explore/other-agent context, the retained
general-purpose `ask`, and packet denial for Write/Edit/NotebookEdit. Absolute and
relative targets share the same containment check, including `../`, Windows drives
and casing, and symlink escapes where the platform permits creating links. Notebook
targets and filenames are never redirected to another file.

Packet compatibility is explicit: absent markers/files and I/O failures pass the
packet check; malformed structures, missing references, and suspected/stale evidence
deny. A passing packet check is not an approval. The JSON and `.active_packet` remediation
exemption under `.claude/temp_task/` skips that check but does not independently authorize writes. Shell commands
are not classified by the packet validator and receive no approval from this hook.
One blocked reference affects file writes outside the remediation directory; this is
not a target-file scope allowlist.

These tests exercise script behavior, not the actual Claude Code permission pipeline,
long-context compliance, or external-effect deduplication. Fresh installs omit whole-tool grants. Upgrades retain existing choices without restoring revoked entries.

### Prompt contracts and behavior cases

Task-policy regression checks preserve the baseline five-table JSON fields and
legacy inputs, including optional grade and extra fields. They also check visible
requirement/scenario gates, manifest/scenario budgets, per-target freshness,
recovery material, behavioral decision logs, and producer activity-pointer steps.
The testgen prompts receive requirement sources and distinguish characterization,
conformance and missing-behavior RED without changing scenario/report JSON or
coverage budgets. `tests/test_planning_policy_cases.py` checks the twelve paired
synthetic cases and their rubric; it is not a model runner or semantic grader.

```text
python -B -m pytest Remy-CC/tests/test_prompt_contracts.py Remy-CC/tests/test_planning_policy_cases.py Remy-CC/tests/test_patch_descriptions.py --noconftest -p no:cacheprovider -q
```

The release installation probe uses a separate temporary home and verifies the
selected skill/template bytes after language-description replacement, manifest
hashes and user-file preservation. It does not activate rules in the developer's
real installation. Withdrawn prototype files must not remain in the archive.

`tests/test_prompt_contracts.py` checks the four evidence states, output-style
frontmatter, scoped authorization, shared procedure references, and short bilingual
reminders. The independent `rules/` files additionally check observation failure,
mixed-question handling, exclusion premises, independent acceptance, and high-impact
operation information. Rust tests verify archive bytes, manifest hashes, upgrades
from a v4 surface without rules, conflicts, missing/drift diagnostics and preservation
of user-owned rules during uninstall, all in temporary install roots.
`docs/PROMPT_BEHAVIOR_CASES.md` defines unexecuted model-comparison cases;
passing text checks does not prove model compliance or permission-prompt frequency.

The shared-marker migration additionally checks optional acquired-basis and investigation-method attributes, plan's nonnumeric routing and carried blockers, debug/CI diagnosis output, unchanged packet fields, and reminders that name the four markers without requiring every sentence to be tagged. `tests/test_insight_contract.py` validates new finding schemas with JSON Schema, checks current and legacy inputs, exercises all five Jinja sections and fallback rendering, and invokes the CLI on synthetic temporary data. Legacy confidence never upgrades evidence, and adversarial votes remain distinct from the evidence state. These tests do not fix or validate insight's existing vote thresholds or agent-budget scheduling.

`tests/test_permission_gate.py` also checks the absence of implicit approval for both project and home plans, including with the retired preview flag, neighboring paths, non-Markdown files, other tools, traversal and symlink escapes, and the PermissionRequest response. It does not grant permissions to general source files or shell commands. Browser tests cover the decision overview, collapsed categories, three path examples and saved decisions versus unsaved preferences.

`tests/test_shared_permissions.py` and the configuration handler tests use temporary homes to check empty defaults, scope isolation, pausing and resuming, revocation, legacy records, link changes, stale lists and request authentication. Browser tests at 390 and 1280 pixels cover explicit confirmation, revocation and project pauses without real sessions.

Targeted checks without the unrelated index conftest:

```text
python -B -m pytest Remy-CC/tests/test_prompt_contracts.py Remy-CC/tests/test_insight_contract.py Remy-CC/tests/test_permission_gate.py Remy-CC/tests/test_pre_tool_guard.py --noconftest -p no:cacheprovider -q
cargo test --offline --manifest-path Remy-CC/remy-cc/Cargo.toml install::embedded::tests::prompt_entries_match_current_source_bytes
```

The insight tests require the existing JSON Schema validator and Jinja2; testing fallback alone is not evidence that both paths pass. The archive test compares source bytes for shared rules, affected skills, diagnosis templates, insight schemas/renderer, the permission hook, and reminders; it does not install them.

### Hook and installer module coverage

The three modules previously listed here as having no behavioural coverage
gained tests; two of the suites remain since R4.3:

```
python -m pytest Remy-CC/tests/test_enforcer_hook.py Remy-CC/tests/test_patch_descriptions.py -v
```

**Removed (R4.3)**: `tests/test_logic_dirty_tracker.py` retired together with
the dirty-queue hook (`9d1d3e8`); the PostToolUse dirty path is now
`remy-cc hook dirty` over IPC, covered by `tests/test_daemon_ipc.py`.

`tests/test_enforcer_hook.py` copies the hook into a temporary directory to
control the reminder file set: `REMY_LANG=zh-CN` selects
`reminder_prompt_zh.md`, `en` (or an unset language) selects the English file,
a missing primary falls back to the other language, the documented default
string is returned when both files are absent, and the loaded text is
stripped. Event `cwd` selects project configuration; output is structured
`additionalContext` for UserPromptSubmit or SessionStart. Invalid event input
produces a diagnostic without context. `remy-src` is supplied through `PYTHONPATH`.

`tests/test_patch_descriptions.py` covers `patch()` in-process: the
`description:` line is rewritten only within the first `MAX_FRONTMATTER_LINES`
lines, the requested language falls back to `en`, an unchanged line does not
write the file (proven with a read-only target file), and a missing or
malformed `skill_descriptions.json` warns on stderr without touching any
SKILL.md.

`remy-src/patch_descriptions.py` appears in the logic index as being called
from `test_mcp_minimal.py`; that edge is a same-name collision with
`unittest.mock.patch` and predates the real coverage above.

## R2.4 installer transaction matrix

R2.4 moves install ownership into `remy-src/install_runtime/`. Tests use explicit
`CLAUDE_CONFIG_DIR`, `REMY_CC_HOME`, `HOME`, and `USERPROFILE` values under the
system temporary directory. No install, upgrade, rollback, or uninstall test
uses the developer's real user directories.

The matrix covers manifest v1/v2 migration to v3, Python and Rust Hook modes,
repeated installation, unknown targets, modified managed files and settings
claims, corrupt manifest and transaction metadata, strict transaction/runtime
fields, daemon running/unknown rejection, stale unheld lock handling,
same-version/different-hash daemon rejection, pre-commit rollback, the
manifest-publication crash window, committed cleanup recovery, atomic
uninstall manifest removal, default state preservation, explicit state purge,
project-index preservation, spaces and non-ASCII root paths, exclusion of
Python cache files from deployment, preservation of pre-existing settings
permissions, stable JSON results, and exit codes 0 through 4.

```bash
python -m pytest Remy-CC/tests/test_install_manifest.py Remy-CC/tests/test_cli_manifest.py Remy-CC/tests/test_cli_daemon.py Remy-CC/tests/test_daemon_ipc.py -q -p no:cacheprovider
pyright -p Remy-CC/pyrightconfig.json
cargo fmt --check --manifest-path Remy-CC/remy-cc/Cargo.toml
cargo clippy --workspace --manifest-path Remy-CC/remy-cc/Cargo.toml --all-targets -- -D warnings
cargo test --workspace --manifest-path Remy-CC/remy-cc/Cargo.toml
```

The 2026-08-13 Windows verification passed 130 targeted Python tests with 1
skip, 957 full Python tests with 3 skips, 60 Rust unit tests, 13 Rust CLI
integration tests, and Pyright with zero errors and warnings. The known
`IncompleteFieldDefinitionWarning` from the MCP dependency remains unchanged.
A `crt-static` release build reported `remy-daemon 0.2.0` and contained no
`VCRUNTIME140` byte string. A temporary-directory end-to-end probe verified
Rust-mode install, verify, default uninstall, reinstall, `--purge-state`, and
project-index preservation. The unchanged browser UI suite passed 8 Chromium tests.

## F.1 incremental postprocess (scanner-core 0.2.0)

The Rust `scan_files` path replaces the global postprocess with
`postprocess::run_incremental`: the direct-edge reset covers only the
affected edge set (edges of touched files ∪ callee in the old∪new name
superset of touched files ∪ edges of import-binding hosts touched by .py
additions/removals; old callee_file captured before the reset, matching
edge_candidates deleted with it), purge/synth/trait-bases stay global but
are bracketed by `(source_file, callee_file, callee_qualified)` count
snapshots, and the diff endpoints plus the direct-edge old/new endpoints
drive targeted kind_hint (per file) and cluster (per top-level group)
recomputation. `scan_full` keeps the global `run()`. Equivalence gate:
incremental and full-rescan VIEWS states are byte-identical (clusters,
edge_candidates, and retrieval_documents included), locked by:

- `scan.rs` inline tests: a perturbation sequence (rename / add / delete)
  compared step-by-step against full rescans over an extended projection
  including kinds, clusters, and candidates; two-file scan-order
  commutativity; zero edge_candidates orphans (`edges.id` is AUTOINCREMENT
  and the connection never enables foreign_keys, so the write layer
  deletes candidates before their edges).
- `test_scanner_core_diff.py`: perturbation sequences with zero blocking
  findings over the full views, an orphan regression, and a fanout-cap
  overflow case (`REMY_SYNTH_EVENT_FANOUT_CAP=1`: a delta file pushes an
  observer signal past the cap, dropping an inferred edge between two
  non-delta files and sinking the pkg cluster below the density
  threshold — exercising snapshot-diff coverage of non-delta endpoints).
- `test_postprocess_parity.py`: summary/retrieval state parity with the
  Python oracle along the incremental path.

Registered note: the python fallback arm keeps `REMY_STRUCT_SCAN_TIMEOUT`
(default 60 s; the gpu corpus measured 65.3 s) for incremental jobs — raise
it per repository size before switching back.

## C2 docstring hash exclusion (contract version 3)

The C2 ruling (docs/RETIREMENT.md §4) removes the Python docstring literal
from the symbol hash input on both implementations. The parser locates the
docstring node (ast / tree-sitter) and splices its byte span out of the
symbol's segment into `SymbolInfo.hash_source_segment`; the hash consumers
(`scanner.scan_file`, Rust `parse_one` and `write_file_facts`) hash
`hash_segment()` instead of `source_segment`. `source_segment` itself is
unchanged — LLM summarization and the filter-small line count still see the
full text. `CACHE_CONTRACT_VERSION` bumped 2 → 3 on both sides; existing
databases re-parse `.py` rows via the identity-invalid path on first scan.

Equivalence gate: both implementations produce byte-identical hash inputs.
Locked by:

- `test_struct_scan.py::TestDocstringExcludedFromHash`: docstring-only edits
  keep the hash and body edits change it across four literal styles (plain,
  `#` inside the docstring, raw single-quoted, class docstring); a
  triple-quoted assignment value stays inside the hash; symbols without a
  docstring carry `hash_source_segment=None`.
- `parse_python.rs` inline tests: splice correctness, CPython
  constant-folding parity for concatenated plain literals, rejection of
  f-string/bytes/assigned first statements, per-symbol class/method removal.
- `test_scanner_core_diff.py::test_docstring_hash_exclusion_matches_across_implementations`
  and `::test_docstring_only_edit_is_hash_neutral_in_rust`: identical
  `symbols.hash` values across implementations over a mixed corpus, and
  hash neutrality of docstring-only edits on the Rust arm.

Known asymmetry (registered, not a gate): CPython folds adjacent plain
string literals into one `Constant`, so a concatenated docstring is removed
on both sides (`concat.py` in the diff corpus); f-strings and bytes
literals are never docstrings on either side.

## Rust import probe case check (rust parser contract version 4)

`resolve_imports` maps `use`/`mod` heads to project files by an existence
probe; on case-insensitive filesystems (Windows/macOS) that probe matched
entries regardless of case, so `use super::Clock` inside `clock.rs` recorded
a dangling self-import `Clock.rs` that never appears on Linux. Both sides
now verify every source-derived segment against the on-disk entry name
(`_case_exact_on_disk` in `rust_parser.py`, `case_exact_on_disk` in
`parse_rust.rs`) after the existence hit; a case mismatch counts as absent
and the k-shrinking probe loop continues. Case-sensitive filesystems are
unaffected (an existence hit is always an exact match there). The rust
parser `CACHE_CONTRACT_VERSION` bumped 3 → 4 on both sides so existing
`.rs` rows re-parse via the identity-invalid path and stale wrong-case
entries drop out. Locked by
`test_rust_parser.py::TestRustImports::test_use_super_type_name_does_not_self_import`
/ `test_mod_declaration_case_mismatch_is_not_recorded`, the
`case_mismatched_probes_are_rejected` inline test in `parse_rust.rs`, and
the `casing.rs` corpus fixture in the cross-implementation diff suite.

## Language-bounded global resolution (all parser contracts +1)

The direct-edge resolver's global same-name tier matched symbols regardless
of source language, so a bare Python call like `dirname` could resolve to a
Rust `fn dirname` (a workspace probe on 2026-08-26 counted 986 such
cross-language edges, 12.9% of resolved edges; the index does not model
cross-language FFI, so every one is wrong). Both sides now join `files`
in the global tier and require `files.language` equality with the caller's
file; same-file and import tiers are inherently same-language and are
unchanged. Because the Rust incremental postprocess only re-resolves
targeted edges, already-resolved rows in deployed databases would never
heal on their own — all four parser `CACHE_CONTRACT_VERSION`s bumped by one
(python 3 → 4, c_cpp 1 → 2, ts 2 → 3, rust 4 → 5, both sides in lockstep)
so every stored row re-enters the identity-invalid path and the full edge
set re-resolves under the new rule on the first scan after upgrade.
Symbol content hashes are unchanged, so summaries do not regenerate.
Locked by
`test_struct_scan.py::TestResolveCallEdges::test_global_tier_skips_cross_language_candidates`
/ `test_global_tier_same_language_candidate_wins_over_cross_language`, the
`global_tier_is_language_bounded` inline test in `postprocess.rs`, and the
`cross_lang.py` / `cross_lang.rs` corpus pair in the cross-implementation
diff suite.

## state.db WAL backup constraint

`~/.remy-cc/state.db` runs in WAL journal mode. Rows not yet checkpointed live
only in `state.db-wal`, so copying the main database file alone silently drops
them. A workspace probe on 2026-08-21 confirmed the failure mode: the real
state database held 47 jobs, all of them still in the WAL, and a bare copy of
`state.db` produced a database with 0 jobs.

Any snapshot of a live state database must therefore use one of:

- the SQLite backup API (`rusqlite` `backup` feature, `sqlite3 ".backup"`, or
  Python `sqlite3.Connection.backup`), which folds WAL content into the copy; or
- a file-level copy that includes `state.db-wal` and `state.db-shm` alongside
  the main file, taken while no writer holds the database.

The daemon's built-in v1→v2 migration uses the backup API for its pre-migration
`state.db.bak`, so the shipped path is unaffected. The constraint applies to
manual snapshots, test fixtures, and any future tooling that copies a live
state database.

## R4.2 schema owner and the frozen Python ladder

R4.2 ruling (authoritative text: RETIREMENT §2.5): the Rust owner
(`writer.rs::open_db`) supports the current schema version only. The five-state
dispatch matrix is covered at two layers — `test_schema_rebuild.py` (CLI
end-to-end, skipped without a built binary) and the `writer.rs` unit tests:

- below current, or tables present without a version row → backup to `.bak`
  via the backup API, then rebuild; an incremental entry escalates to the full
  file set inside the same locked call (`SCHEMA_REBUILD` stderr notice; the
  scan_result v1 line is unchanged);
- equal to current → idempotent DDL replay, zero data writes, no `.bak`;
- above current, or unparseable version string → refused unchanged
  (byte-identity assertion).

Window discipline (until the R4.3 Python exit):

1. The ladder in `migrations.py` is **frozen** — no edits to existing
   segments. The single exception is a schema bump shipped inside the window:
   the Python side adds the segment plus its `test_migration_ladder.py` case
   matrix (idempotent re-entry, rollback on failure, migration_log record);
   the Rust rebuild floor tracks `SCHEMA_VERSION` automatically and needs no
   change.
2. Known behavioral difference between the arms: Rust rebuilds below-current
   databases (self-healing; `summary_versions` content stays in `.bak` only),
   while the Python ladder migrates 6–11 losslessly and refuses <6. Use the
   Python arm (`struct_scan.py`) when a lossless migration is required. The
   difference converges at R4.3.
3. Resident-state sample factories are single-sourced in
   `tests/ladder_samples.py`, shared by the ladder tests and the rebuild
   tests; no pre-generated database binaries are committed.

**Window closed (R4.3)**: the ladder, `migrate_json`, and their suites
(`test_migration_ladder.py`, `ladder_samples.py`) are deleted.
`initialize_database` now refuses every non-current schema version with the
database preserved and points at `remy-cc scan` as the schema owner;
`tests/test_initialize_database.py` asserts the refusal against the frozen
DDL snapshots in `tests/schema_snapshots.py` (v6/v7/v10, iterdump-identical
before and after), and `tests/test_run_routing.py` covers the run.py
routing that spawns `remy-cc scan` for the structural segment and gates
the semantic segment on `schema.VERSION`. The dirty queue, its hooks
(`logic_dirty_tracker.py`, `logic_enrichment_hook.py`), the
`--consume-dirty`/`--worker-config-json` arms, and the daemon's python
provider arm are deleted in the same batch; the daemon suites run rust-only
(`test_daemon_provider.py`), hook IPC failures emit diagnostics instead of
falling back, and enrichment stays available without a running daemon
(INV-R1, `test_daemon_ipc.py`).

## Enrichment output contract

Run from the workspace root with existing development dependencies:

```bash
cargo build --workspace --offline --manifest-path Remy-CC/remy-cc/Cargo.toml
cargo test --offline --manifest-path Remy-CC/remy-cc/Cargo.toml -p remy-cc hook_client::tests
python -m pytest Remy-CC/tests/test_daemon_ipc.py -q -p no:cacheprovider
python -m pytest Remy-CC/tests/test_remy_config.py -q -p no:cacheprovider
pyright -p Remy-CC/pyrightconfig.json
```

The IPC suite uses `target/debug/remy-cc`, not the release binary. Its existing skip check detects missing tools/binaries, not stale binaries: build from the source under acceptance first. Missing dependencies, stale/missing binaries, skipped required cases, and failures are blockers, not passes. Do not install dependencies automatically to manufacture a result.

The production-DDL fixture reads `skills/remy-index/schema.sql`; `test_enrichment_rust_scan_uses_production_index` also generates a database through the Rust scan command. Existing Python-oracle fixtures remain as compatibility coverage. The module-local environment fixture isolates HOME, USERPROFILE, REMY_CC_HOME and CLAUDE_CONFIG_DIR and clears sample-affecting Remy/model settings. All projects and homes are temporary, and IPC endpoints bind loopback only. The suite does not use deployment directories, real model credentials, model requests, or remote services; the shared test helper still inherits the environment outside this local control.

Coverage includes:
- `test_enrichment_neighbors_are_stable_under_permutation_and_indexes`, duplicate-edge and mixed/missing/unknown-category tests: bounded deterministic selection and evidence preservation with production, covering, and absent edge indexes.
- `test_enrichment_via_examples_are_bounded_without_losing_categories`, imports fallback, long identity/title and Unicode-budget tests: complete identifiers, explicit omission, per-direction/import caps, unchanged fallback conditions, and a 4,000-Unicode-scalar limit including the wrapper and notices.
- `test_enrichment_body_and_freshness_output_matrix`, `test_enrichment_promote_observes_current_job_state`, `test_enrichment_all_job_states_preserve_actions`, and `test_enrichment_display_caps_do_not_limit_import_job_coordination`: context-only output with no permission field, and coordination beyond the displayed imports.
- Initial refusal, missing database/target, post-connect failure, database-error, and lost-submit-response tests: body availability at initial IPC failure, diagnostics after connection, and no replay of an unknown submission outcome.
- Configuration tests cover user/project/environment precedence and existing tier, entry, and signature-prefix behavior; the configuration registry does not gain a budget field.

## Declared Read range contract

A `Read` request may declare `offset`/`limit`. When both resolve to usable positive safe integers, the body narrows to the symbols whose indexed span overlaps `[offset, offset+limit-1]`; `offset` defaults to 1 only when absent, never when explicitly unusable. Every other request keeps the file-level overview. The declared span is not the range the host actually read, and this hook runs before the read.

- `test_enrichment_declared_range_selects_overlapping_symbols`, `test_enrichment_range_keeps_necessary_neighbor_past_the_file_cap`, and `test_enrichment_range_evidence_does_not_borrow_unselected_edges`: selection precedes the display cap, and provenance/`via` come only from edges the selected symbols own.
- `test_enrichment_degrades_to_file_scope`, `test_enrichment_any_conflict_in_the_file_degrades_to_file_scope`, `test_enrichment_anchor_limit_degrades_instead_of_truncating`, and `test_enrichment_unattributed_caller_degrades_to_file_scope`: unknown spans, any conflicting definition in the file (including one outside the read window), unattributable edge callers, no overlap, and more than 32 overlapping names all degrade the whole file with a stated reason rather than claiming a truncated selection. The conflict check runs before names are chosen, per the plan.
- `test_enrichment_declared_range_degrades_on_index_without_span_tables`: an index predating `symbol_occurrences` degrades to file scope instead of failing. This is a deliberate departure from "SQL errors propagate as diagnostics": a missing span table is an index-capability gap, not a defect, and returning nothing would break the stronger promise that a declared range only narrows.
- `test_enrichment_range_with_no_selected_neighbors_keeps_its_scope`, `test_enrichment_imports_fallback_still_answers_raw_file_relations`, and `test_enrichment_range_keeps_remote_consumers`: an empty selected neighborhood keeps its own explanation, the import fallback remains reserved for files with no raw relations, and consumers outside the target file are retained.
- `test_enrichment_range_metadata_share_the_character_budget`, `test_enrichment_unusable_range_values_still_serve_the_file_body`, and `test_enrichment_non_read_tools_ignore_declared_range`: range metadata competes inside the same 4,000-character budget, and an unusable declaration on any tool never turns a valid request into a parse failure.

Rust tests cover the input boundary that makes this safe: `range_fields_keep_their_acceptance_surface`, `unusable_numbers_degrade_instead_of_failing_the_request`, `known_fields_keep_their_former_rejections`, `old_object_and_sequence_forms_are_preserved`, `ignored_values_keep_their_former_escape_tolerance`, `short_reads_and_buffers_do_not_change_classification`, and `span_summary_fits_its_budget_and_never_truncates_a_name`. The request decoder lives in `src/hook_client/input.rs` and classifies the two range fields by observing the bytes handed to `serde_json` while `IgnoredAny` consumes them.

**Dependency coupling.** That classification relies on two implementation properties of the pinned `serde_json` 1.0.151: object fields call their `DeserializeSeed` only after the colon is consumed, and the reader keeps a single-byte lookahead. These are not public trait guarantees. Upgrading `serde`/`serde_json` must re-run the range-input acceptance tests and the short-read/buffer matrix above; a clean compile does not establish that the window still sees the first byte of a value.

Rust tests `complete_context_counts_unicode_at_budget_boundary` and `evidence_and_full_entries_remain_bounded` cover precise budget accounting and minimal state/direction output. `via_with_embedded_nul_is_bounded_before_display` checks the byte and scalar limits even when SQLite text length stops at NUL. `body_snapshot_survives_concurrent_commit` pins a read snapshot, synchronizes a separate writer commit, and checks old metadata/details/evidence followed by a new snapshot; `body_snapshot_releases_on_success_and_error` checks release after successful, empty, and SQL-error paths. These are bounded fixtures, not a proof of every interleaving. IPC freshness is a separate observation, not the same atomic snapshot as the body.

For resource comparison, preserve before/after source and binary identities, use the same production DDL and 2/201/1001-file, high-fanout and 500-import fixtures, and record warmups, sample count, median and nearest-rank p95. End-to-end process time includes launch, configuration and path normalization, not only SQL. Do not compare runs under different concurrent loads as causal evidence. Existing timeout/resource tests must pass; new overhead affecting the goal requires review. Character counts do not establish token savings, model quality, or performance improvement.

**Declared-range measurement (2026-10-25).** Release builds of `62badbc` and the working tree, identical dependency set, production DDL, 2 warmups + 20 samples per cell:

| Fixture | Files/relations/imports | File mode | Declared mode |
| :-- | :-- | --: | --: |
| small | 2/32/0 | 9.05 ms | 9.42 ms |
| mid_fanout | 201/1500/0 | 10.16 ms | 9.31 ms |
| large | 1001/32/0 | 8.28 ms | 8.98 ms |
| imports | 2/0/500 | 54.79 ms | 56.78 ms |
| span_dense | 2/200/0 | 8.55 ms | 9.77 ms |
| span_conflict | 2/200/0 | 9.06 ms | 9.15 ms |

Process time is dominated by launch (about 9 ms), so these deltas are not a query-cost signal. Measuring the statements directly on a 2000-edge fixture separates them: the outgoing neighbor query drops from 373 µs (file) to 28 µs (span), while the quality check costs 26 µs and the overlap query 29 µs — roughly 55 µs added against 345 µs saved. On a fixture whose span selects a relation-free symbol, the body shrinks from 1565 to 327 characters with process time unchanged.

These are finite observations on synthetic fixtures, not a production profile. The comparison does not cover indexes without `symbol_occurrences`, concurrent writers, or projects far larger than 1001 files.

## query_dependencies dedicated suite (Rust single-implementation)

`tests/test_mcp_dependencies.py` is the acceptance surface for the
`query_dependencies` MCP tool, which has no Python oracle arm and is excluded
from the H.4 differential matrix (MCP_RUST_PARITY_BASELINE.md §4.2). It drives
the release `remy-cc mcp` binary (skipped when not built) against a
purpose-built corpus and asserts: stored-plus-derived edge merging with a
golden rendering, unique-suffix derivation (stdlib short-circuit, multi-hit
drop), the `(not indexed)` dangling marker, up/down duality, cycle
termination, depth clamping to `REMY_MCP_BFS_MAX_DEPTH`, the invalid-direction
error, byte-identical repeated calls, and an unchanged DB snapshot hash.

```bash
python -m pytest Remy-CC/tests/test_mcp_dependencies.py -v
```

## R4.4 segment 1: self-install module (Rust)

The `src/install/` module family ships its own unit surface inside the crate
(part of `cargo test --workspace`): archive reconciliation against an
independent source-tree enumeration plus ignore/safety/size invariants
(`embedded`), the settings merge family behaviorally ported from
`install_runtime/settings.py` with verbatim error texts (`settings`), v4
manifest validation with read-only v3 parsing (`manifest`), pending-deletes
v1 interop (`pending`), the install lock (`lock`), canonical JSON parity —
the workspace compiles serde_json with `preserve_order`, so key sorting is
explicit (`storage`) — and the install/verify/uninstall operations
end-to-end in temp roots including v3 migration and legacy hook clearing
(`ops`, `update`). `tests/daemon_cli.rs` adds `restart`/`logs` integration.
The release-binary probe matrix (temp roots, 12 items) covers fresh install,
clean verify, idempotent rerun, drift and tamper rejection, interrupted-run
convergence, daemon start/restart/logs/stop on the deployed binary,
default-uninstall preservation (project data, user config, engine state),
rename-aside deferral of the running image with a later pending sweep, v3
manifest migration (shim and pre-rename binary removed), and
`--purge-state`.

### Isolated release-binary installation

`tests/release_install_probe.py --binary <candidate>` checks the real binary rather than calling the Rust install functions directly. It creates a fresh temporary home, redirects HOME/USERPROFILE/CLAUDE_CONFIG_DIR/REMY_CC_HOME, and checks version, installation, deployed hooks, permissions, sidebar operations and uninstall from a separate work directory. It checks deployed binary and rule bytes against the candidate/source, manifest hashes, preserved synthetic user settings/rules/MCP entries, and content-idempotent reinstallation. Non-interactive installation skips PATH registration; the probe neither starts Claude nor starts a daemon. Test CI invokes it for the Linux musl and Windows release builds. The roots isolate the application's known installation paths, not arbitrary executable behavior at an OS sandbox boundary.

### Install conflict resolution (2026-09-04 batch)

The preflight ownership check collects the full unmanaged-conflict list on
`InstallError.conflicts` instead of failing at the first hit. Unit surface
(in `ops` and the new `legacy` module, same crate test run): multi-conflict
collection with a zero-modification guarantee on the error path; approved
overwrites writing a byte-identical `.bak` before deployment; refusal of an
approved overwrite whose disk hash drifted between runs; the legacy
`.installer_manifest.json` hash gate (byte-identical records deletable;
hash-mismatch / no-hash / outside-claude-root / `..` / missing records
retained with reasons); v1 absolute and v2 relative path shapes; corrupt or
unshaped legacy manifests erroring without touching disk; execute() pruning
emptied directories, dropping settings.json hook entries that reference a
deleted script (emptied events removed), and renaming the manifest to
`.bak`; post-commit renaming (not deleting) a leftover legacy manifest.
Manual acceptance scenarios (E1-E8): refuse prompt 1 / refuse prompt 2
(zero modification, full report, exit 1), conflicts without a legacy
manifest (prompt 2 only), corrupt legacy manifest (warn, prompt 2 path),
`--non-interactive` or non-TTY stdin (report and exit 1, no prompts),
between-run drift abort, identical-content adoption (no prompt, unchanged),
and a v3/v4 upgrade with a leftover legacy manifest (renamed to `.bak`
post-commit).

## Daemon startup test diagnostics

The integration helper gives `start` a 30-second end-to-end process deadline. Other commands retain 10 seconds, and explicit caller deadlines remain unchanged. The production CLI's own 10-second readiness timer begins only after its platform launcher returns; the test deadline includes that launch overhead and does not change the production timeout or turn a nonzero exit into success.

A timeout prints bounded tails of the isolated daemon's PID, port, and log files before re-raising the original exception. Token content is not read. Nonzero startup errors other than the expected already-running result also print diagnostics. Both the shared context manager and IPC fixture attempt cleanup even when startup raises before yielding.

The Rust CI job uses a dedicated pytest base directory and uploads only `log/daemon.log*` on failure for seven days, not endpoint tokens or state databases. `tests/test_daemon_test_support.py` checks the budgets, explicit overrides, preserved failure results, diagnostic bounds, and cleanup paths. These changes improve observation of a slow or failed startup; a passing retry alone does not establish which startup stage caused an earlier timeout.

## Boundaries

Committed tests use synthetic source or the fixed MulanPSL-2.0 TEE fixture, temporary directories, and temporary SQLite databases. They do not require an LLM API key or network access. P0.3 compares normalized full and incremental states. P0.4 adds fixed-revision symbols and relationships, repeated full-scan idempotency, handler rename/delete comparisons, parser-backend reporting, and local full-project measurement commands. P0.5 moves the structural implementation into `schema.py`, `symbol_names.py`, `migrations.py`, and `scanner.py`; `struct_scan.py` remains the stable CLI/import entry point. P0.6 rejects scalar and byte arrays before emitting positional registration facts, rejects numeric and expression handler values, preserves Unicode word identifiers, reports pattern types and sources, and checks the three known image arrays in the fixed full project. The fixed project has no known function-pointer struct table that omits inner aggregate braces; that C form remains outside the verified parser contract. Migration tests import without parser modules, while the full suite, Pyright, compatibility exports, both fixture backends, and the three fixed full-project scans verify the current behavior.
