<p align="center">
  <img src="remy-assets/logo.svg" width="200" alt="Remy">
</p>

<h1 align="center">Remy</h1>

<p align="center">
  <b>为 <a href="https://docs.anthropic.com/en/docs/claude-code">Claude Code</a> 打造的工程约束层——</b><br>
  规则注入、工具拦截、依赖追踪、上下文持久化与结构化工作流，让长会话不再失控。
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>&nbsp;
  <img src="https://img.shields.io/badge/Claude_Code-≥2.1.139-blueviolet" alt="Claude Code ≥2.1.139">&nbsp;
  <img src="https://img.shields.io/badge/Python-3.10+-green.svg" alt="Python 3.10+">
</p>

<p align="center">
  <b>中文</b>&nbsp;|&nbsp;<a href="README.md">English</a>
</p>

---

## ❓ Remy 是什么？

在大型项目中，尤其是在接入能力较弱的模型时，Claude Code 可能面临**模型幻觉**或**上下文腐败**问题。尽管 Claude Code 提供了 `/compact` 等命令，一定程度平衡任务的连续性和上下文窗口的限制，但它们往往会丢失函数签名/接口等结构性细节，也无法持久化保留重要的开发记录和项目架构。

Remy 针对这些局限，在 Claude Code 之上添加了一层**自动化执行机制**和**结构化工作流**。此外，它还能够提取项目的**文件结构、语义索引和调用关系**，持久化地**记录开发历史**，并将它们注入到 Claude Code 的上下文中，以实现持续的上下文感知和依赖追踪。**具体而言，Remy 提供以下能力：**

- **行为提醒** — 用户消息与压缩后注入简短规则。可验证的是上下文投递；长上下文遵循效果需要单独行为验证。
- **依赖感知的代码修改** — 语义逻辑索引记录了函数级调用图数据（Python AST、C/C++/TypeScript/Rust tree-sitter），并提取类继承关系、合成动态分派边。系统在修改代码前能够追踪上游调用者和下游依赖。摘要按 symbol/file/cluster 三层组织，子节点变更通过 LLM 判定是否级联到父层。
- **自动化上下文维护** — 项目文件树、语义代码索引和会话历史通过生命周期钩子自动更新。文档注入器同步维护`CLAUDE.md`中的引用。结构索引继续以`struct_scan.py`作为稳定CLI和导入入口，schema、migration和scanner职责由独立模块承担。
- **可组合的验证流水线** — 架构预审 → 代码修改 → 测试验证 → 变更日志 → 上下文回退 → 三方一致性审计，通过 `.claude/temp_task/` 中的 JSON 任务包串联。每个步骤相互独立，按任务复杂度选用。
- **跨会话记忆** — 里程碑系统将结构化历史报告写入时间线索引。新会话加载过滤视图，在不占满上下文窗口的前提下提供连续性。
- **项目特定执行** — 保留工具输入和文件目标，命名与环境准备遵循项目指令；全局钩子不执行环境脚本或激活 Conda/Mamba。

<p align="center">
  <img src="remy-assets/banner_preview.png" width="700" alt="Remy 启动横幅">
</p>

---

## ✨ 核心功能

### 设计原则

Remy 不追求全自动化或多智能体协作；非只读类技能需要用户手动调用，并在关键决策点阻塞等待确认。这一设计的出发点是：在 agent 间传递概要时，函数签名、类型约束等结构性细节容易丢失；而让人始终参与开发回路，能够在每个阶段保持对变更意图和范围的控制。

### 整体架构

整个系统由四个协作层构成：

- **系统提示词**（`CLAUDE.md`、`style.md`、输出风格定义）规定了工程原则、沟通约束和禁止行为，构成会话启动时加载的静态行为基线。
- **运行时钩子**（hooks）在 Claude Code 事件上自动触发——每次工具调用前、每条用户消息发送时、以及会话生命周期的关键节点。它们按事件上下文注入短提醒，检查部分任务包、路径和代理条件，在读取时追加调用关系并维护项目快照。辅助钩子不批准调用；运行时检查与模型遵循的文字规则具有不同边界。
- **MCP 服务器**（`remy-cc mcp`，由 Rust 二进制承载；Python oracle 保留在 `remy-src/index_mcp_server.py` 供开发期差分测试）是基于 stdio 的 Model Context Protocol 服务器，会话启动时自动拉起。暴露 13 个代码智能查询 tool（`query_symbol`、`query_symbol_summary`、`query_file_summary`、`query_callers`、`query_callees`、`query_impact`、`query_patterns`、`query_search`、`query_flow`、`query_cluster_summary`、`query_cluster_files`、`query_navigate`、`query_dependencies`），使 Claude 可直接访问语义代码图，无需启动子进程。注入系统固定渲染 MCP Minimal 视图：索引统计、集群地图和短查询入口；会话已连接时，详情按需查询。
- **技能**（skills）是需要手动调用的斜杠命令（`/remy-plan`、`/remy-patch`、`/remy-audit` 等），用于执行结构化的多步骤开发任务。每个技能都定义了明确的输入、输出和停止条件。

