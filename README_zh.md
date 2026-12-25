<p align="center"><img src="remy-assets/logo.svg" width="120" alt="Remy"></p>

# Remy · Claude Code 工程助手

[English](README.md) · **简体中文** · [用户指南](docs/GUIDE_zh.md) · [命令与技能参考](docs/REFERENCE_zh.md) · [发行版本](https://github.com/MyPeacefulValentine/Remy-CC/releases)

改一个函数前，先查谁在调用它。Remy 在本机为符号定义、调用关系和文件依赖建立索引，Claude Code 读取文件时，钩子会补充相关上下文。修改后，你可以用技能对照计划检查代码，也可以把决策和待办写成里程碑，供下次会话接续。

> [!IMPORTANT]
> **正在从 2.4.0 或 2.4.1 升级？** 旧版 `update` 路径可能先替换程序，再检查冲突。请按 [2.4.2 升级说明](docs/releases/v2.4.2.md) 操作，不要先覆盖已安装的程序。升级会保留已有的 Claude Code 权限，包括旧版授予的宽泛规则。

## 安装与验证

请使用 Claude Code CLI 2.1.139 或更高版本，并为钩子、技能和配置页准备 Python 3.10+。随包扫描器支持 Python、C/C++、TypeScript 和 Rust，本地结构扫描不需要 Python tree-sitter 包或模型密钥。

按平台选择一条命令，安装**最新公开版**。[Unix 脚本](install.sh) 和 [Windows 脚本](install.ps1) 会先用配套的 SHA-256 文件校验发行包，再运行安装器。安装会在用户级配置中加入钩子、技能、规则和 `remy-index` MCP 服务器。[会话侧栏](mods/session-sidebar/README_zh.md)默认关闭。

**macOS / Linux**

```sh
curl -fsSL https://raw.githubusercontent.com/MyPeacefulValentine/Remy-CC/main/install.sh | sh
```

**Windows PowerShell**

```powershell
irm https://raw.githubusercontent.com/MyPeacefulValentine/Remy-CC/main/install.ps1 | iex
```

也可以手动下载[对应平台的发行包和校验文件](https://github.com/MyPeacefulValentine/Remy-CC/releases/latest)，校验后解压到新目录，在该目录运行 `./remy-cc install` 或 `.\remy-cc.exe install`。安装时可选简体中文，安装后可用 `remy-cc config` 切换语言。

打开新终端。如果 `PATH` 中找不到命令，请使用 `~/.remy-cc/bin/` 下的程序。

```sh
remy-cc -V
remy-cc verify
```

在项目中重启 Claude Code。若安装返回 `3`，请先[修复配置](docs/GUIDE_zh.md#升级与修复)，不要重复运行 `update`。

## 试一次文件权限检查

在项目根目录运行 `remy-cc config --path .`，打开**权限与访问**，点击**修改项目外文件**。预览只根据已保存的规则说明 Remy 会如何处理，不会修改文件，也不能预测 Claude Code 是否弹窗。

![项目权限预览：编辑 ../example.txt 需要确认，因为只读目录授权不包括写入。](remy-assets/permissions_zh.png)

只给当前项目查阅资料，请选「只在此项目中读取」。要让**所有现有和未来项目**都能检索某个目录，请退出项目配置页，再运行 `remy-cc config`。只添加适合整目录共享的资料。目录授权仅涵盖 `Read`、`Grep` 和 `Glob`，不包括写入或执行命令。[查看或撤销授权](docs/GUIDE_zh.md#权限与访问)。

## 在项目里使用

| 目标 | 从哪里开始 |
| --- | --- |
| 了解项目范围 | [建立索引](skills/remy-index/README_zh.md)，用 [`/remy-lookup`](skills/remy-lookup/README_zh.md) 查看上次生成的概览。 |
| 查找调用者或导入者 | 请 Claude 用 `query_callers` 查函数，用 `query_dependencies` 查文件。[看一个三文件示例](remy-src/MCP_README_zh.md)。 |
| 按计划修改并检查 | 在[规划](skills/remy-plan/README_zh.md)时区分要求、决定、证据和验收条件。批准后在声明范围内[执行任务包](skills/remy-patch/README_zh.md)，再[审计](skills/remy-audit/README_zh.md)计划、日志与代码是否一致。 |
| 换个会话继续 | 对长期任务，用[里程碑](skills/remy-milestone/README_zh.md)记录历史决定、已执行检查和未完成工作。 |

**模型服务与数据：** [索引摘要](docs/GUIDE_zh.md#设置索引摘要)是可选功能。配置模型服务后，生成摘要可能发送源码内容，`query_navigate` 可能发送查询意图和候选索引信息。启用前请在 `remy-cc config` 中核对服务地址。

[全部技能与命令](docs/REFERENCE_zh.md) · [安装、侧栏与卸载](docs/GUIDE_zh.md) · [开发与持续集成](docs/TESTING_zh.md) · [MIT 许可证](LICENSE) · [第三方样本许可](docs/REFERENCE_zh.md#第三方测试样本)

感谢 [LINUX DO](https://linux.do/) 社区的支持与反馈。
