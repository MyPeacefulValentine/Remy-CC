"""Integration tests for the remy-cc protocol v5 and Hook clients."""

import contextlib
import json
import os
import random
import re
import socket
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from daemon_test_support import (
    PROTOCOL_VERSION,
    STATE_SCHEMA_VERSION,
    DaemonClient,
    daemon_env,
    force_cleanup,
    run_daemon,
    skip_reason,
    wait_for_state,
    wait_for_terminal,
)

pytestmark = pytest.mark.skipif(skip_reason() is not None, reason=skip_reason() or "")

INDEX_DIR = Path(__file__).resolve().parent.parent / "skills" / "remy-index"
STRUCT_SCAN = INDEX_DIR / "struct_scan.py"


@pytest.fixture(autouse=True)
def isolated_hook_environment(monkeypatch, tmp_path):
    # daemon_env保留继承环境；这里只隔离本模块样本的配置与凭据，
    # 不改变共享辅助函数的环境契约。
    for key in tuple(os.environ):
        if key.startswith(("REMY_", "SUMMARY_", "BOOTSTRAP_", "FORCE_RECOMPUTE_", "OPENAI_", "LLM_", "ANTHROPIC_")) or key.endswith(("_API_KEY", "_ACCESS_TOKEN")):
            monkeypatch.delenv(key, raising=False)
    home = tmp_path / "environment-home"
    for key, value in daemon_env(home).items():
        if key in {"HOME", "USERPROFILE", "REMY_CC_HOME", "CLAUDE_CONFIG_DIR"}:
            monkeypatch.setenv(key, value)
    monkeypatch.setenv("SUMMARY_BOOTSTRAP_MODE", "never")
    monkeypatch.setenv("REMY_SYMBOL_SUMMARY_MODE", "never")


@pytest.fixture
def daemon_home(tmp_path):
    home = tmp_path / "home"
    try:
        result = run_daemon(home, ["start"])
        assert result.returncode == 0, result.stderr
        yield home
    finally:
        force_cleanup(home)


def connected_client(home):
    return DaemonClient(Path(home) / "run").discover()


def submit(client, project, file_path="src/main.py", priority="background"):
    return client.job_request(
        "submit_job",
        project_path=str(project),
        db_path=str(project / ".claude" / "logic_index.db"),
        file_path=file_path,
        priority=priority,
    )


def _hook_payload(tool_name, project, file_path, **tool_input):
    return json.dumps(
        {
            "tool_name": tool_name,
            "tool_input": {"file_path": str(file_path), **tool_input},
            "cwd": str(project),
        }
    )


def _symbol_at(connection, qualified, lineno, end_lineno):
    """Place one symbol at an explicit span so range fixtures are unambiguous."""
    connection.execute(
        "UPDATE symbols SET lineno=?, end_lineno=? WHERE file_path||'::'||name=?",
        (lineno, end_lineno, qualified),
    )


def _occurrence(connection, qualified, index, lineno, end_lineno, canonical=False):
    """Add a conflicting instance for `qualified` without touching its canonical row."""
    file_path, name = qualified.split("::", 1)
    connection.execute(
        "INSERT INTO symbol_occurrences(file_path,name,occurrence_index,type,args,lineno,"
        "end_lineno,hash,is_canonical,conflict_kind,selection_reason) "
        "VALUES (?,?,?,?,?,?,?,?,?,'signature_variant','earliest_source_position')",
        (file_path, name, index, "function", "(other)", lineno, end_lineno, "fixture-hash",
         int(canonical)),
    )


def _seed_enrichment_db(project, home):
    result = subprocess.run(
        [
            sys.executable,
            str(STRUCT_SCAN),
            "--cwd",
            str(project),
            "--files",
            "main.py",
            "utils.py",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=daemon_env(home),
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def _write_config(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"schema_version": "1.0.0", "values": values}), encoding="utf-8"
    )


class FakeEndpoint:
    def __init__(self, home, responder, expected_connections=1):
        self.home = Path(home)
        self.responder = responder
        self.expected_connections = expected_connections
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen()
        self.token = "test-token"
        run_dir = self.home / "run"
        run_dir.mkdir(parents=True)
        (run_dir / "daemon.port").write_text(
            str(self.listener.getsockname()[1]), encoding="ascii"
        )
        (run_dir / "daemon.token").write_text(self.token, encoding="ascii")
        self.thread = threading.Thread(target=self._serve)

    def _serve(self):
        for index in range(self.expected_connections):
            connection, _ = self.listener.accept()
            with connection:
                with connection.makefile("r", encoding="utf-8") as reader:
                    payload = json.loads(reader.readline())
                self.responder(connection, payload, index)
        self.listener.close()

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_args):
        del _args
        self.thread.join(timeout=5)
        self.listener.close()
        assert not self.thread.is_alive()


class EnrichmentEndpoint(FakeEndpoint):
    """支持同一连接内多请求的loopback协议v6端点。"""

    def __init__(self, home, responder):
        self.requests = []
        self.errors = []
        self.stopping = threading.Event()
        super().__init__(home, responder)
        self.listener.settimeout(0.05)

    def _serve(self):
        try:
            while not self.stopping.is_set():
                try:
                    connection, _ = self.listener.accept()
                except socket.timeout:
                    continue
                with connection:
                    connection.settimeout(2)
                    with connection.makefile("rb") as reader:
                        while line := reader.readline():
                            request = json.loads(line)
                            assert request["token"] == self.token
                            assert request["protocol_version"] == PROTOCOL_VERSION
                            assert request["state_schema_version"] == STATE_SCHEMA_VERSION
                            self.requests.append(request)
                            assert len(self.requests) <= 100
                            response = self.responder(request)
                            if response is None:
                                break
                            connection.sendall((json.dumps(response) + "\n").encode("utf-8"))
        except Exception as error:
            self.errors.append(error)
        finally:
            self.listener.close()

    def __exit__(self, *_args):
        self.stopping.set()
        self.thread.join(timeout=5)
        self.listener.close()
        assert not self.thread.is_alive()
        assert not self.errors, self.errors


def _job_response(project, file_path, status="running", job_id=1):
    # 保留既有state::Job完整serde字段；模拟响应不修改数据库或替换协议。
    return {
        "id": job_id,
        "project_id": 1,
        "project_path": str(project),
        "target_db_path": str(project / ".claude" / "logic_index.db"),
        "job_type": "incremental_scan",
        "file_path": file_path,
        "priority": "background",
        "provider": "rust",
        "status": status,
        "progress_current": None,
        "progress_total": None,
        "progress_message": None,
        "result": None,
        "error": None,
        "created_at": 1,
        "started_at": None,
        "finished_at": None,
        "superseded_by_job_id": None,
    }


def _job_list_response(request, jobs):
    assert request["cmd"] == "list_jobs"
    assert request["limit"] == 1
    assert request["job_type"] == "incremental_scan"
    assert request["status"] is None
    return {
        "type": "job_list",
        "jobs": jobs,
        "limit": 1,
        "filters": {key: request[key] for key in ("project_path", "file_path", "status", "job_type")},
    }