这四层之间存在设计上的耦合。钩子负责维护技能所依赖的上下文——文件树、语义代码索引、会话历史都通过生命周期事件自动更新。MCP 服务器与钩子共享 SQLite 数据库（`logic_index.db`，WAL 模式并发读）。反过来，技能产出的工件（任务包、变更日志、审计报告）也会被钩子在工具调用时校验。例如，`/remy-patch` 按任务包变更提案限制自身流程范围，而 `pre_tool_guard` 只检查部分证据引用，不执行逐文件授权白名单。原生 Markdown 计划不会自动转换为任务包。现有整工具 allow 规则保留；任务包存在或权限允许均不证明用户已授权。

### Prompts（静态规则）

| 文件 | 内容 |
| :--- | :--- |
| `CLAUDE.md` | 协议入口。引用其它提示词文件，声明反幻觉规则，列出核心 Skills 清单，注入动态上下文（项目树、逻辑索引、时间线） |
| `style.md` | 共享授权、四种证据状态符号、主张范围及现状文档更新规则 |
| `rules/communication.md` | 表达类别、点名词限制及引用和技术语境例外 |
| `rules/reasoning-and-decisions.md` | 结构化问前观察、推理检查及独立验收边界 |
| `tools_ref.md` | 技术执行参考。文件操作流程、Git 工作流、文档同步规则、GitHub CLI 约束 |
| `output-styles/system-architect.md` | 按任务范围组织工程解释和审查；在完整系统提示中保留内置编码指导 |

仓内 `rules/` 是安装输入，不是当前工作区的自动加载目录。重新构建的安装器将文件
部署到 `~/.claude/rules/`，由原生机制无条件加载，不另加 `@` 导入。部署时同步规则
与共享正文，不仅复制 `style.md`。拆文件不减少加载总量，也不证明行为等价；safe mode
等加载限制仍适用，实际会话遵循需单独验证。

### Hooks（自动执行）

| Hook | 触发时机 | 功能 |
| :--- | :--- | :--- |
| 协议注入 | 每次用户消息；压缩后会话重建 | 注入简要规则，对抗长对话中的指令衰减与压缩后的约束丢失 |
| 工具前置检查 | 部分工具调用前 | 保留输入，检查任务包引用、项目外写目标及 general-purpose 代理启动；提醒 cwd 差异，不自动换目录；辅助上下文不批准调用 |
| 逻辑富化 | Read/Grep/Glob 执行前 | 直读逻辑索引提供调用关系；经 IPC 协调相关扫描作业但不等待完成，在可用时报告观察到的作业新鲜度。`Read` 声明了可用 `limit` 时正文收窄到与该区段重叠的符号；其他工具及不可用的声明仍按文件级概览回答 |
| 脏文件追踪 | Edit/Write 执行后 | 经 IPC 向 daemon 提交被修改路径的后台增量扫描；失败输出诊断并跳过提交，不回退到本地脏文件队列 |
| 文件自动批准 | Edit / Write / Read / Grep / Glob 需要权限决定时 | 仅对指定的项目辅助文件、已安装工具的读取及本机登记的只读目录按设置代为确认。未匹配时交给宿主，不等同于拒绝。 |
| 生命周期管理 | 会话启动/结束、上下文压缩前 | 重新生成项目树快照和语言指令文件；触发全量结构扫描以刷新符号行号和调用图；会话启动时幂等拉起常驻 daemon（已运行实例不受影响；可用 `REMY_DAEMON_AUTOSTART` 关闭）；记录会话根锚点，cwd 漂移时保持 `.claude/` 工件位置不变 |
| 子代理语言注入 | 子代理启动时 | 向每个子代理的上下文注入配置的响应语言指令 |
| CWD 防护 | 工作目录变化时 | cwd 偏离锚定会话根时向用户发终端提醒；工件写入始终锚定会话根 |
| 文档注入 | 按需触发 | 将项目树、逻辑索引和时间线引用注入 `CLAUDE.md` |

自动刷新项目树最多展示两层，`/remy-tree` 按项目深度规则展开。三份生成视图各自限制在 120,000 个 UTF-16 代码单元内（含换行），超限时按完整条目省略并提示。时间线先按配置过滤再限长，完整历史和索引仍可单独查询。

