"""Lifecycle tests for the managed background dashboard process."""

import json
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from bastron.agent import service
from bastron.agent.config import load_config


def _config(tmp_path):
    return load_config({"data_dir": tmp_path / "data", "reports_dir": tmp_path / "reports"})


class _Process:
    def __init__(self, pid=4242, code=None):
        self.pid = pid
        self.code = code
        self.returncode = code

    def poll(self):
        return self.code


def _patch_runtime(monkeypatch, process, probe=None):
    monkeypatch.setattr("bastron.web.app.is_available", lambda: True)
    monkeypatch.setattr("bastron.web.app.ensure_safe_bind", lambda config: None)
    monkeypatch.setattr(service.subprocess, "Popen", lambda command, **kwargs: process)
    if probe is not None:
        monkeypatch.setattr(service, "_probe", lambda host, port, timeout=1.0: probe)


def test_start_dashboard_writes_state_logs_and_stops(monkeypatch, tmp_path):
    config = _config(tmp_path)
    process = _Process()
    _patch_runtime(monkeypatch, process, probe=(True, {"status": "ready"}))

    result = service.start_dashboard(config, timeout=2)
    state_path = config.data_dir / "dashboard.json"
    log_path = config.data_dir / "logs" / "dashboard.log"

    assert result["running"] is True
    assert result["ready"] is True
    assert result["pid"] == 4242
    assert state_path.exists()
    if os.name != "nt":
        assert stat.S_IMODE(state_path.stat().st_mode) == 0o600
    assert log_path.exists()

    monkeypatch.setattr(service, "_is_bastron_process", lambda pid: pid == 4242)
    again = service.start_dashboard(config)
    assert again["already_running"] is True

    terminated = []
    monkeypatch.setattr(service, "_terminate", lambda pid, timeout=6.0: terminated.append(pid) or True)
    stopped = service.stop_dashboard(config)
    assert stopped["stopped"] is True
    assert stopped["pid"] == 4242
    assert terminated == [4242]
    assert not state_path.exists()


def test_start_dashboard_requires_web_runtime(monkeypatch, tmp_path):
    config = _config(tmp_path)
    monkeypatch.setattr("bastron.web.app.is_available", lambda: False)
    with pytest.raises(RuntimeError, match="dashboard runtime is not installed"):
        service.start_dashboard(config)


def test_start_dashboard_reports_process_exit(monkeypatch, tmp_path):
    config = _config(tmp_path)
    _patch_runtime(monkeypatch, _Process(pid=5151, code=2))

    with pytest.raises(RuntimeError, match="exited with code 2"):
        service.start_dashboard(config, timeout=2)
    assert not (config.data_dir / "dashboard.json").exists()


def test_start_dashboard_times_out_and_cleans_up(monkeypatch, tmp_path):
    config = _config(tmp_path)
    _patch_runtime(monkeypatch, _Process(pid=6161), probe=(False, {}))
    terminated = []
    monkeypatch.setattr(service, "_terminate", lambda pid, timeout=6.0: terminated.append(pid) or True)

    with pytest.raises(RuntimeError, match="did not become ready"):
        service.start_dashboard(config, timeout=0.01)
    assert terminated == [6161]
    assert not (config.data_dir / "dashboard.json").exists()


def test_dashboard_status_reports_running_and_log(monkeypatch, tmp_path):
    config = _config(tmp_path)
    state_path = config.data_dir / "dashboard.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {
                "pid": 777,
                "host": "127.0.0.1",
                "port": 8123,
                "started_at": "2026-12-29T00:00:00+00:00",
                "log_file": str(config.data_dir / "logs" / "dashboard.log"),
            }
        )
    )
    monkeypatch.setattr(service, "_is_bastron_process", lambda pid: pid == 777)
    monkeypatch.setattr(service, "_probe", lambda host, port, timeout=1.0: (True, {"status": "ready"}))

    status = service.dashboard_status(config)
    assert status["running"] is True
    assert status["ready"] is True
    assert status["url"] == "http://127.0.0.1:8123"
    assert status["log_file"].endswith("dashboard.log")


def test_stop_dashboard_missing_state_and_stale_process(monkeypatch, tmp_path):
    config = _config(tmp_path)
    assert service.stop_dashboard(config)["reason"] == "not_started"

    state_path = config.data_dir / "dashboard.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({"pid": 88}))
    monkeypatch.setattr(service, "_is_bastron_process", lambda pid: True)
    monkeypatch.setattr(service, "_terminate", lambda pid, timeout=6.0: False)
    result = service.stop_dashboard(config)
    assert result["stopped"] is False
    assert result["reason"] == "stop_failed"
    assert not state_path.exists()


def test_invalid_state_and_tail_helpers(tmp_path):
    config = _config(tmp_path)
    state_path = config.data_dir / "dashboard.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text("{broken")
    assert service.dashboard_status(config)["reason"] == "not_started"

    state_path.write_text("[]")
    assert service.dashboard_status(config)["reason"] == "not_started"

    log = tmp_path / "log.txt"
    log.write_text("\n".join(f"line-{index}" for index in range(12)))
    tail = service._tail(log, lines=3)
    assert tail.splitlines() == ["line-9", "line-10", "line-11"]
    assert service._tail(tmp_path / "missing") == ""


def test_is_bastron_process_rejects_invalid_pid():
    assert service._is_bastron_process(0) is False
    assert service._is_bastron_process(-1) is False
    assert service._is_bastron_process(999999999) is False


class _ReadyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"status":"ready"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def test_probe_reads_ready_endpoint():
    server = HTTPServer(("127.0.0.1", 0), _ReadyHandler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    try:
        ready, payload = service._probe("127.0.0.1", server.server_port, timeout=2)
    finally:
        server.server_close()
    assert ready is True
    assert payload["status"] == "ready"


def test_probe_handles_connection_failure():
    ready, payload = service._probe("127.0.0.1", 1, timeout=0.2)
    assert ready is False
    assert payload == {}
