"""只读取 transcript 生成当前分支的请求清单。

由 mod 以 `python -I -B inventory.py <transcript> --session <id>` 调用，结果写到 stdout。
只读：不修改源文件、不建临时文件、不联网。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

SCHEMA = 2
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
PREVIEW_CHARS = 80

COMMAND_PREFIXES = (
    "<command-name>",
    "<command-message>",
    "<local-command-stdout>",
    "<local-command-caveat>",
)
HUMAN_ORIGINS = ("human", "composer", "bridge")
MISSING = object()


def _clean(text: str) -> str:
    """压平空白并去掉控制字符，保留可读的单行预览。"""
    flat = " ".join(str(text).split())
    return "".join(ch for ch in flat if ch >= " " or ch == "\t")


PASTE_OPEN = re.compile(r'\s*<pasted_content id="([0-9a-fA-F]{4})">')
PASTE_CLOSE = re.compile(r'<[/\\]pasted_content(?: id="([0-9a-fA-F]{4})")?>')


def _unwrap_pastes(text: str, language: str) -> str:
    """只展开开头连续的完整粘贴块，标签与正文之间不要求有换行。"""
    if not text.startswith('<pasted_content '):
        return text
    parts: list[str] = []
    pos = 0
    while opening := PASTE_OPEN.match(text, pos):
        closing = PASTE_CLOSE.search(text, opening.end())
        if closing is None or closing[1] not in (None, opening[1]):
            break
        parts.append(text[opening.end():closing.start()])
        pos = closing.end()
    parts.append(text[pos:])
    body = ' '.join(parts)
    return body if body.strip() else ('[Paste]' if language == 'en' else '［粘贴内容］')


def _image_caption(text: str, language: str) -> str:
    """仅在有图片块时处理开头编号和末尾独立的图片来源行。"""
    lines = text.splitlines()
    while lines:
        last = lines[-1].strip()
        if last and not (last.startswith('[Image: source: ') and last.endswith(']')):
            break
        lines.pop()
    caption = '\n'.join(lines).strip()
    while caption.startswith('[Image #'):
        label, bracket, rest = caption.partition(']')
        if not bracket or not label.removeprefix('[Image #').isdecimal():
            break
        caption = rest.lstrip()
    return caption or ('[Image]' if language == 'en' else '［图片］')


def request_text(row: dict[str, Any], language: str = "zh-CN") -> str | None:
    if row.get("type") != "user" or row.get("isMeta") or row.get("isSidechain"):
        return None
    if row.get("isCompactSummary") or row.get("sourceToolUseID"):
        return None
    origin = row.get("origin")
    if isinstance(origin, dict) and origin.get("kind") not in HUMAN_ORIGINS:
        return None
    message = row.get("message")
    if not isinstance(message, dict) or message.get("role") != "user":
        return None
    content = message.get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        if any(isinstance(block, dict) and block.get("type") == "tool_result" for block in content):
            return None
        text = "\n".join(
            block["text"] for block in content
            if isinstance(block, dict) and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        )
    else:
        return None
    if "<task-notification>" in text or not text.strip():
        return None
    if text.lstrip().startswith(COMMAND_PREFIXES) or text.lstrip().startswith("/"):
        return None
    # 先按原始输入判断请求身份，再整理显示文本；粘贴的路径不是斜杠命令。
    text = text.strip()
    # 中断提示仍是父链节点；仅在整条纯文本匹配时不为它分配目录编号。
    if text == '[Request interrupted by user]' and (
        isinstance(content, str) or all(isinstance(block, dict) and block.get('type') == 'text' for block in content)
    ):
        return None
    if isinstance(content, list) and any(isinstance(block, dict) and block.get('type') == 'image' for block in content):
        text = _image_caption(text, language)
    cleaned = _clean(_unwrap_pastes(text, language))
    if not cleaned:
        return None
    return cleaned if len(cleaned) <= PREVIEW_CHARS else cleaned[:PREVIEW_CHARS - 1] + "…"


def _is_compact_boundary(row: dict[str, Any]) -> bool:
    return row.get("type") == "system" and row.get("subtype") == "compact_boundary"


class Inventory:
    """一次扫描中累积的会话事实。"""

    def __init__(self, session: str, language: str = "zh-CN") -> None:
        self.language = language
        self.session = session
        self.parents: dict[str, Any] = {}
        self.ordinals: dict[str, int] = {}
        self.requests: list[dict[str, Any]] = []
        self.messages: set[str] = set()
        self.boundary: dict[str, Any] = {"kind": "session-start", "ordinal": 0, "id": None}
        self.last_leaf: str | None = None
        self.explicit = False
        self.cleared = False
        self.after_checkpoint: str | None = None
        self.leaf_seen = False
        self.reason = "no-records"
        self.terminal_count = 0
        self.counts = {
            "lines": 0, "invalidLines": 0, "partialLastLine": 0,
            "otherSession": 0, "duplicateUuid": 0,
        }

    def feed(self, number: int, row: Any) -> None:
        if not isinstance(row, dict):
            self.counts["invalidLines"] += 1
            return
        metadata = row.get("type") == "last-prompt"
        if row.get("sessionId") != self.session and not (metadata and "sessionId" not in row):
            self.counts["otherSession"] += 1
            return
        if row.get("isSidechain"):
            return

        if metadata:
            # 无sessionId的检查点属于按--session选定的单个文件，不作为普通图节点。
            self.leaf_seen = True
            leaf = row.get("leafUuid", MISSING)
            if isinstance(leaf, str) and leaf:
                if self.cleared and self.after_checkpoint is None and row.get("explicit") is not True:
                    return
                if not (leaf == self.last_leaf and row.get("explicit") is not True):
                    self.last_leaf = leaf
                    self.explicit = row.get("explicit") is True
                    self.cleared = False
                    self.after_checkpoint = None
            elif leaf is None and row.get("explicit") is True:
                self.last_leaf = None
                self.explicit = True
                self.cleared = True
                self.after_checkpoint = None
            return

        if row.get("isCompactSummary") is True or _is_compact_boundary(row):
            # 边界之前的记录不再属于当前会话段，父图也一并重开。
            self.requests.clear()
            self.parents.clear()
            self.ordinals.clear()
            self.messages.clear()
            self.last_leaf = None
            self.explicit = self.cleared = False
            self.after_checkpoint = None
            identifier = row.get("uuid")
            self.boundary = {"kind": "compact", "ordinal": number,
                             "id": identifier if isinstance(identifier, str) else None}
            if isinstance(identifier, str) and identifier:
                self.parents[identifier] = None
                self.ordinals[identifier] = number
            return

        identifier = row.get("uuid")
        if not isinstance(identifier, str) or not identifier:
            return
        parent = row.get("parentUuid", MISSING)
        if identifier in self.parents:
            if self.parents[identifier] != parent:
                self.counts["duplicateUuid"] += 1
            return
        self.parents[identifier] = parent
        self.ordinals[identifier] = number
        message = row.get("message")
        if row.get("type") in ("user", "assistant") and isinstance(message, dict) and message.get("role") == row.get("type"):
            self.messages.add(identifier)
            if self.leaf_seen:
                self.after_checkpoint = identifier

        text = request_text(row, self.language)
        if text is not None:
            timestamp = row.get("timestamp")
            self.requests.append({
                "uuid": identifier,
                "ordinal": number,
                "time": timestamp if isinstance(timestamp, str) else None,
                "preview": text,
            })

    def terminals(self) -> list[str]:
        """辅助节点只连接父链，不成为主对话末端。"""
        ancestors: set[str] = set()
        for identifier in self.messages:
            seen = {identifier}
            cursor = self.parents[identifier]
            while isinstance(cursor, str) and cursor in self.parents and cursor not in seen:
                seen.add(cursor)
                if cursor in self.messages:
                    ancestors.add(cursor)
                    break
                cursor = self.parents[cursor]
            if cursor == identifier:
                ancestors.add(identifier)
        return sorted(self.messages - ancestors, key=self.ordinals.__getitem__)

    def chain(self, head: str) -> tuple[str, set[str]]:
        seen: set[str] = set()
        cursor: Any = head
        while cursor is not None:
            if isinstance(cursor, str) and cursor in seen:
                return "cycle", seen
            if not isinstance(cursor, str) or cursor not in self.parents:
                return "missing-parent", seen
            seen.add(cursor)
            cursor = self.parents[cursor]
        return "complete", seen

    def resolve(self) -> tuple[str, set[str]]:
        terminals = self.terminals()
        self.terminal_count = len(terminals)
        head: str | None = None
        resolved: tuple[str, set[str]] | None = None
        if self.cleared and self.after_checkpoint is None:
            self.reason = "explicit-empty"
            return "confirmed", set()
        if self.after_checkpoint and (self.last_leaf or self.cleared):
            validity, newer = self.chain(self.after_checkpoint)
            if validity == "complete" and (self.cleared or self.last_leaf in newer):
                head = self.after_checkpoint
                resolved = validity, newer
                self.reason = "main-message-after-checkpoint"
        if head is None and self.explicit and self.last_leaf:
            if self.last_leaf not in self.parents:
                self.reason = "explicit-anchor-unavailable"
                return "ambiguous", set()
            resolved = self.chain(self.last_leaf)
            validity, anchored = resolved
            if validity != "complete":
                self.reason = validity
                return ("cycle" if validity == "cycle" else "ambiguous"), set()
            if not anchored.intersection(self.messages):
                self.reason = "checkpoint-without-main-message"
                return "ambiguous", set()
            # 检查点可落在主分支的辅助记录；身份来自精确父链，不猜最后一条消息。
            head = self.last_leaf
            self.reason = "explicit-checkpoint"
        if head is None and self.last_leaf:
            matching: list[tuple[str, tuple[str, set[str]]]] = []
            for uuid in terminals:
                result = self.chain(uuid)
                if self.last_leaf in result[1]:
                    matching.append((uuid, result))
            if len(matching) == 1:
                head, resolved = matching[0]
                self.reason = "checkpoint-unique-descendant"
            elif (not matching and self.after_checkpoint is None
                  and self.last_leaf not in self.messages and self.last_leaf in self.parents):
                result = self.chain(self.last_leaf)
                if result[0] == "complete" and result[1].intersection(self.messages):
                    head, resolved = self.last_leaf, result
                    self.reason = "auxiliary-checkpoint-tail"
        if head is None and len(terminals) == 1:
            head = terminals[0]
            self.reason = "single-main-terminal"
        if head is None:
            self.reason = "multiple-main-terminals" if terminals else "no-main-records"
            if self.messages and not terminals:
                return "cycle", set()
            return ("ambiguous" if terminals else "no-records"), set()
        validity, chain = resolved if resolved is not None else self.chain(head)
        if validity != "complete":
            self.reason = validity
            return ("cycle" if validity == "cycle" else "ambiguous"), set()
        return "confirmed", chain


def _trim(payload: dict[str, Any]) -> bytes:
    """输出超过预算时从最旧的请求开始丢弃，并如实记录。"""
    requests = payload["requests"]
    dropped = 0
    while True:
        payload["counts"]["omittedBySize"] = dropped
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) <= MAX_OUTPUT_BYTES:
            return encoded
        if not requests:
            return json.dumps({"schema": SCHEMA, "error": "chain-output-too-large"}).encode("utf-8")
        requests.pop(0)
        dropped += 1


def scan(path: str, session: str, language: str = "zh-CN") -> dict[str, Any]:
    state = Inventory(session, language)
    with open(path, "rb") as source:
        for number, raw in enumerate(source, 1):
            state.counts["lines"] = number
            if not raw.endswith(b"\n"):
                state.counts["partialLastLine"] = 1
                break
            try:
                row = json.loads(raw)
            except (ValueError, UnicodeError):
                state.counts["invalidLines"] += 1
                continue
            state.feed(number, row)

    status, chain = state.resolve()
    kept = [row for row in state.requests if row["uuid"] in chain] if chain else []
    kept.sort(key=lambda row: row["ordinal"])
    counts = {
        **state.counts,
        "requests": len(kept),
        "excludedOutsideBranch": len(state.requests) - len(kept),
        "terminalCount": state.terminal_count if status != "confirmed" else 1,
        "omittedBySize": 0,
    }
    return {
        "schema": SCHEMA,
        "sessionId": session,
        "boundary": state.boundary,
        "branch": status,
        "complete": not any(state.counts[key] for key in ("invalidLines", "partialLastLine", "duplicateUuid")),
        "members": sorted(chain, key=state.ordinals.__getitem__),
        "reason": state.reason,
        "leafRecordSeen": state.leaf_seen,
        "requests": kept,
        "counts": counts,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("transcript")
    parser.add_argument("--lang", choices=("zh-CN", "en"), default="zh-CN")
    parser.add_argument("--session", required=True)
    args = parser.parse_args(argv)
    try:
        payload = scan(args.transcript, args.session, args.lang)
    except OSError as error:
        json.dump({"schema": SCHEMA, "error": f"read-failed: {error.__class__.__name__}"},
                  sys.stdout, ensure_ascii=False)
        return 1
    sys.stdout.buffer.write(_trim(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
