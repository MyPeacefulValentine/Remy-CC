"""
Enrichment channel for the A/B harness.

Wraps the baseline `read` tool so a call also carries the relationship context
the deployed `remy-cc hook enrich` prints for that file. The live hook fires on
PreToolUse and the host inserts its `additionalContext` beside the tool result;
here the same text is appended to the result string, which is the closest an
in-process tool dispatch can get.

Fidelity limits, carried into every report this channel produces:

  * the host wraps the text in a system reminder and inserts it as its own
    message; this channel appends it to the tool result, so the message
    structure differs even when the token content is the same;
  * the harness `read` takes start_line/end_line while the hook reads
    offset/limit, so the range is converted before the hook sees it;
  * a file outside the patched-in `cwd` yields no context, matching the hook's
    own containment rule.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Callable

# The deployment under test. Overridable so a report can name the binary it used.
DEFAULT_BINARY = Path.home() / ".remy-cc" / "bin" / "remy-cc.exe"
HOOK_TIMEOUT_SECONDS = 30


def _payload(root: Path, rel: str, start: int | None, end: int | None,
             declare_range: bool) -> dict:
    """Build the hook request the host would send for this read."""
    tool_input: dict = {"file_path": str((root / rel).resolve())}
    if declare_range and start is not None and end is not None:
        tool_input["offset"] = start
        tool_input["limit"] = max(1, end - start + 1)
    return {
        "tool_name": "Read",
        "tool_input": tool_input,
        "cwd": str(root),
    }


def fetch_context(binary: Path, root: Path, rel: str,
                  start: int | None, end: int | None,
                  declare_range: bool) -> str:
    """Return the hook's `additionalContext`, or "" when it produced none.

    A missing binary, a timeout, or unparsable output yields "", so an
    experiment records "no context" rather than failing the episode.
    """
    if not binary.is_file():
        return ""
    request = _payload(root, rel, start, end, declare_range)
    try:
        proc = subprocess.run(
            [str(binary), "hook", "enrich"],
            input=json.dumps(request).encode(),
            capture_output=True,
            timeout=HOOK_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    text = proc.stdout.decode("utf-8", "replace").strip()
    if not text:
        return ""
    try:
        doc = json.loads(text)
    except ValueError:
        return ""
    return doc.get("hookSpecificOutput", {}).get("additionalContext", "") or ""


class EnrichedRead:
    """Adds relationship context to `read` results.

    `declare_range=False` sends the file path alone, so the hook answers with
    its file-level overview. That isolates the effect of symbol selection from
    the effect of having context at all.
    """

    def __init__(self, root: Path | str, dispatch: Callable[[str, dict], str],
                 *, declare_range: bool, binary: Path | str | None = None):
        self.root = Path(root).resolve()
        self._dispatch = dispatch
        self.declare_range = declare_range
        self.binary = Path(binary) if binary else DEFAULT_BINARY

    def __call__(self, name: str, args: dict) -> str:
        result = self._dispatch(name, args)
        if name != "read":
            return result
        rel = args.get("path") or args.get("file")
        if not rel:
            return result
        context = fetch_context(
            self.binary,
            self.root,
            rel,
            args.get("start_line"),
            args.get("end_line"),
            self.declare_range,
        )
        if not context:
            return result
        return f"{result}\n\n{context}"