富化对声明了可用 `limit` 的 `Read` 回答与该区段重叠符号的邻域，其余请求仍按文件级概览回答。这里的区段指工具请求声明的范围，不是宿主实际读取的范围：声明不可用、索引跨度未知、文件内存在任何定义冲突、边 caller 无法对应任何符号，或重叠名称超过 32 个，都回退到文件级概览并说明原因。可用区段但没有已解析邻居时保留自身说明，不改用其他符号的关系，也不使用 imports 回退——后者只留给原始两方向关系为空的文件。完整 `additionalContext`（包括包装、范围摘要、新鲜度观测和省略说明）限制为 4,000 个 Unicode 标量字符。原项目规模档位、每方向条目上限及签名前缀上限保留；imports 回退采用相同展示上限，但不限制相关作业协调。稳定索引顺序不是任务相关性排名。

关系保留索引证据类别，包括混合、缺失与未知证据；合成关系的 `via` 提示可省略，但须明示。这些标签用于定位，不是源码或运行时实证。截断结果不承诺完整邻居列表；过长标识被省略，不输出貌似可用的半截路径。

关系正文在作业协调之后从一个 SQLite 快照读取。IPC 新鲜度只描述本次请求观察到的相关文件，不代表 daemon 全部作业，也不与正文共享原子快照。初始 daemon 连接失败时仍尝试正文，连接后的错误保持诊断与无输出路径。输出只携带上下文：hook 不声明权限决策，宿主对该次读取保持自己的权限流程。enrich 只为落在请求 `cwd` 之内的目标产出输出，而该范围内宿主本就不提示。正文和新鲜度均为空时不输出。

### MCP 服务器 [📖](remy-src/MCP_README_zh.md)

`remy-index` MCP 服务器通过 Model Context Protocol 暴露 13 个查询 tool，使 Claude 可直接访问代码智能图，无需启动子进程：

| Tool | 用途 |
| :--- | :--- |
| `query_symbol` | 按名称查找符号定义 — 位置、类型、签名、层 |
| `query_symbol_summary` | 获取符号级摘要和文档字符串 |
| `query_file_summary` | 获取文件级语义摘要（角色、关键符号、所属层） |
| `query_callers` | BFS 上游调用者（支持 `include_ambiguous` 和 `static_only`） |
| `query_callees` | BFS 下游被调用者 |
| `query_impact` | 完整影响分析（等价于 `impact.py` CLI） |
| `query_patterns` | 查询事件/回调注册关系 |
| `query_search` | 结构化符号搜索，支持all/any/phrase匹配、语言/类型/路径过滤和编辑距离回退 |
| `query_flow` | 通过双向 BFS 查找命名符号间的调用路径 |
| `query_cluster_summary` | 单/全集群的语义摘要（short / full）与元数据 |
| `query_cluster_files` | 列出指定 cluster 的成员文件（含 layer），可选附短摘要 |
| `query_navigate` | 按自然语言意图跨 cluster → file → symbol 排序，含相关性评分 |
| `query_dependencies` | 文件级导入/包含关系（up/down/both）——调用图不表达的纯导入依赖 |

服务器在 **MCP 进程启动时计算共享索引新鲜度警告**：比较存储的 `source_commit` 与 git HEAD，提交相同时检查已跟踪脏文件数量，无法比较提交时使用 struct_hash 抽样。警告在进程生命周期内复用，不逐查询重算；以 `Error:` 开头的结果不附此前缀，原样返回。无警告不证明索引当前一致，启动后的源码修改也不会自动产生新警告。

安装时自动注册到 `~/.claude.json`，Claude Code 会话启动时自动拉起。查询使用以读写标志打开的短生命周期 SQLite 连接并设置 WAL；普通事实、图和搜索查询不写入索引记录。`query_navigate` 命中可解析缓存时直接返回；缓存未命中且有候选和已配置 API key 时，可能把意图及候选索引信息发送给配置的模型服务。无 key 时使用启发式。可解析且非空的模型排名会尝试写入 `judge_cache`；写入失败不证明排名已保存。通过 `remy-cc config` 的“MCP 服务器”分组及共享模型服务配置设置参数。

上下文注入系统固定渲染 **MCP Minimal 模式**，不检查 MCP 连接状态：文件/符号/集群统计、数据库 `meta.last_updated` 记录的索引时间（缺失时为 `Unknown`，不是视图生成时间），随后展示含 `label (name)` 定位信息、当前可用 short 摘要或本地化占位符的集群地图。地图之后是 `query_symbol` / `query_search` / `query_dependencies` 短入口，仅适用于已连接 MCP 的会话。详细查询指引与副作用边界由服务器 instructions 和工具 description 承担；索引摘要及推断关系用于定位，核实实现仍需读取源码。没有测量时，不承诺上下文大小、token 节省或模型行为收益。

