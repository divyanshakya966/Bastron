"""Focused regression tests for the 1.0.1 release features."""

import json
import logging
import os
import stat
from types import SimpleNamespace

import pytest


class _MinimalTools:
    tools: dict = {}


def _cli():
    from bastron.ui.cli import CLI

    brain = SimpleNamespace(
        model="test-model",
        memory=None,
        tools=_MinimalTools(),
        confirm_callback=None,
    )
    return CLI(brain)


def test_log_analyzer_returns_structured_findings(tmp_path):
    from bastron.security.log_analyzer import LogAnalyzer

    log = tmp_path / "auth.log"
    log.write_text("Jan 15 sshd[1]: Failed password for root from 1.2.3.4\n")
    result = LogAnalyzer().scan_findings(file_path=str(log))

    assert result["error"] is None
    assert result["findings"]
    finding = result["findings"][0]
    assert finding["severity"] == "HIGH"
    assert finding["file"] == str(log)
    assert finding["rule"]


def test_nmap_parser_returns_structured_findings():
    from bastron.security.nmap_parser import NmapParser

    raw = "Nmap scan report for 10.0.0.1\n22/tcp open ssh\n445/tcp open microsoft-ds\n"
    result = NmapParser().parse_findings(raw_output=raw)

    assert result["error"] is None
    assert any("445" in finding["message"] for finding in result["findings"])


def test_password_findings_do_not_echo_the_password():
    from bastron.security.password_checker import PasswordChecker

    weak = PasswordChecker().check_findings("password")
    assert weak["rating"] == "VERY WEAK"
    assert any("commonly known" in finding["message"] for finding in weak["findings"])

    secret = "Tr0ub4dor&3Correct-Horse"
    result = PasswordChecker().check_findings(secret)
    assert result["rating"] == "STRONG"
    assert secret not in json.dumps(result)


def test_pcap_findings_are_structured():
    from bastron.security.pcap_parser import PcapParser

    raw = "1\t10.0.0.1\t10.0.0.2\t\t4444\t\t\tTCP\t\t\n"
    result = PcapParser().analyze_findings(raw_output=raw)

    assert result["error"] is None
    assert result["findings"]
    assert result["findings"][0]["rule"].startswith("pcap-")


def test_validate_config_file_reports_unknown_keys_and_bad_json(tmp_path):
    from bastron.agent.config import validate_config_file

    bad_type = tmp_path / "array.json"
    bad_type.write_text("[1, 2]\n")
    assert any("JSON object" in problem for problem in validate_config_file(bad_type))

    unknown = tmp_path / "unknown.json"
    unknown.write_text(json.dumps({"model": "llama3", "bogus": True}))
    assert any("bogus" in problem for problem in validate_config_file(unknown))

    broken = tmp_path / "broken.json"
    broken.write_text("{")
    assert validate_config_file(broken)


def test_write_default_config_sets_private_permissions(tmp_path):
    from bastron.agent.config import write_default_config

    path = tmp_path / "config" / "config.json"
    written = write_default_config(path)

    assert written == path
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    with pytest.raises(FileExistsError):
        write_default_config(path)
    rewritten = write_default_config(path, force=True)
    if os.name != "nt":
        assert stat.S_IMODE(rewritten.stat().st_mode) == 0o600


