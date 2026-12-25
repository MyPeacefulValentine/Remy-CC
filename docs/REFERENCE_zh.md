# Remy 技术参考

[首页](../README_zh.md) · [用户指南](GUIDE_zh.md) · [技术参考](REFERENCE_zh.md) · [测试](TESTING_zh.md) · [English](REFERENCE.md)

## 命令

| 二进制命令 | 说明 |
| :--- | :--- |
| `remy-cc sidebar status\|enable\|disable` | 查看或切换全局会话导航侧栏的注册，返回 JSON。 |
| `remy-cc install [--lang en\|zh-CN] [--non-interactive] [--with-session-sidebar]` | 幂等自安装：部署嵌入的 Claude Code 工件与二进制自身、合并 settings、注册 MCP，并把 v3 manifest 迁移到 v4 契约（schema 4、Rust 单 owner、`artifact_sha256`、无 `hook_mode`） |
| `remy-cc update` | 从最新 GitHub Release 更新。必须通过 SHA-256 校验；gh CLI 可用时尝试验证构建来源。已校验的新版安装器从临时目录运行，先检查文件冲突，再替换已安装内容。后台服务原本在运行时，仅在安装成功后重启。 |
| `remy-cc sync-language` | 从已安装程序读取已保存的用户语言，在安装锁内同步技能描述、语言指令、侧栏运行配置及文件清单。全局界面切换语言时自动调用。 |
| `remy-cc verify` / `remy-cc uninstall [--yes] [--purge-state]` | v4 manifest 哈希对账与按 manifest 精确卸载（默认保留项目数据、用户 settings 条目与引擎状态） |
| `remy-cc summary-rebuild\|summary-audit\|summary-vacuum` | 委派部署侧 Python CLI 执行（Python 3.10+ 为运行前置） |
| `remy-cc config` | 打开 daemon 托管的用户配置编辑器，编辑`~/.claude/remy-config.json`：按需启动 daemon，打印页面 URL（仅终端下另开浏览器），重复调用返回同一运行中页面（幂等）。托管 UI 子进程随 daemon 停止而退出（stdin EOF 生命周期）；`REMY_CONFIG_UI_IDLE_TIMEOUT`（秒，默认 0=永不；正值低于 15 时提升到该下限）可选启用空闲退出 |
| `remy-cc config --path <路径>` | 同上，打开项目配置编辑器，编辑`<路径>/.claude/remy-config.json`；与运行中编辑器的 mode/target 不同时报告冲突 |
| `remy-cc start\|stop\|restart\|status [--json]` | 控制常驻 daemon；`status --json` 报告作业、扫描器 provider 状态（`desired`/`published`/`diagnostic`）与托管配置 UI 实例（`ui`：pid/port/mode/target，不含 token，无实例时为 `null`） |
| `remy-cc logs [--tail N] [--follow]` | 读取 daemon 日志 |
| `remy-cc scan --root <目录> --db <路径> [...]` | 扫描源码树生成逻辑索引数据库 |
| `remy-cc -V` | 显示二进制版本 |

rust 扫描器是唯一的生产 provider。daemon 启动时，状态库若无已发布的 rust 行——全新库或携带历史 python 行——会触发两级探针（版本握手 + 内嵌微语料扫描）；只有验证通过的二进制才会发布，实际发布会对每个已注册项目提交一个后台全量重扫作业。验证失败不发布任何 provider，并在 `remy-cc status --json` 中给出诊断。

设置页管理 Remy 参数、随包侧栏、公共及项目专属只读目录。宿主凭据与原生权限仍由 Claude Code 管理。

## 模型服务参数