### Skills（手动调用）

标记为 `disable-model-invocation: true` 的 Skills 必须手动调用。每个 Skill 定义了输入、输出和停止条件。

代码任务策略由目标、契约和责任决定，不由二级分级控制。`/remy-plan` 保留七阶段、五类检查、五表和原审计/留档 JSON；按需任务注记不替代可见确认，也不授予权限。`/remy-patch` 保留恢复材料和行为决定日志；测试生成区分现状刻画与要求符合性，以及缺失行为失败与环境失败。

| 命令 | 功能 | 文档（链接） |
| :--- | :--- | :--- |
| `/remy-plan` | 在编写代码前深度分析并制定方案——五表审计含假设清单、场景探测和验证计划 | [📖](skills/remy-plan/README_zh.md) |
| `/remy-patch` | 带依赖追踪、发现检查点和决策日志的代码修改 | [📖](skills/remy-patch/README_zh.md) |
| `/remy-inspect` | 多角度缺陷预判 + 测试执行 + 语义质量审计（支持 low/medium/high 级别） | [📖](skills/remy-inspect/README_zh.md) |
| `/remy-testgen` | 生成持久化单元测试——后补测试（默认）或 TDD 模式，支持多角度 Agent 分析 | [📖](skills/remy-testgen/README_zh.md) |
| `/remy-secure` | 面向分支变更的安全审查——正则预扫描 + 并行分类 Agent + 误报过滤 | [📖](skills/remy-secure/README_zh.md) |
| `/remy-changelog` | 生成结构化变更日志，记录修改内容和影响 | [📖](skills/remy-changelog/README_zh.md) |
| `/remy-audit` | 验证计划、变更日志与实际代码之间的一致性 | [📖](skills/remy-audit/README_zh.md) |
| `/remy-milestone` | 生成历史报告并更新项目时间线 | [📖](skills/remy-milestone/README_zh.md) |
| `/remy-index` | 解析源代码，生成语义摘要和调用图数据 | [📖](skills/remy-index/README_zh.md) |
| `/remy-lookup` | 显示当前逻辑索引 | [📖](skills/remy-lookup/README_zh.md) |
| `/remy-tree` | 重新生成项目目录快照 | [📖](skills/remy-tree/README_zh.md) |
| `/remy-debug` | 仅诊断的调试技能 | [📖](skills/remy-debug/README_zh.md) |
| `/remy-reposcout` | 在沙盒临时目录中检查 GitHub 仓库 | [📖](skills/remy-reposcout/README_zh.md) |
| `/remy-insight` | 多智能体仓库深度分析——支持全局、聚焦和对照模式，可配置分析深度 | [📖](skills/remy-insight/README_zh.md) |
| `/remy-ci` | CI/CD 失败日志分析——编译、链接、测试、sanitizer、QEMU、风格、静态分析、构建配置 | [📖](skills/remy-ci/README_zh.md) |

### 共享输出标记

影响判断的陈述使用 `[✓]`、`[~]`、`[?]`、`[×]`，需要区分已有依据时可写为 `[~｜源码+实测]`。问题主类仍为文字 `[事实问题]`、`[用户决定]`；当前只读查证或实验验证方式仅在有助于区分时附加，表格已有方法列时不重复。plan、debug、CI 诊断及 insight 报告使用这套共享语义。insight 新 finding schema 使用 `evidence_state`；旧 JSON 可以重渲染，但保留未按新规则复核的说明，不把数字评分转为已验证。

### 权限与访问

`remy-cc config` 编辑用户默认值，`remy-cc config --path <项目根目录>` 编辑项目设置。在「权限与访问」先查看谁会要求确认。项目模式下可用「读取源码」「修改项目外文件」「更新目录树」三个示例试算，也可输入自己的路径。全局布尔值使用开关，项目可选择继承、开启或关闭；在此组里任一来源关闭都有效，项目不能覆盖用户或环境的关闭设置。文件自动批准总开关关闭时，所有类别和额外目录都暂停。普通开关需要保存；侧栏开关与额外目录各自单独保存，重置普通参数不更改它们。

