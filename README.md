<p align="center"><img src="remy-assets/logo.svg" width="120" alt="Remy"></p>

# Remy for Claude Code

**English** · [简体中文](README_zh.md) · [User guide](docs/GUIDE.md) · [Command and skill reference](docs/REFERENCE.md) · [Releases](https://github.com/MyPeacefulValentine/Remy-CC/releases)

Remy builds a local map of definitions, callers and imports so you can trace a change before editing. Its Claude Code hooks add context to file reads, and its skills let you compare the resulting code with a plan or carry a milestone into another session.

> [!IMPORTANT]
> **Upgrading from 2.4.0 or 2.4.1?** Older `update` paths can replace the binary before checking conflicts. Use the [2.4.2 upgrade instructions](docs/releases/v2.4.2.md) instead. Do not overwrite the installed binary first. Upgrades keep existing Claude Code permissions, including broad rules from older versions.

## Install and verify

Use Claude Code CLI 2.1.139 or later and Python 3.10+ for hooks, skills and the settings editor. The installed scanner handles Python, C/C++, TypeScript and Rust without Python tree-sitter packages or a model key.

Choose one command for the **latest published release**. The [Unix](install.sh) and [Windows](install.ps1) scripts check the package against its SHA-256 file before running the installer. Installation adds user-level hooks, skills, rules and the `remy-index` MCP server. The [session sidebar](mods/session-sidebar/README.md) is off by default.

**macOS / Linux**

```sh
curl -fsSL https://raw.githubusercontent.com/MyPeacefulValentine/Remy-CC/main/install.sh | sh
```

**Windows PowerShell**

```powershell
irm https://raw.githubusercontent.com/MyPeacefulValentine/Remy-CC/main/install.ps1 | iex
```

Prefer a manual install? Download the matching [archive and checksum](https://github.com/MyPeacefulValentine/Remy-CC/releases/latest), verify the archive, extract it to a new directory and run `./remy-cc install` or `.\remy-cc.exe install` there. Choose a language during installation or switch it later in `remy-cc config`.

Open a new terminal. If the command isn't on `PATH`, use the executable under `~/.remy-cc/bin/`.

```sh
remy-cc -V
remy-cc verify
```

Restart Claude Code in your project. If installation returns `3`, [repair the configuration](docs/GUIDE.md#upgrade-and-repair) rather than running `update` again.

## Try a file permission check

From your project root, run `remy-cc config --path .`. Open **Permissions** and choose **Edit outside project**. The preview uses saved rules and does not edit the file. It explains Remy's decision, not whether Claude Code will prompt.

![The project preview asks for confirmation to edit ../example.txt because a read grant does not cover edits.](remy-assets/permissions.png)

For one project's reference material, use **Read in this project only**. To share a folder with **all current and future projects**, exit the project editor and run `remy-cc config`. Only share folders safe to search in full. Grants cover `Read`, `Grep` and `Glob`, not writes or shell commands. [Manage or revoke access](docs/GUIDE.md#permissions).

## Work in a project

| Goal | Where to start |
| --- | --- |
| Explore the project | [Build an index](skills/remy-index/README.md), then use [`/remy-lookup`](skills/remy-lookup/README.md) to see the last saved overview. |
| Find callers or importers | Ask Claude to use `query_callers` for functions or `query_dependencies` for files. [See a three-file example](remy-src/MCP_README.md). |
| Plan and check a change | Use [the plan](skills/remy-plan/README.md) to separate requirements, decisions, evidence and acceptance checks. After approval, [execute the packet within its declared scope](skills/remy-patch/README.md) and [audit](skills/remy-audit/README.md) the log against the plan and code. |
| Resume in another session | For long-lived work, record a [milestone](skills/remy-milestone/README.md) with historical decisions, performed checks and remaining work. |

**Model use:** [Index summaries](docs/GUIDE.md#configure-index-summaries) are optional. With a configured model service, summarization can send source content, and `query_navigate` can send the search intent and candidate index information. Review the endpoint in `remy-cc config` before enabling these features.

[All skills and commands](docs/REFERENCE.md) · [Installation, sidebar and removal](docs/GUIDE.md) · [Development and CI](docs/TESTING.md) · [MIT license](LICENSE) · [Third-party fixture license](docs/REFERENCE.md#third-party-test-fixture)

Thanks to the [LINUX DO](https://linux.do/) community for feedback and support.
