# 为项目建立代码索引

[English](README.md) · [查看已有概览](../remy-lookup/README_zh.md) · [默认扫描规则](default_logic_config.template)

要改一个函数，先找它的定义和调用者。这些信息来自**本地结构扫描**。要了解一组文件分别负责什么，还可以让模型生成**语义摘要**。两者可以分开使用。

## 选择入口

| 我想做什么 | 在哪里操作 | 会发生什么 |
| --- | --- | --- |
| 只建立或刷新代码关系 | 在项目根目录的终端运行下方 `scan` 命令 | 本机解析源码并写入索引，不调用摘要模型 |
| 审查扫描范围，按配置生成摘要 | 在 Claude Code 中输入 `/remy-index` | 技能先确认规则，再扫描并处理待生成的摘要，可能请求模型服务 |
| 看上次生成的概览 | 输入 `/remy-lookup` | 读取已有 Markdown 视图；缺失时先询问是否生成 |
| 查某个函数的调用者 | 在已连接 `remy-index` MCP 的会话中请 Claude 使用 `query_callers` | 查询数据库中的调用关系，不重新扫描 |

### 只做本地扫描

在项目根目录运行，以下命令使用默认数据库位置：

```sh
remy-cc scan --root . --db .claude/logic_index.db
```

如果设置了 `REMY_LOGIC_INDEX_DB_PATH`，请让 `--db` 指向同一位置。扫描会更新数据库，不会替你刷新当前对话中的概览。旧版数据库可能先备份再重建；遇到版本不兼容的提示，请先保留原库并核对 `remy-cc -V`。

随包扫描器支持 Python、C/C++、TypeScript/TSX 和 Rust。建立调用图不需要模型密钥，也不依赖 Python 的 tree-sitter 包。安装 Python 语法包不会改变这个扫描器的解析方式。

**验证结果：** 选一个已知有调用者的函数，在已连接的会话里试问：

> 请先用 `query_symbol` 找到 `load_config` 的定义；如果有重名，按文件区分。再用 `query_callers` 只查一层，打开一个调用位置核实参数。不要修改代码。

将 `load_config` 换成项目中的函数名。若关心的是谁导入了文件，改用 `query_dependencies`。没有调用边不等于函数没有被使用。

### 通过技能生成摘要

1. 在项目根目录启动 Claude Code，输入 `/remy-index`。首次使用时，技能会从模板创建 `.claude/logic_index_config`。确认之前先检查扫描范围。
2. 查看待处理的符号数。符号是函数、类等定义；文件摘要汇总符号，集群摘要再汇总相关文件。模型服务配置完整时，`auto` 可能直接发出请求。
3. 分开看结构扫描和摘要结果。没有密钥时，待生成的摘要可能使整次运行报告 `partial`，但已经写入的结构仍可供查询。
4. 技能按 `REMY_LOGIC_INDEX_AUTO_INJECT`（`ALWAYS`、`ASK`、`NEVER`）处理概览引用。写入上下文的是 `.claude/logic_tree_view.md` 的引用，不是 SQLite 数据库正文。

## 控制扫描范围

`.claude/logic_index_config` 用 `!` **排除**路径，用 `@layer:` 为目录分组。例如：

```text
!**/generated/
!**/vendor/
@layer:Service Layer=service,usecase,business
```

默认模板还排除了 `tests/` 和 `test/`。想查看测试对生产代码的调用时，先检查这些规则。层名称只负责分类，不决定访问权限。扫描排除项也不是其他工具的文件访问限制。

## 模型、数据与费用

`remy-cc config` 编辑用户配置；退出该页面后，在项目根运行 `remy-cc config --path .` 编辑项目覆盖。一般参数的同名进程环境变量优先于文件配置。保存后在下次索引时检查生效值。

**发送前先核对项目实际使用的服务地址。** 符号摘要可能发送整个源文件或单个符号片段；上层摘要和更新判断还可能发送路径、依赖、已有摘要和变更内容。只在项目允许时配置服务。`REMY_LLM_API_KEY` 只能来自用户配置或进程环境，不要写进仓库。

| 设置 | 默认值 | 怎样选择 |
| --- | --- | --- |
| `REMY_SYMBOL_SUMMARY_MODE` | `auto` | 控制待处理符号的摘要生成 |
| `REMY_SYMBOL_AUTO_SIZE_GUARD` | `300` | 待处理符号数超过此值时，自动模式改为询问 |
| `REMY_SUMMARY_BOOTSTRAP_MODE` | `auto` | 控制文件和集群摘要的首次生成 |
| `REMY_BOOTSTRAP_AUTO_SIZE_GUARD` | `500` | 索引中的文件数超过此值时，自动初始化改为询问 |
| `REMY_LLM_MAX_WORKERS` | `8` | 并发请求数，不是总请求数或费用上限 |
| `REMY_LOGIC_INDEX_FILTER_SMALL` | `false` | 是否过滤缺少文档的小函数摘要 |

两个模式都可选 `auto`（满足条件时自动处理）、`ask`（等待确认）或 `never`（跳过该阶段）。例如，首次处理 350 个待摘要符号、120 个文件时，默认符号阈值会触发询问，文件数则未超限。若本轮因模式跳过待处理符号，文件和集群初始化及摘要传播也会跳过。

这些设置分别管不同阶段，不是全局断网开关。已有摘要的更新判断和 MCP 的 `query_navigate` 有各自的请求条件。只需本地建图时请用上面的 `scan` 命令。

## 更新与排查

- **刚改过文件。** `Edit` 或 `Write` 后，钩子向后台服务提交增量扫描。读取时看到的是可用快照，不等待作业结束。用 `remy-cc status --json` 检查作业，需要时手动扫描；通过 `remy-cc logs` 查看诊断。
- **查得到定义，查不到摘要。** 先检查待处理数量、模式、密钥及服务地址。`/remy-index` 在准备摘要时还会用 Python 解析器提取片段。Rust 片段需要 Python 的 `tree-sitter` 和 `tree-sitter-rust`；缺失时请核对运行技能的 Python 环境。此问题与本地扫描器是否支持 Rust 是两回事。
- **中断或部分完成。** `0` 表示成功，`2` 表示存在未完成阶段，`1` 表示失败。保留数据库，按报错检查路径、扫描锁、解析器或服务配置。重跑前核对已完成和待处理的数量；未保存的模型请求可能再次计费。
- **摘要请求失败。** 在用户配置中核对 `REMY_LLM_BASE_URL`、`REMY_LLM_MODEL` 与密钥。遇到限流可降低并发；证书错误应核对服务地址、代理及信任链，不要通过关闭 TLS 校验来排障。
