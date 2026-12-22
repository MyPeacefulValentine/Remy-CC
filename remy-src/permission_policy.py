"""File-tool policy shared by the hooks and the local, non-executing preview."""

import hashlib
import json
import os
from pathlib import Path
from typing import TypedDict

import remy_config

READ_TOOLS = ('Read', 'Grep', 'Glob')
WRITE_TOOLS = ('Edit', 'Write', 'NotebookEdit')
GATE_TOOLS = READ_TOOLS + ('Edit', 'Write')
GATE = 'REMY_PERMISSION_GATE'
ARTIFACTS = 'REMY_PERMISSION_ARTIFACTS'
SUITE = 'REMY_PERMISSION_SUITE_READ'
SWITCHES = (GATE, ARTIFACTS, SUITE)
ARTIFACT_DIRS = frozenset(('history', 'temp_task', 'temp_decisions', 'temp_inspect', 'temp_log',
                           'temp_testgen', 'temp_debug', 'temp_ci', 'temp_insight'))
ARTIFACT_FILES = frozenset(('project_tree.md', 'logic_tree_view.md', 'logic_index.db',
                            'logic_index_dirty.lock', 'logic_index_config', 'tree_config'))


def normalized(path):
    resolved = os.path.normcase(os.path.realpath(path))
    # Rust canonicalize uses extended drive paths. UNC and device paths are not drive aliases.
    if (os.name == 'nt' and resolved.startswith('\\\\?\\') and len(resolved) >= 7 and
            resolved[4] in 'abcdefghijklmnopqrstuvwxyz' and resolved[5:7] == ':\\'):
        return resolved[4:]
    return resolved


def contains(root, target):
    try:
        return os.path.commonpath([root, target]) == root
    except ValueError:
        return False


def project_root(cwd, anchor=None):
    # A session anchor is a location hint, not proof of identity for extra grants.
    started = os.environ.get('CLAUDE_PROJECT_DIR')
    if started and os.path.isabs(started):
        return normalized(started)
    if anchor and os.path.isabs(anchor):
        return normalized(anchor)
    # Never expand the boundary to an ancestor just because it contains a config.
    return normalized(cwd)


def bound_project(root):
    started = os.environ.get('CLAUDE_PROJECT_DIR')
    return bool(started and os.path.isabs(started) and normalized(started) == root)


def switches(root=None):
    snapshot = remy_config.load_config(root, strict=False, include_project=root is not None)
    return {key: {'enabled': not snapshot.diagnostics and bool(snapshot.get(key)), 'source': snapshot.source_of(key)} for key in SWITCHES}


def _local_path(raw):
    if (not isinstance(raw, str) or not raw.strip() or len(raw) > 4096 or
            raw.replace('\\', '/').startswith('//') or any(ord(ch) < 32 for ch in raw)):
        raise ValueError('invalid_path')
    if os.name == 'nt' and (':' in os.path.splitdrive(raw)[1] or
                            any(part.endswith((' ', '.')) and part not in ('.', '..') for part in Path(raw).parts)):
        raise ValueError('invalid_path')
    return raw


def _policies():
    override = os.environ.get('REMY_CC_HOME')
    home = Path(os.environ.get('HOME') or os.environ.get('USERPROFILE') or Path.home())
    root = Path(override) if override is not None else home / '.remy-cc'
    if not root.is_absolute():
        raise ValueError('invalid_policy')
    return Path(_stored_path(normalized(root))) / 'policies'


def _project_id(root):
    return hashlib.sha256(root.encode('utf-8')).hexdigest()


def validate_project(root):
    raw = os.fspath(root)
    if raw.replace('\\', '/').startswith('//') and not (
            os.name == 'nt' and raw.startswith('\\\\?\\') and len(raw) >= 7 and
            raw[4].isascii() and raw[4].isalpha() and raw[5:7] == ':\\'):
        raise ValueError('invalid_path')
    return _stored_path(normalized(root))


def _store(root):
    return _policies() / 'projects' / (_project_id(validate_project(root)) + '.json')


def _check_location(path):
    if normalized(path) != os.path.normcase(str(path)):
        raise ValueError('invalid_policy')


def _read(path):
    _check_location(path)
    try:
        if path.exists() and not path.is_file():
            raise ValueError('invalid_policy')
        with path.open('rb') as stream:
            raw = stream.read(65537)
    except FileNotFoundError:
        return None
    if len(raw) > 65536:
        raise ValueError('invalid_policy')
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise ValueError('invalid_policy')
    return doc


def _write(path, doc):
    _check_location(path)
    if len(json.dumps(doc, indent=2, ensure_ascii=False).encode('utf-8')) >= 65536:
        raise ValueError('policy_full')
    remy_config._atomic_write_json(path, doc)


def _stored_path(raw) -> str:
    # Listing and revocation must work even when the original directory is gone.
    raw = _local_path(raw)
    if (not Path(raw).is_absolute() or raw != os.path.normcase(os.path.normpath(raw)) or
            any(c in raw for c in '*?')):
        raise ValueError('invalid_policy')
    return raw


