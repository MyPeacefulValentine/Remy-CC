# View the saved index overview

[简体中文](README_zh.md) · [Build or update the index](../remy-index/README.md)

Enter `/remy-lookup` in Claude Code to display the last generated `.claude/logic_tree_view.md`. If the file exists, the skill reads it without scanning source or generating summaries.

- **Check coverage.** A normal view lists file, symbol and cluster counts, then the cluster names, file counts and available summaries. A missing summary does not mean structural data is missing.
- **Check the timestamp.** It reflects the index time recorded in the database when the view was generated, not the current time. The view may predate a scan and does not establish an MCP connection.
- **Need detail?** In a session connected to `remy-index` MCP, ask Claude to list a cluster's files with `query_cluster_files`, or locate a function and its callers with `query_symbol` and `query_callers`.

If the view is missing, the skill asks whether to run `/remy-index`. The database may still exist. Generation can contact a model service; decline if you only want to view existing information.
