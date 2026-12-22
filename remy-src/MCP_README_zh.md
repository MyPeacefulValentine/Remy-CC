# 用 Remy 查询代码关系

[首页](../README_zh.md) · [English](MCP_README.md) · [13 个工具的参数与示例](../docs/MCP_TOOLS_zh.md) · [服务实现与维护](../docs/MCP_DEVELOPMENT_zh.md)

想改一个函数，但不确定哪些地方会受影响？在已连接 `remy-index` 的 Claude Code 会话中，直接描述任务即可，不必手写 JSON 请求。

> 我要修改 `load_config` 的返回值。先找出它的定义，再列出直接调用者。打开调用位置，告诉我哪些代码依赖旧返回值。只调查，不修改文件。

如果项目还没有索引，请先[建立本地索引](../skills/remy-index/README_zh.md)。安装器会注册 `remy-cc mcp`，重启 Claude Code 后检查工具是否可用。`/remy-lookup` 展示的是已保存的概览，不是连接测试。

## 同一段代码，两个不同的问题

考虑下面三个文件。`main.py` 调用了函数，`report.py` 只导入了模块。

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

| 想知道什么 | 请 Claude 使用 | 这个例子的一层结果 |
| --- | --- | --- |
| 谁调用了 `load_config`？ | [`query_callers`](../docs/MCP_TOOLS_zh.md#query_callers)，`symbol="config.py::load_config"`，`depth=1` | `main.py::start` |
| 谁导入了 `config.py`？ | [`query_dependencies`](../docs/MCP_TOOLS_zh.md#query_dependencies)，`files=["config.py"]`，`direction="up"`，`depth=1` | `main.py` 和 `report.py` |

改返回值时，先读 `start()`；移动或重命名模块时，两个文件都要检查。调用图不会列出所有纯导入关系，导入关系也不能证明某个函数真的执行过。

## 按任务选工具

| 任务 | 查询方式 |
| --- | --- |
| 知道名字，找定义 | [`query_symbol`](../docs/MCP_TOOLS_zh.md#query_symbol)。重名时用项目相对路径和 `文件::符号` 区分。 |
| 只记得部分名称或概念 | [`query_search`](../docs/MCP_TOOLS_zh.md#query_search)。可按路径、语言或符号类型缩小范围。 |
| 沿调用关系追踪 | 上游用 [`query_callers`](../docs/MCP_TOOLS_zh.md#query_callers)，下游用 [`query_callees`](../docs/MCP_TOOLS_zh.md#query_callees)，两个已知符号间的路径用 [`query_flow`](../docs/MCP_TOOLS_zh.md#query_flow)。 |
| 评估文件变更 | [`query_impact`](../docs/MCP_TOOLS_zh.md#query_impact) 查文件内符号的上下游；[`query_dependencies`](../docs/MCP_TOOLS_zh.md#query_dependencies) 查导入或包含。 |
| 查事件和回调注册 | [`query_patterns`](../docs/MCP_TOOLS_zh.md#query_patterns) 查索引已识别的注册模式。 |
| 了解职责 | [`query_symbol_summary`](../docs/MCP_TOOLS_zh.md#query_symbol_summary) 和 [`query_file_summary`](../docs/MCP_TOOLS_zh.md#query_file_summary) 查已有摘要。 |
| 从模块概览进入文件 | [`query_cluster_summary`](../docs/MCP_TOOLS_zh.md#query_cluster_summary) 找集群名，再用 [`query_cluster_files`](../docs/MCP_TOOLS_zh.md#query_cluster_files) 看成员。 |
| 不知道从哪里读起 | [`query_navigate`](../docs/MCP_TOOLS_zh.md#query_navigate) 按意图排序。先核对下方的数据发送条件。 |

## 判断结果能说明什么

- 从一层关系开始。需要扩大范围时再增加深度。`include_ambiguous=true` 纳入歧义候选；`static_only=true` 只保留 `definite` 和 `probable`，可能漏掉动态分派。两者都不能代替源码核实。
- 索引摘要为英文。按概念查找时可以给出英文关键词，例如 `configuration loader`。配置文件、模板和未索引的资源请直接搜索或读取。
- **模型请求与缓存：** 普通图查询不要求摘要模型。`query_navigate` 在缓存未命中、有候选且配置了密钥时，可能发送意图、位置和摘要；无词法匹配时可能用全部集群的短摘要排序。服务会尝试缓存有效排名。若不希望 Remy 发出这类请求，请用 `query_search` 配合图查询。此说明不涵盖 Claude Code 本身的模型通信。

## 查不到结果时

1. **没有工具：** 执行 `remy-cc verify`，确认 `remy-index` 注册指向已安装程序，参数为 `mcp`。在「MCP查询」检查 `REMY_MCP_SERVER_ENABLED`，修改后重启会话。
2. **没有数据库或结果为空：** 检查项目根、`REMY_LOGIC_INDEX_DB_PATH` 和 `.claude/logic_index_config` 的排除项。默认模板排除了测试目录，查询测试调用者时尤其要留意。
3. **改完代码仍见旧结果：** 用 `remy-cc status --json` 看扫描作业，必要时重新扫描并读源码。MCP 的新鲜度警告只在进程启动时计算，可能在重扫后仍显示；反过来，没有警告也不能证明索引与当前文件一致。
4. **刚扫描就提示 `sampled files differ`：** 检查项目根目录，以及已索引文件是否有内容变化、缺失或不可读。自 2.4.1 起，[抽样与扫描使用相同的换行规则](../docs/MCP_DEVELOPMENT_zh.md#换行与抽样)。升级后请重启 Claude Code 以替换旧 MCP 进程。无需仅因 CRLF 而转换文件或重建索引。
