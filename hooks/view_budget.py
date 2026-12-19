"""Size limit for each generated Markdown view referenced by CLAUDE.md."""

import os
from collections.abc import Iterable


VIEW_LIMIT = 120_000


def _units(text: str) -> int:
    # Match text-mode writes, including CRLF on Windows and surrogate pairs.
    return len(text.replace("\n", os.linesep).encode("utf-16-le")) // 2


def bounded_view(parts: Iterable[str], *, notice: str, suffix: str = "",
                 complete_header: str = "") -> str:
    """Keep whole entries, preserving the footer and dropping counts on overflow.

    Parts include their own separators. Stop consuming the iterator on overflow,
    so a large tree need not be traversed just to count omitted entries.
    """
    capacity = VIEW_LIMIT - _units(suffix)
    if _units(notice) > capacity:
        raise ValueError("view footer and omission notice exceed the view limit")
    kept: list[str] = []
    remaining = capacity - _units(complete_header)
    for part in parts:
        size = _units(part)
        if size > remaining:
            break
        kept.append(part)
        remaining -= size
    else:
        if remaining >= 0:
            return complete_header + "".join(kept) + suffix

    remaining += _units(complete_header) - _units(notice)
    while remaining < 0:
        remaining += _units(kept.pop())
    return "".join(kept) + notice + suffix
