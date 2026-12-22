# Inside the MCP server

[Query guide](../remy-src/MCP_README.md) · [Tool reference](MCP_TOOLS.md) · [Developer notes](MCP_DEVELOPMENT.md) · [简体中文](MCP_DEVELOPMENT_zh.md)

The installed stdio server is `remy-cc mcp`. The Python server is a development comparison target only. See the [parity baseline](MCP_RUST_PARITY_BASELINE.md) for its scope.

## Architecture

```
┌─────────────────────┐       JSON-RPC (stdio)       ┌──────────────────────────┐
│   Claude Code       │ ◄──────────────────────────► │  remy-cc mcp         │
│   (MCP client)      │                              │  (rmcp, per-session)     │
└─────────────────────┘                              │  ├─ init_freshness()     │
                                                     │  ├─ 13 tool handlers     │
                                                     │  └─ with_freshness()     │
                                                     └──────────┬───────────────┘
                                                                │ mod
                                                     ┌──────────▼───────────────┐
                                                     │  domain modules          │
                                                     │  ├─ config / common      │
                                                     │  ├─ facts / graph        │
                                                     │  ├─ search / navigate    │
                                                     │  └─ deps / freshness     │
                                                     └──────────┬───────────────┘
                                                                │ rusqlite (WAL)
                                                     ┌──────────▼───────────────┐
                                                     │  .claude/logic_index.db  │
                                                     │  (SQLite, WAL mode)      │
                                                     └──────────────────────────┘
```

**Data flow**: the Rust `remy-cc scan` scanner (Python `struct_scan.py` remains a development-period tool for the oracle and tests) writes symbols, edges, and patterns into `logic_index.db` under the project scan lock. The MCP server opens short-lived connections with read/write flags (WAL + `busy_timeout=3000`) per query; ordinary fact/graph/search queries do not write indexed records, and WAL allows reads concurrent with the active writer. `query_navigate` can call the configured model service and attempts to cache parseable nonempty model rankings in `judge_cache`; it is not a read-only tool. Query rendering parity is scoped by the H.4 baseline (`docs/MCP_RUST_PARITY_BASELINE.md`), not a guarantee that every tool has no side effects.

## Startup & Registration

The server is registered in `~/.claude.json` during installation (template: `remy_mcp.json`):

Example only: the installer records the absolute deployed path, not a literal `~`.

```json
{
  "mcpServers": {
    "remy-index": {
      "type": "stdio",
      "command": "/home/example/.remy-cc/bin/remy-cc",
      "args": ["mcp"]
    }
  }
}
```

- Claude Code launches the server automatically at session start.
- The server runs for the lifetime of the Claude Code session (one process per session).

### Startup Sequence

1. **`config::load()`**: reads `remy-config.json` (user level, then project overrides) and `REMY_*` process environment; diagnostics for invalid values go to stderr.
2. Environment check: if `REMY_MCP_SERVER_ENABLED=false`, print a stderr note and exit 0.
3. **`init_freshness()`**: probes index staleness (git commit comparison or hash sampling) once, before the tokio runtime starts; the resulting warning string is immutable afterwards.
4. **`serve(stdio())`**: starts the tokio runtime and begins accepting JSON-RPC requests.

## Index Staleness Detection

On startup, `init_freshness()` (`remy-cc/src/mcp/freshness.rs`) checks whether the index is current:

```
┌─────────────────────────────┐
│ Read source_commit from DB  │
└──────────┬──────────────────┘
           │
     ┌─────▼─────┐     yes    ┌──────────────────┐
     │ git avail?├────────────│ Compare HEAD vs  │
     └─────┬─────┘            │ source_commit    │
           │ no               └────────┬─────────┘
           │                           │
           │                     ┌─────▼──────┐
  ┌────────▼───────────┐         │  Match?    │
  │ Hash sampling      │         └──┬──────┬──┘
  │ (10% of files,     │         yes│      │no
  │  max 10 samples)   │            │      ▼
  └────────┬───────────┘            │  ┌──────────────────────┐
           │                        │  │ Warning: commit drift│
           │                        │  └──────────────────────┘
  ┌────────▼───────────┐            │
  │ >20% differ?       │   ┌────────▼─────────────┐
  │ >50% differ?       │   │ Check git status     │
  └────────────────────┘   │ (porcelain)          │
                           └────────┬─────────────┘
                                    │
                              ┌─────▼──────┐
                              │ >20% dirty?│──► Warning
                              └────────────┘
```

The warning is computed once at MCP process startup and reused unchanged.
It is prepended to tool responses unless the result starts with `Error:`;
those errors are returned as-is. No warning does not prove current index
consistency: missing/unreadable databases, unavailable checks, or a sample
below the threshold may also yield no warning. The startup probe does not
recheck files after subsequent edits.

Example of a prefixed response:

```
[Warning: index built at commit a1b2c3d4, current HEAD is e5f6g7h8. Run /remy-index to rebuild.]

symbols matching 'parse_file' (1 results)
  ...
```

The warning does NOT block tool usage — results are still returned, but may be incomplete or stale.

### Line endings and sampling

When commit comparison is unavailable, the startup probe compares sampled files with `files.struct_hash`. The scanner [normalizes newlines before hashing](../remy-cc/scanner-core/src/hashes.rs); the [MCP probe](../remy-cc/src/mcp/freshness.rs) hashes UTF-8 content without that conversion. Unchanged CRLF files can therefore count as mismatches. In a three-file Windows sample outside Git, the CRLF version produced a `1/1` warning immediately after scanning; the LF version did not. Both returned the same caller and import sets. This observation is specific to sampling, not the Git comparison path.

## MCP Minimal Mode

The context injection system (`injector.py`) always renders MCP Minimal;
it does not check whether the session is connected to an MCP server. On the
normal path, `.claude/logic_tree_view.md` contains:
- The index timestamp stored in database `meta.last_updated` (`Unknown` if
  absent), not the view generation time or proof of freshness.
- File, symbol, and cluster counts.
- A cluster map, when clusters exist: `label (name)` locators (or name alone),
  file counts, and currently usable short summaries or localized placeholders.
- A short query entry after the map: `query_symbol`, `query_search`, and
  `query_dependencies`, conditional on the session already being connected.

The bilingual template is a short entry, not the complete tool catalog;
all 13 tools remain registered in Rust and documented in the [tool reference](MCP_TOOLS.md). Detailed
selection and side-effect guidance belongs to server instructions and tool
descriptions. Read source to verify implementation; the index map does not
establish MCP availability or current source consistency. Missing/unreadable
or malformed-JSON templates keep the hint-only early-return path without
statistics or a cluster map. Missing and empty database behavior is unchanged.
No payload-size, token-saving, performance, or model-behavior benefit is
claimed here without measurement.

## For Developers

### Source Files (Rust host, `remy-cc/src/mcp/`)

| Module | Role |
| :--- | :--- |
| `mod.rs` | rmcp server definition, tool registration (`#[tool]`), INSTRUCTIONS text, tokio entry |
| `config.rs` | `REMY_*` field registry, remy-config.json scopes, env overrides, diagnostics |
| `common.rs` | Shared DB access (`open_db`), summary lookup, freshness prefix helper |
| `facts.rs` | Symbol/file/cluster/pattern fact queries |
| `graph.rs` | Ambiguous BFS, callers/callees/impact, flow traversal and formatting |
| `search.rs` | Query validation, exact/prefix/BM25/fuzzy channels, candidate merging |
| `navigate.rs` | Intent navigation: candidates, judge_cache key, prompt, LLM ranking (reqwest) |
| `deps.rs` | File-level import relations (reuses `scanner_core::postprocess::derive_import_bindings`) |
| `freshness.rs` | Startup staleness probe (git comparison, hash sampling) |