@pytest.fixture
def production_index(tmp_path):
    project = tmp_path / "production-project"
    project.mkdir()
    (project / "main.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    db_path = project / ".claude" / "logic_index.db"
    db_path.parent.mkdir()
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        connection.executescript((INDEX_DIR / "schema.sql").read_text(encoding="utf-8"))
        connection.execute("INSERT INTO meta(key,value) VALUES ('schema_version','12.0.0')")
        _fixture_symbol(connection, "main.py::run")
        connection.commit()
    return project, tmp_path / "hook-home", db_path


def _fixture_symbol(connection, qualified, *, args="(argument, other)", layer="Core"):
    file_path, name = qualified.split("::", 1)
    connection.execute(
        "INSERT OR IGNORE INTO files(path,struct_hash,language,layer,imports) VALUES (?,?,?,?,?)",
        (file_path, "fixture-hash", "python", layer, "[]"),
    )
    connection.execute(
        "INSERT OR IGNORE INTO symbols(file_path,name,short_name,type,args,lineno,end_lineno,hash) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (file_path, name, name.rsplit(".", 1)[-1], "function", args, 11, 12, "fixture-hash"),
    )


def _fixture_edges(connection, rows):
    """边行字段为调用者限定名、被调用者限定名、provenance和via。"""
    for caller, callee, provenance, via in rows:
        _fixture_symbol(connection, caller)
        _fixture_symbol(connection, callee)
        source_file, caller_name = caller.split("::", 1)
        callee_file, callee_name = callee.split("::", 1)
        connection.execute(
            "INSERT INTO edges(source_file,caller,callee,callee_file,callee_qualified,provenance,via) "
            "VALUES (?,?,?,?,?,?,?)",
            (source_file, caller_name, callee_name, callee_file, callee, provenance, via),
        )


def _fixture_imports(db_path, imports):
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        connection.execute("UPDATE files SET imports=? WHERE path='main.py'", (json.dumps(imports),))
        connection.commit()


def _index_rows(db_path):
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
        return {
            name: sorted(
                connection.execute('SELECT * FROM "' + name.replace('"', '""') + '"').fetchall(),
                key=repr,
            )
            for (name,) in tables
        }


def _enrich(project, home, *, extra_env=None, payload=None):
    result = run_daemon(
        home, ["hook", "enrich"],
        input_data=payload or _hook_payload("Read", project, project / "main.py"),
        extra_env=extra_env,
    )
    assert result.returncode == 0, result.stderr
    if not result.stdout:
        return result, None
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "PreToolUse"
    assert output["permissionDecision"] == "allow"
    context = output["additionalContext"]
    assert len(context) <= 4000, (len(context), context)
    assert context.startswith("<logic_context>\n")
    assert context.endswith("\n</logic_context>")
    return result, context


def _direction(context, label):
    lines = context.splitlines()
    start = next((index for index, line in enumerate(lines) if label in line), None)
    if start is None:
        return ""
    end = next((index for index in range(start + 1, len(lines))
                if re.match(r"  (Calls into:|Called by:|Imports:)", lines[index])), len(lines))
    return "\n".join(lines[start:end])


def _assert_omission(text):
    assert re.search(r"truncat|omitt|not fully|not listed|not shown|incomplete", text, re.IGNORECASE), text


def _percentile(samples, quantile):
    ordered = sorted(samples)
    index = max(0, min(len(ordered) - 1, int(len(ordered) * quantile + 0.999999) - 1))
    return ordered[index]


def _distribution(samples):
    return {
        "n": len(samples),
        "p50_ms": statistics.median(samples),
        "p90_ms": _percentile(samples, 0.90),
        "p99_ms": _percentile(samples, 0.99),
        "max_ms": max(samples),
    }


def test_hello_handshake_golden_sample(daemon_home):
    compatible, response = connected_client(daemon_home).hello()
    assert compatible is True
    assert response["type"] == "hello"
    assert response["protocol_version"] == PROTOCOL_VERSION
    assert response["state_schema_version"] == STATE_SCHEMA_VERSION
    assert response["daemon_version"]


def test_bad_token_rejected(daemon_home):
    client = connected_client(daemon_home)
    response = client.request({"cmd": "ping", "token": "not-the-token"})
    assert response["type"] == "error"
    assert response["code"] == "bad_token"


def test_version_mismatch_triggers_client_fallback(daemon_home):
    compatible, response = connected_client(daemon_home).hello(protocol_version=999)
    assert response["type"] == "hello"
    assert response["protocol_version"] == PROTOCOL_VERSION
    assert compatible is False


def test_business_version_mismatches_are_rejected(daemon_home, tmp_path):
    client = connected_client(daemon_home)
    project = tmp_path / "project"
    project.mkdir()
    payload = {
        "cmd": "submit_job",
        "protocol_version": 999,
        "state_schema_version": STATE_SCHEMA_VERSION,
        "token": client.token,
        "project_path": str(project),
        "db_path": str(project / "index.db"),
        "file_path": "a.py",
        "priority": "interactive",
    }
    assert client.request(payload)["code"] == "incompatible_protocol"
    payload["protocol_version"] = PROTOCOL_VERSION
    payload["state_schema_version"] = 999
    assert client.request(payload)["code"] == "incompatible_state_schema"


def test_submit_get_cancel_and_pending_deduplication(daemon_home, tmp_path):
    # Restart with a held scan lock so the first job stays running while the
    # dedupe, get, and cancel assertions execute (the rust scan of a missing
    # file otherwise reaches a terminal state within milliseconds).
    assert run_daemon(daemon_home, ["stop"]).returncode == 0
    assert wait_for_state(daemon_home, False)
    restart = run_daemon(
        daemon_home,
        ["start"],
        timeout=60,
        extra_env={"REMY_SCAN_LOCK_HOLD_MS": "20000"},
    )
    assert restart.returncode == 0, restart.stderr
    client = connected_client(daemon_home)
    project = tmp_path / "project"
    project.mkdir()
    first = submit(client, project)
    assert first["type"] == "submitted"
    assert first["created"] is True
    assert first["job"]["status"] == "pending"
    job_id = first["job"]["id"]
    duplicate = submit(client, project, priority="interactive")
    assert duplicate["job"]["id"] in {job_id, job_id + 1}
    if duplicate["created"]:
        assert duplicate["job"]["status"] == "pending"
    else:
        assert duplicate["job"]["priority"] == "interactive"
    queried = client.job_request("get_job", job_id=job_id)
    assert queried["type"] == "job"
    assert queried["job"]["id"] == job_id
    assert queried["job"]["result"] is None
    assert queried["job"]["error"] is None
    cancelled = client.job_request("cancel_job", job_id=job_id)
    assert cancelled["type"] == "cancelled"
    assert cancelled["changed"] is True
    assert cancelled["job"]["status"] in {"cancelled", "cancel_requested"}
    repeated = client.job_request("cancel_job", job_id=job_id)
    assert repeated["changed"] is False


def test_promote_job_never_creates_a_successor(daemon_home, tmp_path):
    client = connected_client(daemon_home)
    project = tmp_path / "promote_project"
    project.mkdir()
    (project / "main.py").write_text("x = 1\n", encoding="utf-8")
    submitted = submit(client, project, file_path="main.py", priority="background")
    promoted = client.job_request(
        "promote_job", job_id=submitted["job"]["id"], priority="interactive"
    )
    assert promoted["type"] == "promoted"
    assert promoted["job"]["id"] == submitted["job"]["id"]
    jobs = client.job_request(
        "list_jobs", project_path=str(project), file_path="main.py", limit=10
    )["jobs"]
    assert [job["id"] for job in jobs] == [submitted["job"]["id"]]


def test_incremental_scan_worker_writes_structured_result(daemon_home, tmp_path):
    client = connected_client(daemon_home)
    project = tmp_path / "worker_project"
    project.mkdir()
    (project / "main.py").write_text("def answer():\n    return 42\n", encoding="utf-8")
    response = submit(client, project, file_path="main.py", priority="interactive")
    job = wait_for_terminal(client, response["job"]["id"])
    assert job["status"] == "succeeded"
    assert job["progress_current"] == job["progress_total"] == 3
    assert job["result"]["schema_version"] == 1
    assert job["result"]["outcome"] == "success"
    assert job["result"]["successful_paths"] == ["main.py"]
    assert job["result"]["failed_paths"] == []
    assert job["result"]["postprocess_complete"] is True
    assert (project / ".claude" / "logic_index.db").exists()


def test_list_jobs_file_filter_and_status_json_contract(daemon_home, tmp_path):
    client = connected_client(daemon_home)
    project = tmp_path / "list_project"
    project.mkdir()
    for name in ("main.py", "other.py"):
        (project / name).write_text("x = 1\n", encoding="utf-8")
    first = submit(client, project, file_path="main.py")
    second = submit(client, project, file_path="other.py")
    wait_for_terminal(client, first["job"]["id"])
    wait_for_terminal(client, second["job"]["id"])
    response = client.job_request(
        "list_jobs",
        project_path=str(project),
        file_path="main.py",
        status="succeeded",
        job_type="incremental_scan",
        limit=50,
    )
    assert response["type"] == "job_list"
    assert response["filters"] == {
        "project_path": str(project),
        "file_path": "main.py",
        "status": "succeeded",
        "job_type": "incremental_scan",
    }
    assert [job["id"] for job in response["jobs"]] == [first["job"]["id"]]
    status = run_daemon(daemon_home, ["status", "--json"])
    payload = json.loads(status.stdout)
    assert payload["running"] is True
    assert payload["protocol_version"] == PROTOCOL_VERSION
    assert payload["state_schema_version"] == STATE_SCHEMA_VERSION
    assert payload["scanner"]["desired"] == "rust"
    assert payload["scanner"]["published"]["provider"] == "rust"
    assert payload["scanner"]["diagnostic"] is None
    assert response["jobs"][0]["provider"] == "rust"


def test_invalid_paths_and_unknown_jobs_have_stable_error_codes(daemon_home, tmp_path):
    client = connected_client(daemon_home)
    project = tmp_path / "project"
    project.mkdir()
    assert submit(client, project, file_path="../outside.py")["code"] == "invalid_request"
    assert client.job_request("get_job", job_id=9_999_999)["code"] == "not_found"
    invalid_filter = client.job_request(
        "list_jobs", project_path=str(project), file_path="../outside.py", limit=1
    )
    assert invalid_filter["code"] == "invalid_request"


def test_ping_roundtrip(daemon_home):
    client = connected_client(daemon_home)
    assert client.request({"cmd": "ping", "token": client.token}) == {"type": "ack"}


def test_shutdown_stops_daemon(daemon_home):
    client = connected_client(daemon_home)
    assert client.request({"cmd": "shutdown", "token": client.token}) == {"type": "ack"}
    assert run_daemon(daemon_home, ["status"]).returncode == 1


def test_invalid_json_reports_error(daemon_home):
    client = connected_client(daemon_home)
    assert client.port is not None
    with socket.create_connection(("127.0.0.1", client.port), timeout=2.0) as sock:
        sock.sendall(b"this is not json\n")
        with sock.makefile("r", encoding="utf-8") as reader:
            response = json.loads(reader.readline())
    assert response["type"] == "error"
    assert response["code"] == "invalid_request"


def test_hook_dirty_submits_without_writing_dirty_queue(daemon_home, tmp_path):
    project = tmp_path / "hook_project"
    project.mkdir()
    source = project / "main.py"
    source.write_text("x = 1\n", encoding="utf-8")
    result = run_daemon(
        daemon_home, ["hook", "dirty"], input_data=_hook_payload("Write", project, source)
    )
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""
    assert not (project / ".claude" / "logic_index_dirty").exists()
    response = connected_client(daemon_home).job_request(
        "list_jobs", project_path=str(project), file_path="main.py", limit=1
    )
    assert len(response["jobs"]) == 1


def test_hook_dirty_emits_diagnostic_when_daemon_is_stopped(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    project.mkdir()
    source = project / "main.py"
    source.write_text("x = 1\n", encoding="utf-8")
    result = run_daemon(
        home, ["hook", "dirty"], input_data=_hook_payload("Write", project, source)
    )
    assert result.returncode == 0
    assert result.stdout == ""
    assert "remy-hook:" in result.stderr
    assert not (project / ".claude" / "logic_index_dirty").exists()


def test_hook_ignores_missing_path_without_creating_queue(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    project.mkdir()
    payload = json.dumps({"tool_name": "Write", "tool_input": {}, "cwd": str(project)})
    result = run_daemon(home, ["hook", "dirty"], input_data=payload)
    assert result.returncode == 0
    assert result.stdout == result.stderr == ""
    assert not (project / ".claude" / "logic_index_dirty").exists()


def test_hook_dirty_skips_during_partial_endpoint_publication(tmp_path):
    home = tmp_path / "home"
    run_dir = home / "run"
    run_dir.mkdir(parents=True)
    (run_dir / "daemon.port").write_text("45678", encoding="ascii")
    project = tmp_path / "project"
    project.mkdir()
    source = project / "main.py"
    source.write_text("x = 1\n", encoding="utf-8")
    result = run_daemon(
        home, ["hook", "dirty"], input_data=_hook_payload("Write", project, source)
    )
    assert result.returncode == 0
    assert result.stdout == ""
    assert "remy-hook:" in result.stderr
    assert not (project / ".claude" / "logic_index_dirty").exists()


@pytest.mark.parametrize("mode", ["version", "invalid_json", "disconnect", "timeout"])
def test_hook_dirty_skips_for_unconfirmed_response(tmp_path, mode):
    home = tmp_path / "home"
    project = tmp_path / "project"
    project.mkdir()
    source = project / "main.py"
    source.write_text("x = 1\n", encoding="utf-8")

    def respond(connection, payload, *_ignored):
        del _ignored
        assert payload["cmd"] == "submit_job"
        if mode == "version":
            connection.sendall(
                (json.dumps({
                    "type": "error",
                    "code": "incompatible_protocol",
                    "message": "do not expose this path",
                }) + "\n").encode("utf-8")
            )
        elif mode == "invalid_json":
            connection.sendall(b"{not-json}\n")
        elif mode == "timeout":
            time.sleep(0.1)

    with FakeEndpoint(home, respond):
        result = run_daemon(
            home, ["hook", "dirty"], input_data=_hook_payload("Write", project, source)
        )
    assert result.returncode == 0
    assert result.stdout == ""
    assert "do not expose" not in result.stderr
    assert "remy-hook:" in result.stderr
    assert not (project / ".claude" / "logic_index_dirty").exists()


def test_response_loss_after_submit_preserves_state_without_dirty_queue(daemon_home, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    source = project / "main.py"
    source.write_text("x = 1\n", encoding="utf-8")
    run_dir = Path(daemon_home) / "run"
    original_port = int((run_dir / "daemon.port").read_text(encoding="ascii"))
    proxy = socket.socket()
    proxy.bind(("127.0.0.1", 0))
    proxy.listen()
    proxy_port = proxy.getsockname()[1]
    observed = []

    def forward_then_drop():
        downstream, _ = proxy.accept()
        with downstream, socket.create_connection(("127.0.0.1", original_port), timeout=2) as upstream:
            request = downstream.makefile("rb").readline()
            upstream.sendall(request)
            response = upstream.makefile("rb").readline()
            observed.append(json.loads(response))
        proxy.close()

    thread = threading.Thread(target=forward_then_drop)
    thread.start()
    (run_dir / "daemon.port").write_text(str(proxy_port), encoding="ascii")
    try:
        result = run_daemon(
            daemon_home,
            ["hook", "dirty"],
            input_data=_hook_payload("Write", project, source),
        )
    finally:
        (run_dir / "daemon.port").write_text(str(original_port), encoding="ascii")
        thread.join(timeout=5)
        proxy.close()
    assert not thread.is_alive()
    assert observed[0]["type"] == "submitted"
    assert result.returncode == 0
    assert "remy-hook:" in result.stderr
    assert not (project / ".claude" / "logic_index_dirty").exists()
    jobs = connected_client(daemon_home).job_request(
        "list_jobs", project_path=str(project), file_path="main.py", limit=10
    )["jobs"]
    assert len(jobs) == 1


def test_enrichment_output_carries_call_context(daemon_home, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "main.py").write_text(
        "import os\nfrom utils import helper\n\ndef run():\n    return helper(1)\n",
        encoding="utf-8",
    )
    (project / "utils.py").write_text("def helper(x):\n    return x\n", encoding="utf-8")
    _seed_enrichment_db(project, daemon_home)
    payload = _hook_payload("Read", project, project / "main.py")
    result = run_daemon(daemon_home, ["hook", "enrich"], input_data=payload)
    assert result.returncode == 0
    output = json.loads(result.stdout)
    context = output["hookSpecificOutput"]["additionalContext"]
    assert output["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    assert output["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert "[Logic Context] main.py" in context
    assert "Calls into:" in context
    assert "utils.py" in context and "helper" in context


def test_enrichment_config_precedence_env_project_user(daemon_home, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "main.py").write_text(
        "import os\nfrom utils import helper\n\ndef run():\n    return helper(1)\n",
        encoding="utf-8",
    )
    (project / "utils.py").write_text("def helper(argument):\n    return argument\n", encoding="utf-8")
    _seed_enrichment_db(project, daemon_home)
    _write_config(
        daemon_home / ".claude" / "remy-config.json",
        {"REMY_ENRICHMENT_SIG_MAX_CHARS": "6"},
    )
    _write_config(
        project / ".claude" / "remy-config.json",
        {"REMY_ENRICHMENT_SIG_MAX_CHARS": "4"},
    )
    payload = _hook_payload("Read", project, project / "main.py")
    expectations = {
        "2": "(a... (1 args)",
        "invalid": "(arg... (1 args)",
    }
    for environment_value, truncated in expectations.items():
        result = run_daemon(
            daemon_home,
            ["hook", "enrich"],
            input_data=payload,
            extra_env={"REMY_ENRICHMENT_SIG_MAX_CHARS": environment_value},
        )
        assert result.returncode == 0
        context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        assert truncated in context, context


def test_enrichment_serves_without_daemon(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    project.mkdir()
    (project / "main.py").write_text(
        "import os\nfrom utils import helper\n\ndef run():\n    return helper(1)\n",
        encoding="utf-8",
    )
    (project / "utils.py").write_text("def helper(x):\n    return x\n", encoding="utf-8")
    _seed_enrichment_db(project, home)
    payload = _hook_payload("Read", project, project / "main.py")
    result = run_daemon(home, ["hook", "enrich"], input_data=payload)
    assert result.returncode == 0
    assert result.stderr == ""
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "[Logic Context] main.py" in context
    assert "Index freshness" not in context


def test_enrichment_ignores_legacy_dirty_queue_file(daemon_home, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    source = project / "main.py"
    source.write_text("x = 1\n", encoding="utf-8")
    _seed_enrichment_db(project, daemon_home)
    dirty = project / ".claude" / "logic_index_dirty"
    dirty.write_text("main.py\n", encoding="utf-8")
    result = run_daemon(
        daemon_home, ["hook", "enrich"], input_data=_hook_payload("Read", project, source)
    )
    assert result.returncode == 0
    assert result.stderr == ""
    assert dirty.exists()


def test_enrichment_rust_scan_uses_production_index(tmp_path):
    project = tmp_path / "rust-scan-project"
    project.mkdir()
    home = tmp_path / "scan-home"
    (project / "main.py").write_text(
        "from utils import helper\n\ndef run():\n    return helper(1)\n", encoding="utf-8"
    )
    (project / "utils.py").write_text("def helper(argument):\n    return argument\n", encoding="utf-8")
    db_path = project / ".claude" / "logic_index.db"
    scan = run_daemon(
        home, ["scan", "--root", str(project), "--db", str(db_path), "--result-json"],
        timeout=30,
    )
    assert scan.returncode == 0, scan.stderr
    assert json.loads(scan.stdout)["outcome"] == "success"
    before = _index_rows(db_path)
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        assert connection.execute(
            "SELECT provenance FROM edges WHERE callee_qualified='utils.py::helper'"
        ).fetchone() == ("definite",)
    result, context = _enrich(project, home)
    assert result.stderr == ""
    assert context is not None
    assert "Calls into:" in context and "utils.py" in context and "helper" in context
    assert "definite" in context
    assert _index_rows(db_path) == before


@pytest.mark.parametrize("layout", ["production", "covering", "no_edge_indexes"])
def test_enrichment_neighbors_are_stable_under_permutation_and_indexes(production_index, layout):
    project, home, db_path = production_index
    rows = []
    for index in range(5):
        rows.extend([
            ("main.py::run", f"out{index}.py::same", "definite", None),
            (f"in{index}.py::same", "main.py::run", "probable", None),
        ])
    expected = None
    for seed in (0, 17, 101):
        shuffled = rows.copy()
        random.Random(seed).shuffle(shuffled)
        with contextlib.closing(sqlite3.connect(db_path)) as connection:
            connection.execute("DELETE FROM edges")
            if layout == "covering":
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS fixture_cover ON edges(source_file,callee_qualified DESC,provenance)"
                )
            elif layout == "no_edge_indexes":
                for (name,) in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='edges'"
                ).fetchall():
                    connection.execute('DROP INDEX "' + name.replace('"', '""') + '"')
            _fixture_edges(connection, shuffled)
            # 重复边不多占cap槽位，也不成为额外佐证；保留推断边唯一索引规则。
            _fixture_edges(connection, shuffled[:3] * 4)
            connection.commit()
        before = _index_rows(db_path)
        result, context = _enrich(
            project, home, extra_env={"REMY_ENRICHMENT_CAP": "3", "REMY_ENRICHMENT_CAP_LARGE": "1"}
        )
        assert result.stderr == ""
        assert context is not None
        outgoing = _direction(context, "Calls into:")
        incoming = _direction(context, "Called by:")
        for line, prefix in ((outgoing, "out"), (incoming, "in")):
            positions = [line.index(f"{prefix}{index}.py") for index in range(3)]
            assert positions == sorted(positions)
            assert f"{prefix}3.py" not in context and f"{prefix}4.py" not in context
            _assert_omission(line)
        if expected is None:
            expected = context
        assert context == expected
        assert _index_rows(db_path) == before


def test_enrichment_duplicate_edges_do_not_change_evidence(production_index):
    project, home, db_path = production_index
    row = ("main.py::run", "utils.py::helper", "probable", "observer")
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [row])
        connection.commit()
    _, single = _enrich(project, home)
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [row] * 25)
        connection.commit()
    _, repeated = _enrich(project, home)
    assert repeated == single


@pytest.mark.parametrize("reverse", [False, True])
def test_enrichment_preserves_mixed_missing_and_unknown_categories(production_index, reverse):
    project, home, db_path = production_index
    categories = ["definite", "probable", "speculative", "inferred", None, "", "unrecognized-category"]
    caller, callee = ("main.py::run", "utils.py::helper")
    if reverse:
        caller, callee = callee, caller
    rows = [(caller, callee, category, None) for category in categories]
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, rows)
        connection.commit()
    result, context = _enrich(project, home)
    assert result.stderr == ""
    assert context is not None
    direction = _direction(context, "Called by:" if reverse else "Calls into:")
    assert "utils.py" in direction and "helper" in direction
    for category in categories[:4]:
        assert category in direction
    assert "missing" in direction.lower() and "unknown" in direction.lower()
    assert "unrecognized-category" not in direction


@pytest.mark.parametrize("category,expected", [(None, "missing"), ("", "missing"), ("new-producer-label", "unknown")])
def test_enrichment_missing_or_unknown_evidence_is_not_promoted(production_index, category, expected):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", category, None)])
        connection.commit()
    _, context = _enrich(project, home)
    assert context is not None and expected in context
    assert not any(label in context for label in ("definite", "probable", "speculative", "inferred"))


@pytest.mark.parametrize("long_via", [False, True])
def test_enrichment_via_examples_are_bounded_without_losing_categories(production_index, long_via):
    project, home, db_path = production_index
    vias = ["via_alpha", "via_beta", "via_gamma"]
    if long_via:
        vias = ["long-via-" + "界" * 4500]
    rows: list[tuple[str, str, str | None, str | None]] = [
        ("main.py::run", "utils.py::helper", "inferred", via) for via in vias
    ]
    rows.append(("main.py::run", "utils.py::helper", "speculative", None))
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, rows)
        connection.commit()
    _, context = _enrich(project, home)
    assert context is not None
    assert "inferred" in context and "speculative" in context
    if long_via:
        assert "long-via-" not in context
    else:
        assert "via_alpha" in context and "via_beta" in context
        assert "via_gamma" not in context
    _assert_omission(context)


@pytest.mark.parametrize("file_count,has_signature,has_line", [(2, True, True), (201, False, True), (1001, False, False)])
def test_enrichment_production_tier_detail_boundaries(production_index, file_count, has_signature, has_line):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        connection.executemany(
            "INSERT INTO files(path,struct_hash,imports) VALUES (?,?,'[]')",
            [(f"unused{index}.py", "fixture-hash") for index in range(file_count - 2)],
        )
        connection.commit()
    _, context = _enrich(project, home)
    assert context is not None
    assert ("(argument, other)" in context) is has_signature
    assert ("[L11-L12]" in context) is has_line
    assert "definite" in context


@pytest.mark.parametrize("environment,project_value,user_value,expected", [
    ("1", "2", "3", 1), ("invalid", "2", "3", 2),
    (None, "invalid", "3", 3), ("101", "0", "2", 2),
    (None, None, None, 15),
])
def test_enrichment_cap_precedence_includes_user_and_default(production_index, environment, project_value, user_value, expected):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", f"lib{index:02}.py::helper", "definite", None) for index in range(18)])
        connection.commit()
    if user_value is not None:
        _write_config(home / ".claude" / "remy-config.json", {"REMY_ENRICHMENT_CAP": user_value})
    if project_value is not None:
        _write_config(project / ".claude" / "remy-config.json", {"REMY_ENRICHMENT_CAP": project_value})
    extra_env = {"REMY_ENRICHMENT_CAP_LARGE": "1"}
    if environment is not None:
        extra_env["REMY_ENRICHMENT_CAP"] = environment
    _, context = _enrich(project, home, extra_env=extra_env)
    assert context is not None
    assert len(re.findall(r"lib\d{2}\.py", context)) == expected
    _assert_omission(context)


def test_enrichment_signature_user_layer_and_zero_are_preserved(production_index):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        connection.commit()
    _write_config(home / ".claude" / "remy-config.json", {"REMY_ENRICHMENT_SIG_MAX_CHARS": "4"})
    _, context = _enrich(project, home)
    assert context is not None and "(arg... (2 args)" in context
    _, context = _enrich(project, home, extra_env={"REMY_ENRICHMENT_SIG_MAX_CHARS": "0"})
    assert context is not None and "args)" not in context and "argument" not in context


@pytest.mark.parametrize("count", [2, 50, 500])
def test_enrichment_imports_fallback_obeys_cap_and_budget(production_index, count):
    project, home, db_path = production_index
    imports = [f"library{index:03}.py" for index in range(count)]
    _fixture_imports(db_path, imports)
    before = _index_rows(db_path)
    result, context = _enrich(project, home)
    assert result.stderr == ""
    assert context is not None and "Imports:" in context
    assert "library000.py" in context
    assert len(re.findall(r"library\d{3}\.py", context)) == min(count, 15)
    if count > 15:
        _assert_omission(context)
    assert _index_rows(db_path) == before


@pytest.mark.parametrize("raw", ["not-json", '["valid.py", 3]', '[null]', '[]'])
def test_enrichment_invalid_or_empty_imports_do_not_create_output(production_index, raw):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        connection.execute("UPDATE files SET imports=? WHERE path='main.py'", (raw,))
        connection.commit()
    result, context = _enrich(project, home)
    assert result.stderr == ""
    assert context is None and result.stdout == ""


@pytest.mark.parametrize("failure", ["null_imports", "missing_column", "corrupt"])
def test_enrichment_database_failures_remain_diagnostics(production_index, failure):
    project, home, db_path = production_index
    if failure == "corrupt":
        db_path.write_bytes(b"this is not sqlite")
    else:
        with contextlib.closing(sqlite3.connect(db_path)) as connection:
            if failure == "null_imports":
                connection.execute("UPDATE files SET imports=NULL WHERE path='main.py'")
            else:
                connection.execute("ALTER TABLE edges RENAME COLUMN callee_qualified TO unavailable_column")
            connection.commit()
    result, context = _enrich(project, home)
    assert context is None and result.stdout == ""
    assert "remy-hook:" in result.stderr and "sqlite" in result.stderr
    if failure != "corrupt":
        with contextlib.closing(sqlite3.connect(db_path, timeout=0.2)) as connection:
            connection.execute("BEGIN EXCLUSIVE")
            connection.rollback()


@pytest.mark.parametrize("symbol_length", [3999, 4000, 4001])
def test_enrichment_long_identity_keeps_directions_and_never_falls_back_to_imports(production_index, symbol_length):
    project, home, db_path = production_index
    _fixture_imports(db_path, ["fallback_must_not_appear.py"])
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [
            ("main.py::run", "a.py::" + "界" * symbol_length, "definite", None),
            ("b.py::" + "界" * symbol_length, "main.py::run", "probable", None),
        ])
        connection.commit()
    _, context = _enrich(project, home)
    assert context is not None
    assert "Calls into:" in context and "Called by:" in context
    assert "fallback_must_not_appear" not in context and "Imports:" not in context
    assert "界" not in context
    _assert_omission(context)


