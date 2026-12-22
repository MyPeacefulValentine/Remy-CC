# Build a code index

[简体中文](README_zh.md) · [View an existing overview](../remy-lookup/README.md) · [Default scan rules](default_logic_config.template)

To change a function, first locate its definition and callers. A **local structural scan** provides those relationships. To understand what a group of files does, you can also generate **model summaries**. You can use the graph without generating summaries.

## Choose an entry point

| Goal | Where to start | What happens |
| --- | --- | --- |
| Build or refresh the graph only | Run the `scan` command below at the project root | Parses source and writes a local index without calling a summary model |
| Review scope and generate summaries | Enter `/remy-index` in Claude Code | Confirms the rules, scans and processes pending summaries; may contact a model service |
| See the last overview | Enter `/remy-lookup` | Reads the Markdown view, asking before generation if missing |
| Find callers of one function | Ask Claude to use `query_callers` in a session connected to the `remy-index` MCP server | Queries the database without rescanning |

### Local scan only

Run this at the project root for the default database location:

```sh
remy-cc scan --root . --db .claude/logic_index.db
```

If you set `REMY_LOGIC_INDEX_DB_PATH`, point `--db` at the same location. A scan updates the database, not the overview already in your conversation. Older databases may be backed up and rebuilt. If you see an incompatible version message, keep the database and check `remy-cc -V`.

The bundled scanner supports Python, C/C++, TypeScript/TSX and Rust. It needs neither a model key nor Python tree-sitter packages to build the call graph. Installing Python grammars does not change how this scanner parses files.

**Check the result:** choose a function with a known caller and try this in a connected session:

> Use `query_symbol` to locate `load_config`. If several definitions match, distinguish them by file. Then use `query_callers` at depth one and open one call site to verify the arguments. Don't edit anything.

Replace `load_config` with a function in your project. To find imports instead, use `query_dependencies`. A missing call edge does not prove the function is unused.

### Generate summaries with the skill

1. Start Claude Code at the project root and enter `/remy-index`. On first use, the skill creates `.claude/logic_index_config` from a template. Review the scan scope before confirming.
2. Check how many symbols need summaries. Symbols are definitions such as functions and classes. File summaries combine symbol information; cluster summaries combine related files. With a configured service, `auto` may send requests without another prompt.
3. Check the scan and summary results separately. Without a key, pending summaries can cause a `partial` result even when the graph has been written and can be queried.
4. The skill uses `REMY_LOGIC_INDEX_AUTO_INJECT` (`ALWAYS`, `ASK`, `NEVER`) to handle the overview reference. The context refers to `.claude/logic_tree_view.md`, not the contents of the SQLite database.

## Choose what to scan

In `.claude/logic_index_config`, `!` **excludes** paths and `@layer:` groups directories. For example:

```text
!**/generated/
!**/vendor/
@layer:Service Layer=service,usecase,business
```

The default template also excludes `tests/` and `test/`. Check these rules if you want test callers in your graph. Layers classify files; they do not set permissions. Scan exclusions do not restrict other tools' access to files.

## Models, data and cost

Use `remy-cc config` for user settings. Exit that page before running `remy-cc config --path .` at the project root for overrides. For ordinary settings, same-name process environment variables take precedence over files. Save the changes and check the effective values on the next index run.

**Check the effective endpoint for this project before sending data.** Symbol summarization can send a whole source file or an individual symbol's source. Higher-level summaries and update decisions can include paths, dependencies, existing summaries and changes. Configure a service only if your project allows it. Keep `REMY_LLM_API_KEY` in user settings or the process environment, never in the repository.

| Setting | Default | What it controls |
| --- | --- | --- |
| `REMY_SYMBOL_SUMMARY_MODE` | `auto` | Generation for pending symbols |
| `REMY_SYMBOL_AUTO_SIZE_GUARD` | `300` | Switches automatic generation to confirmation above this many pending symbols |
| `REMY_SUMMARY_BOOTSTRAP_MODE` | `auto` | Initial generation of file and cluster summaries |
| `REMY_BOOTSTRAP_AUTO_SIZE_GUARD` | `500` | Switches automatic initialization to confirmation above this many indexed files |
| `REMY_LLM_MAX_WORKERS` | `8` | Concurrent requests, not a limit on total requests or cost |
| `REMY_LOGIC_INDEX_FILTER_SMALL` | `false` | Whether to filter small undocumented functions from summarization |

Both modes accept `auto` (when eligible), `ask` (wait for confirmation) and `never` (skip that stage). With 350 pending symbols across 120 indexed files, the default symbol threshold prompts for confirmation but the file count is below its threshold. If the selected mode skips pending symbols, this run also skips higher-level initialization and propagation.

These settings govern individual stages, not all network access. Updating existing summaries and MCP `query_navigate` have separate request conditions. Use `scan` above when all you need is a local graph.

## Updates and troubleshooting

- **After an edit.** Following `Edit` or `Write`, a hook submits an incremental scan to the daemon. Reads use the available snapshot without waiting for the job. Check `remy-cc status --json`, scan manually if needed and use `remy-cc logs` for diagnostics.
- **Definitions but no summaries.** Check pending counts, modes, key and endpoint. `/remy-index` also uses Python parsers to extract source for summaries. Rust extraction requires Python's `tree-sitter` and `tree-sitter-rust`. Check the skill's Python environment if these are missing. This is separate from Rust support in the bundled scanner.
- **Interrupted or incomplete run.** Exit codes are `0` for success, `2` for partial completion and `1` for failure. Keep the database. Follow the error to check paths, the scan lock, parsers or service settings. Compare completed and pending counts before retrying; requests whose results were not saved may incur charges again.
- **Model requests failed.** Check `REMY_LLM_BASE_URL`, `REMY_LLM_MODEL` and the key in user settings. Reduce concurrency for rate limits. For certificate errors, check the endpoint, proxy and trust chain rather than disabling TLS verification.