def _directory(raw, root=None):
    raw = _local_path(raw)
    if not Path(raw).is_absolute() or any(c in raw for c in '*?') or '..' in Path(raw).parts:
        raise ValueError('absolute_directory_required')
    path = normalized(raw)
    home = normalized(Path.home())
    if (path != os.path.normcase(os.path.normpath(raw)) or not Path(path).is_dir() or
            contains(path, home) or Path(path).parent == Path(path) or
            (root is not None and (contains(path, root) or contains(root, path))) or
            any(part.lower() in PROTECTED_DIRS for part in Path(path).parts)):
        raise ValueError('unsafe_directory')
    return path


PROTECTED_DIRS = frozenset(('.claude', '.remy-cc', '.git', '.ssh', '.gnupg', '.aws'))


def _validate_rows(rows) -> list[dict[str, str]]:
    if not isinstance(rows, list) or len(rows) > 32:
        raise ValueError('invalid_policy')
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {'path', 'access'} or row['access'] != 'read' or
                _stored_path(row['path']) in seen):
            raise ValueError('invalid_policy')
        seen.add(row['path'])
    return rows


class ProjectPolicy(TypedDict):
    version: int
    project: str
    directories: list[dict[str, str]]
    disabled: list[str]


def _project(path, root=None) -> ProjectPolicy:
    doc = _read(path)
    if doc is None:
        if root is None:
            raise ValueError('stale_policy')
        return {'version': 2, 'project': root, 'directories': [], 'disabled': []}
    if doc.get('version') == 1 and set(doc) == {'version', 'project', 'directories'}:
        doc = dict(doc, version=2, disabled=[])
    if (set(doc) != {'version', 'project', 'directories', 'disabled'} or doc['version'] != 2 or
            _project_id(_stored_path(doc['project'])) != path.stem or
            (root is not None and doc['project'] != root)):
        raise ValueError('invalid_policy')
    directories = _validate_rows(doc['directories'])
    disabled = doc['disabled']
    if not isinstance(disabled, list) or len({_stored_path(p) for p in disabled}) != len(disabled):
        raise ValueError('invalid_policy')
    return {'version': 2, 'project': _stored_path(doc['project']), 'directories': directories, 'disabled': disabled}


def read_grants(root):
    return _project(_store(root), normalized(root))['directories']


def _shared():
    doc = _read(_policies() / 'shared.json')
    if doc is None:
        return []
    if set(doc) != {'version', 'directories'} or doc['version'] != 1:
        raise ValueError('invalid_policy')
    return _validate_rows(doc['directories'])


