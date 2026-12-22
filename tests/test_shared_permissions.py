"""Local grants never confer write access or create project files."""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'remy-src'))
import permission_policy as policy


@pytest.fixture()
def folders(tmp_path, monkeypatch):
    home, first, second, docs = (tmp_path / name for name in ('home', 'first', 'second', 'public docs'))
    for folder in (home, first, second, docs):
        folder.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.delenv('REMY_CC_HOME', raising=False)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: home))
    for key in policy.SWITCHES:
        monkeypatch.delenv(key, raising=False)
    return first, second, docs


def change(root, path, action):
    return policy.change_shared(root, policy.shared_view(root)['revision'], str(path), action)


def check(root, path, tool='Read', bound=True):
    return policy.evaluate(root, root, tool, str(path), bound=bound)


def test_shared_opt_in_and_project_pause(folders):
    a, b, docs = folders
    target = docs / 'manual.txt'
    assert policy.shared_view()['directories'] == []
    assert check(a, target)['gate'] == 'pass'
    item = change(None, docs, 'add')['directories'][0]['path']
    assert check(a, target, bound=False)['gate'] == 'pass'
    for tool in policy.READ_TOOLS:
        result = check(a, target, tool)
        assert (result['gate'], result['source']) == ('allow', 'shared')
    for tool in policy.WRITE_TOOLS:
        result = check(a, target, tool)
        assert (result['gate'], result['guard']) == ('pass', 'ask')
    for protected in (docs / '.env', docs / '.ssh' / 'config', docs / '..' / 'other.txt'):
        assert check(a, protected)['gate'] == 'pass'
    change(a, item, 'disable')
    assert check(a, target)['reason'] == 'shared_disabled'
    assert check(b, target)['gate'] == 'allow'
    change(None, item, 'remove')
    assert check(b, target)['gate'] == 'pass'
    change(None, docs, 'add')
    assert check(a, target)['gate'] == 'pass'
    change(a, item, 'enable')
    assert check(a, target)['source'] == 'shared'
    assert not list(a.iterdir()) and not list(b.iterdir())


def test_independent_grants_and_offline_revocation(folders):
    a, b, docs = folders
    folder = change(None, docs, 'add')['directories'][0]['path']
    change(a, folder, 'disable')
    policy.change_grant(a, policy.grant_view(a)["revision"], str(docs), 'read')
    result = check(a, docs)
    assert result['source'] == 'local'
    record, = policy.project_grants()['projects']
    assert record['project'] == policy.normalized(a)
    a.rename(a.with_name('renamed'))
    policy.revoke_project(record['id'], record['revision'], folder)
    assert not a.exists() and not policy.project_grants()['projects']
    assert check(a, docs)['reason'] == 'shared_disabled'
    assert check(b, docs)['source'] == 'shared'
    with pytest.raises(ValueError, match='stale_policy'):
        policy.revoke_project(record['id'], record['revision'], folder)


def test_shared_changes_reject_stale_or_overlapping_grants(folders):
    a, _, docs = folders
    old = policy.shared_view()
    change(None, docs, 'add')
    with pytest.raises(ValueError, match='stale_policy'):
        policy.change_shared(None, old['revision'], str(docs), 'remove')
    child = docs / 'sub'
    child.mkdir()
    for invalid in (child, docs, docs.parent, Path.home(), Path(docs.anchor)):
        with pytest.raises(ValueError):
            change(None, invalid, 'add')
    for action in ('add', 'remove', 'write'):
        with pytest.raises(ValueError):
            change(a, docs, action)
    with pytest.raises(ValueError):
        policy.revoke_project('../shared', '', str(docs))
    assert len(policy.shared_view()['directories']) == 1


def test_old_project_file_and_unreadable_policy(folders):
    a, b, docs = folders
    path = policy._store(a)
    path.parent.mkdir(parents=True)
    rows = [{'path': policy.normalized(docs), 'access': 'read'}]
    v1 = {'version': 1, 'project': policy.normalized(a), 'directories': rows}
    path.write_text(json.dumps(v1), encoding='utf8')
    policy._store(b).write_text(json.dumps(v1), encoding='utf8')
    assert check(a, docs)['source'] == 'local'
    assert check(b, docs)['reason'] == 'invalid_policy'
    assert policy.project_grants()['invalid'] == 1
    assert json.loads(path.read_bytes()) == v1
    changed = policy.change_grant(a, policy.grant_view(a)["revision"], rows[0]['path'], 'remove')
    assert changed == []
    assert json.loads(path.read_bytes())['version'] == 2


def test_shared_link_redirect_does_not_expand_scope(folders):
    a, b, docs = folders
    change(None, docs, 'add')
    try:
        (docs / 'elsewhere').symlink_to(b, target_is_directory=True)
    except OSError:
        pytest.skip('directory symlinks unavailable')
    assert check(a, docs / 'elsewhere' / 'readme')['gate'] == 'pass'
    assert check(a, docs / 'manual.txt')['gate'] == 'allow'
    docs.rename(docs.with_name('previous'))
    docs.symlink_to(b, target_is_directory=True)
    assert check(a, b / 'other')['gate'] == 'pass'
    assert check(a, docs / 'other')['gate'] == 'pass'
    change(None, os.path.normcase(str(docs)), 'remove')

def test_installs_do_not_share_grants(folders, tmp_path, monkeypatch):
    a, _, docs = folders
    for suffix in ('first-install', 'second-install'):
        home = tmp_path / suffix
        monkeypatch.setenv('REMY_CC_HOME', str(home))
        assert check(a, docs)['gate'] == 'pass'
        change(None, docs, 'add')
        assert check(a, docs)['gate'] == 'allow'
        assert (home / 'policies/shared.json').is_file()
    monkeypatch.setenv('REMY_CC_HOME', 'relative')
    assert check(a, docs)['gate'] == 'pass'


@pytest.mark.skipif(os.name != 'nt', reason='Windows local drive aliases')
def test_extended_root_is_one_policy_identity(folders):
    a, _, docs = folders
    extended = '\\\\?\\' + str(a.resolve())
    assert policy.normalized(extended) == policy.normalized(a)
    shared = change(None, docs, 'add')['directories'][0]['path']
    change(extended, shared, 'disable')
    assert check(a, docs)['reason'] == 'shared_disabled'
    assert policy._store(a) == policy._store(extended)
    assert policy.shared_view(a)['directories'][0]['disabled']
    with pytest.raises(ValueError):
        policy.validate_project('\\\\?\\UNC\\example\\share')


def test_expected_secure_report_is_not_a_blanket_grant(folders):
    a, _, _ = folders
    assert check(a, '.claude/temp_secure/security_audit_20261221_102030.md', 'Write')['gate'] == 'allow'
    for path in ('.claude/temp_secure/not_a_report.py', '.claude/temp_audit/unrelated.md'):
        assert check(a, path, 'Write')['gate'] == 'pass'