def test_init_migrates_legacy_config_and_preserves_existing(tmp_path, monkeypatch, capsys):
    from bastron.agent import config as config_module

    legacy = tmp_path / "legacy" / "config.local.json"
    legacy.parent.mkdir()
    legacy.write_text(json.dumps({"model": "legacy-model"}))
    legacy.chmod(0o644)
    canonical = tmp_path / "canonical" / "config.json"
    monkeypatch.setattr(config_module, "GLOBAL_CONFIG_PATH", canonical)
    monkeypatch.setattr(config_module, "LEGACY_GLOBAL_CONFIG_PATH", legacy)

    interface = _cli()
    interface._cmd_init("")
    assert canonical.exists()
    assert json.loads(canonical.read_text())["model"] == "legacy-model"
    if os.name != "nt":
        assert stat.S_IMODE(canonical.stat().st_mode) == 0o600
        assert stat.S_IMODE(canonical.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(legacy.stat().st_mode) == 0o600
    assert "Migrated legacy config" in capsys.readouterr().out

    canonical.write_text(json.dumps({"model": "custom-model"}))
    interface._cmd_init("")
    assert json.loads(canonical.read_text())["model"] == "custom-model"
    assert "already exists" in capsys.readouterr().out

    interface._cmd_init("--force")
    assert json.loads(canonical.read_text())["model"] == "llama3"
    assert "Created default config" in capsys.readouterr().out


def test_check_command_reports_invalid_file(tmp_path, capsys):
    bad = tmp_path / "config.json"
    bad.write_text(json.dumps({"model": "llama3", "bogus": True}))
    interface = _cli()

    interface._cmd_check(str(bad))

    output = capsys.readouterr().out
    assert "problem" in output
    assert "bogus" in output


def test_clean_default_leaves_vector_memory_and_all_requires_confirmation(monkeypatch):
    from bastron.ui.cli import CLI

    calls = []

    class _Vector:
        def clear(self):
            calls.append("clear")

        def save(self):
            calls.append("save")

    class _Http:
        def clear_cache(self):
            calls.append("cache")

    monkeypatch.setattr("bastron.agent.http_client.get_http_client", lambda: _Http())
    brain = SimpleNamespace(
        model="test-model",
        memory=None,
        confirm_callback=lambda action: False,
        tools=SimpleNamespace(tools={"vector_memory": _Vector()}),
    )
    interface = CLI(brain)
    interface._confirm_action = lambda action: False

    interface._cmd_clean("")
    assert calls == ["cache"]

    calls.clear()
    interface._cmd_clean("--all")
    assert calls == ["cache"]

    calls.clear()
    interface._confirm_action = lambda action: True
    interface._cmd_clean("--all")
    assert calls == ["cache", "clear", "save"]


def test_export_endpoints_return_safe_download_urls(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from bastron.agent.brain import AgentBrain
    from bastron.agent.config import load_config
    from bastron.web.app import create_app

    reports_dir = tmp_path / "reports"
    config = load_config({"data_dir": tmp_path, "reports_dir": reports_dir})
    brain = AgentBrain(config=config, use_memory=True, check_ollama=False)
    brain.memory.save_report("log_analysis", "SSH brute force detected", title="Auth Report")
    client = TestClient(create_app(brain=brain, config=config))

    exported = client.post("/api/export", json={"format": "md", "title": "Auth Report"})
    assert exported.status_code == 200
    payload = exported.json()
    assert payload["download_url"].startswith("/api/exports/")
    assert str(reports_dir) not in json.dumps(payload)
    assert "path" not in payload

    listing = client.get("/api/exports").json()["exports"]
    assert any(item["download_url"] == payload["download_url"] for item in listing)
    assert all("path" not in item for item in listing)

    download = client.get(payload["download_url"])
    assert download.status_code == 200
    assert "Auth Report" in download.text

    assert client.get("/api/exports/..%2Fsecret.txt").status_code != 200


def test_password_endpoint_returns_findings_without_echoing(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from bastron.agent.brain import AgentBrain
    from bastron.agent.config import load_config
    from bastron.web.app import create_app

    config = load_config({"data_dir": tmp_path, "reports_dir": tmp_path / "reports"})
    brain = AgentBrain(config=config, use_memory=False, check_ollama=False)
    client = TestClient(create_app(brain=brain, config=config))

    secret = "Tr0ub4dor&3Correct-Horse"
    response = client.post("/api/password", json={"password": secret})
    assert response.status_code == 200
    payload = response.json()
    assert payload["rating"] in ("STRONG", "VERY STRONG")
    assert payload["score"] >= 8
    assert secret not in json.dumps(payload)


def test_dashboard_state_stale_cleanup(tmp_path):
    from bastron.agent.config import load_config
    from bastron.agent.service import dashboard_status, stop_dashboard

    config = load_config({"data_dir": tmp_path, "reports_dir": tmp_path / "reports"})
    state = tmp_path / "dashboard.json"
    state.write_text(json.dumps({"pid": 999999, "host": "127.0.0.1", "port": 8000}))

    status = dashboard_status(config)
    assert status["running"] is False
    assert status["reason"] == "stale"

    stopped = stop_dashboard(config)
    assert stopped["stopped"] is False
    assert stopped["reason"] == "stale_state_removed"
    assert not state.exists()


def test_configure_logging_can_silence_console_while_writing_file(tmp_path):
    from bastron.agent.config import configure_logging, load_config

    log_file = tmp_path / "bastron.log"
    config = load_config({"log_file": log_file, "log_format": "json"})
    root = configure_logging(config, force=True, console_level=logging.CRITICAL + 1, console_format="text")
    try:
        logging.getLogger("bastron.test").info("quiet", extra={"event": "test"})
    finally:
        for handler in list(root.handlers):
            if getattr(handler, "_bastron_handler", False):
                handler.close()
                root.removeHandler(handler)

    assert "quiet" in log_file.read_text()


def test_nmap_machine_output_via_cli(tmp_path, capsys, monkeypatch):
    import requests

    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("offline")))
    scan = tmp_path / "scan.txt"
    scan.write_text("Nmap scan report for 10.0.0.1\n445/tcp open microsoft-ds\n")

    import bastron.cli as cli_module

    code = cli_module.main(["--nmap", str(scan), "--json", "--no-memory"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["tool"] == "nmap-parser"
    assert payload["findings"]


def test_check_password_machine_output_via_cli(capsys, monkeypatch):
    import requests

    import bastron.cli as cli_module

    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("offline")))
    monkeypatch.setattr(cli_module, "_read_password_stdin", lambda: "z9!Kq2#vLp7@Tt")

    code = cli_module.main(["--check-password", "--json", "--no-memory"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["tool"] == "password-checker"
    assert payload["target"] == "(stdin)"
    assert "entropy" in payload


def test_validate_args_rejects_conflicting_flags():
    import bastron.cli as cli_module

    parser = cli_module.build_parser()
    args = parser.parse_args(["--sast", ".", "--deps", "."])
    with pytest.raises(SystemExit):
        cli_module.validate_args(parser, args)

    args = parser.parse_args(["--serve", "--json"])
    with pytest.raises(SystemExit):
        cli_module.validate_args(parser, args)

    args = parser.parse_args(["--sast", ".", "--json", "--sarif"])
    with pytest.raises(SystemExit):
        cli_module.validate_args(parser, args)
