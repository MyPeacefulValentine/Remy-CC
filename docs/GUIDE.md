# Remy user guide

[Home](../README.md) · [User guide](GUIDE.md) · [Reference](REFERENCE.md) · [Testing](TESTING.md) · [中文](GUIDE_zh.md)

Start with the [installation steps](../README.md#install-and-verify). This guide covers upgrades, access decisions and the optional sidebar. For commands and workflows, see the [reference](REFERENCE.md).

## Upgrade and repair

The updater in v2.4.0 replaces the executable before running the installer. To adopt the new ordering from v2.4.0, use the release bootstrap or run `install --non-interactive` directly from the verified new executable before replacing the installed executable. If a daemon was running, run `remy-cc restart` after that installation succeeds.

Exit code `3` from `install` or the new `update` means deployment completed but configuration did not. Review the reported file, preserve any edits, then run the installed `remy-cc install --non-interactive`. Restart a previously running daemon with `remy-cc restart`, then run `remy-cc verify`. Verification includes the MCP command and arguments. A same-version update does not repair configuration. See the [2.4.1 notes](releases/v2.4.1.md).

If a managed file conflicts, back up local edits before resolving it. The installer checks known conflicts before deployment; interrupted writes do not have a whole-install rollback guarantee. If a global language change fails to synchronize, resolve any local edits, run `remy-cc sync-language` and then `remy-cc verify`.

## Permissions

Use `remy-cc config` for user defaults and `remy-cc config --path <project-root>` for a project. Permissions shows who asks for approval. Project mode offers three examples (read source, edit outside the project, update the project tree) and a custom path check. Project switches can inherit, turn on or turn off. Any off value in the environment, user or project settings wins; the project cannot override an upstream veto. The master switch pauses all automatic approvals, including additional directories. Save ordinary preferences explicitly. The sidebar and directory list save separately and are not changed by a general reset.

- **Let Remy approve selected files** (`REMY_PERMISSION_GATE`) controls only Remy approvals, not the outside-write, agent or packet checks. It neither guarantees a prompt nor overrides host permissions. Expand **Customize automatic approvals** for the two categories below.
- `REMY_PERMISSION_ARTIFACTS` covers named project artifacts, not every `temp_` prefix. Only JSON and `.active_packet` qualify for write exceptions in `.claude/temp_task/`; do not put scripts there. The OS temp root and arbitrary project memories no longer receive blanket approval.
- `REMY_PERMISSION_SUITE_READ` covers reads of `skills/`, `hooks/` and `output-styles/` under the user's `.claude` directory.

`plans/` is an ordinary directory. Neither its name nor a Markdown extension grants access. The retired preview setting `REMY_PERMISSION_PLANS` has no effect; independent host rules are unchanged.

**Check a file operation** simulates Remy path decisions from saved settings, relative to the selected project. It runs no tool and does not model packets, native rules, plugins or shell commands. It is not an OS sandbox. Hooks prefer the host's `CLAUDE_PROJECT_DIR`, then the session anchor, then the event working directory. Relative tool paths always resolve against the event working directory.

### Which projects can read a directory?

| Goal | Where | Scope |
| --- | --- | --- |
| Share a public SDK | User settings → Shared read-only directories → Add shared folder | All current and future projects for this user; initially empty |
| Exclude one project | Project → Shared read-only directories → Pause here | Other projects are unaffected. Resume to inherit again. Re-adding the same shared path retains the pause. |
| Add project-specific material | Project → Read in this project only | A local grant, not a checkout setting |
| Review or revoke | User settings → Project grants → expand a project → Revoke | Removes only that grant, even for a moved project. No project files are deleted. |

These grants apply only to `Read/Grep/Glob` with a matching host `CLAUDE_PROJECT_DIR`. They do not grant writes or enforce OS isolation. Choose dedicated directories safe to read in full. Directory searches do not enforce per-file isolation. Use existing absolute local directories, not drive roots, home directories, redirected links or overlapping shared folders. Shared and direct grants are independent: pausing inheritance does not remove an explicit project grant, and revoking one grant does not prevent other approvals. Check the path in project settings to see which source matches.

Directory changes are confirmed and saved separately. Shared grants live in `<Remy root>/policies/shared.json`. Project grants and pauses live in `<Remy root>/policies/projects/<canonical-root-digest>.json`. The root defaults to `~/.remy-cc`; custom installs use an absolute `REMY_CC_HOME`. Use consistent roots for the host, installer and daemon. The shared list and each direct project list have separate limits of 32 entries. Re-register a moved project.

General resets preserve permission switches, directory grants and sidebar registration. Restoring inheritance removes only selected project overrides. A stale page cannot overwrite newer settings. Copy your draft and refresh on conflict. Do not use the user settings file as a project target.

Fresh installs add only scoped suite rules, not whole-tool `allow` entries. Upgrades and reinstalls preserve native rules without restoring revoked grants or clearing broad grants made by earlier releases. Review native grants in the host. Modified managed code and missing managed hook registrations still block replacement.

### Pause inheritance in one project

Suppose several projects use `sdk`, but this project should not inherit the shared grant for `reference`:

1. Open **Permissions** in `remy-cc config` and check the shared folders. Share only folders suitable for all projects. If just one project needs the material, give it a project-specific grant instead.
2. Exit the user settings editor. At the project root, run `remy-cc config --path .`. Choose **Pause here** for `reference`, check the path and confirm. Directory actions save immediately, separately from the page's Save button.
3. Check that `sdk` says **Inherited** and `reference` says **Paused**. If reads are still approved, check separate project grants and host rules. Choose **Resume** to restore inheritance.

![The project inherits sdk but pauses reference. Absolute paths in this example are masked.](../remy-assets/shared_folders.png)

## Configure index summaries

Just need callers? Start with a [local structural scan](../skills/remy-index/README.md) without configuring a model. For symbol, file or cluster summaries, first decide what code may be sent to the service.

1. Open **LLM Service** in `remy-cc config` and set the endpoint, model and key. Keys cannot be stored in project settings. Exit the editor, run `remy-cc config --path .` and check the effective endpoint. Review the project's scan exclusions separately.
2. Under **Summary System**, expand advanced settings if needed to find the four fields below. This project inherits user defaults. To change a mode for this project only, enable its override, select `ask` and save.
3. Run `/remy-index`. Symbol generation and initial file and cluster summaries have separate prompts. Set both modes to `ask` to request confirmation for both stages.

![Inherited project settings: the default guards are 500 indexed files for initialization and 300 pending symbols for symbol summaries.](../remy-assets/summary_modes.png)

The thresholds count **all indexed files** and **pending symbols**, not requests or cost. `never` skips the corresponding stage. Updating existing summaries and [MCP intent navigation](MCP_TOOLS.md#query_navigate) have separate request conditions. See the [index guide](../skills/remy-index/README.md).

## Session Sidebar (Preview, off by default)

Since 2.4.0, Remy has bundled the [session navigation mod](../mods/session-sidebar/README.md) under `~/.remy-cc/mods/session-sidebar`. It is **not registered by default**. Use `remy-cc install --with-session-sidebar` on first install, or use the global `remy-cc config` switch or the following commands later:

```bash
remy-cc sidebar status
remy-cc sidebar enable
remy-cc sidebar disable
```

Restart Claude Code after changing the switch. In a compatible fullscreen terminal, open the navigation pane to browse requests in the current branch since the latest compaction. The mod reads the current local transcript on open and on refresh while the pane is open. It does not send the transcript to a model or maintain a separate history cache. The installer binds the detected Python 3.10+ interpreter and the installation language. The development build was exercised with Claude Code 2.1.352; the suite's minimum version does not guarantee support for mod hooks.

Enabling appends the managed path to `env.CLAUDE_CODE_PLUGIN_DIRS` in user settings. Disable or uninstall removes only the claimed entry. Reinstall and update retain an active registration. If an existing copy is configured, keep it or remove its registration yourself before opting in; do not load both. `status` reports the installation and registration, not the state of a running terminal.

## Installation details

A source build works the same way: `cargo build --release --manifest-path remy-cc/Cargo.toml`, then run `remy-cc/target/release/remy-cc install`. When running a local bootstrap script, `sh install.sh --with-session-sidebar` or `./install.ps1 -WithSessionSidebar` opts in at install time (requires a 2.4.0+ release).

The installer:
- Deploys the embedded Claude Code artifacts (hooks, skills, output styles, root protocol files, and the delegated Python CLI) under `~/.claude/`, and copies itself into `~/.remy-cc/bin/`
- Records every managed file as a root identifier (`claude` or `remy`), a root-relative path, and a SHA-256 digest in the v4 manifest at `~/.remy-cc/install/manifest.json`; `artifact_sha256` is optional metadata, `null` when not supplied; it is not proof of download verification
- Migrates an install.py-era (v3) installation in place: the old manifest is read once as migration input, obsolete files — the retired Python shim included — are removed by manifest diff, and the v3 manifest is deleted after commit
- Registers `hook dirty` and `hook enrich` and the remy-index MCP server (`~/.claude.json`) against the absolute binary path
- Merges managed hooks, permissions and defaults into `~/.claude/settings.json`. The sidebar's directory is registered only on opt-in.
- Prompts for language and PATH registration in interactive mode. Use `remy-cc config` to set the language or model service later. `--non-interactive` skips prompts and uses the deployed configuration when available.

**Upgrading from a v1.x installation (pre-2.0, install.py era):** when the preflight finds files it does not own — deployments of the old installer, or your own files sharing a managed path — the installer lists every conflicting path instead of overwriting. If the old install manifest (`~/.claude/.installer_manifest.json`) is present and readable, it offers to clean up the legacy installation first: files byte-identical to the old records are deleted (stale `settings.json` hook entries pointing at removed scripts go with them), anything unverifiable is kept and reported, and the old manifest is renamed to `.bak`. Remaining conflicts can then be backed up as `.bak` and overwritten — each step asks `[y/N]` and defaults to No; declining a step does not undo a previously approved cleanup. Non-interactive runs never modify conflicting files: they report and exit.

## Uninstall

Run `remy-cc uninstall` to remove the managed installation. A normal uninstall retains local policies. Reinstalling in the same root can reactivate them. `--purge-state` removes the entire selected Remy state root, including policies, logs and other engine state. Check that `REMY_CC_HOME` is dedicated to Remy and keep project indexes outside it.