在 `remy-cc config` 的「LLM服务」中编辑用户默认值。发送代码前核对项目实际使用的地址，保留 TLS 校验。确认模式见[摘要设置](GUIDE_zh.md#设置索引摘要)。

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `REMY_LLM_API_KEY` | — | API密钥；只允许用户配置或进程环境 |
| `REMY_LLM_MODEL` | `deepseek-v4-flash` | 模型名称 |
| `REMY_LLM_BASE_URL` | `https://api.deepseek.com/v1/chat/completions` | API端点 |
| `REMY_LLM_MAX_WORKERS` | `8` | 并发线程数（范围：`1..64`） |
| `REMY_LLM_RETRY_LIMIT` | `8` | 重试次数（范围：`0..32`；单次重试等待不超过60秒） |
| `REMY_LLM_TIMEOUT` | `300` | 超时秒数（范围：`30..3600`） |
| `REMY_LLM_MAX_TOKENS` | `32768` | 响应Token上限（范围：`1024..1048576`） |
| `REMY_LLM_TLS_INSECURE` | `false` | 禁用LLM端点的TLS证书校验（不安全）；只允许用户配置或进程环境 |

## 工作流

根据任务选择步骤。只在本机建图可用 `remy-cc scan`。[索引技能](../skills/remy-index/README_zh.md)还可能向配置的模型服务发送源码。要按计划核对实现，请保留 `/remy-plan` 的任务包与 `/remy-changelog` 的日志供 `/remy-audit` 使用。任务包本身不授予权限。

1. **`/remy-plan`** — 区分目标、决定、证据和验收条件。五表审计包含验证计划；仅在获准、模式允许且无阻塞时写入任务包。（[文档](../skills/remy-plan/README_zh.md)）
2. **`/remy-patch [任务包]`** — 在声明范围内执行计划或证据任务包，并检查新鲜度、恢复和验收。独立需求仍受用户批准范围约束。（[文档](../skills/remy-patch/README_zh.md)）
3. **`/remy-testgen`** — 生成单元测试。默认后补测试模式，也可选 TDD 模式（从计划任务包生成红色测试骨架）。（[文档](../skills/remy-testgen/README_zh.md)）
4. **`/remy-inspect`** — 多角度缺陷预判、测试执行、分支覆盖率、语义质量审计。支持努力级别。（[文档](../skills/remy-inspect/README_zh.md)）
5. **`/remy-changelog`** — 生成结构化变更日志，记录变更内容和原因。（[文档](../skills/remy-changelog/README_zh.md)）
6. **`/rewind`** — （Claude Code 内置命令）将对话上下文回退到修改前的检查点，再进行独立审查。
7. **`/remy-audit [日志] [任务包]`** — 校验计划、变更日志与代码之间的一致性。（[文档](../skills/remy-audit/README_zh.md)）
8. **`git commit`** — 提交已验证的变更。
9. **`/remy-milestone`** — 记录历史报告并更新项目时间线。（[文档](../skills/remy-milestone/README_zh.md)）
10. **`/remy-tree`**（可选） — 如文件结构发生变化，刷新项目树快照。一般情况下，hooks 会自动更新和注入，无需手动调用。（[文档](../skills/remy-tree/README_zh.md)）

没有计划任务包时，`/remy-audit` 只核对日志与代码。用户指定的修改范围和授权要求仍然适用。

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
> 4. /remy-index          → 生成 logic_index.db（模型摘要需要 API 密钥）
> 5. /clear               → 刷新注入的上下文
> 6. /remy-insight [模式] → 执行分析（global | focus <主题> | compare <文档>）
>```
> `/remy-reposcout` 在克隆前进行浅层元数据评估。`/remy-insight` 在索引完成后进行深度语义分析。

## Skills（手动调用）

标记为 `disable-model-invocation: true` 的 Skills 必须手动调用。每个 Skill 定义了输入、输出和停止条件。

代码任务策略由目标、契约和责任决定，不由二级分级控制。`/remy-plan` 保留七阶段、五类检查、五表和原审计/留档 JSON；按需任务注记不替代可见确认，也不授予权限。`/remy-patch` 保留恢复材料和行为决定日志；测试生成区分现状刻画与要求符合性，以及缺失行为失败与环境失败。

| 命令 | 功能 | 文档（链接） |
| :--- | :--- | :--- |
| `/remy-plan` | 在编写代码前区分目标、决定、证据和验收——完成五表审计并准备结构化执行任务包 | [📖](../skills/remy-plan/README_zh.md) |
| `/remy-patch` | 在声明范围内执行计划或证据任务包，并检查新鲜度、恢复和验收 | [📖](../skills/remy-patch/README_zh.md) |
| `/remy-inspect` | 修改后代码检视：有证据范围的缺陷候选、可选临时探针和测试质量审计 | [📖](../skills/remy-inspect/README_zh.md) |
| `/remy-testgen` | 生成持久化单元测试——后补测试（默认）或 TDD 模式，支持多角度 Agent 分析 | [📖](../skills/remy-testgen/README_zh.md) |
| `/remy-secure` | 面向分支变更的安全审查——正则预扫描 + 并行分类 Agent + 误报过滤 | [📖](../skills/remy-secure/README_zh.md) |
| `/remy-changelog` | 生成临时审计输入，区分已确认决定、提案和已执行检查 | [📖](../skills/remy-changelog/README_zh.md) |
| `/remy-audit` | 进行有证据范围的意图、日志和代码校验；状态只描述检查范围 | [📖](../skills/remy-audit/README_zh.md) |
| `/remy-milestone` | 为长期任务或跨会话工作记录历史决定和进展 | [📖](../skills/remy-milestone/README_zh.md) |
| `/remy-index` | 解析源代码，生成语义摘要和调用图数据 | [📖](../skills/remy-index/README_zh.md) |
| `/remy-lookup` | 查看已保存的索引概览，不重新扫描 | [📖](../skills/remy-lookup/README_zh.md) |
| `/remy-tree` | 重新生成项目目录快照 | [📖](../skills/remy-tree/README_zh.md) |
| `/remy-debug` | 仅诊断的调试技能 | [📖](../skills/remy-debug/README_zh.md) |
| `/remy-reposcout` | 在沙盒临时目录中检查 GitHub 仓库 | [📖](../skills/remy-reposcout/README_zh.md) |
| `/remy-insight` | 多智能体仓库深度分析——支持全局、聚焦和对照模式，可配置分析深度 | [📖](../skills/remy-insight/README_zh.md) |
| `/remy-ci` | CI/CD 失败日志分析——编译、链接、测试、sanitizer、QEMU、风格、静态分析、构建配置 | [📖](../skills/remy-ci/README_zh.md) |

## 共享输出标记

影响判断的陈述使用 `[✓]`、`[~]`、`[?]`、`[×]`，需要区分已有依据时可写为 `[~｜源码+实测]`。问题主类仍为文字 `[事实问题]`、`[用户决定]`；当前只读查证或实验验证方式仅在有助于区分时附加，表格已有方法列时不重复。plan、debug、CI 诊断及 insight 报告使用这套共享语义。insight 新 finding schema 使用 `evidence_state`；旧 JSON 可以重渲染，但保留未按新规则复核的说明，不把数字评分转为已验证。

## 运行架构

`remy-cc scan` 在本机为 Python、C/C++、TypeScript 和 Rust 建立索引。正式扫描器编入 Rust 二进制；随包扫描器不依赖 Python tree-sitter 包。Python 摘要阶段仍使用语言解析器提取待处理片段，其中 Rust 片段需要 Python 的 Rust 语法包。`struct_scan.py` 仅作开发和对照工具。后台服务调度扫描任务并托管配置页，钩子与 MCP 服务器共享项目 SQLite 索引。`/remy-reposcout` 和 `/remy-ci` 的 GitHub Actions 模式需要 `gh`。环境激活遵循项目指令。

`/remy-patch` 按任务包约束修改范围。工具前置检查只核对部分证据引用，不执行逐文件授权白名单。原生 Markdown 计划不会自动转换为任务包。

## Prompts（静态规则）

| 文件 | 内容 |
| :--- | :--- |
| `CLAUDE.md` | 协议入口。引用共享指令并声明调查边界 |
| `style.md` | 共享授权、四种证据状态符号、主张范围及现状文档更新规则 |
| `rules/communication.md` | 表达类别、点名词限制及引用和技术语境例外 |
| `rules/reasoning-and-decisions.md` | 结构化问前观察、推理检查及独立验收边界 |
| `tools_ref.md` | 技术执行参考。文件操作流程、Git 工作流、文档同步规则、GitHub CLI 约束 |
| `output-styles/system-architect.md` | 按任务范围组织工程解释和审查；在完整系统提示中保留内置编码指导 |

仓内 `rules/` 是安装输入，不是当前工作区的自动加载目录。重新构建的安装器将文件
部署到 `~/.claude/rules/`，由原生机制无条件加载，不另加 `@` 导入。部署时同步规则
与共享正文，不仅复制 `style.md`。拆文件不减少加载总量，也不证明行为等价；safe mode
等加载限制仍适用，实际会话遵循需单独验证。

## Hooks（自动执行）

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

关系正文在作业协调之后从一个 SQLite 快照读取。IPC 新鲜度只描述本次请求观察到的相关文件，不代表 daemon 全部作业，也不与正文共享原子快照。初始 daemon 连接失败时仍尝试正文，连接后的错误保持诊断与无输出路径。输出只携带上下文：hook 不声明权限决策，宿主对该次读取保持自己的权限流程。enrich 只为落在请求 `cwd` 之内的目标产出输出。正文和新鲜度均为空时不输出。

## MCP 查询

[查找调用者与导入者](../remy-src/MCP_README_zh.md) · [13 个工具的参数](MCP_TOOLS_zh.md) · [服务实现与新鲜度检查](MCP_DEVELOPMENT_zh.md)

MCP 服务查询项目索引。概览文件存在不代表会话已连接。用 `remy-cc verify` 检查注册，在「MCP查询」分组设置查询参数。使用 `query_navigate` 前请核对[模型请求与缓存条件](MCP_TOOLS_zh.md#query_navigate)。

## 开发与测试

固定版本的开发依赖、本地验证命令、解析器后端覆盖范围和持续集成范围见 [docs/TESTING_zh.md](TESTING_zh.md)。

### 第三方测试样本

`tests/fixtures/tee_canary/`包含取自[OpenTrustee tee_tee_os_framework](https://gitee.com/openharmony-sig/tee_tee_os_framework)提交`b11ffb19d83da42047cc0b5cbfbbfb95ba3304f4`的最小源码样本。

该样本只用于离线解析器和调用图回归测试。它继续适用MulanPSL-2.0，不属于Remy的MIT许可证授权范围。样本目录保存了许可证副本、源码版本和各文件的Git blob SHA。
