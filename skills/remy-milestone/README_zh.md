# remy-milestone（历史报告）

remy-milestone 为长期任务或跨会话交接创建阶段报告，并维护项目时间线索引。它执行“先审计、后记录”的工作流，将技术决策和实验结果保存为历史证据，而不是当前授权或持续有效性的证明。

## 何时使用

- 阶段性任务完成后，需要记录技术决策和实验结果
- `/compact` 之前确实需要为当前上下文建立可持久交接记录时
- 完成长阶段任务，或需要保留跨会话决定和未完成工作时
- 需要回顾项目历史时

## 工作流

### Phase 1: 上下文审计（必需）

生成任何文件前，AI 必须执行审计：

1. 查看 `git status` 和 `git log`，同时确认自上次里程碑以来的提交与当前工作树状态；审计范围包括已暂存和未暂存修改。
2. 对每个修改文件，追踪其上游调用者和下游依赖。
3. 使用 `Read` 验证变更函数的源定义。
4. 在能解释每个变更的"涟漪效应"和"系统影响"之前不得继续。

### Phase 2: 生成草稿

运行 `/remy-milestone`。系统将：

- 执行 `generate_draft.py`，在 `.claude/history/reports/` 中创建带时间戳的报告文件（如 `20260130_103000.md`）。
- 在 `.claude/history/timeline.md` 中新增一行记录。

### Phase 3: 填充内容

AI 按照 `report_schema.json` 中的结构填充报告。必需章节：

| 章节 | 内容 |
| :--- | :--- |
| 1. 摘要 | 工作概述（1-3 句） |
| 2. 技术决策 | 关键架构选择及理由 |
| 3. 实现细节 | 每文件修改详情、数据流角色和涟漪效应 |
| 4. 系统影响分析 | 对数据流、框架、API、性能、并发的影响 |
| 5. 实验与调试 | 测试结果、日志、诊断过程及证据 |
| 6. 不变量与 PBT 规约 | 基于属性的测试不变量 |
| 7. 技术债务与后续计划 | 遗留任务和已知风险 |

语言遵循已加载的`language.md`指令。

### Phase 4: 摘要同步

报告撰写完成后，再次运行 `/remy-milestone`（或 `python "~/.claude/skills/remy-milestone/sync_timeline.py"`）。系统将：

- 读取报告的摘要章节。
- 将摘要回填到 `timeline.md`。
- 根据当前过滤配置重新生成 `.claude/history/timeline_view.md`。

## 内容标准

1. **完整性**：不得为节省 Token 而省略或概括技术细节。
2. **否定知识**：必须记录被否定的假设和失败的尝试。
3. **客观风格**：使用正式的陈述句。禁止不必要的形容词、副词。
4. **认知谦逊**：无经验数据（日志/测试）支持时，不得声明"已修复"或"已解决"。使用"已实现"或"已尝试"。

## 时间线过滤配置

注入 `CLAUDE.md` 的时间线来源于 `timeline_view.md`（`timeline.md` 的过滤视图）。通过 `settings.json` 或 `settings.local.json` 配置：

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `TIMELINE_INJECT_MODE` | `"all"` | 过滤模式 |
| `TIMELINE_INJECT_VALUE` | `""` | 模式参数（见下表） |

| 模式 | VALUE 含义 | 示例 |
| :--- | :--- | :--- |
| `all` | 忽略；注入全部记录 | — |
| `last_n` | 整数；保留最新 N 条 | `"10"` |
| `since_date` | `YYYY-MM-DD`；保留此日期之后的记录 | `"2026-03-01"` |
| `within_days` | 整数；保留最近 N 天内的记录 | `"30"` |

先按上表筛选记录，再限制视图长度。`VALUE` 无效时回退到 `mode=all` 并输出 stderr 警告。非 `all` 模式通常在开头显示总数和可见范围。任一模式超过 120,000 个 UTF-16 代码单元（含换行）时，`timeline_view.md` 按整行省略后续内容，以省略提示替代范围说明。完整历史保留在 `timeline.md` 中。

## 目录结构

```text
.claude/history/
├── timeline.md          # 完整索引表（日期 | ID | 链接 | 摘要）
├── timeline_view.md     # 过滤视图（注入 CLAUDE.md）
└── reports/             # 详细报告存储
    ├── 20260124_xxxx.md
    └── 20260130_xxxx.md
```

## 注意事项

- **无占位符**：完成报告后，才把时间线条目作为可用交接资料。
- **写入状态**：当前生成器使用时间戳路径并直接写入；未核对保存文件前，不要把报告或时间线行当作持久恢复副本。

## 相关文件

| 文件 | 用途 |
| :--- | :--- |
| `SKILL.md` | 完整协议定义（由 Claude Code 加载） |
| `milestone_history_contract.md` | 紧凑的历史生命周期与有效性边界 |
| `report_schema.json` | 报告章节 Schema |
| `report_template_en.md` | 英文报告模板 |
| `report_template_zh.md` | 中文报告模板 |
| `generate_draft.py` | 草稿生成脚本 |
| `sync_timeline.py` | 时间线同步脚本 |
