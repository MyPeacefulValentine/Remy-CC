# MCP tool reference

[Query guide](../remy-src/MCP_README.md) · [Tool reference](MCP_TOOLS.md) · [Developer notes](MCP_DEVELOPMENT.md) · [简体中文](MCP_TOOLS_zh.md)

- **Symbols and search** · [`query_symbol`](#query_symbol) · [`query_search`](#query_search) · [`query_patterns`](#query_patterns)
- **Calls and imports** · [`query_callers`](#query_callers) · [`query_callees`](#query_callees) · [`query_impact`](#query_impact) · [`query_flow`](#query_flow) · [`query_dependencies`](#query_dependencies)
- **Summaries and navigation** · [`query_symbol_summary`](#query_symbol_summary) · [`query_file_summary`](#query_file_summary) · [`query_cluster_summary`](#query_cluster_summary) · [`query_cluster_files`](#query_cluster_files) · [`query_navigate`](#query_navigate)

Use paths relative to the indexed project. Examples illustrate output format, not live repository data. Breadth-first search (BFS) groups results by distance. `static_only` filters by the stored edge category; it cannot establish that a call ran. Read the [navigation data policy](#query_navigate) before sending an intent.

## Symbols and search

### query_symbol

Find symbol definitions by name.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `name` | `str` | (required) | Symbol name, short name, or qualified name (`file::name`) |
| `file` | `str` | `""` | Filter results to a specific file path |

**Output example:**
```
symbols matching 'parse_file' (2 results)

  [function] src/parser.py::parse_file(path, encoding='utf-8')  src/parser.py:L42-L87 (Core)
        Parse a source file and return an AST node.
  [method] src/loader.py::Loader.parse_file(self, path)  src/loader.py:L120-L145 (IO)
        Delegate to parser with loader-specific options.
```

### query_search

Search symbols through a deterministic candidate union: an exact-name channel,
a token-prefix channel, and a BM25 summary channel run independently, merge by
node identity, and keep every matching source with its per-source rank. The
edit-distance fuzzy fallback runs only when all three deterministic channels
are empty. Invalid input or a channel execution failure returns an `Error:`
result and does not continue to later channels.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `text` | `str` | (required) | Query text; operators and punctuation are treated as separators |
| `limit` | `int` | `10` | Result limit in the range `1..REMY_MCP_RESULT_LIMIT` |
| `file_hint` | `str` | `""` | Compatibility alias for `path_hint` |
| `match` | `str` | `"all"` | `all`, `any`, or exact contiguous `phrase` semantics |
| `language` | `str` | `""` | `python`, `c_cpp`, `typescript`, or `rust` parser family |
| `symbol_type` | `str` | `""` | Exact symbol type filter |
| `path_hint` | `str` | `""` | Case-insensitive literal path substring filter |

`file_hint` and `path_hint` may both be supplied only when they normalize to the
same value. Path separators are normalized. `%` and `_` are literal characters,
not wildcards. The location line for symbol type, file, name, and line remains
unchanged; each result adds indented `sources` / `priority` and optional
`sig` / `summary` lines. The exact channel compares the whole query text with
Unicode casefolding and ignores `match`.

**Output example:**
```
search results for 'parse_file' (2 results, matched via union)

  [function] src/parser.py::parse_file  src/parser.py:L42 (Core)
        sources: exact#1, prefix#1 | priority=0
        sig: (path) | summary: parses one source file
  [method] src/loader.py::Loader.parse_file  src/loader.py:L120 (IO)
        sources: prefix#2 | priority=1
```

### query_patterns

Query event/callback registration patterns (Django signals, PyQt signals, observer pattern).

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `pattern_type` | `str` | `""` | Filter by type: `django_signal`, `pyqt_signal`, `observer` |
| `signal_name` | `str` | `""` | Filter by signal name |
| `file` | `str` | `""` | Filter by file path |

**Output example:**
```
event/callback patterns (3 results)

  [django_signal] post_save -> handle_user_created  src/signals.py:L15
  [pyqt_signal] clicked -> on_button_click  src/ui/main_window.py:L42
  [observer] on_data_changed -> DataView.refresh  src/views.py:L88
```

## Calls and imports

### query_callers

Find upstream callers of a symbol via BFS, grouped by depth level.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `symbol` | `str` | (required) | Symbol name or qualified name |
| `depth` | `int` | `2` | Max BFS depth (clamped to `REMY_MCP_BFS_MAX_DEPTH`) |
| `include_ambiguous` | `bool` | `False` | Include edges resolved via `edge_candidates` table |
| `static_only` | `bool` | `False` | Keep only `definite` and `probable` edges |

**Output example:**
```
callers of parse_file (2 levels, 5 results)

[depth 1] direct:
  src/loader.py::Loader.load [L30-L55] (IO)
  src/cli.py::main [L10-L25] (Entry)

[depth 2]
  tests/test_loader.py::test_load_valid [L15-L30] (Test)
  tests/test_cli.py::test_main_happy [L8-L20] (Test)
  src/app.py::Application.start [L100-L130] (Entry)
```

### query_callees

Find downstream callees of a symbol via BFS.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `symbol` | `str` | (required) | Symbol name or qualified name |
| `depth` | `int` | `2` | Max BFS depth (clamped to `REMY_MCP_BFS_MAX_DEPTH`) |
| `include_ambiguous` | `bool` | `False` | Include ambiguous resolution candidates |
| `static_only` | `bool` | `False` | Keep only `definite` and `probable` edges |

Output format is identical to `query_callers`.

### query_impact

Analyze the impact radius of modifying one or more files. Shows both upstream callers and downstream callees of all symbols defined in the target files.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `files` | `list[str]` | (required) | File paths (forward slashes, relative to project root) |
| `depth_up` | `int` | `3` | Upstream BFS depth |
| `depth_down` | `int` | `3` | Downstream BFS depth |
| `include_ambiguous` | `bool` | `False` | Include ambiguous edges |
| `static_only` | `bool` | `False` | Keep only `definite` and `probable` edges |

**Output example:**
```
impact analysis for: src/parser.py

upstream (callers into these files):
  [depth 1] 4 file(s), 7 symbol(s): src/loader.py, src/cli.py, src/app.py, tests/test_loader.py
  [depth 2] 6 file(s), 9 symbol(s): src/app.py, src/server.py, src/worker.py, tests/test_cli.py, tests/test_app.py ... +1 more file(s)

downstream (called by these files):
  [depth 1] 2 file(s), 3 symbol(s): src/ast_nodes.py, src/utils.py
  [depth 2] 1 file(s), 1 symbol(s): src/tokenizer.py

summary: 12 files affected, 16 upstream + 4 downstream symbols
```

Each depth line labels distinct files, so a file holding several matched symbols appears once. The `file(s)` and `symbol(s)` counts, and the `files affected` total, cover every result at that level. At most five file labels are printed per level and the remainder is reported as `+N more file(s)`; `REMY_MCP_RESULT_LIMIT` does not apply to this tool.

### query_flow

Find call paths among two or more named symbols via bidirectional BFS.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `symbols` | `list[str]` | (required, min 2) | Symbol names in traversal order |
| `max_depth` | `int` | `15` | Max BFS depth per pair |
| `max_visited` | `int` | `2000` | Max nodes visited per pair (prevents combinatorial explosion) |
| `static_only` | `bool` | `False` | Keep only `definite` and `probable` edges |

**Symbol syntax:**
- Bare name: `parse_file`
- Qualified: `src/parser.py::parse_file`
- Class.method: `Loader.parse_file`
- File hint: `parser.py:parse_file`

**Output example:**
```
## Flow (call path among queried symbols)

1. main (src/cli.py:10)
   ↓ call
2. load (src/loader.py:30)
   ↓ call
3. parse_file (src/parser.py:42)
   ↓ call
4. tokenize (src/tokenizer.py:15)
```

When symbols are not connected:
```
## Flow (partial — 2/3 symbols connected)

1. main (src/cli.py:10)
   ↓ call
2. parse_file (src/parser.py:42)

[Break: pair (parse_file, unrelated_func) not connected within depth=15]

3. unrelated_func (src/other.py:5)
```

### query_dependencies

Analyze file-level import/include relations — the pure import dependencies the
call graph does not express. The dependency graph merges the stored resolved
imports (`files.imports`) with query-time unique-suffix derivation from
`files.import_bindings` (the same `derive_import_bindings` rule the scanner's
edge resolution uses, so scan-time and query-time semantics cannot drift).
Multi-hit bindings produce no edge (unique-only); stdlib modules are
short-circuited. Entries stored in `imports` that are not present in the
files table are rendered with a `(not indexed)` marker.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `files` | `list[str]` | (required) | Project-relative paths; backslashes are normalized |
| `direction` | `str` | `both` | `up` = files importing the targets, `down` = files the targets import, `both` = both sections |
| `depth` | `int` | `2` | BFS depth, clamped to `REMY_MCP_BFS_MAX_DEPTH` |

Levels are lexicographically sorted; each file appears only in its
first-reached level (cycles terminate via the visited set).

**Output example:**
```
dependency analysis for: app/main.py

imported by (upstream importers):
  (none)

imports (downstream dependencies):
  [depth 1] 2 file(s): app/util.py, libs/helpers.py
  [depth 2] 1 file(s): vendor/missing.py (not indexed)

summary: 0 upstream file(s), 3 downstream file(s)
```

**Errors:**
- Invalid direction: `Error: direction must be one of up/down/both.`
- No target in the index: `No indexed files found matching: <inputs>`

## Summaries and navigation

### query_symbol_summary

Get symbol-level summary and docstring without reading the source file.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `name` | `str` | (required) | Symbol name or qualified name |
| `file` | `str` | `""` | Filter to a specific file |

**Output example:**
```
summary for 'bfs_callers'

  [function] skills/remy-index/impact.py::bfs_callers(db, target_set, max_depth, static_only=False)  L55
  summary: BFS traversal upstream from target symbols. Returns dict[depth] -> list[qualified_name].
```

### query_file_summary

Get file-level semantic summary (role, key symbols, layer) without reading the full source.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `file` | `str` | (required) | Repo-relative file path (`\` is auto-normalized to `/`) |

**Output example:**
```
## skills/remy-index/impact.py (8 symbols, layer=Core)
  short: BFS-based impact analysis over the call graph.
  full: Provides bfs_callers / bfs_callees / format_output utilities used by /remy-plan and /remy-patch.
  key symbols:
    - [function] bfs_callees  L91-L120
    - [function] bfs_callers  L60-L88
    ... (+6 more)
```

Key symbols are sorted by case-folded name and capped at `REMY_MCP_RESULT_LIMIT` entries; a `... (+N more)` line reports the remainder, and a file with no indexed symbols prints `key symbols: (none)`.

Errors: returns `No file '<path>' in index. Run /remy-index to scan.` when the path is not indexed.

### query_cluster_summary

Return subsystem-level summaries for one or all clusters.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `name` | `str` | `""` | Cluster name (exact match); empty returns all clusters ordered by `file_count DESC, name` |

Each cluster renders a `## <name> (<N> files)` header (plus `[alias: <label>]`
when a distinct label exists), then `short:` / `full:` lines when a usable
summary version exists, up to 5 `entry_symbols`, and a `status:` line only
when the current summary status is not `ok`.

**Output example** (live probe; this cluster has no generated summary yet, so
`short:`/`full:` are absent and the pending status is shown):
```
## Remy-CC/hooks (11 files)
  entry_symbols: Remy-CC/hooks/session_anchor.py::read, Remy-CC/hooks/permission_gate.py::decide, Remy-CC/hooks/pre_tool_guard.py::validate_packet
  status: stale
```

**Errors:**
- Unknown cluster: `No clusters found matching '<name>'`
- Empty table: `No clusters found`

### query_cluster_files

List member files of a cluster, optionally with short summaries.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `cluster` | `str` | (required) | Cluster name (exact match; obtainable from `query_cluster_summary`) |
| `with_summary` | `bool` | `False` | If `True`, append a `short:` line under each file |

**Output example (`with_summary=False`):**
```
## Remy-CC/skills (23 files)
  - skills/remy-index/impact.py  (layer=Core)
  - skills/remy-index/run.py  (layer=Core)
  - skills/remy-index/struct_scan.py  (layer=Core)
```

**Output example (`with_summary=True`):**
```
## Remy-CC/skills (23 files)
  - skills/remy-index/impact.py  (layer=Core)
      short: BFS-based impact analysis on the call graph.
  - skills/remy-index/run.py  (layer=Core)
      short: (no summary available)
```

**Error cases:**
- Empty `cluster`: `Error: cluster name is required`
- Unknown cluster: `No cluster '<name>' found. Use query_cluster_summary() to list all clusters.`
- Cluster exists but has no member files: `Cluster '<name>' has no member files.`

### query_navigate

Locate work by natural-language intent over bounded cluster/file/symbol
candidates. The intent is tokenized and run through the P1.3 deterministic
channels with `any` semantics: symbol candidates come from the
exact/prefix/BM25 union (single-word intents additionally try the fuzzy
channel when all deterministic channels are empty), and file/cluster
candidates come from a BM25 query over the projection rows (name, path
tokens, path, and summary columns, weighted). Each layer is capped by its
quota parameter; only the selected candidates are read for ranking.
Symbol candidates carry their file and cluster, and file candidates carry
their cluster, supporting layer-by-layer drill-down.

**Before calling**: a parseable `judge_cache` hit returns directly without a
model request. On a cache miss with candidates and a nonempty configured
`REMY_LLM_API_KEY`, the query may send the intent plus candidate kind,
cluster, file/symbol locations, and short summaries to the configured
`REMY_LLM_BASE_URL` model service. If lexical candidates are empty and a key
and clusters are available, the candidates become all cluster summaries
(the per-layer lexical quotas do not bound this fallback). Without a key,
the query uses heuristics; if no candidates are available it returns a
no-match/no-index result instead of requesting a ranking. A parseable
nonempty model ranking attempts an `INSERT OR REPLACE` into `judge_cache`.
The write result is ignored by the implementation, so returned rankings do
not prove successful cache persistence.

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `intent` | `str` | (required) | Natural-language intent; English is recommended because index summaries are stored in English |
| `top_k` | `int` | `5` | Result cap, clamped to `1..20` |

The header `source=` label reports the path taken: `llm` (candidate prompt
ranked by the LLM), `llm-cluster-only` (lexical candidates empty — e.g.
non-English intents — so all cluster summaries were ranked instead),
`heuristic` (no LLM configured; deterministic candidate order),
`heuristic-fallback` (model request fails or returns no parseable ranking),
or `cache`. The cache key derives from the normalized intent, `top_k`,
the candidate `(kind, node_ref, content_hash)` sequence, and the prompt
template version — summary writes unrelated to the candidates do not
invalidate the cache.

**Output example:**
```
## Navigate results for 'locate authentication token parser' (top 2, source=llm)

1. [0.92] security / auth/token_parser.py :: parse_token
   - parses and validates raw tokens
2. [0.55] security / auth/session.py
   - session lifecycle around token use
```

## Configuration

Use `remy-cc config` for user defaults or `remy-cc config --path .` for project overrides. Same-name process environment variables take precedence. Start a new MCP process to load changes.

| Variable | Default | Description |
| :--- | :--- | :--- |
| `REMY_MCP_SERVER_ENABLED` | `true` | Set to `false` to disable the server at next launch |
| `REMY_MCP_BFS_MAX_DEPTH` | `5` | Hard cap on BFS depth for callers/callees/impact/dependencies |
| `REMY_MCP_RESULT_LIMIT` | `50` | Shared result cap for BFS levels and query_search |
| `REMY_MCP_STATIC_ONLY_DEFAULT` | `false` | The public tools default to `false`; pass `static_only` explicitly to filter edges |
| `REMY_FLOW_MAX_DEPTH` | `15` | Hard cap on query_flow depth |
| `REMY_FLOW_MAX_VISITED` | `2000` | Hard cap on query_flow visited nodes |
| `REMY_NAVIGATE_CANDIDATE_CLUSTERS` | `5` | Cluster candidate cap per query_navigate intent |
| `REMY_NAVIGATE_CANDIDATE_FILES` | `10` | File candidate cap per query_navigate intent |
| `REMY_NAVIGATE_CANDIDATE_SYMBOLS` | `10` | Symbol candidate cap per query_navigate intent |
| `REMY_LOGIC_INDEX_DB_PATH` | `.claude/logic_index.db` | Database path relative to the project root |
