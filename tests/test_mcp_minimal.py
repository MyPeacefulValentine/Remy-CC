import json
import sqlite3
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks" / "doc_manager"))
from injector import _render_mcp_minimal


def _create_db(path, clusters=None, files_count=5, symbols_count=20):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, struct_hash TEXT NOT NULL, language TEXT, layer TEXT DEFAULT 'Core', imports TEXT, kind_hint TEXT, actual_kind TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS symbols (file_path TEXT, name TEXT, qualified TEXT, type TEXT, args TEXT, lineno INT, end_lineno INT, source_hash TEXT, bases TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS clusters (id INTEGER PRIMARY KEY, name TEXT, label TEXT, entry_symbols TEXT, file_count INT)")
    db.execute("CREATE TABLE IF NOT EXISTS summary_versions (id INTEGER PRIMARY KEY AUTOINCREMENT, node_kind TEXT NOT NULL, node_ref TEXT NOT NULL, version INTEGER NOT NULL, summary TEXT, status TEXT NOT NULL DEFAULT 'ok', decision_rationale TEXT, decision_dimension TEXT, decision_confidence TEXT, created_at TEXT NOT NULL, UNIQUE(node_kind, node_ref, version))")
    db.execute("INSERT INTO meta VALUES ('last_updated', '2026-06-13 03:00:00')")
    for i in range(files_count):
        db.execute("INSERT INTO files (path, struct_hash, language, layer, imports) VALUES (?, 'h', 'P', 'Core', '[]')", (f"src/f{i}.py",))
    for i in range(symbols_count):
        db.execute("INSERT INTO symbols VALUES (?, ?, ?, 'function', '()', ?, ?, NULL, NULL)",
                   (f"src/f{i % files_count}.py", f"fn{i}", f"src/f{i % files_count}.py::fn{i}", i+1, i+5))
    if clusters:
        for cid, (name, label, entries, fc) in enumerate(clusters):
            db.execute("INSERT INTO clusters VALUES (?, ?, ?, ?, ?)",
                       (cid, name, label, json.dumps(entries), fc))
    db.commit()
    return db


def _assert_short_entry(text, lang):
    assert text.count("query_") == 3
    for call in ("query_symbol(name)", "query_search(text)", "query_dependencies(files)"):
        assert f"- `{call}`" in text
    assert "MCP Available" not in text
    assert "MCP available" not in text
    assert "Code Intelligence" not in text
    assert "| Scenario | Tool | Purpose |" not in text
    assert "| 场景 | Tool | 用途 |" not in text
    assert "When to use" not in text
    assert "使用时机" not in text
    if lang == "zh-CN":
        assert "## 查询入口" in text
        assert "仅在本会话已连接 MCP 时可用" in text
        assert "核实实现或准备修改时仍需读取源码" in text
        assert "不证明连接状态或索引新鲜度" in text
    else:
        assert "## Query Entry Points" in text
        assert "only when this session is connected to MCP" in text
        assert "read source to verify implementation or prepare edits" in text
        assert "does not establish connection status or index freshness" in text


class TestRenderMcpMinimal:
    @pytest.mark.parametrize("lang", ["zh-CN", "en"])
    def test_no_clusters(self, tmp_path, lang):
        db = _create_db(str(tmp_path / "test.db"), clusters=None)
        output = []
        try:
            _render_mcp_minimal(db, output, lang)
        finally:
            db.close()
        text = "\n".join(output)
        assert "Files: 5 | Symbols: 20 | Clusters: 0" in text
        assert "Cluster Overview" not in text
        assert "集群概览" not in text
        assert "| :-- |" not in text
        _assert_short_entry(text, lang)

    @pytest.mark.parametrize(
        "lang, map_title, entry_title, columns, placeholder",
        [
            ("zh-CN", "## 集群概览", "## 查询入口", "| 集群 | 文件数 | 描述 |", "(暂无描述)"),
            ("en", "## Cluster Overview", "## Query Entry Points", "| Cluster | Files | Description |", "(no summary)"),
        ],
    )
    def test_map_precedes_short_entry(self, tmp_path, lang, map_title, entry_title, columns, placeholder):
        clusters = [
            ("api", None, ["src/f2.py::fn2"], 2),
            ("core", "Core", ["src/f0.py::fn0", "src/f1.py::fn1"], 3),
        ]
        db = _create_db(str(tmp_path / "test.db"), clusters=clusters)
        db.execute(
            "INSERT INTO summary_versions (node_kind, node_ref, version, summary, status, created_at) "
            "VALUES ('cluster', 'core', 1, ?, 'ok', '2025-01-01T00:00:00')",
            (json.dumps({"short": "Core services", "full": "Full description not shown"}),),
        )
        db.commit()
        output = []
        try:
            _render_mcp_minimal(db, output, lang)
        finally:
            db.close()
        text = "\n".join(output)
        stats = "> Files: 5 | Symbols: 20 | Clusters: 2"
        core_row = "| Core (core) | 3 | Core services |"
        api_row = f"| api | 2 | {placeholder} |"
        assert text.index(stats) < text.index(map_title) < text.index(columns)
        assert text.index(columns) < text.index(core_row) < text.index(api_row) < text.index(entry_title)
        assert text.count("| :-- | :-- | :-- |") == 1
        assert "Full description not shown" not in text
        assert "src/f0.py::fn0" not in text
        _assert_short_entry(text, lang)

    @pytest.mark.parametrize("lang", ["zh-CN", "en"])
    @pytest.mark.parametrize("broken_template", ["missing", "invalid_json"])
    def test_template_error_only_conditional_hint(self, tmp_path, lang, broken_template):
        db = _create_db(
            str(tmp_path / "test.db"),
            clusters=[("core", "Core", ["src/f0.py::fn0"], 3)],
        )
        if broken_template == "invalid_json":
            (tmp_path / "mcp_minimal_template.json").write_text("{invalid", encoding="utf-8")
        output = []
        try:
            with patch("injector.os.path.dirname", return_value=str(tmp_path)):
                _render_mcp_minimal(db, output, lang)
        finally:
            db.close()
        expected = (
            "> 若本会话已连接 MCP，可使用 query_symbol / query_search / query_dependencies；核实实现需要读取源码。"
            if lang == "zh-CN" else
            "> If this session is connected to MCP, use query_symbol / query_search / query_dependencies; read source to verify implementation."
        )
        assert output == [expected]
        text = "\n".join(output)
        assert "Files:" not in text
        assert "Core" not in text
        assert "Cluster Overview" not in text
        assert "集群概览" not in text
        assert "MCP available" not in text
