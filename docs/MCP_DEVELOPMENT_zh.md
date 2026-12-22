# MCP 服务实现与维护

[查询指南](../remy-src/MCP_README_zh.md) · [工具参数](MCP_TOOLS_zh.md) · [开发说明](MCP_DEVELOPMENT_zh.md) · [English](MCP_DEVELOPMENT.md)

正式版通过 `remy-cc mcp` 提供标准输入输出服务。Python 服务器只用于开发对照，范围见[差分基线](MCP_RUST_PARITY_BASELINE_zh.md)。

## 架构

```
┌─────────────────────┐       JSON-RPC (stdio)       ┌──────────────────────────┐
│   Claude Code       │ ◄──────────────────────────► │  remy-cc mcp         │
│   (MCP 客户端)      │                              │  (rmcp，每会话一进程)    │
└─────────────────────┘                              │  ├─ init_freshness()     │
                                                     │  ├─ 13 个tool handler    │
                                                     │  └─ with_freshness()     │
                                                     └──────────┬───────────────┘
                                                                │ mod
                                                     ┌──────────▼───────────────┐
                                                     │  域模块                  │
                                                     │  ├─ config / common      │
                                                     │  ├─ facts / graph        │
                                                     │  ├─ search / navigate    │
                                                     │  └─ deps / freshness     │
                                                     └──────────┬───────────────┘
                                                                │ rusqlite (WAL)
                                                     ┌──────────▼───────────────┐
                                                     │  .claude/logic_index.db  │
                                                     │  (SQLite, WAL 模式)      │
                                                     └──────────────────────────┘
```

**数据流向**：Rust `remy-cc scan` 扫描器（Python `struct_scan.py` 仅作为 oracle 与测试的开发期工具保留）在项目扫描锁保护下向 `logic_index.db` 写入符号、边和模式。MCP 服务器为每次查询打开带读写标志的短生命周期连接（WAL + `busy_timeout=3000`）；普通事实、图和搜索查询不写入索引记录，WAL 允许读取与当前写入者并发。`query_navigate` 可调用配置的模型服务，并尝试把可解析且非空的模型排名缓存到 `judge_cache`，不是只读工具。查询渲染平价受 H.4 基线（`docs/MCP_RUST_PARITY_BASELINE_zh.md`）范围约束，不是所有工具无副作用的保证。

## 启动与注册

安装时注册到 `~/.claude.json`（模板：`remy_mcp.json`）：

以下仅为示例。安装器写入部署后的绝对路径，不使用字面量 `~`。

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

- Claude Code 在会话启动时自动拉起服务器。
- 服务器在 Claude Code 会话期间持续运行（每会话一个进程）。

### 启动流程

1. **`config::load()`**：读取 `remy-config.json`（用户级，项目级覆盖）与 `REMY_*` 进程环境变量；非法值诊断输出到 stderr。
2. 环境检查：若 `REMY_MCP_SERVER_ENABLED=false`，向 stderr 输出提示并以 exit 0 退出。
3. **`init_freshness()`**：探测索引新鲜度（git commit 比对或 hash 抽样），仅执行一次且先于 tokio runtime 启动；警告串此后不可变。
4. **`serve(stdio())`**：启动 tokio runtime，开始接收 JSON-RPC 请求。

## 索引新鲜度检测

启动时，`init_freshness()`（`remy-cc/src/mcp/freshness.rs`）检查索引是否最新：

```
┌─────────────────────────────┐
│ 从 meta 表读取 source_commit│
└──────────┬──────────────────┘
           │
     ┌─────▼─────┐     是     ┌──────────────────┐
     │ git 可用？├───────────►│ 比较 HEAD 与     │
     └─────┬─────┘            │ source_commit    │
           │ 否               └────────┬─────────┘
           │                           │
           │                     ┌─────▼──────┐
  ┌────────▼───────────┐         │  匹配？    │
  │ Hash 抽样          │         └──┬──────┬──┘
  │ (10% 文件,         │          是│      │否
  │  最多 10 个样本)   │            │      │
  └────────┬───────────┘            │  ┌───▼──────────────────┐
           │                        │  │ 警告: commit 漂移    │
           │                        │  └──────────────────────┘
  ┌────────▼───────────┐            │
  │ >20% 不匹配？      │   ┌────────▼─────────────┐
  │ >50% 不匹配？      │   │ 检查 git status      │
  └────────┬───────────┘   │ (porcelain)          │
           │               └────────┬─────────────┘
           │                        │
  ┌────────▼───────┐          ┌─────▼──────┐
  │ 发出警告       │          │ >20% 脏？  │──► 警告
  └────────────────┘          └────────────┘
```