@pytest.mark.parametrize("character", ["中", "é", "\U0001f642"])
def test_enrichment_unicode_budget_balances_directions_and_skips_long_candidates(production_index, character):
    project, home, db_path = production_index
    rows = [("main.py::run", "a.py::" + character * 4500, "definite", None)]
    for index in range(20):
        rows.extend([
            ("main.py::run", f"out{index:02}.py::helper_{character * 8}", "definite", None),
            (f"in{index:02}.py::helper_{character * 8}", "main.py::run", "probable", None),
        ])
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, rows)
        connection.execute("UPDATE symbols SET args=?", ("(" + character * 480 + ")",))
        connection.commit()
    _, context = _enrich(project, home, extra_env={"REMY_ENRICHMENT_SIG_MAX_CHARS": "500"})
    assert context is not None
    assert "out00.py" in context and "in00.py" in context
    assert "a.py::" not in context
    assert character * 8 in context
    assert len(context.encode("utf-8")) > len(context)
    _assert_omission(context)


def test_enrichment_long_title_does_not_consume_relation_budget(production_index):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        connection.execute("UPDATE files SET layer=? WHERE path='main.py'", ("long-layer-" + "层" * 4500,))
        connection.commit()
    _, context = _enrich(project, home)
    assert context is not None and "utils.py" in context
    assert "long-layer-" not in context