- 「让 Remy 代为确认部分文件操作」是总开关（`REMY_PERMISSION_GATE`）。展开「选择可代为确认的操作」可分别设置以下两类。总开关只管 Remy 自动批准，不关闭越界写入确认、代理确认或任务包检查。关闭不保证弹窗，开启也不保证宿主放行。
- `REMY_PERMISSION_ARTIFACTS`：仅匹配列出的项目工件，不再按 `temp_` 前缀自动批准。`.claude/temp_task/` 只为 JSON 和 `.active_packet` 提供写入例外，不用来存脚本。系统临时目录、任意项目记忆不再整类自动批准。
- `REMY_PERMISSION_SUITE_READ`：只读用户 `.claude` 下的 `skills/`、`hooks/`、`output-styles/`。

`plans/` 只是普通目录，名称和 Markdown 扩展名都不构成授权。旧预览的 `REMY_PERMISSION_PLANS` 已不参与判断；宿主已有的独立规则不受影响。

「Remy 会怎么处理这个文件？」使用已保存的设置模拟 Remy 的文件路径判断，相对路径以页面指定项目为准。不会运行工具，不模拟任务包、原生权限、插件或 Shell，也不是操作系统沙箱。实际钩子优先使用宿主的 `CLAUDE_PROJECT_DIR`，其次为会话锚点，均缺失时仅使用事件工作目录。相对工具参数始终相对事件工作目录解析。

#### 哪些项目能读取这个目录？

| 需求 | 在哪里操作 | 影响 |
| --- | --- | --- |
| 让多个项目查阅公共 SDK | 全局 → 公共只读目录 → 添加公共目录 | 适用于此用户的所有现有及未来项目，默认列表为空 |
| 单个项目不继承公共目录 | 项目 → 公共只读目录 → 仅此项目停用 | 不改变其他项目。可恢复继承；移除后重新添加同一路径仍记住停用选择 |
| 只给当前项目额外资料 | 项目 → 只在此项目中读取 | 只在本机登记，不向项目配置写入授权 |
| 查看或撤销已有项目授权 | 全局 → 项目专属授权 → 展开项目 → 撤销 | 仅撤销所选条目，不删除文件；项目已移动也可撤销旧登记 |

目录授权只让 Remy 对 `Read/Grep/Glob` 请求提供自动批准，不授予写入权限，也不替代操作系统隔离。实际请求须由宿主提供匹配的 `CLAUDE_PROJECT_DIR`。只添加可整体共享且没有敏感文件的本地目录，目录搜索不做逐文件隔离。只接受现有的本地绝对目录，不接受根目录、主目录、链接重定向和互相包含的公共目录。公共与项目专属授权独立：停用公共目录不撤销单独登记的授权，撤销项目授权也不阻止其他规则批准读取。用项目页面的路径检查查看匹配来源。

目录变更单独确认并立即保存。公共授权保存在 `<Remy 根>/policies/shared.json`，项目专属授权与停用选择保存在 `<Remy 根>/policies/projects/<项目规范路径摘要>.json`。Remy 根默认是 `~/.remy-cc`，自定义安装使用绝对路径 `REMY_CC_HOME`；请让宿主、安装器和后台服务使用同一组目录变量。公共列表和每个项目的专属列表分别最多 32 项。移动项目后需在新位置重新登记。

普通重置保留权限开关、目录授权和侧栏注册。恢复项目继承只移除明确选择的覆盖项；过期页面不能覆盖较新的配置。遇到冲突时先保留草稿并刷新核对。不要将用户配置目录当作项目配置目标。

全新安装不再写入整工具 `allow`，仅加入模板中限定的套件规则。重装与升级保留原生规则，不补回撤销项，也不会清掉旧版曾授予的整工具权限。检查原生授权请使用宿主权限设置。安装器仍会拒绝覆盖已修改的受管代码或失去归属的钩子注册。

### 开发与测试

固定版本的开发依赖、本地验证命令、解析器后端覆盖范围和持续集成范围见 [docs/TESTING_zh.md](docs/TESTING_zh.md)。

#### 第三方测试样本