警告只在 MCP 进程启动时计算一次，此后原样复用。除以 `Error:` 开头的结果
原样返回外，警告前置到 tool 响应中。无警告不证明索引当前一致：数据库缺失
或不可读、检查不可用、抽样未超过阈值等也可能不产生警告。启动期探测不会在
后续编辑之后重新检查文件。

附加警告的响应示例：

```
[Warning: index built at commit a1b2c3d4, current HEAD is e5f6g7h8. Run /remy-index to rebuild.]

symbols matching 'parse_file' (1 results)
  ...
```

警告不阻止 tool 使用——结果仍然返回，但可能不完整或过时。

### 换行与抽样

无法比较提交时，[MCP 启动抽样](../remy-cc/src/mcp/freshness.rs)复用扫描器的 [decode_source 和 struct_hash](../remy-cc/scanner-core/src/hashes.rs)，将每个样本与 `files.struct_hash` 比较。严格按 UTF-8 解码，保留字节序标记（BOM），将 CRLF 和单独的 CR 统一为 LF，混合换行也按此处理。仅换行风格不同不计为不匹配；增删文件末尾的换行仍是内容变化。文件缺失、读取失败或 UTF-8 无效均计为不匹配。该规则不改变 Git 状态检查。

## MCP Minimal 模式

上下文注入系统（`injector.py`）固定渲染 MCP Minimal，不检查会话是否已连接
MCP 服务器。正常路径下，`.claude/logic_tree_view.md` 包含：
- 数据库 `meta.last_updated` 记录的索引时间（缺失时为 `Unknown`），不是视图
  生成时间，也不证明新鲜度。
- 文件、符号和集群数量。
- 有集群时展示集群地图：`label (name)` 定位信息（无 label 时仅 name）、文件
  数量、当前可用 short 摘要或本地化占位符。
- 地图之后的短查询入口：`query_symbol`、`query_search`、`query_dependencies`，
  以会话已连接为使用条件。

双语模板是短入口，不是完整工具目录；13 个工具仍由 Rust 注册并在[工具参数](MCP_TOOLS_zh.md)中记录。
详细选择指引和副作用说明属于服务器 instructions 与工具 description。核实
实现应读取源码，索引地图不证明 MCP 可用或当前源码一致。模板缺失、不可读或
JSON 损坏时，保持仅提示提前返回的路径，不展示统计和集群地图。无数据库与空
数据库的处理保持不变。没有测量时，此处不承诺载荷大小、token 节省、性能或
模型行为收益。

## 开发者指南

### 源文件（Rust 宿主，`remy-cc/src/mcp/`）

| 模块 | 职责 |
| :--- | :--- |
| `mod.rs` | rmcp 服务器定义、tool 注册（`#[tool]`）、INSTRUCTIONS 文本、tokio 入口 |
| `config.rs` | `REMY_*` 字段注册表、remy-config.json 作用域、环境变量覆盖、诊断 |
| `common.rs` | 共享数据库访问（`open_db`）、摘要查找、新鲜度前缀辅助 |
| `facts.rs` | symbol/file/cluster/pattern 事实查询 |
| `graph.rs` | ambiguous BFS、callers/callees/impact、flow 遍历与格式化 |
| `search.rs` | 查询校验、exact/prefix/BM25/fuzzy 四通道、候选合并 |
| `navigate.rs` | 意图导航：候选收集、judge_cache 键、prompt、LLM 排序（reqwest） |
| `deps.rs` | 文件级导入关系（复用 `scanner_core::postprocess::derive_import_bindings`） |
| `freshness.rs` | 启动期新鲜度探测（git 比对、hash 抽样） |

