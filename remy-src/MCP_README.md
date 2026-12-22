# Query code with Remy

[Home](../README.md) · [简体中文](MCP_README_zh.md) · [Parameters and examples for all 13 tools](../docs/MCP_TOOLS.md) · [Server internals](../docs/MCP_DEVELOPMENT.md)

Changing a function and not sure what might break? In a Claude Code session connected to `remy-index`, describe the task. You don't need to write a JSON request.

> I want to change the return value of `load_config`. Find the definition and direct callers. Open the call sites and tell me which depend on the old return value. Investigate only; don't edit files.

If you have no index yet, [build a local one](../skills/remy-index/README.md). The installer registers `remy-cc mcp`. Restart Claude Code and check that the tools are available. `/remy-lookup` shows a saved overview, not the connection status.

## Same code, different questions

Consider three files. `main.py` calls the function. `report.py` only imports the module.

```python
# config.py
def load_config():
    return {}

# main.py
from config import load_config

def start():
    return load_config()

# report.py
import config

def report():
    return 1
```

| Question | Ask Claude to use | First-level result here |
| --- | --- | --- |
| Who calls `load_config`? | [`query_callers`](../docs/MCP_TOOLS.md#query_callers) with `symbol="config.py::load_config"`, `depth=1` | `main.py::start` |
| Who imports `config.py`? | [`query_dependencies`](../docs/MCP_TOOLS.md#query_dependencies) with `files=["config.py"]`, `direction="up"`, `depth=1` | `main.py` and `report.py` |

For a return-value change, read `start()` first. For a module rename, check both files. The call graph misses import-only relationships, and an import doesn't prove that a function ran.

## Choose a tool

| Task | Query |
| --- | --- |
| Locate a known definition | [`query_symbol`](../docs/MCP_TOOLS.md#query_symbol). Distinguish duplicates with project-relative paths and `file::symbol`. |
| Search by partial name or concept | [`query_search`](../docs/MCP_TOOLS.md#query_search). Narrow results by path, language or symbol type. |
| Trace calls | [`query_callers`](../docs/MCP_TOOLS.md#query_callers) goes upstream, [`query_callees`](../docs/MCP_TOOLS.md#query_callees) downstream. Use [`query_flow`](../docs/MCP_TOOLS.md#query_flow) for paths between known symbols. |
| Assess changes to files | [`query_impact`](../docs/MCP_TOOLS.md#query_impact) follows calls around their symbols. [`query_dependencies`](../docs/MCP_TOOLS.md#query_dependencies) follows imports and includes. |
| Find events and callbacks | [`query_patterns`](../docs/MCP_TOOLS.md#query_patterns) finds indexed registration patterns. |
| Understand responsibilities | [`query_symbol_summary`](../docs/MCP_TOOLS.md#query_symbol_summary) and [`query_file_summary`](../docs/MCP_TOOLS.md#query_file_summary) retrieve existing summaries. |
| Explore modules | Get names from [`query_cluster_summary`](../docs/MCP_TOOLS.md#query_cluster_summary), then list members with [`query_cluster_files`](../docs/MCP_TOOLS.md#query_cluster_files). |
| Find a starting point by intent | [`query_navigate`](../docs/MCP_TOOLS.md#query_navigate) ranks candidates. Check the data handling notes below first. |

## Interpret the results

- Start with one hop and increase depth as needed. `include_ambiguous=true` includes ambiguous candidates. `static_only=true` keeps only `definite` and `probable` edges and can miss dynamic dispatch. Neither replaces reading the source.
- Summaries are in English. For concept searches try English terms such as `configuration loader`. Search or read configuration, templates and other unindexed assets directly.
- **Model requests and caching:** ordinary graph queries don't need a summary model. On a cache miss with candidates and a configured key, `query_navigate` may send your intent, locations and summaries to the configured service. Without lexical matches, it can rank short summaries of all clusters. The server attempts to cache valid rankings. To avoid this request from Remy, use `query_search` and graph queries instead. This does not describe Claude Code's own model traffic.

## If results are missing

1. **No tools:** run `remy-cc verify`. Check that the `remy-index` registration points to the installed binary with argument `mcp`. Check `REMY_MCP_SERVER_ENABLED` under **MCP Queries** and restart the session after changes.
2. **Missing database or empty results:** check the project root, `REMY_LOGIC_INDEX_DB_PATH` and the exclusions in `.claude/logic_index_config`. In particular, the default template excludes test directories.
3. **Old results after edits:** check jobs with `remy-cc status --json`, rescan if necessary and read current source. The MCP process computes its warning only at startup. It can persist after a rescan, and no warning does not prove the index is current.
4. **`sampled files differ` immediately after a scan:** check the project root and whether indexed files have changed, disappeared or become unreadable. Since 2.4.1, [sampling normalizes line endings](../docs/MCP_DEVELOPMENT.md#line-endings-and-sampling) just like the scanner. After upgrading, restart Claude Code to replace the old MCP process. You do not need to convert files or rebuild the index solely for CRLF.