def grant_revision(value):
    body = json.dumps(value, sort_keys=True, ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(body).hexdigest()


def _policy_lock():
    _check_location(_policies())
    return remy_config.ConfigFileLock(_policies())


def _changed(rows, key, remove):
    keep = [row for row in rows if row['path'] != key]
    if remove:
        if len(keep) == len(rows):
            raise ValueError('stale_policy')
        return keep
    if len(keep) != len(rows):
        raise ValueError('duplicate')
    if len(rows) >= 32:
        raise ValueError('policy_full')
    return rows + [{'path': key, 'access': 'read'}]


def grant_view(root):
    rows = read_grants(root)
    return {'directories': rows, 'revision': grant_revision(rows)}


def change_grant(root, revision, path, access):
    root = normalized(root)
    if not isinstance(revision, str) or access not in ('read', 'remove'):
        raise ValueError('invalid_request')
    location = _store(root)
    with _policy_lock():
        doc = _project(location, root)
        before = doc['directories']
        if grant_revision(before) != revision:
            raise ValueError('stale_policy')
        key = _stored_path(path) if access == 'remove' else _directory(path, root)
        doc['directories'] = _changed(before, key, access == 'remove')
        _write(location, doc)
        return read_grants(root)


def shared_view(root=None):
    entries = _shared()
    disabled = [] if root is None else _project(_store(root), normalized(root))['disabled']
    rows = [{'path': row['path'], 'disabled': row['path'] in disabled} for row in entries]
    return {'directories': rows, 'revision': grant_revision(rows)}


def change_shared(root, revision, path, action):
    allowed = ('add', 'remove') if root is None else ('disable', 'enable')
    if action not in allowed:
        raise ValueError('invalid_request')
    with _policy_lock():
        view = shared_view(root)
        if revision != view['revision']:
            raise ValueError('stale_policy')
        if root is None:
            rows = _shared()
            key = _directory(path) if action == 'add' else _stored_path(path)
            if action == 'add' and any(contains(key, r['path']) or contains(r['path'], key) for r in rows):
                raise ValueError('overlap')
            _write(_policies() / 'shared.json', {'version': 1, 'directories': _changed(rows, key, action == 'remove')})
        else:
            key = _stored_path(path)
            if not any(r['path'] == key and r['disabled'] == (action == 'enable') for r in view['directories']):
                raise ValueError('stale_policy')
            location = _store(root)
            doc = _project(location, normalized(root))
            if action == 'disable':
                doc['disabled'].append(key)
            else:
                doc['disabled'].remove(key)
            _write(location, doc)
        return shared_view(root)


def project_grants():
    # Only inspect the local registry, never enumerate checkouts or follow stored project paths.
    folder = _policies() / 'projects'
    _check_location(folder)
    items = []
    invalid = 0
    for location in sorted(folder.glob('*.json')):
        try:
            doc = _project(location)
        except (ValueError, OSError, RecursionError):
            invalid += 1
            continue
        if doc['directories']:
            items.append({'id': location.stem, 'project': doc['project'], 'directories': doc['directories'],
                          'revision': grant_revision(doc)})
    return {'projects': items, 'invalid': invalid}


def revoke_project(project_id, revision, path):
    if (not isinstance(project_id, str) or len(project_id) != 64 or
            any(ch not in '0123456789abcdef' for ch in project_id)):
        raise ValueError('invalid_request')
    location = _policies() / 'projects' / (project_id + '.json')
    with _policy_lock():
        doc = _project(location)
        if revision != grant_revision(doc):
            raise ValueError('stale_policy')
        doc['directories'] = _changed(doc['directories'], _stored_path(path), True)
        _write(location, doc)


def _extra(root, target, tool):
    if tool not in READ_TOOLS or any(part.lower() in PROTECTED_DIRS for part in Path(target).parts):
        return None
    if Path(target).name.lower().startswith(('settings', 'remy-config', '.env')):
        return None
    doc = _project(_store(root), root)
    for source, rows in (('local', doc['directories']), ('shared', _shared())):
        for entry in rows:
            path = entry['path']
            if not contains(path, target):
                continue
            if source == 'shared' and path in doc['disabled']:
                return 'disabled'
            try:
                if _directory(path, root) == path:
                    return source
            except (OSError, ValueError):
                continue
    return None


def classify(root, target, tool):
    suite = normalized(remy_config.user_config_path().parent)
    claude = os.path.join(root, '.claude')
    if contains(claude, target):
        parts = Path(target).relative_to(claude).parts
        if not parts:
            return 'root'
        head = parts[0]
        if head.lower().startswith(('settings', 'remy-config')):
            return 'denied'
        if head == 'temp_secure' and len(parts) == 2 and parts[1].startswith('security_audit_') and parts[1].endswith('.md'):
            return ARTIFACTS
        if head in ARTIFACT_DIRS or (len(parts) == 1 and head in ARTIFACT_FILES):
            if head == 'temp_task' and tool in WRITE_TOOLS and not packet_file(root, target):
                return 'unlisted'
            return ARTIFACTS
        return 'unlisted'
    if tool in READ_TOOLS and any(contains(os.path.join(suite, sub), target)
                                  for sub in ('skills', 'hooks', 'output-styles')):
        return SUITE
    return 'outside'


def packet_file(root, target):
    base = os.path.join(root, '.claude', 'temp_task')
    return contains(base, target) and (target.endswith('.json') or target == os.path.join(base, '.active_packet'))


def outside_project(root, cwd, raw):
    try:
        return not contains(root, normalized(os.path.join(cwd, _local_path(raw))))
    except (ValueError, OSError):
        return True


def evaluate(root, cwd, tool, raw, *, bound=False):
    """A preview of Remy path checks only. No host, task packet or tool execution."""
    root = normalized(root)
    result = {'guard': 'pass', 'gate': 'pass', 'reason': 'tool', 'source': 'builtin'}
    if tool not in READ_TOOLS + WRITE_TOOLS:
        return result
    if not raw:
        return dict(result, reason='no_path')
    try:
        target = normalized(os.path.join(cwd, _local_path(raw)))
    except (OSError, ValueError):
        return dict(result, guard='ask' if tool in WRITE_TOOLS else 'pass', reason='invalid_path')
    outside = outside_project(root, cwd, raw)
    if tool in WRITE_TOOLS and outside:
        result['guard'] = 'ask'
    if tool not in GATE_TOOLS:
        return result
    category = classify(root, target, tool)
    options = switches(root)
    if not options[GATE]['enabled']:
        return dict(result, reason='disabled', source=options[GATE]['source'])
    if category in SWITCHES:
        option = options[category]
        result.update(reason=category, source=option['source'])
        if option['enabled']:
            result.update(gate='allow')
    elif category == 'outside' and outside and bound and tool in READ_TOOLS:
        try:
            origin = _extra(root, target, tool)
            if origin == 'disabled':
                return dict(result, reason='shared_disabled', source='project')
            if origin:
                return dict(result, gate='allow', reason='directory', source=origin)
        except (ValueError, OSError, RecursionError):
            return dict(result, reason='invalid_policy')
        result['reason'] = category
    else:
        result['reason'] = category
    return result
