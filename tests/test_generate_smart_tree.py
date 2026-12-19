import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks" / "tree_system"))
from generate_smart_tree import TreeGenerator
from view_budget import bounded_view


def test_view_limit_preserves_exact_fit_and_stops_on_overflow():
    entry = "x" * 119_999
    assert bounded_view([entry], suffix="!", notice="...") == entry + "!"

    def rows():
        yield "keep"
        yield "🌳" * 59_997
        yield "xx"
        pytest.fail("read beyond the first omitted row")

    assert bounded_view(rows(), suffix="!", notice="...") == "keep...!"


@pytest.fixture
def tree_project(tmp_path):
    (tmp_path / ".claude").mkdir()
    config = tmp_path / ".claude" / "tree_config"
    config.write_text(". -depth 5\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "sub1").mkdir()
    (tmp_path / "src" / "sub1" / "deep").mkdir()
    (tmp_path / "src" / "sub2").mkdir()
    (tmp_path / "src" / "sub1" / "a.py").write_text("")
    (tmp_path / "src" / "sub1" / "deep" / "b.py").write_text("")
    (tmp_path / "src" / "sub2" / "c.py").write_text("")
    (tmp_path / "README.md").write_text("")
    original_cwd = os.getcwd()
    os.chdir(tmp_path)
    yield tmp_path
    os.chdir(original_cwd)


def test_default_template_prunes_build_and_cache_directories(tmp_path):
    for name in ("target", ".pytest_cache", ".mypy_cache", ".ruff_cache"):
        (tmp_path / "crate" / name).mkdir(parents=True)
    (tmp_path / "target").touch()
    text = TreeGenerator(tmp_path).build_tree()
    assert "target/" not in text and "cache/" not in text
    assert "target" in text  # A regular file with this name is not a build directory.


def test_zero_root_quota_does_not_turn_into_unlimited_depth(tree_project):
    (tree_project / ".claude/tree_config").write_text(". -depth 0 -if_file true\n")
    text = TreeGenerator(tree_project).build_tree()
    assert "README.md" in text and "src/" in text
    assert "sub1/" not in text and "b.py" not in text


def test_custom_manual_rules_are_preserved(tree_project):
    (tree_project / "target").mkdir()
    (tree_project / ".claude/tree_config").write_text(". -depth 2\nsrc -depth -1 -if_file true\n")
    assert "target/" in TreeGenerator(tree_project).build_tree()
    assert "b.py" in TreeGenerator(tree_project).build_tree()
    assert "b.py" not in TreeGenerator(tree_project).build_tree(max_depth=2)


@pytest.mark.parametrize("depth", [2, None])
def test_wide_tree_keeps_whole_entries_and_closing_tag(tree_project, monkeypatch, depth):
    names = [f"{i:04}-{'🌳' * 50}.py" for i in range(1600)]
    monkeypatch.setattr(os, "listdir", lambda path: names)
    text = TreeGenerator(tree_project).build_tree(max_depth=depth)
    disk_text = text.replace("\n", os.linesep)
    assert len(disk_text.encode("utf-16-le")) // 2 <= 120_000
    assert text.startswith("<project_tree>\n") and text.endswith("\n</project_tree>")
    assert "truncated" in text and names[0] in text and names[-1] not in text
    entries = text.splitlines()[1:-2]
    assert [line[4:] for line in entries] == names[:len(entries)]


class TestBuildTreeMaxDepth:
    def test_max_depth_none_no_truncation(self, tree_project):
        gen = TreeGenerator(str(tree_project))
        result = gen.build_tree(max_depth=None)
        assert "deep/" in result
        assert "b.py" in result

    def test_max_depth_1_truncates(self, tree_project):
        gen = TreeGenerator(str(tree_project))
        result = gen.build_tree(max_depth=1)
        assert "src/" in result
        assert "sub1/" not in result
        assert "a.py" not in result

    def test_max_depth_2_shows_second_level(self, tree_project):
        gen = TreeGenerator(str(tree_project))
        result = gen.build_tree(max_depth=2)
        assert "sub1/" in result
        assert "sub2/" in result
        assert "deep/" not in result

    def test_max_depth_0_empty_tree(self, tree_project):
        gen = TreeGenerator(str(tree_project))
        result = gen.build_tree(max_depth=0)
        assert "src/" not in result
        assert "<project_tree>" in result

    def test_monotonic_depth_output(self, tree_project):
        gen = TreeGenerator(str(tree_project))
        lines_0 = gen.build_tree(max_depth=0).count("\n")
        gen2 = TreeGenerator(str(tree_project))
        lines_1 = gen2.build_tree(max_depth=1).count("\n")
        gen3 = TreeGenerator(str(tree_project))
        lines_2 = gen3.build_tree(max_depth=2).count("\n")
        assert lines_0 <= lines_1 <= lines_2