@pytest.mark.parametrize("has_body,has_freshness", [(False, False), (False, True), (True, False), (True, True)])
def test_enrichment_body_and_freshness_output_matrix(production_index, has_body, has_freshness):
    project, home, db_path = production_index
    if has_body:
        with contextlib.closing(sqlite3.connect(db_path)) as connection:
            _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
            connection.commit()
    before = _index_rows(db_path)

    def respond(request):
        jobs = [_job_response(project, "main.py")] if has_freshness else []
        return _job_list_response(request, jobs)

    with EnrichmentEndpoint(home, respond):
        result, context = _enrich(project, home)
    assert result.stderr == ""
    assert (context is not None) is (has_body or has_freshness)
    if context is not None:
        assert ("[Logic Context]" in context) is has_body
        assert ("status=running" in context) is has_freshness
    assert _index_rows(db_path) == before


def test_enrichment_refused_initial_connection_still_serves_body(production_index):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        connection.commit()
    with socket.socket() as endpoint:
        endpoint.bind(("127.0.0.1", 0))
        run_dir = home / "run"
        run_dir.mkdir(parents=True)
        (run_dir / "daemon.port").write_text(str(endpoint.getsockname()[1]), encoding="ascii")
        (run_dir / "daemon.token").write_text("test-token", encoding="ascii")
        result, context = _enrich(project, home)
    assert result.stderr == "" and context is not None
    assert "utils.py" in context and "Index freshness" not in context


