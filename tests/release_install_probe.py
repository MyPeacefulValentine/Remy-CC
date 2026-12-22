"""Exercise a release binary's install/verify path in an isolated temporary home."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent.parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def invoke(binary, arguments, env, cwd):
    return subprocess.run([str(binary), *arguments], env=env, cwd=cwd,
                          stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=120)


def run(binary, arguments, env, cwd):
    result = invoke(binary, arguments, env, cwd)
    if result.returncode:
        raise RuntimeError(f"{arguments}: exit {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def snapshot(home):
    return {str(path.relative_to(home)): digest(path) for path in home.rglob("*") if path.is_file()}


def release_version(text):
    components = text.split('.')
    if len(components) != 3 or not all(v.isascii() and v.isdigit() and str(int(v)) == v for v in components):
        raise ValueError('Expected a stable x.y.z release')
    return tuple(map(int, components))


def managed_roundtrip(installed, env, work, claude, remy):
    """Exercise the installed daemon's CLI → UI → policy → hook path, without opening a browser."""
    from http.client import HTTPConnection
    import re

    project = work / 'example project'
    shared = work / 'manuals'
    project.mkdir()
    shared.mkdir()
    assert Path(env['REMY_CC_HOME']).resolve() == remy.resolve()
    assert remy.resolve().parent == Path(env['HOME']).resolve() and remy.name == 'custom remy'

    def session(args):
        url = run(installed, ['config', *args], env, work).strip().splitlines()[-1]
        match = re.fullmatch(r'http://127\.0\.0\.1:(\d+)', url)
        assert match, 'unexpected configuration URL'
        port = int(match.group(1))

        def request_bytes(method, route, payload=None) -> bytes:
            connection = HTTPConnection('127.0.0.1', port, timeout=45)
            try:
                headers = {'Host': f'127.0.0.1:{port}'}
                if method == 'POST':
                    headers.update({'X-Remy-Session': token, 'Origin': url, 'Content-Type': 'application/json'})
                connection.request(method, route, None if payload is None else json.dumps(payload), headers)
                response = connection.getresponse()
                data = response.read()
                assert response.status == 200, (route, response.status)
                return data
            finally:
                connection.close()

        token = ''
        found = re.search(rb'var sessionToken="([\w-]+)";', request_bytes('GET', '/'))
        assert found, 'missing configuration session token'
        token = found.group(1).decode('ascii')
        def request(method, route, payload=None) -> dict:
            response = json.loads(request_bytes(method, route, payload))
            assert isinstance(response, dict)
            return response

        return request

    def hook_check():
        payload = {'cwd': str(project), 'tool_name': 'Read', 'tool_input': {'file_path': str(shared / 'doc.txt')}}
        result = subprocess.run([sys.executable, '-I', '-B', str(claude / 'hooks' / 'permission_gate.py')],
                                env=dict(env, CLAUDE_PROJECT_DIR=str(project)), cwd=work,
                                input=json.dumps(payload).encode(), timeout=15, capture_output=True, check=True)
        assert not result.stderr
        return bool(result.stdout.strip())

    endpoint = '/api/permissions/shared'
    run(installed, ['start'], env, work)
    try:
        global_ui = session([])
        settings = global_ui('GET', '/api/config')
        assert settings['mode'] == 'global'
        saved = global_ui('POST', '/api/save', {'revision': settings['revision'], 'values': {'REMY_LANG': 'zh-CN'}})
        assert not saved.get('language_sync_failed')
        assert 'Chinese-simplified' in (claude / 'language.md').read_text(encoding='utf-8')
        run(installed, ['verify'], env, work)
        initial = global_ui('POST', endpoint, {})
        assert initial['directories'] == []
        added = global_ui('POST', endpoint, {'revision': initial['revision'], 'action': 'add', 'path': str(shared)})
        folder = added['directories'][0]['path']
        assert hook_check()
    finally:
        run(installed, ['stop'], env, work)
    run(installed, ['start'], env, work)
    try:
        project_ui = session(['--path', str(project)])
        assert project_ui('GET', '/api/config')['mode'] == 'project'
        for action in ('disable', 'enable'):
            current = project_ui('POST', endpoint, {})
            project_ui('POST', endpoint, {'revision': current['revision'], 'action': action, 'path': folder})
            assert project_ui('POST', endpoint, {})['directories'][0]['disabled'] is (action == 'disable')
            assert hook_check() is (action == 'enable')
    finally:
        run(installed, ['stop'], env, work)
    print('PASS: installed daemon, language sync, project path, shared grants and deployed hook', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True)
    parser.add_argument("--upgrade-from", help="Trusted v2.3.2 or newer release binary to use as a distinct upgrade baseline")
    parser.add_argument('--managed-ui', action='store_true',
                        help='Exercise a temporary daemon and configuration service over local loopback')
    args = parser.parse_args()
    binary = Path(args.binary).resolve(strict=True)
    expected = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    scratch = Path(tempfile.mkdtemp(prefix="remy_release_install_")).resolve()
    home, work = scratch / "home", scratch / "work"
    claude, remy = home / ".claude", home / ("custom remy" if args.managed_ui else ".remy-cc")
    claude.mkdir(parents=True)
    work.mkdir()
    print(f"Isolated install root: {scratch}", flush=True)
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("REMY_") or key in ("PYTHONPATH", "PYTHONHOME"):
            env.pop(key, None)
    env.update(HOME=str(home), USERPROFILE=str(home), CLAUDE_CONFIG_DIR=str(claude),
               REMY_CC_HOME=str(remy), REMY_DAEMON_AUTOSTART="false")
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    settings_path = claude / "settings.json"
    plugin_key = "CLAUDE_CODE_PLUGIN_DIRS"
    user_dirs = os.pathsep.join((str(home / "other plugin"), str(home / "more")))
    settings_path.write_text(json.dumps({"env": {"USER_SENTINEL": "keep", plugin_key: user_dirs},
                                         "permissions": {"allow": ["Read(synthetic.txt)"]},
                                         "outputStyle": "user-style"}), encoding="utf-8")
    user_rule = claude / "rules" / "user_local.md"
    user_rule.parent.mkdir()
    user_rule.write_text("Keep this user rule.\n", encoding="utf-8")
    user_bytes = user_rule.read_bytes()
    mcp_path = home / ".claude.json"
    other_server = {"command": "synthetic-server", "args": []}
    mcp_path.write_text(json.dumps({"mcpServers": {"user-server": other_server}}), encoding="utf-8")
    installed = remy / "bin" / ("remy-cc.exe" if os.name == "nt" else "remy-cc")
    install_args = ["install", "--non-interactive", "--lang", "en"]
    assert run(binary, ["--version"], env, work).strip() == f"remy-cc {expected}"
    existing = {}
    baseline = None
    if args.upgrade_from:
        previous = Path(args.upgrade_from).resolve(strict=True)
        banner = run(previous, ['--version'], env, work).strip()
        baseline = banner.removeprefix('remy-cc ')
        if banner == baseline or not (release_version('2.3.2') <= release_version(baseline) < release_version(expected)):
            parser.error('Upgrade requires a remy-cc baseline >= 2.3.2 and strictly older than the candidate')
        assert digest(previous) != digest(binary), "upgrade probe needs distinct binaries"
        run(previous, install_args, env, work)
        assert read_json(remy / 'install' / 'manifest.json')['suite_version'] == baseline
        assert read_json(settings_path)['env'][plugin_key] == user_dirs
        existing = read_json(settings_path)
        allow = existing['permissions']['allow']
        allow.remove('Skill(remy-plan)')
        existing['permissions']['ask'] = ['Edit(./local/**)']
        settings_path.write_text(json.dumps(existing), encoding='utf-8')
        guard = claude / 'hooks' / 'pre_tool_guard.py'
        original = guard.read_bytes()
        guard.write_bytes(original + b'\n# Synthetic local modification.\n')
        before = snapshot(home)
        blocked = invoke(binary, install_args, env, work)
        assert blocked.returncode == 1, blocked
        assert 'managed file has local changes:' in blocked.stderr, blocked.stderr
        assert 'pre_tool_guard.py' in blocked.stderr, blocked.stderr
        assert snapshot(home) == before, 'blocked upgrade changed the installation'
        assert run(installed, ['--version'], env, work).strip() == f'remy-cc {baseline}'
        guard.write_bytes(original)
        if baseline == '2.4.0':
            assert json.loads(run(installed, ['sidebar', 'enable'], env, work))['enabled']
            run(sys.executable, ['-I', '-B', str(claude / 'remy-src/patch_descriptions.py'),
                                 '--claude-home', str(claude), '--lang', 'zh-CN'], env, work)
            assert 'zh-CN' in read_json(claude / 'skills/skill_descriptions.json')['remy-plan']
            legacy_skill = claude / 'skills/remy-plan/SKILL.md'
            localized = legacy_skill.read_bytes()
            legacy_skill.write_bytes(localized + b'\n# User content\n')
            before_legacy = snapshot(home)
            conflict = invoke(binary, install_args, env, work)
            assert conflict.returncode == 1 and 'remy-plan' in conflict.stderr, conflict.stderr
            assert snapshot(home) == before_legacy
            legacy_skill.write_bytes(localized)
        print(f'Isolated upgrade conflict preserved baseline {baseline}', flush=True)
    run(binary, install_args, env, work)
    assert digest(installed) == digest(binary)
    assert run(installed, ["--version"], env, work).strip() == f"remy-cc {expected}"
    run(installed, ["verify"], env, work)
    if baseline == '2.4.0':
        assert json.loads(run(installed, ['sidebar', 'status'], env, work))['enabled']
        assert read_json(settings_path)['env'][plugin_key].split(os.pathsep) == [
            *user_dirs.split(os.pathsep), str(remy / 'mods' / 'session-sidebar')]
        run(installed, ['sidebar', 'disable'], env, work)
        assert read_json(settings_path)['env'][plugin_key] == user_dirs
    manifest = read_json(remy / "install" / "manifest.json")
    assert manifest["schema_version"] == 4 and manifest["suite_version"] == expected
    descriptions = read_json(ROOT / "skills" / "skill_descriptions.json")
    checked = (
        "style.md", "rules/communication.md", "rules/reasoning-and-decisions.md",
        "skills/remy-plan/SKILL.md", "skills/remy-plan/output_schema.json",
        "skills/remy-plan/audit_template_en.md", "skills/remy-plan/audit_template_zh.md",
        "skills/remy-patch/SKILL.md", "skills/remy-testgen/SKILL.md",
        "skills/remy-testgen/prompts/generate_behavioral.md",
        "skills/remy-testgen/prompts/generate_boundary.md",
        "skills/remy-testgen/prompts/generate_property.md",
    )
    for relative in checked:
        deployed = claude / relative
        expected_bytes = (ROOT / relative).read_bytes()
        if relative.endswith("/SKILL.md"):
            skill = relative.split("/")[1]
            lines = expected_bytes.decode("utf-8").splitlines(keepends=True)
            for index, line in enumerate(lines):
                if line.startswith("description:"):
                    lines[index] = f"description: {descriptions[skill]['en']}\n"
                    break
            expected_bytes = "".join(lines).encode("utf-8")
        assert deployed.read_bytes() == expected_bytes, relative
        record = next(item for item in manifest["files"]
                      if item["root"] == "claude" and item["path"] == relative)
        role = "claude_skill" if relative.startswith("skills/") else "claude_protocol"
        assert record["sha256"] == digest(deployed) and record["role"] == role
    for name in ("planning_contract.py", "planning_contract.schema.json", "planning_contract.md"):
        relative = f"skills/remy-plan/{name}"
        assert not (claude / relative).exists(), relative
        assert not any(item["root"] == "claude" and item["path"] == relative for item in manifest["files"])
    settings = read_json(settings_path)
    permissions = settings['permissions']
    if args.upgrade_from:
        assert permissions == existing['permissions'], 'upgrade changed user permissions'
    else:
        assert not set(permissions['allow']).intersection({'Bash','PowerShell','Write','Edit','NotebookEdit','Skill'})
        assert 'Skill(remy-plan)' in permissions['allow']
    assert (claude / 'remy-src' / 'permission_policy.py').is_file()
    hook_env = dict(env, CLAUDE_PROJECT_DIR=str(work))
    for tool, relative, expected_decision in [('Read', '.claude/temp_task/case.json', True),
                                               ('Write', '.claude/temp_task/script.py', False),
                                               ('Write', '../outside.py', False)]:
        check = subprocess.run([sys.executable, '-I', '-B', str(claude / 'hooks' / 'permission_gate.py')],
                               input=json.dumps({'cwd':str(work), 'tool_name':tool, 'tool_input':{'file_path':relative}}).encode(),
                               cwd=work, env=hook_env, capture_output=True, check=True, timeout=15)
        assert not check.stderr, check.stderr
        assert bool(check.stdout.strip()) == expected_decision
        if expected_decision:
            assert json.loads(check.stdout)['hookSpecificOutput']['decision']['behavior'] == 'allow'
    assert settings["env"]["USER_SENTINEL"] == "keep"
    assert "Read(synthetic.txt)" in settings["permissions"]["allow"]
    assert settings["outputStyle"] == "user-style"
    assert user_rule.read_bytes() == user_bytes
    servers = read_json(mcp_path)["mcpServers"]
    assert servers["user-server"] == other_server
    assert Path(servers["remy-index"]["command"]).resolve() == installed.resolve()
    before = snapshot(home)
    output = run(binary, ["install", "--non-interactive", "--lang", "en"], env, work)
    run(installed, ["verify"], env, work)
    assert snapshot(home) == before, "repeated installation changed content"
    assert "0 file(s) written" in output
    sidebar = remy / 'mods' / 'session-sidebar'
    paths = read_json(settings_path)['env'][plugin_key]
    assert paths == user_dirs, 'default install registered the sidebar'
    payload = {str(p.relative_to(remy).as_posix()) for p in sidebar.rglob('*') if p.is_file()}
    expected_payload = set((ROOT / 'remy-cc' / 'sidebar-files.txt').read_text(encoding='utf-8').splitlines())
    assert payload == expected_payload, (payload - expected_payload, expected_payload - payload)
    records = {item['path']: item for item in manifest['files'] if item['role'] == 'session_sidebar'}
    assert set(records) == payload
    for name in payload:
        assert records[name]['root'] == 'remy' and records[name]['sha256'] == digest(remy / name), name
        if not name.endswith('/runtime.ts'):
            assert digest(remy / name) == digest(ROOT / name), name
    assert not any('test' in f.name or 'fixture' in f.name for f in sidebar.rglob('*'))
    runtime = (sidebar / 'hooks/runtime.ts').read_text(encoding='utf-8')
    assert json.dumps(read_json(remy / 'runtime/python.json')['executable'], ensure_ascii=False) in runtime
    assert '"en"' in runtime
    # Match the module's process argv with a synthetic branch, including an
    # interruption marker which links messages but is not a request itself.
    sample = work / 'synthetic.jsonl'
    with sample.open('x', encoding='utf-8') as stream:
        for index, text in enumerate(('First', '[Request interrupted by user]', '继续')):
            line = {'type': 'user', 'sessionId': 'synthetic', 'uuid': str(index),
                    'parentUuid': str(index - 1) if index else None,
                    'message': {'role': 'user', 'content': text}}
            print(json.dumps(line), file=stream)
    inventory = json.loads(run(read_json(remy / 'runtime/python.json')['executable'],
                               ['-I', '-B', str(sidebar / 'inventory.py'), '--lang', 'en',
                                str(sample), '--session', 'synthetic'], env, work))
    assert inventory['complete'] and inventory['branch'] == 'confirmed'
    assert [(r['uuid'], r['preview']) for r in inventory['requests']] == [('0', 'First'), ('2', '继续')]

    def command(action):
        return json.loads(run(installed, ['sidebar', action], env, work))

    assert command('status') == {'enabled': False, 'available': True, 'reason': ''}
    # Exercise the deployed UI adapter and installed executable together. Do
    # not open a browser or send any configuration to a network service.
    adapter = subprocess.run(
        [sys.executable, '-I', '-B', '-c',
         'import runpy, sys, json; call = runpy.run_path(sys.argv[1])["_run_sidebar"]; '
         'print(json.dumps([call(None), call(True), call(False)]))',
         str(claude / 'remy-src' / 'config_ui.py')], cwd=work, env=env,
        stdin=subprocess.DEVNULL, capture_output=True, timeout=45, check=True,
    )
    assert [s['enabled'] for s in json.loads(adapter.stdout)] == [False, True, False]
    assert read_json(settings_path)['env'][plugin_key] == user_dirs
    assert command('enable')['enabled'] and command('enable')['enabled']
    assert read_json(settings_path)['env'][plugin_key].split(os.pathsep) == [*user_dirs.split(os.pathsep), str(sidebar)]
    if args.managed_ui:
        managed_roundtrip(installed, env, work, claude, remy)
        run(binary, install_args, env, work)
    config_path = claude / 'remy-config.json'
    language = read_json(config_path)
    language['values']['REMY_LANG'] = 'zh-CN'
    config_path.write_text(json.dumps(language), encoding='utf-8')
    skill_path = claude / 'skills/remy-plan/SKILL.md'
    saved_skill = skill_path.read_bytes()
    skill_path.write_bytes(saved_skill + b'\nlocal change\n')
    before_sync = snapshot(home)
    refused = invoke(installed, ['sync-language'], env, work)
    assert refused.returncode != 0 and 'SKILL.md' in refused.stderr
    assert snapshot(home) == before_sync
    skill_path.write_bytes(saved_skill)
    run(installed, ['sync-language'], env, work)
    assert descriptions['remy-plan']['zh-CN'] in skill_path.read_text(encoding='utf-8')
    assert 'Chinese-simplified' in (claude/'language.md').read_text(encoding='utf-8')
    assert '"zh-CN"' in (sidebar / 'hooks/runtime.ts').read_text(encoding='utf-8')
    run(installed, ['verify'], env, work)
    run(binary, ['install', '--non-interactive', '--lang', 'zh-CN'], env, work)
    assert command('status')['enabled']
    assert '"zh-CN"' in (sidebar / 'hooks/runtime.ts').read_text(encoding='utf-8')
    run(installed, ['verify'], env, work)
    assert not command('disable')['enabled']
    assert read_json(settings_path)['env'][plugin_key] == user_dirs
    run(binary, ['install', '--non-interactive', '--with-session-sidebar'], env, work)
    assert command('status')['enabled']
    mcp_original = mcp_path.read_bytes()
    mcp_path.write_text('{broken', encoding='utf-8')
    incomplete = invoke(binary, ['install', '--non-interactive'], env, work)
    assert incomplete.returncode == 3 and 'configuration incomplete' in incomplete.stderr
    assert mcp_path.read_text(encoding='utf-8') == '{broken'
    assert invoke(installed, ['verify'], env, work).returncode != 0
    mcp_path.write_text(json.dumps({'mcpServers': {'user-server': other_server}}), encoding='utf-8')
    assert invoke(installed, ['verify'], env, work).returncode != 0
    run(installed, ['install', '--non-interactive'], env, work)
    assert read_json(mcp_path) == json.loads(mcp_original)
    run(installed, ['verify'], env, work)
    policy = remy / 'policies/shared.json'
    policy.parent.mkdir(exist_ok=True)
    if not policy.exists():
        policy.write_text('{"version":1,"directories":[]}', encoding='utf-8')
    assert 'permission policies retained' in run(binary, ['uninstall', '--yes'], env, work)
    assert policy.is_file()
    assert not (sidebar / 'hooks/register.tsx').exists()
    assert read_json(settings_path)['env'][plugin_key] == user_dirs
    assert user_rule.read_bytes() == user_bytes
    assert 'Existing local permission policies' in run(binary, install_args, env, work)
    run(binary, ['uninstall', '--yes', '--purge-state'], env, work)
    assert not policy.exists() and not remy.exists() and user_rule.read_bytes() == user_bytes
    print(f"PASS: {expected} install, verify, permissions, language sync, MCP recovery, idempotence, sidebar and purge")


if __name__ == "__main__":
    main()
