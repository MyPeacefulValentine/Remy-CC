# Session sidebar (Preview)

[简体中文](README_zh.md) · [Remy-CC](../../README.md) · [MIT license](../../LICENSE)

Browse numbered requests in the **current Claude Code terminal conversation** and jump to a request without sending a new prompt. This optional Remy-CC mod starts disabled. It needs Python 3.10+ and a Claude Code terminal with fullscreen panes, function hooks and request-ID scrolling. Other clients and host versions may not support these interfaces.

## Enable or disable

For a new installation, run `remy-cc install --with-session-sidebar`. For an existing installation that includes the sidebar, use:

```sh
remy-cc sidebar status
remy-cc sidebar enable
```

Start Claude Code again after enabling. Run `remy-cc sidebar disable` and restart Claude Code to turn it off. Closing the pane only hides it in the current session.

- Remy-CC installs the files in `~/.remy-cc/mods/session-sidebar`. Enabling registers that path in `env.CLAUDE_CODE_PLUGIN_DIRS` in user settings. Disabling removes the registration managed by Remy-CC, not the files or another copy.
- `status` reports registration and availability, not whether the running terminal rendered the pane. Resolve a detected `session-sidebar` conflict by disabling the other registration first. Avoid also passing the mod separately at launch.
- The installer writes the UI language (`en` or `zh-CN`) and detected absolute Python path to `hooks/runtime.ts`. The repository copy intentionally has no interpreter. If Python is missing or moved, make it available and reinstall Remy-CC. The mod does not try a different program on the project’s `PATH`.

## Navigate

1. Click **Requests ›** beside the prompt hint. Opening reads existing history, including after resume. Click **Hide requests ‹** to collapse the pane.
2. Scroll over the list to browse. Hover over a truncated row to see a preview when space permits. Click the row to jump, or use **↑ / ↓** to select and **Go** to jump. Selection alone does not scroll the conversation.
3. **Bottom** goes to a display marker placed at the conversation end at click time. It does not follow later output. Click the **≡ Requests** heading for the time from opening to building a navigable UI tree, not the terminal’s paint time.

## Scope and privacy

- The list follows the confirmed main branch since the latest compaction. It is not a transcript search or a session switcher. Subagent messages, tool results, slash-prefixed commands, summaries and standalone `[Request interrupted by user]` notices are not numbered. Quoting the notice within a request does not hide that request.
- Jumps use the exact request UUID. Return from agent view to the main conversation first. If history is incomplete or ambiguous, the old list may remain visible but cannot be used until verified. Opening may retry once while history becomes available; use **Retry** if needed. A host can still refuse a scroll. Very large lists may omit older requests to fit the 2 MiB reader output limit.
- While open, the mod uses a local `python -I -B` process to read the current session’s host-supplied JSONL file on open and refresh. It does not enumerate other sessions, modify the transcript, call a model or send requests over the network. Python receives the file path and session ID as arguments. The host’s session state holds request IDs, timestamps, previews (up to 80 characters) and navigation state, including while collapsed. Previews may reveal sensitive text on screen. Timing messages contain no prompt text.
