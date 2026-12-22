"""Tests for permission_gate.py: whitelist decisions, deny precedence, and fail-open IO."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parent.parent / "hooks" / "permission_gate.py"
spec = importlib.util.spec_from_file_location("permission_gate_tested", MODULE_PATH)
assert spec and spec.loader
gate = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = gate
spec.loader.exec_module(gate)

REMY_SRC = Path(__file__).resolve().parent.parent / "remy-src"
if str(REMY_SRC) not in sys.path:
    sys.path.insert(0, str(REMY_SRC))
import remy_config


@pytest.fixture(autouse=True)
def isolated_temp_root(tmp_path, monkeypatch):
    """Isolate the simulated session from the calling terminal."""
    fake = tmp_path / "fake_system_temp"
    fake.mkdir()
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    yield fake


@pytest.fixture(autouse=True)
def isolated_remy_user_config(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.delenv('REMY_CC_HOME', raising=False)
    monkeypatch.setattr(remy_config.Path, "home", classmethod(lambda _cls: home))
    monkeypatch.delenv("REMY_PERMISSION_GATE", raising=False)
    with remy_config._CACHE_LOCK:
        remy_config._FILE_CACHE.clear()
    yield
    with remy_config._CACHE_LOCK:
        remy_config._FILE_CACHE.clear()


def _run_hook(stdin_bytes, home, *args):
    env = dict(os.environ)
    env.pop("REMY_PERMISSION_GATE", None)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    proc = subprocess.run(
        [sys.executable, str(MODULE_PATH), *args],
        input=stdin_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env, timeout=60,
    )
    return proc.returncode, proc.stdout.decode("utf-8", "replace").strip()


def _payload(cwd, tool="Write", path=".claude/temp_task/x.json"):
    return json.dumps(
        {"tool_name": tool, "tool_input": {"file_path": path}, "cwd": str(cwd)}
    ).encode("utf-8")


def _write_project_config(cwd, values):
    claude_dir = Path(cwd) / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    (claude_dir / "remy-config.json").write_text(
        json.dumps({"schema_version": "1.0.0", "values": values}), encoding="utf-8"
    )


class TestDecide:
    @pytest.mark.parametrize("path", [
        ".claude/temp_task/x.json",
        ".claude/temp_task/sub/deep.json",
        ".claude/temp_decisions/d.md",
        ".claude/history/reports/r.md",
        ".claude/project_tree.md",
        ".claude/logic_tree_view.md",
        ".claude/logic_index.db",
        ".claude/logic_index_dirty.lock",
        ".claude/tree_config",
    ])
    def test_system_artifacts_allowed(self, tmp_path, path):
        assert gate.decide(str(tmp_path), "Write", path) == "allow"

    def test_absolute_path_allowed(self, tmp_path):
        target = tmp_path / ".claude" / "temp_task" / "x.json"
        assert gate.decide(str(tmp_path), "Edit", str(target)) == "allow"

    def test_artifact_read_allowed(self, tmp_path):
        assert gate.decide(str(tmp_path), "Read", ".claude/temp_task/x.json") == "allow"

    @pytest.mark.parametrize("tool", ["Grep", "Glob"])
    def test_artifact_search_allowed(self, tmp_path, tool):
        assert gate.decide(str(tmp_path), tool, ".claude/temp_task") == "allow"

    @pytest.mark.parametrize("path", [
        ".claude/temp_task/x.json",
        ".claude/settings.json",
        ".claude/unknown.md",
        "src/main.py",
    ])
    def test_read_write_symmetry(self, tmp_path, path):
        assert gate.decide(str(tmp_path), "Read", path) == gate.decide(str(tmp_path), "Write", path)

    @pytest.mark.parametrize("tool", ["Grep", "Glob"])
    @pytest.mark.parametrize("path", [
        ".claude/temp_task/x.json",
        ".claude/settings.json",
        ".claude/unknown.md",
        "src/main.py",
    ])
    def test_search_file_target_matches_read(self, tmp_path, tool, path):
        assert gate.decide(str(tmp_path), tool, path) == gate.decide(str(tmp_path), "Read", path)

    @pytest.mark.parametrize("tool", ["Grep", "Glob"])
    def test_claude_root_search_still_prompts(self, tmp_path, tool):
        assert gate.decide(str(tmp_path), tool, ".claude") == "skip:root"

    @pytest.mark.parametrize("path", [
        ".claude/settings.json",
        ".claude/settings.local.json",
        ".claude/SETTINGS.LOCAL.JSON",
        ".claude/remy-config.json",
        ".claude/temp_task/../settings.json",
    ])
    def test_settings_denied(self, tmp_path, path):
        assert gate.decide(str(tmp_path), "Edit", path) == "skip:denied"

    @pytest.mark.parametrize("path", [
        ".claude/settings.json",
        ".claude/settings.local.json",
        ".claude/remy-config.json",
    ])
    @pytest.mark.parametrize("tool", ["Read", "Grep", "Glob"])
    def test_settings_read_denied(self, tmp_path, tool, path):
        assert gate.decide(str(tmp_path), tool, path) == "skip:denied"

    @pytest.mark.parametrize("path", [
        "src/main.py",
        ".claude/temp_task/../../outside.txt",
    ])
    def test_outside_claude_skipped(self, tmp_path, path):
        assert gate.decide(str(tmp_path), "Edit", path) == "skip:outside"

    def test_foreign_project_claude_skipped(self, tmp_path):
        other = tmp_path / "other" / ".claude" / "temp_task"
        other.mkdir(parents=True)
        cwd = tmp_path / "proj"
        cwd.mkdir()
        assert gate.decide(str(cwd), "Write", str(other / "x.json")) == "skip:outside"

    def test_unlisted_claude_file_skipped(self, tmp_path):
        assert gate.decide(str(tmp_path), "Edit", ".claude/unknown.md") == "skip:unlisted"

    def test_claude_root_skipped(self, tmp_path):
        assert gate.decide(str(tmp_path), "Edit", ".claude") == "skip:root"

    def test_other_tools_skipped(self, tmp_path):
        assert gate.decide(str(tmp_path), "Bash", ".claude/temp_task/x.json") == "skip:tool"

    def test_empty_path_skipped(self, tmp_path):
        assert gate.decide(str(tmp_path), "Edit", "") == "skip:no_path"

    @pytest.mark.skipif(sys.platform != "win32", reason="drive-letter semantics are Windows-only")
    def test_cross_drive_skipped(self):
        assert gate.decide("Z:\\proj", "Edit", "C:\\other\\.claude\\temp_task\\x.json") == "skip:outside"

    def test_repeated_calls_are_stable(self, tmp_path):
        results = {gate.decide(str(tmp_path), "Write", ".claude/temp_task/x.json") for _ in range(3)}
        assert results == {"allow"}


class TestMemoryDecide:
    @pytest.fixture(autouse=True)
    def fake_home(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir(exist_ok=True)
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
        self.projects = home / ".claude" / "projects"
        yield

    def test_memory_file_not_autoapproved(self, tmp_path):
        target = self.projects / "D--some-project" / "memory" / "MEMORY.md"
        assert gate.decide(str(tmp_path), "Write", str(target)) != "allow"

    def test_memory_nested_file_not_autoapproved(self, tmp_path):
        target = self.projects / "D--some-project" / "memory" / "sub" / "note.md"
        assert gate.decide(str(tmp_path), "Edit", str(target)) != "allow"

    def test_any_project_slug_not_autoapproved(self, tmp_path):
        target = self.projects / "C--another-project" / "memory" / "fact.md"
        assert gate.decide(str(tmp_path), "Write", str(target)) != "allow"

    def test_memory_read_not_autoapproved(self, tmp_path):
        target = self.projects / "D--some-project" / "memory" / "MEMORY.md"
        assert gate.decide(str(tmp_path), "Read", str(target)) != "allow"

    def test_non_memory_sibling_skipped(self, tmp_path):
        target = self.projects / "D--some-project" / "other" / "x.json"
        assert gate.decide(str(tmp_path), "Write", str(target)) == "skip:outside"

    def test_project_slug_root_file_skipped(self, tmp_path):
        target = self.projects / "D--some-project" / "memory.md"
        assert gate.decide(str(tmp_path), "Write", str(target)) == "skip:outside"

    def test_memory_dir_itself_skipped(self, tmp_path):
        target = self.projects / "D--some-project" / "memory"
        assert gate.decide(str(tmp_path), "Write", str(target)) == "skip:outside"

    @pytest.mark.parametrize("tool", ["Grep", "Glob"])
    def test_memory_dir_search_not_autoapproved(self, tmp_path, tool):
        target = self.projects / "D--some-project" / "memory"
        assert gate.decide(str(tmp_path), tool, str(target)) != "allow"

    @pytest.mark.parametrize("tool", ["Grep", "Glob"])
    def test_memory_file_search_not_autoapproved(self, tmp_path, tool):
        target = self.projects / "D--some-project" / "memory" / "MEMORY.md"
        assert gate.decide(str(tmp_path), tool, str(target)) != "allow"

    @pytest.mark.parametrize("tool", ["Grep", "Glob"])
    def test_project_slug_root_search_skipped(self, tmp_path, tool):
        target = self.projects / "D--some-project"
        assert gate.decide(str(tmp_path), tool, str(target)) == "skip:outside"

    def test_projects_root_file_skipped(self, tmp_path):
        target = self.projects / "stray.md"
        assert gate.decide(str(tmp_path), "Write", str(target)) == "skip:outside"

    def test_traversal_out_of_memory_skipped(self, tmp_path):
        target = self.projects / "D--some-project" / "memory" / ".." / ".." / "escape.md"
        assert gate.decide(str(tmp_path), "Write", str(target)) == "skip:outside"

    def test_other_tools_still_skipped(self, tmp_path):
        target = self.projects / "D--some-project" / "memory" / "MEMORY.md"
        assert gate.decide(str(tmp_path), "Bash", str(target)) == "skip:tool"


class TestTempDecide:
    def test_temp_file_not_autoapproved(self, tmp_path, isolated_temp_root):
        target = isolated_temp_root / "probe" / "script.py"
        assert gate.decide(str(tmp_path), "Write", str(target)) != "allow"

    def test_temp_nested_edit_not_autoapproved(self, tmp_path, isolated_temp_root):
        target = isolated_temp_root / "a" / "b" / "data.json"
        assert gate.decide(str(tmp_path), "Edit", str(target)) != "allow"

    def test_temp_read_not_autoapproved(self, tmp_path, isolated_temp_root):
        target = isolated_temp_root / "tasks" / "agent.output"
        assert gate.decide(str(tmp_path), "Read", str(target)) != "allow"

    @pytest.mark.parametrize("tool", ["Grep", "Glob"])
    def test_temp_dir_search_not_autoapproved(self, tmp_path, isolated_temp_root, tool):
        target = isolated_temp_root / "tasks"
        assert gate.decide(str(tmp_path), tool, str(target)) != "allow"

    @pytest.mark.parametrize("tool", ["Grep", "Glob"])
    def test_temp_root_search_not_autoapproved(self, tmp_path, isolated_temp_root, tool):
        assert gate.decide(str(tmp_path), tool, str(isolated_temp_root)) != "allow"

    def test_traversal_out_of_temp_skipped(self, tmp_path, isolated_temp_root):
        target = isolated_temp_root / ".." / "escape.py"
        assert gate.decide(str(tmp_path), "Write", str(target)) == "skip:outside"

    def test_other_tools_still_skipped(self, tmp_path, isolated_temp_root):
        target = isolated_temp_root / "script.py"
        assert gate.decide(str(tmp_path), "Bash", str(target)) == "skip:tool"

    def test_project_claude_inside_temp_keeps_deny(self, isolated_temp_root):
        cwd = isolated_temp_root / "proj"
        (cwd / ".claude").mkdir(parents=True)
        assert gate.decide(str(cwd), "Edit", ".claude/settings.json") == "skip:denied"


class TestSuiteDecide:
    @pytest.fixture(autouse=True)
    def fake_home(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir(exist_ok=True)
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
        self.claude_home = home / ".claude"
        yield

    @pytest.mark.parametrize("tool", ["Read", "Grep", "Glob"])
    @pytest.mark.parametrize("sub", ["skills", "output-styles", "hooks"])
    def test_suite_file_readonly_allowed(self, tmp_path, tool, sub):
        target = self.claude_home / sub / "remy-plan" / "halt_protocol.md"
        assert gate.decide(str(tmp_path), tool, str(target)) == "allow"

    @pytest.mark.parametrize("tool", ["Grep", "Glob"])
    def test_suite_dir_search_allowed(self, tmp_path, tool):
        target = self.claude_home / "skills" / "remy-plan"
        assert gate.decide(str(tmp_path), tool, str(target)) == "allow"

    @pytest.mark.parametrize("tool", ["Read", "Grep", "Glob", "Edit", "Write"])
    @pytest.mark.parametrize("relative", ["rules", "rules/communication.md"])
    def test_rules_do_not_expand_suite_autoapproval(self, tmp_path, tool, relative):
        target = self.claude_home / relative
        assert gate.decide(str(tmp_path), tool, str(target)) == "skip:outside"

    @pytest.mark.parametrize("tool", ["Edit", "Write"])
    def test_suite_file_write_skipped(self, tmp_path, tool):
        target = self.claude_home / "skills" / "remy-plan" / "SKILL.md"
        assert gate.decide(str(tmp_path), tool, str(target)) == "skip:outside"

    @pytest.mark.parametrize("name", ["settings.json", "settings.local.json", "CLAUDE.md", ".credentials.json"])
    def test_claude_home_root_files_skipped(self, tmp_path, name):
        target = self.claude_home / name
        assert gate.decide(str(tmp_path), "Read", str(target)) == "skip:outside"

    def test_traversal_out_of_suite_dir_skipped(self, tmp_path):
        target = self.claude_home / "skills" / ".." / "settings.json"
        assert gate.decide(str(tmp_path), "Read", str(target)) == "skip:outside"

    def test_other_tools_still_skipped(self, tmp_path):
        target = self.claude_home / "skills" / "remy-plan" / "SKILL.md"
        assert gate.decide(str(tmp_path), "Bash", str(target)) == "skip:tool"


class TestPlanPermissions:
    @pytest.fixture(autouse=True)
    def home(self, tmp_path, monkeypatch):
        home = tmp_path / "plan_home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
        return home

    @pytest.mark.parametrize("tool", ["Edit", "Write"])
    @pytest.mark.parametrize("relative", ["plan.md", "nested/plan.MD"])
    def test_plan_markdown_has_no_implicit_grant(self, tmp_path, home, tool, relative):
        assert gate.decide(str(tmp_path), tool, str(home / ".claude" / "plans" / relative)) != "allow"
        assert gate.decide(str(tmp_path), tool, str(tmp_path / "plans" / relative)) != "allow"
        assert gate.decide(str(tmp_path), tool, "plans/new_plan.md") != "allow"

    @pytest.mark.parametrize("relative", [
        "plans/script.py", "plans/settings.json", "plans/../outside.md",
        "plans_other/plan.md", "src/plan.md", "plans",
    ])
    def test_other_workspace_paths_not_granted(self, tmp_path, relative):
        assert gate.decide(str(tmp_path), "Write", relative) != "allow"

    @pytest.mark.parametrize("tool", ["Read", "Grep", "Glob", "NotebookEdit", "Bash"])
    def test_plan_rule_does_not_grant_other_tools(self, tmp_path, home, tool):
        target = home / ".claude" / "plans" / "plan.md"
        assert gate.decide(str(tmp_path), tool, str(target)) != "allow"

    def test_home_traversal_not_granted(self, tmp_path, home):
        target = home / ".claude" / "plans" / ".." / "settings.json"
        assert gate.decide(str(tmp_path), "Edit", str(target)) != "allow"

    def test_symlink_escape_not_granted(self, tmp_path, home):
        plans = home / ".claude" / "plans"
        plans.mkdir(parents=True)
        outside = home / "outside.md"
        outside.write_text("original", encoding="utf-8")
        link = plans / "linked.md"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            pytest.skip("symlinks unavailable")
        assert gate.decide(str(tmp_path), "Edit", str(link)) != "allow"

    def test_plan_root_symlink_not_granted(self, tmp_path, home):
        outside = home / "outside"
        outside.mkdir()
        (home / ".claude").mkdir()
        plans = home / ".claude" / "plans"
        try:
            plans.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("symlinks unavailable")
        assert gate.decide(str(tmp_path), "Write", str(plans / "plan.md")) != "allow"

    def test_plan_permission_hook_output(self, tmp_path, home):
        target = home / ".claude" / "plans" / "plan.md"
        rc, out = _run_hook(_payload(tmp_path, "Write", str(target)), home)
        assert rc == 0
        assert not out


    def test_old_preview_preference_no_longer_grants_plan_edits(self, tmp_path, home):
        _write_project_config(tmp_path, {"REMY_PERMISSION_PLANS": "true"})
        rc, out = _run_hook(_payload(tmp_path, "Edit", "plans/design.md"), home)
        assert rc == 0 and not out
        assert gate.decide(str(tmp_path), "Edit", "plans/design.md") == gate.decide(
            str(tmp_path), "Edit", "docs/design.md")


class TestGateEnabled:
    def test_default_is_enabled(self, tmp_path):
        assert gate.gate_enabled(str(tmp_path)) is True

    def test_env_off_disables(self, tmp_path, monkeypatch):
        monkeypatch.setenv("REMY_PERMISSION_GATE", "false")
        assert gate.gate_enabled(str(tmp_path)) is False

    def test_project_config_off_disables(self, tmp_path):
        _write_project_config(tmp_path, {"REMY_PERMISSION_GATE": "false"})
        assert gate.gate_enabled(str(tmp_path)) is False


class TestMainIO:
    def test_allow_emits_documented_decision(self, tmp_path):
        rc, out = _run_hook(_payload(tmp_path), tmp_path / "home")
        assert rc == 0
        assert json.loads(out) == gate.ALLOW_DECISION

    def test_read_allow_emits_documented_decision(self, tmp_path):
        rc, out = _run_hook(_payload(tmp_path, "Read"), tmp_path / "home")
        assert rc == 0
        assert json.loads(out) == gate.ALLOW_DECISION

    def test_grep_path_field_emits_documented_decision(self, tmp_path):
        stdin_bytes = json.dumps(
            {"tool_name": "Grep",
             "tool_input": {"pattern": "x", "path": ".claude/temp_task"},
             "cwd": str(tmp_path)}
        ).encode("utf-8")
        rc, out = _run_hook(stdin_bytes, tmp_path / "home")
        assert rc == 0
        assert json.loads(out) == gate.ALLOW_DECISION

    def test_grep_without_path_emits_nothing(self, tmp_path):
        stdin_bytes = json.dumps(
            {"tool_name": "Grep", "tool_input": {"pattern": "x"}, "cwd": str(tmp_path)}
        ).encode("utf-8")
        rc, out = _run_hook(stdin_bytes, tmp_path / "home")
        assert rc == 0
        assert out == ""

    @pytest.mark.parametrize("stdin_bytes", [b"", b"not json at all", b"[1, 2]"])
    def test_malformed_stdin_fails_open(self, tmp_path, stdin_bytes):
        rc, out = _run_hook(stdin_bytes, tmp_path / "home")
        assert rc == 0
        assert out == ""

    def test_denied_path_emits_nothing(self, tmp_path):
        rc, out = _run_hook(_payload(tmp_path, "Edit", ".claude/settings.json"), tmp_path / "home")
        assert rc == 0
        assert out == ""

    def test_gate_off_via_project_config_emits_nothing(self, tmp_path):
        _write_project_config(tmp_path, {"REMY_PERMISSION_GATE": "false"})
        rc, out = _run_hook(_payload(tmp_path), tmp_path / "home")
        assert rc == 0
        assert out == ""

    def test_trace_flag_writes_log(self, tmp_path):
        rc, out = _run_hook(_payload(tmp_path), tmp_path / "home", "--trace")
        assert rc == 0
        assert json.loads(out) == gate.ALLOW_DECISION
        log = tmp_path / ".claude" / "temp_log" / "permission_gate_trace.log"
        assert log.is_file()
        assert "outcome=allow" in log.read_text(encoding="utf-8")


@pytest.mark.parametrize("tool", ["Read", "Grep", "Glob"])
def test_read_directory_requires_bound_project_and_never_grants_edits(tmp_path, monkeypatch, tool):
    project, other, shared = [tmp_path / name for name in ("alpha", "beta", "shared")]
    for directory in (project, other, shared):
        directory.mkdir()
    child = project / "sub"
    child.mkdir()
    target = str(shared / "doc.txt")
    saved = gate.policy.change_grant(project, gate.policy.grant_view(project)["revision"], str(shared), "read")
    assert gate.decide(str(project), tool, target) != "allow"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    assert gate.decide(str(child), tool, target) == "allow"
    assert gate.decide(str(child), "Write", target) != "allow"
    assert gate.decide(str(child), tool, str(shared / ".claude" / "settings.json")) != "allow"
    assert gate.decide(str(child), tool, str(shared.parent / "shared-other" / "doc.txt")) != "allow"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(other))
    assert gate.decide(str(project), tool, target) != "allow"
    assert gate.policy.change_grant(project, gate.policy.grant_view(project)["revision"], saved[0]['path'], 'remove') == []
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    assert gate.decide(str(child), tool, target) != "allow"


def test_project_cannot_expand_global_approval(tmp_path, monkeypatch):
    project = tmp_path / "p"
    child = project / "nested"
    child.mkdir(parents=True)
    monkeypatch.setenv('CLAUDE_PROJECT_DIR', str(project))
    key = 'REMY_PERMISSION_SUITE_READ'
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('USERPROFILE', str(tmp_path / 'home'))
    remy_config.save_config(remy_config.user_config_path(), {key:'false'})
    _write_project_config(project, {key:'true'})
    assert gate.decide(str(child), 'Read', str(tmp_path / 'home' / '.claude' / 'skills' / 's' / 'SKILL.md')) != 'allow'
    assert gate.policy.switches(project)[key] == {'enabled':False,'source':'user'}
    assert gate.decide(str(child), 'Write', '../.claude/temp_task/task.json') == 'allow'
    for path in ('../.claude/temp_task/experiment.py','../.claude/temp_other/task.json','../.claude/settings.json'):
        assert gate.decide(str(child), 'Write', path) != 'allow'
    _write_project_config(project, {'REMY_PERMISSION_GATE':'false'})
    monkeypatch.setenv('REMY_PERMISSION_GATE','true')
    assert gate.decide(str(child), 'Read', '../.claude/temp_task/task.json') == 'skip:disabled'


def test_invalid_config_and_corrupt_grant_never_approve(tmp_path,monkeypatch):
    root=tmp_path/'workspace'
    root.mkdir()
    monkeypatch.setenv('CLAUDE_PROJECT_DIR',str(root))
    path=gate.policy._store(root)
    path.parent.mkdir(parents=True)
    path.write_text('{',encoding='utf-8')
    assert gate.decide(str(root),'Read',str(tmp_path/'x')) == 'skip:invalid_policy'
    _write_project_config(root, {'REMY_PERMISSION_GATE':'maybe'})
    assert not gate.gate_enabled(str(root))