def test_enrichment_missing_database_can_report_freshness(production_index):
    project, home, db_path = production_index
    db_path.unlink()

    def respond(request):
        return _job_list_response(request, [_job_response(project, "main.py")])

    with EnrichmentEndpoint(home, respond):
        result, context = _enrich(project, home)
    assert result.stderr == "" and context is not None
    assert "status=running" in context and "[Logic Context]" not in context
    assert not db_path.exists()


def test_enrichment_missing_target_does_not_create_title_output(production_index):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        connection.execute("DELETE FROM files WHERE path='main.py'")
        connection.commit()
    result, context = _enrich(project, home)
    assert result.stderr == "" and context is None


@pytest.mark.parametrize("promoted_status", ["pending", "running", "succeeded", "failed"])
def test_enrichment_promote_observes_current_job_state(production_index, promoted_status):
    project, home, _db_path = production_index

    def respond(request):
        if request["cmd"] == "list_jobs":
            return _job_list_response(request, [_job_response(project, "main.py", "pending")])
        if request["cmd"] == "promote_job":
            assert request["priority"] == "interactive"
            return {"type": "promoted", "job": _job_response(project, "main.py", promoted_status), "changed": True}
        assert request["cmd"] == "submit_job"
        assert request["priority"] == "interactive"
        return {"type": "submitted", "job": _job_response(project, "main.py", "pending", 2), "created": True}

    with EnrichmentEndpoint(home, respond) as endpoint:
        result, context = _enrich(project, home)
    assert result.stderr == ""
    commands = [request["cmd"] for request in endpoint.requests]
    assert commands[:2] == ["list_jobs", "promote_job"]
    assert commands.count("submit_job") == int(promoted_status == "failed")
    expected = {"pending": "pending", "running": "running", "failed": "retrying"}.get(promoted_status)
    if expected is None:
        assert context is None
    else:
        assert context is not None and f"status={expected}" in context


