# MCP 工具参数

[查询指南](../remy-src/MCP_README_zh.md) · [工具参数](MCP_TOOLS_zh.md) · [开发说明](MCP_DEVELOPMENT_zh.md) · [English](MCP_TOOLS.md)

- **定义与检索** · [`query_symbol`](#query_symbol) · [`query_search`](#query_search) · [`query_patterns`](#query_patterns)
- **调用与导入** · [`query_callers`](#query_callers) · [`query_callees`](#query_callees) · [`query_impact`](#query_impact) · [`query_flow`](#query_flow) · [`query_dependencies`](#query_dependencies)
- **摘要与导航** · [`query_symbol_summary`](#query_symbol_summary) · [`query_file_summary`](#query_file_summary) · [`query_cluster_summary`](#query_cluster_summary) · [`query_cluster_files`](#query_cluster_files) · [`query_navigate`](#query_navigate)

路径相对于索引项目。输出示例只说明格式，不代表当前仓库的数据。广度优先搜索（BFS）按距离分层；`static_only` 只筛选索引记录的边类型，不证明运行时发生过调用。使用意图导航前请先看[请求和缓存条件](#query_navigate)。

## 定义与检索

### query_symbol

按名称查找符号定义。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `name` | `str` | （必需） | 符号名、短名或限定名（`file::name`） |
| `file` | `str` | `""` | 按文件路径过滤结果 |

**输出示例：**
```
symbols matching 'parse_file' (2 results)

  [function] src/parser.py::parse_file(path, encoding='utf-8')  src/parser.py:L42-L87 (Core)
        解析源文件并返回 AST 节点。
  [method] src/loader.py::Loader.parse_file(self, path)  src/loader.py:L120-L145 (IO)
        使用 loader 专属选项委托给解析器。
```

### query_search

通过确定性候选并集搜索符号：精确名称、词前缀和BM25摘要三个通道独立执行，按
节点身份合并去重，每个结果保留全部匹配来源与来源内名次。编辑距离fuzzy回退仅
在三个确定性通道均为空时执行。无效输入或通道执行错误返回`Error:`结果，并且
不继续执行后续通道。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `text` | `str` | （必需） | 查询文本；操作符和标点按分隔符处理 |
| `limit` | `int` | `10` | 结果上限，范围为`1..REMY_MCP_RESULT_LIMIT` |
| `file_hint` | `str` | `""` | `path_hint`的兼容别名 |
| `match` | `str` | `"all"` | `all`、`any`或精确连续`phrase`语义 |
| `language` | `str` | `""` | `python`、`c_cpp`、`typescript`或`rust`解析器家族 |
| `symbol_type` | `str` | `""` | 精确符号类型过滤 |
| `path_hint` | `str` | `""` | 不区分大小写的字面路径子串过滤 |

只有当`file_hint`和`path_hint`规范化后相同时，才可同时提供。路径分隔符会被统一。
`%`和`_`是普通字符，不是通配符。符号类型、文件、名称和行号所在的定位行保持不变；
每个结果追加缩进的`sources`/`priority`行与可选的`sig`/`summary`行。精确通道按
Unicode casefold比较完整查询文本，忽略`match`模式。

**输出示例：**
```
search results for 'parse_file' (2 results, matched via union)

  [function] src/parser.py::parse_file  src/parser.py:L42 (Core)
        sources: exact#1, prefix#1 | priority=0
        sig: (path) | summary: parses one source file
  [method] src/loader.py::Loader.parse_file  src/loader.py:L120 (IO)
        sources: prefix#2 | priority=1
```

### query_patterns

查询事件/回调注册模式（Django signals、PyQt signals、observer 模式）。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `pattern_type` | `str` | `""` | 按类型过滤：`django_signal`、`pyqt_signal`、`observer` |
| `signal_name` | `str` | `""` | 按信号名过滤 |
| `file` | `str` | `""` | 按文件路径过滤 |

**输出示例：**
```
event/callback patterns (3 results)

  [django_signal] post_save -> handle_user_created  src/signals.py:L15
  [pyqt_signal] clicked -> on_button_click  src/ui/main_window.py:L42
  [observer] on_data_changed -> DataView.refresh  src/views.py:L88
```

## 调用与导入

### query_callers

通过 BFS 查找符号的上游调用者，按深度分组。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `symbol` | `str` | （必需） | 符号名或限定名 |
| `depth` | `int` | `2` | 最大 BFS 深度（受 `REMY_MCP_BFS_MAX_DEPTH` 限制） |
| `include_ambiguous` | `bool` | `False` | 包含通过 `edge_candidates` 表解析的边 |
| `static_only` | `bool` | `False` | 仅保留 `definite` 和 `probable` 边 |

**输出示例：**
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

沿调用关系向下查找该符号调用的函数，按距离分组。要回答“这个函数会调用谁”，用本工具；方向相反时用 [`query_callers`](#query_callers)。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `symbol` | `str` | （必需） | 符号名或限定名 |
| `depth` | `int` | `2` | 最大遍历深度（受 `REMY_MCP_BFS_MAX_DEPTH` 限制） |
| `include_ambiguous` | `bool` | `False` | 包含歧义候选 |
| `static_only` | `bool` | `False` | 仅保留 `definite` 和 `probable` 边 |

### query_impact

分析修改一个或多个文件的影响半径。展示目标文件中所有符号的上游调用者和下游被调用者。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `files` | `list[str]` | （必需） | 文件路径（正斜杠，相对于项目根目录） |
| `depth_up` | `int` | `3` | 上游 BFS 深度 |
| `depth_down` | `int` | `3` | 下游 BFS 深度 |
| `include_ambiguous` | `bool` | `False` | 包含歧义边 |
| `static_only` | `bool` | `False` | 仅保留 `definite` 和 `probable` 边 |

**输出示例：**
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

每个深度行列出去重后的文件，因此含多个匹配符号的文件只出现一次。行内的 `file(s)`、`symbol(s)` 计数与 `files affected` 总数覆盖该层全部结果。每层最多打印 5 个文件标签，其余以 `+N more file(s)` 说明；`REMY_MCP_RESULT_LIMIT` 不作用于该工具。

### query_flow

通过双向 BFS 查找两个或多个符号间的调用路径。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `symbols` | `list[str]` | （必需，至少 2 个） | 按遍历顺序排列的符号名 |
| `max_depth` | `int` | `15` | 每对符号的最大 BFS 深度 |
| `max_visited` | `int` | `2000` | 每对符号的最大访问节点数（防止组合爆炸） |
| `static_only` | `bool` | `False` | 仅保留 `definite` 和 `probable` 边 |

**符号语法：**
- 裸名：`parse_file`
- 限定名：`src/parser.py::parse_file`
- 类.方法：`Loader.parse_file`
- 文件提示：`parser.py:parse_file`

**输出示例：**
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

符号不连通时：
```
## Flow (partial — 2/3 symbols connected)

1. main (src/cli.py:10)
   ↓ call
2. parse_file (src/parser.py:42)

[Break: pair (parse_file, unrelated_func) not connected within depth=15]

3. unrelated_func (src/other.py:5)
```

### query_dependencies

分析文件级导入/包含关系——调用图不表达的纯导入依赖。依赖图由已存储的解析
导入（`files.imports`）与查询期从 `files.import_bindings` 做的唯一后缀派生
合并而成（与 scanner 边解析共用同一 `derive_import_bindings` 规则）。多重命中绑定不产生边（unique-only）；stdlib 模块短路。
`imports` 中不在 files 表的条目渲染时附加 `(not indexed)` 标记。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `files` | `list[str]` | （必需） | 项目相对路径；反斜杠自动归一化 |
| `direction` | `str` | `both` | `up` = 导入目标的文件，`down` = 目标导入的文件，`both` = 双段 |
| `depth` | `int` | `2` | BFS 深度，钳制至 `REMY_MCP_BFS_MAX_DEPTH` |

层内路径按字典序；每个文件仅出现在首达层（visited 集合使导入环终止）。

**输出示例：**
```
dependency analysis for: app/main.py

imported by (upstream importers):
  (none)

imports (downstream dependencies):
  [depth 1] 2 file(s): app/util.py, libs/helpers.py
  [depth 2] 1 file(s): vendor/missing.py (not indexed)

summary: 0 upstream file(s), 3 downstream file(s)
```

**错误：**
- 非法 direction：`Error: direction must be one of up/down/both.`
- 目标均不在索引：`No indexed files found matching: <inputs>`

## 摘要与导航

### query_symbol_summary

获取符号级摘要和文档注释，无需读取源文件。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `name` | `str` | （必需） | 符号名或限定名 |
| `file` | `str` | `""` | 按文件过滤 |

**输出示例：**
```
summary for 'bfs_callers'

  [function] skills/remy-index/impact.py::bfs_callers(db, target_set, max_depth, static_only=False)  L55
  summary: 从目标符号向上游 BFS 遍历。返回 dict[depth] -> list[qualified_name]。
```

### query_file_summary

获取文件级语义摘要（角色、关键符号、所属层），无需读取整个源文件。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `file` | `str` | （必需） | 仓库相对路径（自动将 `\` 归一化为 `/`） |

**输出示例：**
```
## skills/remy-index/impact.py (8 symbols, layer=Core)
  short: 基于调用图的 BFS 影响分析。
  full: 提供 bfs_callers / bfs_callees / format_output 工具函数，供 /remy-plan 与 /remy-patch 调用。
  key symbols:
    - [function] bfs_callees  L91-L120
    - [function] bfs_callers  L60-L88
    ... (+6 more)
```

key symbols 按 casefold 名称排序，条数受 `REMY_MCP_RESULT_LIMIT` 限制；截断时以 `... (+N more)` 报告剩余数，无符号文件输出 `key symbols: (none)`。

错误情况：路径未索引时返回 `No file '<path>' in index. Run /remy-index to scan.`

### query_cluster_summary

返回单个或全部集群的子系统级摘要。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `name` | `str` | `""` | 集群名（精确匹配）；空值返回全部集群，按 `file_count DESC, name` 排序 |

每个集群渲染 `## <name> (<N> files)` 头部（存在不同 label 时附 `[alias: <label>]`），
有可用摘要版本时渲染 `short:` / `full:` 行，`entry_symbols` 至多 5 个，仅当
当前摘要 status 非 `ok` 时渲染 `status:` 行。

**输出示例**（实机探针；该集群尚无生成摘要，故无 `short:`/`full:` 行并显示 status）：
```
## Remy-CC/hooks (11 files)
  entry_symbols: Remy-CC/hooks/session_anchor.py::read, Remy-CC/hooks/permission_gate.py::decide, Remy-CC/hooks/pre_tool_guard.py::validate_packet
  status: stale
```

**错误：**
- 未知集群：`No clusters found matching '<name>'`
- 空表：`No clusters found`

### query_cluster_files

列出指定 cluster 的成员文件，可选附短摘要。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `cluster` | `str` | （必需） | cluster 名称（精确匹配；可从 `query_cluster_summary` 获取） |
| `with_summary` | `bool` | `False` | 为 `True` 时在每个文件下追加 `short:` 行 |

**输出示例 (`with_summary=False`)：**
```
## Remy-CC/skills (23 files)
  - skills/remy-index/impact.py  (layer=Core)
  - skills/remy-index/run.py  (layer=Core)
  - skills/remy-index/struct_scan.py  (layer=Core)
```

**输出示例 (`with_summary=True`)：**
```
## Remy-CC/skills (23 files)
  - skills/remy-index/impact.py  (layer=Core)
      short: 基于调用图的 BFS 影响分析。
  - skills/remy-index/run.py  (layer=Core)
      short: (no summary available)
```

**错误情况：**
- 空 `cluster` 参数：`Error: cluster name is required`
- 未知 cluster：`No cluster '<name>' found. Use query_cluster_summary() to list all clusters.`
- cluster 存在但无成员：`Cluster '<name>' has no member files.`

### query_navigate

在有界的 cluster/file/symbol 候选上按自然语言意图定位工作区域。意图先拆词并
以 `any` 语义经 P1.3 确定性通道执行：symbol 候选来自 exact/prefix/BM25 并集
（单词意图在确定性通道全空时追加 fuzzy 通道），file/cluster 候选来自投影行
的加权 BM25 查询（名称、路径词、路径与摘要列）。每层候选受配额参数约束；
只为入选候选读取摘要以供排序。symbol 候选携带所属 file 与 cluster，
file 候选携带所属 cluster，供逐层下钻。

**调用前须知**：命中可解析的 `judge_cache` 缓存时直接返回，不请求模型。
缓存未命中、有候选且已配置非空 `REMY_LLM_API_KEY` 时，查询可能把意图、候选
kind、cluster、file/symbol 位置及 short 摘要发送到 `REMY_LLM_BASE_URL`
配置的模型服务。词法候选为空且有 key 和集群时，候选改为全部集群摘要
（该回退不受每层词法候选配额约束）。无 key 时使用启发式；无可用候选时
返回无匹配/无索引结果，不请求排名。可解析且非空的模型排名会尝试
`INSERT OR REPLACE` 写入 `judge_cache`。实现忽略写入结果，因此返回排名
不证明缓存已成功保存。

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `intent` | `str` | （必需） | 自然语言意图；索引摘要为英文存储，建议使用英文以获得词法召回 |
| `top_k` | `int` | `5` | 结果上限，收敛到 `1..20` |

输出头部的 `source=` 标签报告实际路径：`llm`（候选 prompt 经 LLM 排序）、
`llm-cluster-only`（词法候选为空——例如非英文意图——降级为全部 cluster 短摘要
排序）、`heuristic`（未配置 LLM；按候选确定性顺序输出）、`heuristic-fallback`
（模型请求失败或未返回可解析排名）、`cache`。缓存键由规范化意图、
`top_k`、候选 `(kind, node_ref, content_hash)` 序列与 prompt 模板版本派生——
与候选无关的摘要写入不再使缓存失效。

**输出示例：**
```
## Navigate results for 'locate authentication token parser' (top 2, source=llm)

1. [0.92] security / auth/token_parser.py :: parse_token
   - parses and validates raw tokens
2. [0.55] security / auth/session.py
   - session lifecycle around token use
```

## 配置

`remy-cc config` 管理用户默认值，`remy-cc config --path .` 管理项目覆盖。同名进程环境变量优先。新启动的 MCP 进程才会载入修改。

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `REMY_MCP_SERVER_ENABLED` | `true` | 设为 `false` 后下次启动时禁用服务器 |
| `REMY_MCP_BFS_MAX_DEPTH` | `5` | callers/callees/impact/dependencies的BFS深度上限 |
| `REMY_MCP_RESULT_LIMIT` | `50` | BFS层与query_search共享结果上限 |
| `REMY_MCP_STATIC_ONLY_DEFAULT` | `false` | 公开工具参数默认值为 `false`；需要过滤边时显式传入 `static_only` |
| `REMY_FLOW_MAX_DEPTH` | `15` | query_flow深度硬上限 |
| `REMY_FLOW_MAX_VISITED` | `2000` | query_flow访问节点硬上限 |
| `REMY_NAVIGATE_CANDIDATE_CLUSTERS` | `5` | query_navigate每次意图查询的cluster候选上限 |
| `REMY_NAVIGATE_CANDIDATE_FILES` | `10` | query_navigate每次意图查询的file候选上限 |
| `REMY_NAVIGATE_CANDIDATE_SYMBOLS` | `10` | query_navigate每次意图查询的symbol候选上限 |
| `REMY_LOGIC_INDEX_DB_PATH` | `.claude/logic_index.db` | 相对项目根的数据库路径 |