`tests/fixtures/tee_canary/`包含取自[OpenTrustee tee_tee_os_framework](https://gitee.com/openharmony-sig/tee_tee_os_framework)提交`b11ffb19d83da42047cc0b5cbfbbfb95ba3304f4`的最小源码样本。

该样本只用于离线解析器和调用图回归测试。它继续适用MulanPSL-2.0，不属于Remy的MIT许可证授权范围。样本目录保存了许可证副本、源码版本和各文件的Git blob SHA。

### 开发循环

一次完整的开发循环按以下顺序进行。并非每次修改都需要全部步骤——根据任务复杂度选择。

0. **`/remy-index`**（**初始化**）：为项目生成语义代码索引（需要安装时配置的 LLM API）。在第一次全量扫描后，后续调用此指令会增量更新索引。（[文档](skills/remy-index/README_zh.md)）
1. **`/remy-plan`** — 审查架构风险，消除歧义，五表审计含验证计划，输出任务包。（[文档](skills/remy-plan/README_zh.md)）
2. **`/remy-patch [任务包]`** — 带依赖追踪的代码修改。可选使用任务包作为变更约束。（[文档](skills/remy-patch/README_zh.md)）
3. **`/remy-testgen`** — 生成单元测试。默认后补测试模式，也可选 TDD 模式（从计划任务包生成红色测试骨架）。（[文档](skills/remy-testgen/README_zh.md)）
4. **`/remy-inspect`** — 多角度缺陷预判、测试执行、分支覆盖率、语义质量审计。支持努力级别。（[文档](skills/remy-inspect/README_zh.md)）
5. **`/remy-changelog`** — 生成结构化变更日志，记录变更内容和原因。（[文档](skills/remy-changelog/README_zh.md)）
6. **`/rewind`** — （Claude Code 内置命令）将对话上下文回退到修改前的检查点，消除实现偏见。
7. **`/remy-audit [日志] [任务包]`** — 校验计划、变更日志与代码之间的一致性。（[文档](skills/remy-audit/README_zh.md)）
8. **`bash (git commit)`** — 提交已验证的变更。
9. **`/remy-milestone`** — 记录历史报告并更新项目时间线。（[文档](skills/remy-milestone/README_zh.md)）
10. **`/remy-tree`**（可选） — 如文件结构发生变化，刷新项目树快照。一般情况下，hooks 会自动更新和注入，无需手动调用。（[文档](skills/remy-tree/README_zh.md)）

对于小型、低风险的变更，可跳过步骤 3–6。

> [!NOTE]
> **计划 → 修改 → 审计 与 三方校验**
>
> 三个 Skills 通过 `.claude/temp_task/` 目录下的 JSON 任务包串联：
>```
>/remy-plan                          → 写入任务包
>  └→ /remy-patch <任务包>           → 以任务包作为变更边界
>        └→ /remy-audit <日志> <任务包> → 三方校验（计划 vs. 日志 vs. 代码）
>```
> 每个步骤相互独立。跳过 `/remy-plan` 会移除对 `/remy-patch` 的边界约束，并使 `/remy-audit` 退化为两方校验（仅日志 vs. 代码）。

> [!NOTE]
> **TDD（红绿重构）vs. 后补测试**
>
> `/remy-testgen` 支持两种工作流，取决于测试相对于实现代码的编写时机：
>```
> TDD 工作流 (--tdd)：
>   /remy-plan → /remy-testgen --tdd <任务包> → /remy-patch <任务包> → /remy-inspect
>   （规划 → 红色测试 → 绿色实现 → 验证）
>
> 后补测试工作流（默认）：
>   /remy-plan → /remy-patch <任务包> → /remy-testgen → /remy-inspect
>   （规划 → 实现 → 生成测试 → 验证）
>```
> TDD 模式从接口规约（计划任务包或桩函数）生成预期失败的测试骨架，并输出任务包供 `/remy-patch` 消费。后补模式读取已有实现代码，生成验证当前行为的测试。两种模式均支持 effort 分级（low/medium/high）和可配置的覆盖率阈值。

> [!NOTE]
> **仓库分析工作流**
>
> 使用 `/remy-insight` 分析外部仓库：
>```
> 1. 克隆仓库（手动克隆，或先用 /remy-reposcout 评估）
> 2. cd 进入仓库目录，启动 Claude Code
> 3. /init                → 生成 CLAUDE.md
> 4. /remy-index          → 生成 logic_index.db（需要 LLM API）
> 5. /clear               → 刷新注入的上下文
> 6. /remy-insight [模式] → 执行分析（global | focus <主题> | compare <文档>）
>```
> `/remy-reposcout` 在克隆前进行浅层元数据评估。`/remy-insight` 在索引完成后进行深度语义分析。

---

## 🚀 快速开始

### 环境要求

| 要求 | 用途 |
| :--- | :--- |
| Claude Code CLI ≥ 2.1.139 | 事件 Hooks 和 Skill 调用 |
| Python 3.10+ | Hook 脚本、技能与被委派的 config/summary 命令（运行前置，非安装前置） |
| OpenAI 兼容的 LLM API | `/remy-index` 的语义摘要生成 |
| Conda 或 Mamba（可选） | 按项目环境指令使用，不由全局钩子自动初始化 |
| `gh` CLI（可选） | `/remy-reposcout` 和 `/remy-ci` GitHub Actions 模式依赖 |
| tree-sitter Python 包（可选） | C/C++/TypeScript 的高精度解析与调用图提取；Rust 解析必需该依赖（无回退） |

语言通过`~/.claude/remy-config.json`中的`REMY_LANG`或`remy-cc config`设置。

### 安装插件

Remy 支持一键安装脚本：

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/MyPeacefulValentine/Remy-CC/main/install.sh | sh

# Windows (PowerShell)
irm https://raw.githubusercontent.com/MyPeacefulValentine/Remy-CC/main/install.ps1 | iex
```

或者从[发布页](https://github.com/MyPeacefulValentine/Remy-CC/releases/latest)下载对应平台的资产，比对 `.sha256` 伴随文件后直接运行二进制：

```bash
remy-cc install                  # 默认英文
remy-cc install --lang zh-CN     # 简体中文
```

源码构建同理：`cargo build --release --manifest-path remy-cc/Cargo.toml`，然后运行 `remy-cc/target/release/remy-cc install`。使用本地引导脚本时，可运行 `sh install.sh --with-session-sidebar` 或 `./install.ps1 -WithSessionSidebar` 在安装时启用侧栏（需要 2.4.0 及以上发行版）。

安装器执行以下操作：
- 将嵌入的 Claude Code 工件（hooks、skills、output styles、根协议文件与被委派的 Python CLI）部署到 `~/.claude/`，并把二进制自身拷贝到 `~/.remy-cc/bin/`
- 在 v4 manifest（`~/.remy-cc/install/manifest.json`）中以根标识（`claude` 或 `remy`）、根内相对路径和 SHA-256 记录每个受管理文件；`artifact_sha256` 为可选元数据，未提供时为 `null`，不能据此推断下载校验结果
- 就地迁移 install.py 时代（v3）的安装：旧 manifest 只读取一次作为迁移输入，过时文件（含已退役的 Python shim）按 manifest 差集删除，提交后删除 v3 manifest
- 以二进制绝对路径注册 `hook dirty` 与 `hook enrich`，并将 remy-index MCP 服务器注册到 `~/.claude.json`
- 将受管理的钩子、权限和缺少的默认值合并到 `~/.claude/settings.json`，只有主动启用侧栏才注册其加载目录。
- 幂等重跑语义：无 journal，恢复方向向前——任意中断后重跑安装器收敛到同一状态
- 交互模式询问语言与 PATH 注册，API 配置指向 `remy-cc config`；`--non-interactive` 跳过询问并回落已部署配置

**从 v1.x 安装（2.0 之前，install.py 时代）升级：** 预检发现不属于本安装器的文件时（旧安装器的部署物，或与受管理路径同名的用户自建文件），安装器会列出全部冲突路径而不是直接覆盖。若旧安装清单（`~/.claude/.installer_manifest.json`）存在且可解析，会先询问是否清理旧安装：与旧记录逐字节一致的文件被删除（引用被删脚本的 `settings.json` 失效 hook 条目一并移除），无法核验的条目保留并列报，旧清单改名为 `.bak`。剩余冲突可选择备份为 `.bak` 后覆盖——每一步均为 `[y/N]` 提问且默认拒绝；拒绝即打印完整清单与检查指引后退出，不修改任何文件。非交互运行不会修改冲突文件：仅列报后退出。

普通卸载保留本机目录授权；在同一根目录重装时，已有授权可能重新生效。`--purge-state` 会删除整个 Remy 状态根（包括策略、日志及其他引擎状态）。请先核对 `REMY_CC_HOME` 为专用目录，项目索引应放在其外。

### 会话导航侧栏（预览，默认关闭）

从 2.4.0 起，Remy 在 `~/.remy-cc/mods/session-sidebar` 部署[会话导航组件](mods/session-sidebar/README_zh.md)，**默认不注册**。首次安装可用 `remy-cc install --with-session-sidebar`，已安装的用户可以使用全局 `remy-cc config` 开关，或运行：

```bash
remy-cc sidebar status
remy-cc sidebar enable
remy-cc sidebar disable
```

切换后重启 Claude Code。在支持 mod 的全屏终端中打开“请求导航”，可浏览当前分支最近一次压缩后的请求并点击定位。组件打开时和打开期间刷新时读取本地当前会话文件，不向模型发送历史，不另建历史缓存。安装器绑定探测到的 Python 3.10+ 解释器和安装语言。开发版实屏对照使用 Claude Code 2.1.352；套件最低版本不代表侧栏的兼容下限。

启用时向用户配置的 `env.CLAUDE_CODE_PLUGIN_DIRS` 追加受管理路径；关闭或卸载只移除认领的条目，重装和升级保留已启用状态。若已有同名个人版，可继续使用原版，或自行移除其注册后再启用随包版本，不要同时加载。`status` 报告安装及注册状态，不代表当前终端已实际加载。

### 二进制命令面

自 v2.0.0 起 `remy-cc` 二进制是唯一安装器（`install.py` 已退役）；引导脚本下载发布资产、强制校验 sha256 后调用它完成安装：

| 二进制命令 | 说明 |
| :--- | :--- |
| `remy-cc sidebar status\|enable\|disable` | 查看或切换全局会话导航侧栏的注册，返回 JSON。 |
| `remy-cc install [--lang en\|zh-CN] [--non-interactive] [--with-session-sidebar]` | 幂等自安装：部署嵌入的 Claude Code 工件与二进制自身、合并 settings、注册 MCP，并把 v3 manifest 迁移到 v4 契约（schema 4、Rust 单 owner、`artifact_sha256`、无 `hook_mode`） |
| `remy-cc update` | 从最新 GitHub Release 更新。必须通过 SHA-256 校验；gh CLI 可用时尝试验证构建来源。已校验的新版安装器从临时目录运行，先检查文件冲突，再替换已安装内容。后台服务原本在运行时，仅在安装成功后重启。 |
| `remy-cc sync-language` | 从已安装程序读取已保存的用户语言，在安装锁内同步技能描述、语言指令、侧栏运行配置及文件清单。全局界面切换语言时自动调用。 |
| `remy-cc verify` / `remy-cc uninstall [--yes] [--purge-state]` | v4 manifest 哈希对账与按 manifest 精确卸载（默认保留项目数据、用户 settings 条目与引擎状态） |
| `remy-cc restart` / `remy-cc logs [--tail N] [--follow]` | systemctl 语义的 daemon 重启（未运行时等于 start）；daemon 日志读取 |
| `remy-cc summary-rebuild\|summary-audit\|summary-vacuum` | 委派部署侧 Python CLI 执行（Python 3.10+ 为运行前置） |

v2.4.0 自带的更新器会先替换二进制，再运行新版安装器。从 v2.4.0 首次迁移到采用新顺序的版本时，请用发行版引导脚本，或直接从已校验的新版二进制运行 `install --non-interactive`，不要先手工替换已安装的程序。如果后台服务原本在运行，安装成功后执行 `remy-cc restart`。

若 `install` 或新版 `update` 返回 `3`，表示程序已部署，但后续配置未完成。先检查报错文件并保留本地修改，再用已安装程序执行 `remy-cc install --non-interactive`。如后台服务先前在运行，执行 `remy-cc restart`，再执行 `remy-cc verify`。验证包含 MCP 注册命令与参数；同版本 `update` 不会执行修复。详见[2.4.1 发行说明](docs/releases/v2.4.1.md)。

### 命令与配置

安装完成后，`remy-cc` 命令在系统全局可用：

| 命令 | 说明 |
| :--- | :--- |
| `remy-cc config` | 打开 daemon 托管的用户配置编辑器，编辑`~/.claude/remy-config.json`：按需启动 daemon，打印页面 URL（仅终端下另开浏览器），重复调用返回同一运行中页面（幂等）。托管 UI 子进程随 daemon 停止而退出（stdin EOF 生命周期）；`REMY_CONFIG_UI_IDLE_TIMEOUT`（秒，默认 0=永不；正值低于 15 时提升到该下限）可选启用空闲退出 |
| `remy-cc config --path <路径>` | 同上，打开项目配置编辑器，编辑`<路径>/.claude/remy-config.json`；与运行中编辑器的 mode/target 不同时报告冲突 |
| `remy-cc start\|stop\|restart\|status [--json]` | 控制常驻 daemon；`status --json` 报告作业、扫描器 provider 状态（`desired`/`published`/`diagnostic`）与托管配置 UI 实例（`ui`：pid/port/mode/target，不含 token，无实例时为 `null`） |
| `remy-cc logs [--tail N] [--follow]` | 读取 daemon 日志 |
| `remy-cc scan --root <目录> --db <路径> [...]` | 扫描源码树生成逻辑索引数据库 |
| `remy-cc -V` | 显示二进制版本 |

rust 扫描器是唯一的生产 provider。daemon 启动时，状态库若无已发布的 rust 行——全新库或携带历史 python 行——会触发两级探针（版本握手 + 内嵌微语料扫描）；只有验证通过的二进制才会发布，实际发布会对每个已注册项目提交一个后台全量重扫作业。验证失败不发布任何 provider，并在 `remy-cc status --json` 中给出诊断。

设置页管理 Remy 参数、随包侧栏、公共及项目专属只读目录。宿主凭据与原生权限仍由 Claude Code 管理。

---

## 🔗 友情链接

感谢 **[LINUX DO](https://linux.do/)** 社区朋友们的支持与反馈。
