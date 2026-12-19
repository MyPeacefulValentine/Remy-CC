"""合成夹具测试；真实 transcript 由模块守卫拒绝打开。"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("inventory_tested",
                                               os.path.join(HERE, "inventory.py"))
assert _spec and _spec.loader
inventory = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(inventory)

SESSION = "s-1"
OTHER = "s-2"
FIXTURES: TemporaryDirectory[str]


def _open_fixture(path: str, mode: str):
    root = os.path.normcase(os.path.realpath(FIXTURES.name))
    resolved = os.path.normcase(os.path.realpath(path))
    try:
        allowed = os.path.commonpath([root, resolved]) == root
    except ValueError:
        allowed = False
    if not allowed or mode != "rb":
        raise AssertionError("session reader must only read synthetic fixtures")
    return open(path, mode)


_reader_guard = patch.object(inventory, "open", _open_fixture, create=True)


def setUpModule() -> None:
    global FIXTURES
    FIXTURES = TemporaryDirectory(prefix="sidebar-fixtures-")
    _reader_guard.start()


def tearDownModule() -> None:
    _reader_guard.stop()
    FIXTURES.cleanup()


def user(uuid: str, parent: str | None, text: Any = "请求", **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {"type": "user", "uuid": uuid, "parentUuid": parent,
                           "sessionId": SESSION, "isSidechain": False,
                           "message": {"role": "user", "content": text}}
    row.update(extra)
    return row


def assistant(uuid: str, parent: str | None, tool: str | None = None) -> dict[str, Any]:
    content: list[dict[str, Any]] = [{"type": "text", "text": "答"}]
    if tool:
        content.append({"type": "tool_use", "id": tool, "name": "Bash", "input": {}})
    return {"type": "assistant", "uuid": uuid, "parentUuid": parent,
            "sessionId": SESSION, "isSidechain": False,
            "message": {"role": "assistant", "content": content}}


def scan_rows(rows: list[dict[str, Any]], session: str = SESSION) -> dict[str, Any]:
    path = os.path.join(FIXTURES.name, "_tmp_rows.jsonl")
    try:
        with open(path, "wb") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False).encode("utf-8") + b"\n")
        return inventory.scan(path, session)
    finally:
        if os.path.exists(path):
            os.remove(path)


class RequestFilter(unittest.TestCase):
    def test_plain_composer_request_is_kept(self):
        self.assertEqual(inventory.request_text(user("u1", None, "  好  的\n继续  ")),
                         "好 的 继续")

    def test_interruption_keeps_branch_link_but_not_a_request_number(self):
        notice = '[Request interrupted by user]'
        for content in (notice, [{'type': 'text', 'text': f'\n{notice}\n'}]):
            with self.subTest(content=content):
                result = scan_rows([user('before', None, '处理第一项'), user('stop', 'before', content),
                                    user('after', 'stop', '下一项测试用例')])
                self.assertEqual(result['branch'], 'confirmed')
                self.assertEqual(result['members'], ['before', 'stop', 'after'])
                self.assertEqual(result['counts']['requests'], 2)
                self.assertEqual([r['uuid'] for r in result['requests']], ['before', 'after'])

    def test_interruption_discussion_is_still_navigable(self):
        notice = '[Request interrupted by user]'
        for text in (f'这个 {notice} 是什么？', f'{notice} 还在', 'interrupted',
                     f'<pasted_content id="ab12">{notice}</pasted_content>'):
            with self.subTest(text=text):
                self.assertIsNotNone(inventory.request_text(user('question', None, text)))
        image = [{'type': 'image'}, {'type': 'text', 'text': notice}]
        self.assertEqual(inventory.request_text(user('image', None, image)), notice)

    def test_paste_cleaned_before_preview_budget(self):
        body = '请整理示例项目中的几组数据，并标注不同之处。' * 5
        wrapped = f'<pasted_content id="ab12">\n{body}\n</pasted_content id="ab12">'
        result = scan_rows([user('paste', None, wrapped)])
        self.assertEqual([(r['uuid'], r['preview']) for r in result['requests']],
                         [('paste', body[:79] + '…')])

    def test_inline_paste_and_adjacent_followup(self):
        for closing in ('</pasted_content>', '</pasted_content id="ab12">', r'<\pasted_content id="ab12">'):
            for gap in ('', ' ', '\n'):
                with self.subTest(closing=closing, gap=gap):
                    text = f'<pasted_content id="ab12">{gap}继续开发{gap}{closing}额外说明'
                    self.assertEqual(inventory.request_text(user('u', None, text)), '继续开发 额外说明')

    def test_blank_paste_does_not_remove_navigation_target(self):
        text = '<pasted_content id="a123">\n  \n</pasted_content>'
        result = scan_rows([user('blank', None, text), user('next', 'blank', '后续')])
        self.assertEqual([(r['uuid'], r['preview']) for r in result['requests']],
                         [('blank', '［粘贴内容］'), ('next', '后续')])

    def test_english_labels_only_replace_empty_media(self):
        image = [{'type': 'image'}, {'type': 'text', 'text': '[Image #1]'}]
        paste = '<pasted_content id="a123"> </pasted_content>'
        self.assertEqual(inventory.request_text(user('a', None, image), 'en'), '[Image]')
        self.assertEqual(inventory.request_text(user('b', None, paste), 'en'), '[Paste]')
        self.assertEqual(inventory.request_text(user('c', None, '［图片］'), 'en'), '［图片］')

    def test_multiple_pastes_keep_text_in_order(self):
        blocks = [{'type': 'text', 'text': '<pasted_content id="abcd">\r\n第一段\r\n</pasted_content>'},
                  {'type': 'text', 'text': '<pasted_content id="f001">\n第二段\n</pasted_content id="f001">'},
                  {'type': 'text', 'text': '比较一下'}]
        self.assertEqual(inventory.request_text(user('u', None, blocks)), '第一段 第二段 比较一下')

    def test_pasted_code_remains_code_not_command(self):
        body = '/usr/bin/test <span>原样</span> & `a < b`'
        text = f'<pasted_content id="1234">\n{body}\n</pasted_content>'
        self.assertEqual(inventory.request_text(user('u', None, text)), body)

    def test_literal_markup_and_unpaired_paste_are_preserved(self):
        for text in ['<tag id="ab12">测试</tag>', '<pasted_content>示例</pasted_content>',
                     '<pasted_content id="abcd">\n正文\n</pasted_content id="aaaa">',
                     '<pasted_content id="ab12">\n未结束',
                     '```xml\n<pasted_content id="ab12">\n示例\n</pasted_content>\n```',
                     '解释 <pasted_content id="ab12">示例</pasted_content>', '[Image #2] 是什么意思？']:
            with self.subTest(text=text):
                self.assertEqual(inventory.request_text(user('u', None, text)), ' '.join(text.split()))

    def test_attached_image_preview_prioritizes_question_not_local_path(self):
        blocks = [{'type': 'image'}, {'type': 'text', 'text': '[Image #15] 这是什么意思？'},
                  {'type': 'text', 'text': '[Image: source: C:\\example folder\\private.jpg]'}]
        self.assertEqual(inventory.request_text(user('u', None, blocks)), '这是什么意思？')
        self.assertEqual(inventory.request_text(user('u', None, [blocks[0], blocks[2]])), '［图片］')
        self.assertEqual(inventory.request_text(user('u', None, [blocks[2]])), blocks[2]['text'])

    def test_image_and_paste_do_not_expose_wrappers(self):
        blocks = [{'type': 'image'}, {'type': 'text', 'text': '[Image #1]'},
                  {'type': 'text', 'text': '<pasted_content id="0abc">\n找出差异\n</pasted_content>'}]
        self.assertEqual(inventory.request_text(user('u', None, blocks)), '找出差异')
        self.assertIsNone(inventory.request_text(user('u', None, blocks + [{'type': 'tool_result'}])))

    def test_non_human_origin_is_dropped(self):
        self.assertIsNone(inventory.request_text(
            user("u1", None, "x", origin={"kind": "task-notification"})))

    def test_tool_result_and_meta_are_dropped(self):
        self.assertIsNone(inventory.request_text(
            user("u1", None, [{"type": "tool_result", "tool_use_id": "t", "content": "x"}])))
        self.assertIsNone(inventory.request_text(user("u1", None, "x", isMeta=True)))
        self.assertIsNone(inventory.request_text(user("u1", None, "x", sourceToolUseID="t")))

    def test_command_wrapper_and_summary_are_dropped(self):
        for text in ("<command-name>/compact</command-name>",
                     "/example start",
                     "<local-command-stdout>x</local-command-stdout>"):
            self.assertIsNone(inventory.request_text(user("u1", None, text)))
        self.assertIsNone(inventory.request_text(
            user("u1", None, "摘要", isCompactSummary=True)))

    def test_other_session_row_is_dropped(self):
        rows = [user("a", None, "本会话"), user("b", "a", "外会话", sessionId=OTHER)]
        result = scan_rows(rows)
        self.assertEqual([row["uuid"] for row in result["requests"]], ["a"])
        self.assertEqual(result["counts"]["otherSession"], 1)

    def test_preview_is_bounded_and_control_free(self):
        text = inventory.request_text(user("u1", None, "字" * 400 + "\u0007"))
        self.assertIsNotNone(text)
        assert text is not None
        self.assertLessEqual(len(text), inventory.PREVIEW_CHARS)
        self.assertNotIn("\u0007", text)


class BranchSelection(unittest.TestCase):
    def test_single_terminal_is_confirmed(self):
        result = scan_rows([user("a", None), assistant("b", "a"), user("c", "b")])
        self.assertEqual(result["branch"], "confirmed")
        self.assertEqual([row["uuid"] for row in result["requests"]], ["a", "c"])

    def test_rewind_leftovers_resolved_by_leaf_record(self):
        rows = [user("a", None), user("b", "a"), user("c", "a"),
                {"type": "last-prompt", "leafUuid": "b", "sessionId": SESSION}]
        result = scan_rows(rows)
        self.assertEqual(result["branch"], "confirmed")
        self.assertEqual([row["uuid"] for row in result["requests"]], ["a", "b"])

    def test_two_terminals_without_usable_leaf_is_ambiguous(self):
        rows = [user("a", None), user("b", "a"), user("c", "a"),
                {"type": "last-prompt", "leafUuid": "zzz", "sessionId": SESSION}]
        result = scan_rows(rows)
        self.assertEqual(result["branch"], "ambiguous")
        self.assertEqual(result["requests"], [])
        self.assertGreater(result["counts"]["terminalCount"], 1)

    def test_leaf_pointing_at_interior_node_selects_its_branch(self):
        rows = [user("a", None), user("b", "a"), assistant("d", "b"),
                {"type": "last-prompt", "leafUuid": "b", "sessionId": SESSION}]
        result = scan_rows(rows)
        self.assertEqual(result["branch"], "confirmed")
        self.assertEqual([row["uuid"] for row in result["requests"]], ["a", "b"])

    def test_no_records_reports_its_own_state(self):
        self.assertEqual(scan_rows([])["branch"], "no-records")

    def test_cycle_reports_cycle_not_a_branch(self):
        rows = [{"type": "user", "uuid": "a", "parentUuid": "b", "sessionId": SESSION,
                 "message": {"role": "user", "content": "x"}},
                {"type": "user", "uuid": "b", "parentUuid": "a", "sessionId": SESSION,
                 "message": {"role": "user", "content": "y"}}]
        result = scan_rows(rows)
        self.assertEqual(result["branch"], "cycle")
        self.assertEqual(result["requests"], [])


class Compaction(unittest.TestCase):
    def test_requests_before_last_boundary_are_excluded(self):
        rows = [user("a", None, "旧一"),
                {"type": "system", "subtype": "compact_boundary", "uuid": "x1",
                 "parentUuid": "a", "sessionId": SESSION},
                user("b", "x1", "新一")]
        result = scan_rows(rows)
        self.assertEqual(result["boundary"]["kind"], "compact")
        self.assertEqual([row["preview"] for row in result["requests"]], ["新一"])

    def test_boundary_orphans_older_requests(self):
        rows = [user("a", None, "旧"),
                {"type": "system", "subtype": "compact_boundary", "sessionId": SESSION},
                user("b", None, "新")]
        self.assertEqual([row["preview"] for row in scan_rows(rows)["requests"]], ["新"])


class Robustness(unittest.TestCase):
    def test_other_session_and_sidechain_rows_are_ignored(self):
        rows = [user("a", None),
                user("z", "a", "外", sessionId=OTHER),
                user("y", "a", "子代理", isSidechain=True)]
        self.assertEqual(len(scan_rows(rows)["requests"]), 1)

    def test_partial_last_line_is_reported_not_parsed(self):
        path = os.path.join(FIXTURES.name, "_tmp_partial.jsonl")
        try:
            with open(path, "wb") as handle:
                handle.write(json.dumps(user("a", None)).encode() + b"\n")
                handle.write(b'{"type":"user","uuid":"b"')
            result = inventory.scan(path, SESSION)
        finally:
            os.remove(path)
        self.assertEqual(result["counts"]["partialLastLine"], 1)
        self.assertFalse(result["complete"])
        self.assertEqual([row["uuid"] for row in result["requests"]], ["a"])

    def test_invalid_json_lines_are_counted(self):
        path = os.path.join(FIXTURES.name, "_tmp_invalid.jsonl")
        try:
            with open(path, "wb") as handle:
                handle.write(b"{not json}\n")
                handle.write(json.dumps(user("a", None)).encode() + b"\n")
            result = inventory.scan(path, SESSION)
        finally:
            os.remove(path)
        self.assertEqual(result["counts"]["invalidLines"], 1)
        self.assertFalse(result["complete"])
        self.assertEqual(len(result["requests"]), 1)

    def test_duplicate_uuid_with_different_parent_is_counted(self):
        rows = [user("a", None), user("b", "a"), user("b", "different")]
        self.assertEqual(scan_rows(rows)["counts"]["duplicateUuid"], 1)

    def test_output_stays_within_budget(self):
        rows = [user("a", None)]
        parent = "a"
        for index in range(400):
            uuid = f"u{index:04d}"
            rows.append(user(uuid, parent, "很长的请求文字" * 20))
            parent = uuid
        result = scan_rows(rows)
        encoded = json.dumps(result, ensure_ascii=False).encode("utf-8")
        self.assertLessEqual(len(encoded), inventory.MAX_OUTPUT_BYTES)
        self.assertEqual(result["counts"]["omittedBySize"], 0)

    def test_missing_file_reports_error_not_exception(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = inventory.main([os.path.join(FIXTURES.name, "definitely-absent.jsonl"),
                                   "--session", SESSION])
        self.assertEqual(code, 1)
        self.assertIn("read-failed", buffer.getvalue())

    def test_never_writes_beside_the_source(self):
        path = os.path.join(FIXTURES.name, "_tmp_readonly.jsonl")
        try:
            with open(path, "wb") as handle:
                handle.write(json.dumps(user("a", None)).encode() + b"\n")
            before = sorted(os.listdir(FIXTURES.name))
            inventory.scan(path, SESSION)
            self.assertEqual(sorted(os.listdir(FIXTURES.name)), before)
        finally:
            os.remove(path)

    def test_english_command_line_matches_sidebar_arguments(self):
        path = os.path.join(FIXTURES.name, f"{SESSION}.jsonl")
        rows = [user("a", None, '<pasted_content id="abcd"> </pasted_content>'),
                user("b", "a", "测试正文")]
        with open(path, "w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row) + "\n")
        with io.TextIOWrapper(io.BytesIO(), encoding="utf-8") as output:
            with redirect_stdout(output):
                code = inventory.main(["--lang", "en", path, "--session", SESSION])
            self.assertEqual(code, 0)
            output.seek(0)
            payload = json.load(output)
        self.assertEqual([r["preview"] for r in payload["requests"]], ["[Paste]", "测试正文"])

    def test_guard_blocks_outside_paths(self):
        with self.assertRaises(AssertionError):
            inventory.scan(os.path.join(FIXTURES.name, "..", "outside-fixture.jsonl"), SESSION)


class RepairRegression(unittest.TestCase):
    def test_auxiliary_leaves_do_not_multiply_main_candidates(self):
        rows = [user("a", None), assistant("b", "a")]
        rows.extend({"type": "attachment", "uuid": f"aux-{i}", "parentUuid": "a",
                     "sessionId": SESSION} for i in range(232))
        result = scan_rows(rows)
        self.assertEqual(result["branch"], "confirmed")
        self.assertEqual(result["counts"]["terminalCount"], 1)
        self.assertEqual(result["members"], ["a", "b"])

    def test_auxiliary_nodes_connect_main_chain(self):
        result = scan_rows([user("a", None),
                           {"type": "system", "uuid": "bridge", "parentUuid": "a", "sessionId": SESSION},
                           user("b", "bridge")])
        self.assertEqual(result["branch"], "confirmed")
        self.assertEqual(result["members"], ["a", "bridge", "b"])

    def test_missing_parent_is_not_confirmed(self):
        result = scan_rows([user("a", "missing")])
        self.assertEqual(result["branch"], "ambiguous")
        self.assertEqual(result["reason"], "missing-parent")

    def test_explicit_withdrawal_confirms_empty_without_old_fallback(self):
        result = scan_rows([user("a", None),
                           {"type": "last-prompt", "leafUuid": None, "explicit": True}])
        self.assertEqual(result["branch"], "confirmed")
        self.assertEqual(result["reason"], "explicit-empty")
        self.assertEqual(result["members"], [])
        self.assertEqual(result["requests"], [])

    def test_ordinary_null_does_not_withdraw(self):
        result = scan_rows([user("a", None), user("b", "a"), user("c", "a"),
                           {"type": "last-prompt", "leafUuid": "b", "explicit": True},
                           {"type": "last-prompt", "leafUuid": None, "explicit": False}])
        self.assertEqual([row["uuid"] for row in result["requests"]], ["a", "b"])

    def test_explicit_interior_anchor_does_not_select_removed_descendants(self):
        result = scan_rows([user("a", None), user("b", "a"), user("c", "b"),
                           {"type": "last-prompt", "leafUuid": "b", "explicit": True}])
        self.assertEqual(result["members"], ["a", "b"])

    def test_new_main_message_after_checkpoint_advances_selected_chain(self):
        result = scan_rows([user("a", None), user("b", "a"), user("old", "b"),
                           {"type": "last-prompt", "leafUuid": "b", "explicit": True},
                           user("new", "b")])
        self.assertEqual([row["uuid"] for row in result["requests"]], ["a", "b", "new"])
        self.assertEqual(result["reason"], "main-message-after-checkpoint")

    def test_compact_removes_old_checkpoint(self):
        result = scan_rows([user("a", None),
                           {"type": "last-prompt", "leafUuid": "a", "explicit": True},
                           {"type": "system", "subtype": "compact_boundary", "uuid": "cut", "sessionId": SESSION},
                           user("new", "cut")])
        self.assertEqual(result["members"], ["cut", "new"])

    def test_conflicting_duplicate_is_not_complete(self):
        result = scan_rows([user("a", None), user("b", "a"), user("b", "missing")])
        self.assertFalse(result["complete"])

    def test_ordinary_reappend_does_not_resurrect_withdrawn_chain(self):
        result = scan_rows([user("a", None),
                           {"type": "last-prompt", "leafUuid": None, "explicit": True},
                           {"type": "last-prompt", "leafUuid": "a", "explicit": False}])
        self.assertEqual(result["reason"], "explicit-empty")
        self.assertEqual(result["members"], [])

    def test_ordinary_same_anchor_reappend_keeps_later_main_message(self):
        result = scan_rows([user("a", None), user("b", "a"), user("old", "b"),
                           {"type": "last-prompt", "leafUuid": "b", "explicit": True},
                           user("new", "b"),
                           {"type": "last-prompt", "leafUuid": "b", "explicit": False}])
        self.assertEqual(result["members"], ["a", "b", "new"])

    def test_members_too_large_return_error_inside_output_budget(self):
        payload = scan_rows([])
        payload["members"] = ["x" * inventory.MAX_OUTPUT_BYTES]
        output = inventory._trim(payload)
        self.assertLessEqual(len(output), inventory.MAX_OUTPUT_BYTES)
        self.assertEqual(json.loads(output)["error"], "chain-output-too-large")

    def test_plain_branch_fork_stays_unconfirmed(self):
        result = scan_rows([user("a", None), user("b", "a"), user("c", "a")])
        self.assertEqual(result["branch"], "ambiguous")
        self.assertEqual(result["counts"]["terminalCount"], 2)


class ResumeRegression(unittest.TestCase):
    @staticmethod
    def auxiliary(uuid: str, parent: str | None, **extra: Any) -> dict[str, Any]:
        return {'type': 'attachment', 'uuid': uuid, 'parentUuid': parent,
                'sessionId': SESSION, **extra}

    def test_explicit_checkpoint_on_main_branch_auxiliary_keeps_requests(self):
        rows = [user('a', None), assistant('reply', 'a'), user('b', 'reply'),
                self.auxiliary('tail', 'b'),
                {'type': 'last-prompt', 'leafUuid': 'tail', 'explicit': True}]
        result = scan_rows(rows)
        self.assertEqual(result['branch'], 'confirmed')
        self.assertEqual([row['uuid'] for row in result['requests']], ['a', 'b'])
        self.assertEqual(result['members'], ['a', 'reply', 'b', 'tail'])

    def test_ordinary_auxiliary_checkpoint_disambiguates_a_branch_tail(self):
        rows = [user('a', None), user('old', 'a'), user('b', 'a'),
                self.auxiliary('tail', 'b'),
                {'type': 'last-prompt', 'leafUuid': 'tail', 'explicit': False}]
        result = scan_rows(rows)
        self.assertEqual(result['branch'], 'confirmed')
        self.assertEqual([row['uuid'] for row in result['requests']], ['a', 'b'])
        self.assertNotIn('old', result['members'])

    def test_shared_auxiliary_checkpoint_does_not_choose_between_two_descendants(self):
        rows = [user('a', None), self.auxiliary('bridge', 'a'),
                user('b', 'bridge'), user('c', 'bridge'),
                {'type': 'last-prompt', 'leafUuid': 'bridge', 'explicit': False}]
        self.assertEqual(scan_rows(rows)['branch'], 'ambiguous')

    def test_later_unrelated_message_does_not_reuse_an_old_auxiliary_checkpoint(self):
        rows = [user('a', None), user('old', 'a'), self.auxiliary('tail', 'old'),
                {'type': 'last-prompt', 'leafUuid': 'tail', 'explicit': False},
                user('new', 'a')]
        self.assertEqual(scan_rows(rows)['branch'], 'ambiguous')

    def test_auxiliary_checkpoint_with_missing_parent_stays_unconfirmed(self):
        rows = [user('a', None), self.auxiliary('tail', 'missing'),
                {'type': 'last-prompt', 'leafUuid': 'tail', 'explicit': True}]
        self.assertEqual(scan_rows(rows)['branch'], 'ambiguous')

    def test_auxiliary_only_chain_is_not_a_confirmed_main_conversation(self):
        rows = [self.auxiliary('tail', None),
                {'type': 'last-prompt', 'leafUuid': 'tail', 'explicit': True}]
        self.assertNotEqual(scan_rows(rows)['branch'], 'confirmed')

    def test_sidechain_checkpoint_is_not_admitted(self):
        rows = [user('a', None), self.auxiliary('tail', 'a', isSidechain=True),
                {'type': 'last-prompt', 'leafUuid': 'tail', 'explicit': True}]
        self.assertEqual(scan_rows(rows)['branch'], 'ambiguous')

    def test_unconfirmed_scan_computes_terminal_candidates_once(self):
        original = inventory.Inventory.terminals
        calls = []
        def counted(state):
            calls.append(1)
            return original(state)
        with patch.object(inventory.Inventory, 'terminals', counted):
            result = scan_rows([user('a', None), user('b', 'a'), user('c', 'a')])
        self.assertEqual(result['counts']['terminalCount'], 2)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