The Python oracle counterparts (`index_mcp_server.py` + `index_mcp_common/facts/graph/search/navigate.py`) remain in `remy-src/` for the differential suite and eval harness only.

### Architectural Constraints (Rust host)

**INV-1**: External process invocations (git probes) happen only inside `init_freshness()`, which runs before the tokio runtime starts (`mod.rs::run` ordering). Tool handler code paths spawn no processes; the navigate LLM call uses in-process `reqwest`.

**INV-2**: The freshness warning is computed once by `init_freshness()` and shared read-only (`Arc<String>`); tool handlers never mutate it.

**INV-3**: `with_freshness(result)` skips the warning prefix when the result starts with `Error:` — error messages are returned as-is (`common.rs`).

**INV-4**: Each query opens a short-lived rusqlite connection with read/write flags (WAL + `busy_timeout=3000`). Ordinary fact/graph/search queries do not write indexed records; `query_navigate` can make an in-process model request and attempts to write parseable nonempty model rankings to `judge_cache`. Cache hits and no-key heuristic results do not take that write path. Failed cache writes are not reported as persistence success.

Historical oracle constraint: the Python FastMCP oracle additionally forbids subprocess calls in tool handlers (Windows ProactorEventLoop deadlock — see the historical note below).

### Adding a New Tool

1. Implement `query_xxx_impl(...)` in the domain module owning the concern under `remy-cc/src/mcp/` (create a new module for a new domain, e.g. `deps.rs`).
2. Register in `mod.rs`: a `Params` struct (serde defaults + schemars) + a `#[tool]` method wrapping the impl in `self.wrap(...)` + one INSTRUCTIONS line.
3. Decide the verification surface per `docs/MCP_RUST_PARITY_BASELINE.md` §4.2: a tool with a Python oracle arm joins the differential matrix; a Rust single-implementation tool gets a dedicated suite (see `tests/test_mcp_dependencies.py`) and an entry in the parity `RUST_ONLY_TOOLS` allowlist.
4. Review the `mcp__remy-index__*` rule in `settings.example.json` and the new tool’s side effects. A template rule does not establish the user’s current permissions.
5. Sync the registration surface: the bilingual MCP guide, tool reference and project documentation, the workspace `CLAUDE.md` tool count, and `docs/TESTING.md` (+ `_zh`). `hooks/doc_manager/mcp_minimal_template.json` contains only bilingual short query entries, not a complete registration catalog; change it only when those entries themselves need updating.

### Edge Confidence Tiers

The `edges` table has a `provenance` column with 4 confidence levels:

| Level | Meaning | `static_only=True` |
| :--- | :--- | :--- |
| `definite` | Direct AST-resolved call | Included |
| `probable` | Name-matched cross-file call | Included |
| `inferred` | Synthesized via interface dispatch, observer pattern, or signal connection | **Excluded** |
| `speculative` | Tentative resolution, e.g. a weak attribute match | **Excluded** |

`static_only=true` excludes inferred and speculative edges. This can hide dynamic dispatch.

### File dependency tests

`query_dependencies` has only a Rust implementation. Its tests are in `tests/test_mcp_dependencies.py`, not the H.4 differential matrix
(see `docs/MCP_RUST_PARITY_BASELINE.md` §4.2).

### First tool call hangs (historical — Python oracle only)

This failure mode applies only to the development-time Python oracle (`index_mcp_server.py`), not the Rust production host. On Windows, `subprocess.run(capture_output=True)` inside an asyncio tool handler deadlocks: the ProactorEventLoop's I/O completion ports conflict with pipes created in the same process, so the subprocess read never completes. The fix (v1.4.3) moved all subprocess calls into the oracle's `_init_freshness()`, before `mcp.run()` starts the event loop. When modifying the oracle, keep `subprocess.run` / `subprocess.Popen` / `os.popen` out of every tool handler code path.
