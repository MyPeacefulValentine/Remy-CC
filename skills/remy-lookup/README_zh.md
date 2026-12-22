# 查看已有的索引概览

[English](README.md) · [建立或更新索引](../remy-index/README_zh.md)

在 Claude Code 中输入 `/remy-lookup`，查看上次生成的 `.claude/logic_tree_view.md`。文件存在时，技能直接显示内容，不扫描源码，也不重新生成摘要。

- **先看范围。** 正常视图列出文件、符号和集群数量，以及各集群的名称、文件数和可用摘要。没有摘要不等于没有结构数据。
- **再看时间。** 时间来自生成视图时数据库记录的索引时间，不是当前时间。文件可能早于最近一次扫描，视图也不证明 MCP 已连接。
- **需要细节？** 在已连接 `remy-index` MCP 的会话中，请 Claude 用 `query_cluster_files` 列出某个集群中的文件，或用 `query_symbol` 和 `query_callers` 定位函数及调用者。

如果概览文件缺失，技能会询问是否运行 `/remy-index`。这不一定表示数据库也缺失。生成过程可能请求模型服务；只想查看已有内容时可取消。