@pytest.mark.parametrize("status", ["succeeded", "running", "failed", "cancelled", "cancel_requested", "superseded"])
def test_enrichment_all_job_states_preserve_actions(production_index, status):
    project, home, _db_path = production_index

    def respond(request):
        if request["cmd"] == "list_jobs":
            return _job_list_response(request, [_job_response(project, "main.py", status)])
        assert request["cmd"] == "submit_job"
        return {"type": "submitted", "job": _job_response(project, "main.py", "pending", 2), "created": True}

    with EnrichmentEndpoint(home, respond) as endpoint:
        result, context = _enrich(project, home)
    assert result.stderr == ""
    should_retry = status not in {"succeeded", "running"}
    assert sum(request["cmd"] == "submit_job" for request in endpoint.requests) == int(should_retry)
    if status == "succeeded":
        assert context is None
    else:
        assert context is not None
        assert f"status={'retrying' if should_retry else 'running'}" in context


def test_enrichment_display_caps_do_not_limit_import_job_coordination(production_index):
    project, home, db_path = production_index
    imports = [f"library{index:02}.py" for index in range(30)]
    _fixture_imports(db_path, imports)
    before = _index_rows(db_path)

    # 提升请求以 job_id 寻址，保留同一作业的路径和状态。
    jobs = {}

    def coordinated_response(request):
        if request["cmd"] == "list_jobs":
            path = request["file_path"]
            identifier = len(jobs) + 1
            status = ["pending", "running", "failed"][int(path[7:9]) % 3] if path.startswith("library") else "running"
            job = _job_response(project, path, status, identifier)
            jobs[identifier] = job
            return _job_list_response(request, [job])
        if request["cmd"] == "promote_job":
            return {"type": "promoted", "job": jobs[request["job_id"]], "changed": True}
        assert request["cmd"] == "submit_job"
        return {"type": "submitted", "job": _job_response(project, request["file_path"], "pending", 100), "created": True}

    with EnrichmentEndpoint(home, coordinated_response) as endpoint:
        result, context = _enrich(project, home)
    assert result.stderr == "" and context is not None
    inspected = {request["file_path"] for request in endpoint.requests if request["cmd"] == "list_jobs"}
    assert inspected == set(imports) | {"main.py"}
    assert sum(request["cmd"] == "promote_job" for request in endpoint.requests) == 10
    assert sum(request["cmd"] == "submit_job" for request in endpoint.requests) == 10
    for status in ("pending", "running", "retrying"):
        line = next(line for line in context.splitlines() if f"status={status}" in line)
        assert len(re.findall(r"library\d{2}\.py|main\.py", line)) <= 3
        _assert_omission(line)
    assert "related_files=31" in context
    assert len(re.findall(r"library\d{2}\.py", _direction(context, "Imports:"))) == 15
    assert _index_rows(db_path) == before


@pytest.mark.parametrize("failure", ["eof", "malformed", "wrong_type", "timeout", "daemon_error"])
def test_enrichment_post_connect_failures_do_not_emit_body(production_index, failure):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        connection.commit()
    release = threading.Event()

    def respond(connection, _request, _index):
        if failure == "timeout":
            assert release.wait(timeout=5)
        elif failure == "malformed":
            connection.sendall(b"not-json\n")
        elif failure == "wrong_type":
            connection.sendall(b'{"type":"ack"}\n')
        elif failure == "daemon_error":
            connection.sendall(b'{"type":"error","code":"fixture_error","message":"synthetic failure"}\n')

    with FakeEndpoint(home, respond):
        try:
            result, context = _enrich(project, home)
        finally:
            release.set()
    assert context is None and result.stdout == ""
    assert "remy-hook:" in result.stderr


def test_enrichment_lost_submit_response_is_not_replayed(production_index):
    project, home, _db_path = production_index

    def respond(request):
        if request["cmd"] == "list_jobs":
            return _job_list_response(request, [_job_response(project, "main.py", "failed")])
        assert request["cmd"] == "submit_job"
        return None

    with EnrichmentEndpoint(home, respond) as endpoint:
        result, context = _enrich(project, home)
    assert context is None and "remy-hook:" in result.stderr
    assert [request["cmd"] for request in endpoint.requests] == ["list_jobs", "submit_job"]


def test_enrichment_declared_range_selects_overlapping_symbols(production_index):
    """Only symbols overlapping the declared span drive the neighborhood."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_symbol(connection, "main.py::inside", args="(a)")
        _fixture_symbol(connection, "main.py::outside", args="(b)")
        _symbol_at(connection, "main.py::run", 1, 10)
        _symbol_at(connection, "main.py::inside", 20, 30)
        _symbol_at(connection, "main.py::outside", 40, 50)
        _fixture_edges(connection, [
            ("main.py::run", "old.py::from_run", "definite", None),
            ("main.py::inside", "near.py::from_inside", "definite", None),
            ("main.py::outside", "far.py::from_outside", "definite", None),
        ])
        connection.commit()
    before = _index_rows(db_path)

    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=20, limit=11),
    )
    assert result.stderr == "" and context is not None
    assert "[Read range] selected symbols=1" in context
    assert "near.py" in context
    # Unselected symbols and their neighbors stay out of the body.
    assert "from_inside" in context
    assert "from_run" not in context and "from_outside" not in context
    assert _index_rows(db_path) == before


def test_enrichment_range_keeps_necessary_neighbor_past_the_file_cap(production_index):
    """Selection happens before the display cap, so a late but relevant name survives."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_symbol(connection, "main.py::wanted", args="(a)")
        _symbol_at(connection, "main.py::run", 1, 10)
        _symbol_at(connection, "main.py::wanted", 20, 30)
        # Twenty alphabetically earlier neighbors belong to the unread symbol.
        _fixture_edges(connection, [
            (f"main.py::run", f"aaa{index:02}.py::noise", "definite", None)
            for index in range(20)
        ])
        _fixture_edges(connection, [("main.py::wanted", "zzz.py::needed", "definite", None)])
        connection.commit()

    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=20, limit=11),
        extra_env={"REMY_ENRICHMENT_CAP": "3", "REMY_ENRICHMENT_CAP_LARGE": "1"},
    )
    assert result.stderr == "" and context is not None
    assert "needed" in context
    assert "noise" not in context


