#!/usr/bin/env python
"""PermissionRequest adapter. A miss or failure leaves the decision to the host."""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'remy-src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import permission_policy as policy
import session_anchor

ALLOW_DECISION = {
    'hookSpecificOutput': {
        'hookEventName': 'PermissionRequest',
        'decision': {'behavior': 'allow'},
    }
}


def gate_enabled(cwd):
    return policy.switches(policy.project_root(cwd))[policy.GATE]['enabled']


def decide(cwd, tool_name, file_path, session_id=''):
    if not cwd or not isinstance(cwd, str):
        return 'skip:no_path'
    root = policy.project_root(cwd, session_anchor.read(session_id))
    result = policy.evaluate(root, cwd, tool_name, file_path, bound=policy.bound_project(root))
    return 'allow' if result['gate'] == 'allow' else 'skip:' + result['reason']


def _trace(root, tool, outcome):
    log_dir = Path(root) / '.claude' / 'temp_log'
    if policy.normalized(log_dir) != os.path.normcase(str(log_dir)):
        return
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / 'permission_gate_trace.log'
    if path.is_symlink():
        return
    with path.open('a', encoding='utf-8') as stream:
        stamp = time.strftime('%Y-%m-%dT%H:%M:%S')
        name = tool if tool in policy.GATE_TOOLS else 'other'
        stream.write(f'{stamp} tool={name} outcome={outcome}\n')


def main():
    for stream in (sys.stdin, sys.stdout):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is not None:
            reconfigure(encoding='utf-8')
    try:
        data = json.load(sys.stdin)
        tool = data.get('tool_name', '')
        fields = data.get('tool_input', {})
        cwd = data.get('cwd', '')
        session = data.get('session_id', '')
        path = fields.get('path') if tool in ('Glob', 'Grep') else fields.get('file_path')
        outcome = decide(cwd, tool, path, session)
        if '--trace' in sys.argv[1:] and cwd:
            _trace(policy.project_root(cwd, session_anchor.read(session)), tool, outcome)
        if outcome == 'allow':
            print(json.dumps(ALLOW_DECISION))
    except Exception:
        return


if __name__ == '__main__':
    main()
