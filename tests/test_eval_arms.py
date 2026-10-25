"""Tests for eval/arms.py RemyTools dispatch (database_override routing)."""
import os
import sys

_REMY_ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, _REMY_ROOT)


class TestRemyToolsDispatch:
    def _tools(self, db_dir):
        from eval.arms import RemyTools
        db_path = db_dir / ".claude" / "logic_index.db"
        tools = RemyTools(db_path)
        tools.load()
        return tools

    def test_dispatch_routes_override_and_returns_query_text(self, db_dir):
        tools = self._tools(db_dir)
        out = tools.dispatch("query_symbol", {"name": "main"})
        assert not out.startswith("ERROR")
        assert "a.py::main" in out

    def test_dispatch_unknown_tool_returns_message(self, db_dir):
        tools = self._tools(db_dir)
        assert tools.dispatch("no_such_tool", {}) == "unknown tool: no_such_tool"

    def test_dispatch_before_load_reports_not_loaded(self, db_dir):
        from eval.arms import RemyTools
        tools = RemyTools(db_dir / ".claude" / "logic_index.db")
        tools._schemas["query_symbol"] = {}
        assert tools.dispatch("query_symbol", {"name": "main"}) == (
            "Remy MCP tools are not loaded"
        )


class TestEnrichChannel:
    """The enrichment arms must differ only in what they ask the hook for."""

    def _record(self, monkeypatch, declare_range):
        from eval import enrich_channel

        seen = {}

        def fake_fetch(binary, root, rel, start, end, declare):
            seen.update(binary=binary, root=root, rel=rel, start=start, end=end,
                        declare=declare)
            return "<logic_context>x</logic_context>"

        monkeypatch.setattr(enrich_channel, "fetch_context", fake_fetch)
        channel = enrich_channel.EnrichedRead(
            ".",
            lambda name, args: "BODY",
            declare_range=declare_range,
        )
        return channel, seen

    def test_declared_arm_asks_for_the_line_range(self, monkeypatch):
        channel, seen = self._record(monkeypatch, declare_range=True)
        out = channel("read", {"path": "a.py", "start_line": 10, "end_line": 29})
        assert seen["declare"] is True
        assert (seen["start"], seen["end"]) == (10, 29)
        assert out.startswith("BODY") and "<logic_context>" in out

    def test_file_arm_does_not_declare_a_range(self, monkeypatch):
        channel, seen = self._record(monkeypatch, declare_range=False)
        channel("read", {"path": "a.py", "start_line": 10, "end_line": 29})
        assert seen["declare"] is False

    def test_other_tools_are_untouched(self, monkeypatch):
        channel, seen = self._record(monkeypatch, declare_range=True)
        assert channel("grep", {"pattern": "x"}) == "BODY"
        assert seen == {}

    def test_missing_context_leaves_the_result_alone(self, monkeypatch):
        from eval import enrich_channel

        monkeypatch.setattr(enrich_channel, "fetch_context", lambda *a, **k: "")
        channel = enrich_channel.EnrichedRead(".", lambda n, x: "BODY",
                                              declare_range=True)
        assert channel("read", {"path": "a.py"}) == "BODY"

    def test_absent_binary_yields_no_context(self, tmp_path):
        from eval.enrich_channel import fetch_context
        assert fetch_context(tmp_path / "missing.exe", tmp_path, "a.py",
                             1, 2, True) == ""