def test_enrichment_range_evidence_does_not_borrow_unselected_edges(production_index):
    """Categories and `via` come only from edges the selected symbol owns."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_symbol(connection, "main.py::wanted", args="(a)")
        _symbol_at(connection, "main.py::run", 1, 10)
        _symbol_at(connection, "main.py::wanted", 20, 30)
        _fixture_edges(connection, [
            ("main.py::wanted", "shared.py::helper", "probable", "wanted-via"),
            ("main.py::run", "shared.py::helper", "definite", "run-via"),
        ])
        connection.commit()

    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=20, limit=11),
    )
    assert result.stderr == "" and context is not None
    outgoing = _direction(context, "Calls into:")
    assert "probable" in outgoing
    assert "definite" not in outgoing
    assert "run-via" not in context


@pytest.mark.parametrize("reason", ["no_overlap", "unknown_span", "conflicting"])
def test_enrichment_degrades_to_file_scope(production_index, reason):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_symbol(connection, "main.py::run")
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        if reason == "unknown_span":
            connection.execute("UPDATE symbols SET end_lineno=NULL WHERE file_path='main.py'")
        elif reason == "conflicting":
            _symbol_at(connection, "main.py::run", 90, 95)
            _occurrence(connection, "main.py::run", 0, 90, 95, canonical=True)
            _occurrence(connection, "main.py::run", 1, 92, 94)
        else:
            _symbol_at(connection, "main.py::run", 1, 10)
        connection.commit()

    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=90, limit=5),
    )
    assert result.stderr == "" and context is not None
    assert "[Read range]" in context
    # A degraded selection still answers with the file-level overview.
    assert "utils.py" in context
    expected = {
        "no_overlap": "no overlapping symbol",
        "unknown_span": "index span unknown",
        "conflicting": "conflicting symbol definition",
    }[reason]
    assert expected in context


def test_enrichment_range_with_no_selected_neighbors_keeps_its_scope(production_index):
    """An empty selected neighborhood is not a claim that the file has no relations."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_symbol(connection, "main.py::focus", args="(a)")
        _symbol_at(connection, "main.py::run", 1, 10)
        _symbol_at(connection, "main.py::focus", 20, 30)
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        connection.commit()
    _fixture_imports(db_path, ["sentinel.py"])

    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=20, limit=11),
    )
    assert result.stderr == "" and context is not None
    assert "[Read range] selected symbols=1" in context
    assert "no indexed neighbors" in context
    assert "sentinel.py" not in context
    assert "utils.py" not in context


def test_enrichment_imports_fallback_still_answers_raw_file_relations(production_index):
    """Only a file with no relations at all still falls back to imports."""
    project, home, db_path = production_index
    _fixture_imports(db_path, ["sentinel.py"])
    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=1, limit=5),
    )
    assert result.stderr == "" and context is not None
    assert "Imports:" in context and "sentinel.py" in context


def test_enrichment_range_keeps_remote_consumers(production_index):
    """Inbound consumers may live outside the target file and have no span there."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_symbol(connection, "main.py::focus", args="(a)")
        _symbol_at(connection, "main.py::run", 1, 10)
        _symbol_at(connection, "main.py::focus", 20, 30)
        _fixture_edges(connection, [("remote.py::caller", "main.py::focus", "definite", None)])
        connection.commit()

    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=20, limit=11),
    )
    assert result.stderr == "" and context is not None
    incoming = _direction(context, "Called by:")
    assert "remote.py" in incoming


def test_enrichment_unattributed_caller_degrades_to_file_scope(production_index):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_symbol(connection, "main.py::run")
        _symbol_at(connection, "main.py::run", 1, 10)
        # Insert directly: the helper would create the matching caller symbol.
        connection.execute(
            "INSERT INTO edges(source_file,caller,callee,callee_file,callee_qualified,provenance) "
            "VALUES ('main.py','ghost','helper','utils.py','utils.py::helper','definite')"
        )
        connection.commit()

    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=1, limit=5),
    )
    assert result.stderr == "" and context is not None
    assert "unattributed caller" in context
    assert "utils.py" in context


@pytest.mark.parametrize("count,degraded", [(32, False), (33, True)])
def test_enrichment_anchor_limit_degrades_instead_of_truncating(production_index, count, degraded):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        # The shared fixture ships main.py::run; park it outside the read span
        # so only the anchored names can overlap.
        _symbol_at(connection, "main.py::run", 1, 1)
        for index in range(count):
            name = f"sym{index:02}"
            _fixture_symbol(connection, f"main.py::{name}", args="(a)")
            _symbol_at(connection, f"main.py::{name}", 10 + index, 10 + index)
        _fixture_edges(connection, [("main.py::sym00", "utils.py::helper", "definite", None)])
        connection.commit()

    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=10, limit=count),
    )
    assert result.stderr == "" and context is not None
    if degraded:
        assert "too many overlapping symbols" in context
    else:
        assert f"selected symbols={count}" in context


@pytest.mark.parametrize("tool", ["Glob", "Grep", "Write", "Edit"])
def test_enrichment_non_read_tools_ignore_declared_range(production_index, tool):
    """A declared range on a non-Read tool must not change or break the body."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        connection.commit()

    result, context = _enrich(
        project, home,
        payload=_hook_payload(tool, project, project / "main.py", offset=1, limit="\\uD800"),
    )
    assert result.stderr == "", result.stderr
    # Whatever the tool carries, the process stays healthy and no range notice
    # is invented for a tool that never declared one.
    assert "[Read range]" not in (context or "")
    if context is not None:
        assert "utils.py" in context


@pytest.mark.parametrize("field,value", [
    ("limit", "1e400"),
    ("limit", "18446744073709551616"),
    ("limit", None),
    ("offset", None),
    ("offset", 0),
    ("offset", "2"),
])
def test_enrichment_unusable_range_values_still_serve_the_file_body(production_index, field, value):
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        connection.commit()

    # Raw JSON text, so `1e400` and over-long integers stay valid numbers
    # instead of being rejected by the encoder.
    other = "" if field == "limit" else '"limit":5,'
    literal = "null" if value is None else (f'"{value}"' if isinstance(value, str) else str(value))
    payload = (
        '{"tool_name":"Read","tool_input":{"file_path":"main.py",'
        + other
        + f'"{field}":{literal}'
        + '},"cwd":"'
        + str(project).replace("\\", "\\\\")
        + '"}'
    )
    result, context = _enrich(project, home, payload=payload)
    assert result.stderr == "" and context is not None
    assert "utils.py" in context
    assert "[Read range]" in context


def test_enrichment_range_metadata_share_the_character_budget(production_index):
    """Long anchors, both directions and freshness stay inside 4000 characters."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _symbol_at(connection, "main.py::run", 1, 1)
        for index in range(32):
            name = f"{'长' * 40}{index:02}"
            _fixture_symbol(connection, f"main.py::{name}", args="(a)")
            _symbol_at(connection, f"main.py::{name}", 10 + index, 10 + index)
            _fixture_edges(connection, [(f"main.py::{name}", f"v{index:02}.py::short", "definite", None)])
        _fixture_edges(connection, [("remote.py::caller", "main.py::" + "长" * 40 + "00", "definite", None)])
        connection.commit()

    def respond(request):
        return _job_list_response(request, [_job_response(project, "main.py", "running")])

    with EnrichmentEndpoint(home, respond):
        result, context = _enrich(
            project, home,
            payload=_hook_payload("Read", project, project / "main.py", offset=10, limit=32),
        )
    assert result.stderr == "" and context is not None
    assert len(context) <= 4000
    assert "selected symbols=32" in context
    assert "status=running" in context
    # A name is either shown whole or explicitly omitted, never cut in half.
    assert "长" * 41 not in context
    if "names not fully listed" not in context:
        assert "长" * 40 in context


@pytest.mark.parametrize("declared", [False, True])
def test_enrichment_survives_unresolved_calls(production_index, declared):
    """Unresolved calls store a NULL callee; they must not fail the whole body."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        # Unresolved calls (builtins, stdlib, ambiguous attributes) look like this.
        connection.execute(
            "INSERT INTO edges(source_file,caller,callee,callee_file,callee_qualified,provenance) "
            "VALUES ('main.py','run','print',NULL,NULL,'definite')"
        )
        connection.commit()
    before = _index_rows(db_path)

    payload = _hook_payload("Read", project, project / "main.py", **({"offset": 1, "limit": 5} if declared else {}))
    result, context = _enrich(project, home, payload=payload)
    assert result.stderr == "", result.stderr
    assert context is not None, "unresolved calls must not blank the body"
    assert "utils.py" in context and "helper" in context
    # A NULL neighbor is not a relationship to display.
    assert "print" not in _direction(context, "Calls into:")
    assert _index_rows(db_path) == before