Python oracle 对应模块（`index_mcp_server.py` + `index_mcp_common/facts/graph/search/navigate.py`）保留在 `remy-src/`，仅供差分套与 eval 基准使用。

### 架构约束（Rust 宿主）

**INV-1**：外部进程调用（git 探测）仅发生在 `init_freshness()` 内，且先于 tokio runtime 启动（`mod.rs::run` 顺序）。tool handler 代码路径不派生进程；navigate 的 LLM 调用使用进程内 `reqwest`。

**INV-2**：新鲜度警告由 `init_freshness()` 计算一次，经 `Arc<String>` 只读共享；tool handler 不修改它。

**INV-3**：当结果以 `Error:` 开头时，`with_freshness(result)` 跳过警告前缀——错误消息原样返回（`common.rs`）。

**INV-4**：每次查询打开带读写标志的短生命周期 rusqlite 连接（WAL + `busy_timeout=3000`）。普通事实、图和搜索查询不写入索引记录；`query_navigate` 可在进程内请求模型，并尝试把可解析且非空的模型排名写入 `judge_cache`。缓存命中和无 key 的启发式结果不进入该写路径。缓存写入失败不表示已成功保存。

历史 oracle 约束：Python FastMCP oracle 额外禁止 tool handler 内的 subprocess 调用（Windows ProactorEventLoop 死锁——见下方历史说明）。

### 新增 Tool

1. 在 `remy-cc/src/mcp/` 下对应职责域模块中实现 `query_xxx_impl(...)`（新域则新建模块，如 `deps.rs`）。
2. 在 `mod.rs` 注册：`Params` 结构体（serde 默认值 + schemars）+ 以 `self.wrap(...)` 包装 impl 的 `#[tool]` 方法 + INSTRUCTIONS 增一行。
3. 按 `docs/MCP_RUST_PARITY_BASELINE_zh.md` §4.2 裁定验证面：有 Python oracle 臂的 tool 入差分矩阵；Rust 单实现 tool 建专项套（参照 `tests/test_mcp_dependencies.py`）并加入 parity 的 `RUST_ONLY_TOOLS` 白名单。
4. 检查 `settings.example.json` 的 `mcp__remy-index__*` 规则与新增工具的副作用。不能用模板推断当前用户的有效授权。
5. 同步注册面：双语 MCP 指南、工具参数与项目文档、工作区 `CLAUDE.md` 工具计数、`docs/TESTING.md`（+_zh）。`hooks/doc_manager/mcp_minimal_template.json` 仅保存双语短查询入口，不是完整注册目录；仅在这些入口本身需要变化时更新模板。

### 边置信度层级

`edges` 表的 `provenance` 列有 4 个置信度级别：

| 级别 | 含义 | `static_only=True` |
| :--- | :--- | :--- |
| `definite` | 直接 AST 解析的调用 | 包含 |
| `probable` | 跨文件名称匹配的调用 | 包含 |
| `inferred` | 通过接口派发、观察者模式或信号连接合成 | **排除** |
| `speculative` | 推测性匹配，例如较弱的属性调用匹配 | **排除** |

`static_only=true` 会过滤推断和推测关系，因此可能漏掉动态分派路径。

### 文件依赖查询的测试范围

`query_dependencies` 只有 Rust 实现，对应的验收测试为
`tests/test_mcp_dependencies.py`，不入 H.4 差分矩阵
（见 `docs/MCP_RUST_PARITY_BASELINE_zh.md` §4.2）。

### 首次 tool call 挂起（历史——仅适用开发期 Python oracle）

该故障模式仅适用于开发期 Python oracle（`index_mcp_server.py`），不适用于 Rust 生产宿主。Windows 上 `subprocess.run(capture_output=True)` 在 asyncio tool handler 内部死锁：ProactorEventLoop 的 I/O completion ports 与同进程新建管道冲突，subprocess 读取永不完成。修复（v1.4.3）将全部 subprocess 调用移至 oracle 的 `_init_freshness()`，先于 `mcp.run()` 启动事件循环。修改 oracle 时，tool handler 代码路径中不得出现 `subprocess.run`/`subprocess.Popen`/`os.popen`。
