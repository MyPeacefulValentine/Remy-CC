"""Tests for injector.py generate_logic_tree_view (MCP minimal view)."""

import json
import os
import sqlite3
import sys
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "hooks", "doc_manager"))
from injector import (
    generate_logic_tree_view,
    generate_timeline_view,
    _open_logic_db,
    _render_mcp_minimal,
)

SCHEMA_SQL = """
CREATE TABLE files (path TEXT PRIMARY KEY, struct_hash TEXT NOT NULL, language TEXT, layer TEXT DEFAULT 'Core', imports TEXT);
CREATE TABLE symbols (id INTEGER PRIMARY KEY AUTOINCREMENT, file_path TEXT NOT NULL, name TEXT NOT NULL, short_name TEXT, type TEXT NOT NULL, args TEXT, lineno INTEGER, end_lineno INTEGER, hash TEXT, summary TEXT, bases TEXT, UNIQUE(file_path, name));
CREATE TABLE edges (id INTEGER PRIMARY KEY AUTOINCREMENT, source_file TEXT NOT NULL, caller TEXT NOT NULL, callee TEXT NOT NULL, callee_file TEXT, callee_qualified TEXT, line INTEGER, provenance TEXT, synthesized_from TEXT, via TEXT);
CREATE TABLE clusters (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, label TEXT, entry_symbols TEXT NOT NULL, file_count INTEGER);
CREATE TABLE cluster_members (cluster_id INTEGER NOT NULL, file_path TEXT NOT NULL, PRIMARY KEY (cluster_id, file_path));
CREATE TABLE summary_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    node_kind TEXT NOT NULL,
    node_ref TEXT NOT NULL,
    version INTEGER NOT NULL,
    summary TEXT,
    status TEXT NOT NULL DEFAULT 'ok',
    decision_rationale TEXT,
    decision_dimension TEXT,
    decision_confidence TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(node_kind, node_ref, version)
);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _setup_db(claude_dir, files=None, symbols=None, clusters=None, cluster_members=None):
    db_path = os.path.join(claude_dir, "logic_index.db")
    db = sqlite3.connect(db_path)
    db.executescript(SCHEMA_SQL)
    db.execute("INSERT INTO meta VALUES ('version', '4.0.0')")
    db.execute("INSERT INTO meta VALUES ('last_updated', '2026-06-12 21:00:00')")
    if files:
        db.executemany("INSERT INTO files (path, struct_hash, language, layer, imports) VALUES (?,?,?,?,?)", files)
    if symbols:
        db.executemany("INSERT INTO symbols (file_path, name, short_name, type, args, lineno, end_lineno, hash, summary, bases) VALUES (?,?,?,?,?,?,?,?,?,?)", symbols)
        _now = "2025-01-01T00:00:00"
        for sym_row in symbols:
            file_path, sym_name = sym_row[0], sym_row[1]
            sym_summary = sym_row[8]
            if sym_summary:
                payload = json.dumps({"short": sym_summary, "full": None}, ensure_ascii=False)
                db.execute(
                    "INSERT INTO summary_versions (node_kind, node_ref, version, summary, status, created_at) "
                    "VALUES ('symbol', ?, 1, ?, 'ok', ?)",
                    (f"{file_path}::{sym_name}", payload, _now)
                )
    if clusters:
        db.executemany("INSERT INTO clusters (name, label, entry_symbols, file_count) VALUES (?,?,?,?)", clusters)
    if cluster_members:
        db.executemany("INSERT INTO cluster_members (cluster_id, file_path) VALUES (?,?)", cluster_members)
    db.commit()
    db.close()
    return db_path


def _inject_cluster_summary(claude_dir, cluster_name, short_value, version=1, status="ok"):
    db_path = os.path.join(claude_dir, "logic_index.db")
    db = sqlite3.connect(db_path)
    payload = json.dumps({"short": short_value, "full": None}, ensure_ascii=False)
    db.execute(
        "INSERT INTO summary_versions "
        "(node_kind, node_ref, version, summary, status, created_at) "
        "VALUES ('cluster', ?, ?, ?, ?, '2025-01-01T00:00:00')",
        (cluster_name, version, payload, status),
    )
    db.commit()
    db.close()


@pytest.fixture
def temp_project(tmp_path):
    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir()
    return tmp_path


def test_timeline_uses_target_config_and_limits_whole_rows(temp_project, monkeypatch):
    monkeypatch.chdir(temp_project.parent)
    for key in ("REMY_TIMELINE_INJECT_MODE", "REMY_TIMELINE_INJECT_VALUE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("REMY_LANG", "en")
    config = {"schema_version": "1.0.0", "values": {
        "REMY_TIMELINE_INJECT_MODE": "last_n", "REMY_TIMELINE_INJECT_VALUE": "2",
    }}
    (temp_project / ".claude/remy-config.json").write_text(json.dumps(config), encoding="utf-8")
    history = temp_project / ".claude/history"
    history.mkdir()
    source, view = history / "timeline.md", history / "timeline_view.md"
    header = "| Date | Summary |\n| :--- | :--- |\n"
    first = "| 2026-12-19 | newest |\n"
    source.write_text(header + first + "| 2026-12-18 | second |\n| 2026-12-17 | third |\n", encoding="utf-8")
    generate_timeline_view(str(temp_project))
    text = view.read_text(encoding="utf-8")
    assert "showing latest 2" in text and "second" in text and "third" not in text
    source.write_text(header + first + "| 2026-12-18 | " + "🌳" * 60000 + " |\n", encoding="utf-8")
    original = source.read_bytes()
    generate_timeline_view(str(temp_project))
    raw = view.read_bytes().decode("utf-8")
    assert len(raw.encode("utf-16-le")) // 2 <= 120_000
    assert "newest" in raw and "truncated" in raw and "timeline.md" in raw
    assert "showing latest" not in raw and "2026-12-18" not in raw
    assert source.read_bytes() == original


def test_logic_view_limits_clusters_but_preserves_query_entry(temp_project, monkeypatch):
    directory = str(temp_project / ".claude")
    db_path = _setup_db(directory, files=[("a.py", "h", "P", "Core", "[]")],
                        clusters=[("first", None, "[]", 2), ("oversized", None, "[]", 1)])
    _inject_cluster_summary(directory, "oversized", "🌳" * 60000)
    monkeypatch.setenv("REMY_LOGIC_INDEX_DB_PATH", db_path)
    monkeypatch.setenv("REMY_LANG", "zh-CN")
    generate_logic_tree_view(str(temp_project))
    raw = (temp_project / ".claude/logic_tree_view.md").read_bytes().decode("utf-8")
    assert len(raw.encode("utf-16-le")) // 2 <= 120_000
    assert "Clusters: 2" in raw and "first" in raw and "oversized" not in raw
    assert "省略" in raw and "query_dependencies" in raw


class TestOpenLogicDb:
    def test_missing_returns_none(self, temp_project):
        result = _open_logic_db(str(temp_project))
        assert result is None

    def test_exists_returns_connection(self, temp_project):
        _setup_db(str(temp_project / ".claude"))
        db = _open_logic_db(str(temp_project))
        assert db is not None
        db.close()


class TestGenerateLogicTreeView:
    def test_no_db_removes_view(self, temp_project):
        view_path = temp_project / ".claude" / "logic_tree_view.md"
        view_path.write_text("old content", encoding="utf-8")
        generate_logic_tree_view(str(temp_project))
        assert not view_path.exists()

    def test_empty_db_no_output(self, temp_project):
        _setup_db(str(temp_project / ".claude"))
        generate_logic_tree_view(str(temp_project))
        view_path = temp_project / ".claude" / "logic_tree_view.md"
        assert not view_path.exists()

    def test_empty_db_preserves_existing_view(self, temp_project):
        _setup_db(str(temp_project / ".claude"))
        view_path = temp_project / ".claude" / "logic_tree_view.md"
        view_path.write_text("previous view", encoding="utf-8")
        generate_logic_tree_view(str(temp_project))
        assert view_path.read_text(encoding="utf-8") == "previous view"

    @pytest.mark.parametrize("lang, label", [
        ("zh-CN", "索引记录时间"),
        ("en", "Index Recorded Time"),
    ])
    @pytest.mark.parametrize("updated", ["2026-06-12 21:00:00", None])
    def test_index_recorded_time(self, temp_project, monkeypatch, lang, label, updated):
        db_path = _setup_db(
            str(temp_project / ".claude"),
            files=[("a.py", "h", "P", "Core", "[]")],
        )
        monkeypatch.setenv("REMY_LANG", lang)
        monkeypatch.setenv("REMY_LOGIC_INDEX_DB_PATH", db_path)
        if updated is None:
            with sqlite3.connect(db_path) as db:
                db.execute("DELETE FROM meta WHERE key='last_updated'")
        generate_logic_tree_view(str(temp_project))
        text = (temp_project / ".claude" / "logic_tree_view.md").read_text(encoding="utf-8")
        assert f"> {label}: {updated or 'Unknown'}" in text
        assert "Last Updated:" not in text
        assert "Files: 1 | Symbols: 0 | Clusters: 0" in text
        assert text.index(label) < text.index("query_symbol")

    def test_render_error_preserves_view_and_closes_database(self, temp_project):
        db_path = _setup_db(
            str(temp_project / ".claude"),
            files=[("a.py", "h", "P", "Core", "[]")],
        )
        view_path = temp_project / ".claude" / "logic_tree_view.md"
        view_path.write_text("previous view", encoding="utf-8")
        db = sqlite3.connect(db_path)
        tracked_db = Mock(wraps=db)
        with patch("injector._open_logic_db", return_value=tracked_db), patch(
            "injector._render_mcp_minimal", side_effect=KeyError("entry_title")
        ):
            with pytest.raises(KeyError, match="entry_title"):
                generate_logic_tree_view(str(temp_project))
        tracked_db.close.assert_called_once_with()
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            db.execute("SELECT 1")
        assert view_path.read_text(encoding="utf-8") == "previous view"

    def test_minimal_view_generated_unconditionally(self, temp_project):
        _setup_db(
            str(temp_project / ".claude"),
            files=[("src/app.py", "h1", "PythonParser", "Core", '["src/lib.py"]')],
            symbols=[
                ("src/app.py", "main", "main", "function", "()", 1, 5, None, "Entry point", None),
            ],
            clusters=[("src", "App Core", '["src/app.py::main"]', 1)],
            cluster_members=[(1, "src/app.py")],
        )
        generate_logic_tree_view(str(temp_project))
        view_path = temp_project / ".claude" / "logic_tree_view.md"
        assert view_path.exists()
        content = view_path.read_text(encoding="utf-8")
        assert "逻辑索引" in content
        assert "Files: 1 | Symbols: 1 | Clusters: 1" in content
        assert "query_symbol" in content
        assert "App Core (src)" in content
        assert "### 📄" not in content
        assert "Entry point" not in content


class TestRenderMcpMinimal:
    def _render(self, temp_project, lang="en"):
        db = _open_logic_db(str(temp_project))
        assert db is not None
        output = []
        try:
            _render_mcp_minimal(db, output, lang)
        finally:
            db.close()
        return "\n".join(output)

    def test_cluster_row_label_with_name_locator(self, temp_project):
        _setup_db(
            str(temp_project / ".claude"),
            files=[("a.py", "h", "P", "Core", "[]")],
            clusters=[("raw_name", "Custom Label", "[]", 1)],
            cluster_members=[(1, "a.py")],
        )
        text = self._render(temp_project)
        assert "Custom Label (raw_name)" in text

    def test_cluster_row_uses_summary_short_column(self, temp_project):
        _setup_db(
            str(temp_project / ".claude"),
            files=[("a.py", "h", "P", "Core", "[]")],
            clusters=[("raw_name", None, "[]", 1)],
            cluster_members=[(1, "a.py")],
        )
        _inject_cluster_summary(
            str(temp_project / ".claude"), "raw_name", "Subsystem description"
        )
        text = self._render(temp_project)
        assert "raw_name" in text
        assert "Subsystem description" in text

    def test_cluster_row_placeholder_without_summary(self, temp_project):
        _setup_db(
            str(temp_project / ".claude"),
            files=[("a.py", "h", "P", "Core", "[]")],
            clusters=[("raw_name", None, "[]", 1)],
            cluster_members=[(1, "a.py")],
        )
        text = self._render(temp_project)
        assert "(no summary)" in text

    @pytest.mark.parametrize("lang, placeholder", [
        ("zh-CN", "(暂无描述)"),
        ("en", "(no summary)"),
    ])
    @pytest.mark.parametrize("latest_status", ["stale", "pending", "corrupt", "oversized_hard"])
    def test_cluster_summary_selection_preserved(self, temp_project, lang, placeholder, latest_status):
        claude_dir = str(temp_project / ".claude")
        _setup_db(
            claude_dir,
            files=[("a.py", "h", "P", "Core", "[]")],
            clusters=[("raw_name", "Label", "[]", 1)],
        )
        _inject_cluster_summary(claude_dir, "raw_name", "Earlier usable summary")
        _inject_cluster_summary(
            claude_dir, "raw_name", "Latest unusable summary", version=2, status=latest_status
        )
        text = self._render(temp_project, lang=lang)
        expected = placeholder if latest_status == "stale" else "Earlier usable summary"
        assert f"| Label (raw_name) | 1 | {expected} |" in text
        assert "Latest unusable summary" not in text
        if latest_status == "stale":
            assert "Earlier usable summary" not in text

    def test_zh_placeholder_without_summary(self, temp_project):
        _setup_db(
            str(temp_project / ".claude"),
            files=[("a.py", "h", "P", "Core", "[]")],
            clusters=[("raw_name", None, "[]", 1)],
            cluster_members=[(1, "a.py")],
        )
        text = self._render(temp_project, lang="zh-CN")
        assert "(暂无描述)" in text