def test_enrichment_declared_range_degrades_on_index_without_span_tables(production_index):
    """An index predating symbol_occurrences still answers at file scope."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_edges(connection, [("main.py::run", "utils.py::helper", "definite", None)])
        connection.execute("DROP TABLE symbol_occurrences")
        connection.commit()

    for payload in (
        _hook_payload("Read", project, project / "main.py", offset=1, limit=5),
        _hook_payload("Read", project, project / "main.py"),
    ):
        result, context = _enrich(project, home, payload=payload)
        assert result.stderr == "", result.stderr
        assert context is not None, "a narrower index must not blank the body"
        assert "utils.py" in context


def test_enrichment_never_exceeds_the_character_budget(production_index):
    """Every emitted body stays within 4,000 scalars, notices included."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        for index in range(40):
            name = f"{'n' * 120}{index:02}"
            _fixture_symbol(connection, f"main.py::{name}", args="(" + "a," * 60 + "b)")
            _symbol_at(connection, f"main.py::{name}", 10 + index, 10 + index)
            _fixture_edges(connection, [
                (f"main.py::{name}", f"{'v' * 90}{index:02}.py::callee", "definite", "v" * 300),
                (f"r{'r' * 90}{index:02}.py::caller", f"main.py::{name}", "probable", "c" * 300),
            ])
        connection.commit()
    _fixture_imports(db_path, [f"{'i' * 100}{index:03}.py" for index in range(30)])

    def respond(request):
        jobs = [
            _job_response(project, f"{'pa' * 200}{index}.py", status, index + 1)
            for index, status in enumerate(("pending", "running"))
        ]
        return _job_list_response(request, jobs)

    with EnrichmentEndpoint(home, respond):
        result, context = _enrich(
            project, home,
            payload=_hook_payload("Read", project, project / "main.py", offset=10, limit=40),
        )
    assert result.stderr == "", result.stderr
    assert context is not None
    # `_enrich` already asserts <= 4000; restate the bound where it is earned.
    assert len(context) <= 4000


def test_enrichment_budget_holds_when_every_direction_is_cut(production_index):
    """Both directions truncating at once must not push notices past 4,000."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _symbol_at(connection, "main.py::run", 1, 1)
        _fixture_symbol(connection, "main.py::focus", args="(a)")
        _symbol_at(connection, "main.py::focus", 10, 20)
        rows = []
        for index in range(40):
            # Long identifiers so every entry is char-truncated, not cap-truncated.
            rows.append((f"longv{index:02}.py::{('x' * 400)}", "definite", "v" * 400))
        _fixture_edges(connection, [
            ("main.py::focus", callee, prov, via) for callee, prov, via in rows
        ])
        _fixture_edges(connection, [
            (callee.split("::")[0].replace("longv", "callr") + f"::{('y' * 400)}",
             "main.py::focus", "probable", "c" * 400)
            for callee, _, _ in rows
        ])
        connection.commit()

    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=10, limit=11),
    )
    assert result.stderr == "", result.stderr
    assert context is not None
    assert len(context) <= 4000, len(context)


@pytest.mark.parametrize("outside", [False, True])
def test_enrichment_any_conflict_in_the_file_degrades_to_file_scope(production_index, outside):
    """A conflicted definition blocks narrowing even when it sits outside the span."""
    project, home, db_path = production_index
    with contextlib.closing(sqlite3.connect(db_path)) as connection:
        _fixture_symbol(connection, "main.py::focus", args="(a)")
        _fixture_symbol(connection, "main.py::elsewhere", args="(b)")
        _symbol_at(connection, "main.py::run", 1, 1)
        _symbol_at(connection, "main.py::focus", 10, 20)
        # Keep the conflicting name clear of the 10..20 read window when asked.
        start, stop = (60, 65) if outside else (10, 20)
        _symbol_at(connection, "main.py::elsewhere", start, stop)
        _occurrence(connection, "main.py::elsewhere", 0, start, stop, canonical=True)
        _occurrence(connection, "main.py::elsewhere", 1, start + 1, stop)
        _fixture_edges(connection, [("main.py::focus", "utils.py::helper", "definite", None)])
        connection.commit()

    result, context = _enrich(
        project, home,
        payload=_hook_payload("Read", project, project / "main.py", offset=10, limit=11),
    )
    assert result.stderr == "" and context is not None
    assert "conflicting symbol definition" in context
    assert "utils.py" in context


def test_hook_timeout_distributions_are_recorded(tmp_path):
    samples = 20
    project = tmp_path / "project"
    project.mkdir()
    source = project / "main.py"
    source.write_text("x = 1\n", encoding="utf-8")
    payload = _hook_payload("Write", project, source)

    connect_home = tmp_path / "connect-home"
    connect_run = connect_home / "run"
    connect_run.mkdir(parents=True)
    reserve = socket.socket()
    reserve.bind(("127.0.0.1", 0))
    closed_port = reserve.getsockname()[1]
    reserve.close()
    (connect_run / "daemon.port").write_text(str(closed_port), encoding="ascii")
    (connect_run / "daemon.token").write_text("test-token", encoding="ascii")
    connect_samples = []
    for _ in range(samples):
        start = time.perf_counter()
        result = run_daemon(connect_home, ["hook", "dirty"], input_data=payload)
        connect_samples.append((time.perf_counter() - start) * 1000.0)
        assert result.returncode == 0

    read_home = tmp_path / "read-home"

    def hold_response(_connection, request, *_ignored):
        del _connection, _ignored
        assert request["cmd"] == "submit_job"
        time.sleep(0.1)

    read_samples = []
    with FakeEndpoint(read_home, hold_response, expected_connections=samples):
        for _ in range(samples):
            start = time.perf_counter()
            result = run_daemon(read_home, ["hook", "dirty"], input_data=payload)
            read_samples.append((time.perf_counter() - start) * 1000.0)
            assert result.returncode == 0

    record = {
        "platform": sys.platform,
        "binary": "debug",
        "connect_timeout_ms": 35,
        "read_timeout_ms": 100,
        "connect_diagnostic": _distribution(connect_samples),
        "read_diagnostic": _distribution(read_samples),
    }
    print("\nHook timeout paths: " + json.dumps(record, sort_keys=True))
    assert record["connect_diagnostic"]["p50_ms"] <= record["connect_diagnostic"]["p99_ms"]
    assert record["read_diagnostic"]["p50_ms"] <= record["read_diagnostic"]["p99_ms"]


def test_latency_distributions_are_recorded(daemon_home):
    client = connected_client(daemon_home)
    samples = []
    for _ in range(50):
        start = time.perf_counter()
        response = client.request({"cmd": "ping", "token": client.token})
        samples.append((time.perf_counter() - start) * 1000.0)
        assert response == {"type": "ack"}
    distribution = _distribution(samples)
    print(
        "\nIPC fresh-connection ping: "
        + json.dumps(
            {
                **distribution,
                "platform": sys.platform,
                "python": "{}.{}".format(sys.version_info.major, sys.version_info.minor),
                "binary": "debug",
            },
            sort_keys=True,
        )
    )
    assert distribution["p50_ms"] <= distribution["p90_ms"] <= distribution["p99_ms"]
