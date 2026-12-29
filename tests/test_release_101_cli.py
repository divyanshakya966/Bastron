"""Coverage for the interactive CLI lifecycle, diagnostics and command routing."""

from types import SimpleNamespace

import pytest

import bastron.ui.cli as cli_module
from bastron.ui.cli import CLI


class _Memory:
    def stats(self):
        return {
            "messages": 3,
            "reports": 2,
            "notes": 1,
            "actions": 4,
            "summaries": 1,
            "db_path": "/tmp/memory.db",
        }

    def get_reports(self):
        return [
            {
                "id": 7,
                "type": "log_analysis",
                "title": "Auth Report",
                "content": "report content",
                "timestamp": "2026-12-29T10:00:00",
            }
        ]


class _VulnerabilityTool:
    def search_by_keyword(self, keyword):
        return [{"id": "CVE-2021-44228", "summary": "Log4Shell", "severity": [{"type": "CVSS_V3", "score": 10}]}]

    def get_recent_vulnerabilities(self, days=7):
        return [{"id": "CVE-2026-0001", "summary": "Example", "severity": []}]


class _VectorMemory:
    def __init__(self):
        self.documents = []

    def add(self, text, metadata=None):
        self.documents.append(text)
        return 1

    def save(self):
        pass

    def clear(self):
        self.documents.clear()


class _LogMonitor:
    def __init__(self):
        self.calls = []

    def watch(self, paths, interval=5, iterations=None):
        self.calls.append((paths, interval))


class _Tools:
    def __init__(self):
        self.log_monitor = _LogMonitor()
        self.vector_memory = _VectorMemory()
        self.vulnerability_explainer = _VulnerabilityTool()
        self.knowledge_base = SimpleNamespace(ask=lambda question: f"answer: {question}")
        self.project_scaffold = SimpleNamespace(list_types=lambda: "python-cli\npython-web")
        self.tools = {
            "log_monitor": self.log_monitor,
            "vector_memory": self.vector_memory,
            "vulnerability_explainer": self.vulnerability_explainer,
            "knowledge_base": self.knowledge_base,
            "project_scaffold": self.project_scaffold,
        }

    def list_tools(self):
        return "tool list"


class _Brain:
    def __init__(self, config, memory=None):
        self.model = "test-model"
        self.ollama_host = "http://localhost:11434"
        self.config = config
        self.memory = memory
        self.tools = _Tools()
        self.confirm_callback = None
        self.calls = []
        self.models = {"default": "test-model"}

    def run_tool(self, tool_name, **params):
        self.calls.append((tool_name, params))
        return f"ran {tool_name}"

    def chat(self, message):
        self.calls.append(("chat", {"message": message}))
        return "agent answer"

    def reset_conversation(self):
        self.calls.append(("reset", {}))


def _make_config(tmp_path, config_file=None):
    return SimpleNamespace(
        host="127.0.0.1",
        port=8000,
        config_file=config_file or (tmp_path / "config.json"),
        ollama_host="http://localhost:11434",
    )


def _make_cli(tmp_path, memory=None):
    config = _make_config(tmp_path)
    config.config_file.write_text("{}")
    brain = _Brain(config, memory=memory)
    return CLI(brain), brain


def test_up_status_down_commands(monkeypatch, tmp_path, capsys):
    interface, brain = _make_cli(tmp_path, memory=_Memory())

    monkeypatch.setattr(
        "bastron.agent.service.start_dashboard",
        lambda config: {"pid": 4242, "url": "http://127.0.0.1:8000", "log_file": "/tmp/dash.log"},
    )
    monkeypatch.setattr(
        "bastron.agent.service.dashboard_status",
        lambda config: {
            "running": True,
            "ready": True,
            "url": "http://127.0.0.1:8000",
            "pid": 4242,
            "reason": "running",
        },
    )
    monkeypatch.setattr("bastron.agent.service.stop_dashboard", lambda config: {"stopped": True, "pid": 4242})

    class _Response:
        status_code = 200

        def json(self):
            return {"models": [{"name": "llama3"}]}

    monkeypatch.setattr("requests.get", lambda url, timeout=3: _Response())
    interface._cmd_up("")
    output = capsys.readouterr().out
    assert "Dashboard ready" in output
    assert "llama3" in output

    interface._cmd_status()
    output = capsys.readouterr().out
    assert "Dashboard" in output
    assert "Ollama health" in output

    interface._cmd_down()
    assert "Dashboard stopped" in capsys.readouterr().out


def test_up_reports_start_failure_and_offline_ollama(monkeypatch, tmp_path, capsys):
    interface, _ = _make_cli(tmp_path)

    def _fail(config):
        raise RuntimeError("port in use")

    monkeypatch.setattr("bastron.agent.service.start_dashboard", _fail)
    monkeypatch.setattr(
        "requests.get",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("offline")),
    )

    interface._cmd_up("")
    output = capsys.readouterr().out
    assert "Dashboard failed to start: port in use" in output
    assert "Ollama not reachable" in output


def test_status_not_running_stale_and_unreachable(monkeypatch, tmp_path, capsys):
    interface, _ = _make_cli(tmp_path)
    monkeypatch.setattr(
        "bastron.agent.service.dashboard_status",
        lambda config: {"running": False, "reason": "not_started"},
    )
    monkeypatch.setattr(
        "requests.get",
        lambda *args, **kwargs: SimpleNamespace(status_code=503),
    )
    interface._cmd_status()
    output = capsys.readouterr().out
    assert "Dashboard: stopped" in output
    assert "unhealthy" in output

    monkeypatch.setattr(
        "bastron.agent.service.dashboard_status",
        lambda config: {"running": True, "ready": False, "url": "http://127.0.0.1:8000", "pid": 9},
    )
    monkeypatch.setattr(
        "requests.get",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("offline")),
    )
    interface._cmd_status()
    output = capsys.readouterr().out
    assert "starting" in output
    assert "unreachable" in output

    monkeypatch.setattr(
        "bastron.agent.service.stop_dashboard",
        lambda config: {"stopped": False, "was_running": False, "reason": "stale_state_removed"},
    )
    interface._cmd_down()
    assert "stale" in capsys.readouterr().out

    monkeypatch.setattr(
        "bastron.agent.service.stop_dashboard",
        lambda config: {"stopped": False, "was_running": False, "reason": "not_started"},
    )
    interface._cmd_down()
    assert "not running" in capsys.readouterr().out


def test_doctor_and_update_commands(monkeypatch, tmp_path, capsys):
    config = _make_config(tmp_path)
    config.config_file.write_text("{}")
    brain = _Brain(config, memory=_Memory())
    interface = CLI(brain)

    class _Response:
        def __init__(self, payload=None, status=200):
            self.payload = payload
            self.status_code = status

        def json(self):
            return self.payload or {}

    monkeypatch.setattr("requests.get", lambda url, timeout=3: _Response({"models": []}))
    monkeypatch.setattr("bastron.agent.config.validate_config", lambda current: [])
    interface._cmd_doctor()
    output = capsys.readouterr().out
    assert "Running diagnostics" in output
    assert "Config file" in output

    monkeypatch.setattr(
        "requests.get",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("offline")),
    )
    monkeypatch.setattr("bastron.agent.config.validate_config", lambda current: ["bad setting"])
    interface._cmd_doctor()
    output = capsys.readouterr().out
    assert "Warnings" in output
    assert "bad setting" in output

    monkeypatch.setattr(
        "requests.get",
        lambda url, timeout=5: _Response({"info": {"version": "1.0.1"}}),
    )
    interface._cmd_update()
    assert "up to date" in capsys.readouterr().out

    monkeypatch.setattr(
        "requests.get",
        lambda url, timeout=5: _Response({"info": {"version": "9.9.9"}}),
    )
    interface._cmd_update()
    assert "Latest release: 9.9.9" in capsys.readouterr().out

    monkeypatch.setattr(
        "requests.get",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("offline")),
    )
    interface._cmd_update()
    assert "Could not check PyPI" in capsys.readouterr().out


def test_audit_models_and_password_commands(monkeypatch, tmp_path, capsys):
    interface, brain = _make_cli(tmp_path)

    interface._cmd_audit("src")
    assert [call[0] for call in brain.calls] == ["dependency_scanner", "sast_scanner"]

    from bastron.agent import config as config_module

    monkeypatch.setattr(
        config_module,
        "discover_models",
        lambda host=None: [
            {
                "name": "llama3",
                "parameters": "8B",
                "size_gb": 4.7,
                "context_length": 8192,
                "capabilities": ["completion"],
            }
        ],
    )
    interface._show_models()
    output = capsys.readouterr().out
    assert "llama3" in output
    assert "test-model" in output

    monkeypatch.setattr(
        config_module,
        "discover_models",
        lambda host=None: [],
    )
    interface._show_models()
    assert "No models found" in capsys.readouterr().out

    import getpass

    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "s3cret")
    password = interface._read_password("")
    assert password == "s3cret"
    with pytest.warns(DeprecationWarning):
        assert interface._read_password("legacy") == "legacy"


def test_reports_and_export_commands(tmp_path, capsys):
    interface, brain = _make_cli(tmp_path, memory=_Memory())
    interface._show_reports()
    output = capsys.readouterr().out
    assert "Auth Report" in output

    interface._export_report("latest")
    assert brain.calls[-1][0] == "report_exporter"
    assert brain.calls[-1][1]["content"] == "report content"

    report_file = tmp_path / "report.txt"
    report_file.write_text("manual report")
    interface._export_report(f"{report_file} md,html")
    name, params = brain.calls[-1]
    assert name == "report_exporter"
    assert params["formats"] == ["md", "html"]
    assert params["title"] == "report"

    interface._export_report("missing.txt")
    assert "File not found" in capsys.readouterr().out

    interface, brain = _make_cli(tmp_path)
    interface._export_report("latest")
    assert "Memory is disabled" in capsys.readouterr().out

    empty_memory = SimpleNamespace(get_reports=lambda: [])
    interface, _ = _make_cli(tmp_path, memory=empty_memory)
    interface._export_report("latest")
    assert "No reports stored yet" in capsys.readouterr().out
    interface._show_reports()
    assert "No reports stored yet" in capsys.readouterr().out


def test_builtin_command_routing(monkeypatch, tmp_path, capsys):
    interface, brain = _make_cli(tmp_path, memory=_Memory())
    monkeypatch.setattr("requests.get", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("offline")))
    monkeypatch.setattr("bastron.agent.config.discover_models", lambda host=None: [])
    monkeypatch.setattr("bastron.agent.config.find_config_file", lambda: None)
    monkeypatch.setattr("bastron.agent.config.validate_config", lambda current: [])
    source = tmp_path / "sample.py"
    source.write_text("def run():\n    return 1\n")
    scan = tmp_path / "scan.txt"
    scan.write_text("445/tcp open microsoft-ds")
    capture = tmp_path / "capture.txt"
    capture.write_text("1\t10.0.0.1\t10.0.0.2\n")

    assert interface._handle_builtin("review " + str(source))
    assert interface._handle_builtin("refactor " + str(source))
    assert interface._handle_builtin("tests " + str(source))
    assert interface._handle_builtin("vuln CVE-2021-44228")
    assert interface._handle_builtin("cve CVE-2021-44228 --llm")
    assert "matching" in _capture_builtin(interface, "cve-search log4j", capsys)
    assert "Recent vulnerabilities" in _capture_builtin(interface, "cve-recent 3", capsys)
    assert interface._handle_builtin("nmap " + str(scan))
    assert interface._handle_builtin("pcap " + str(capture))
    assert interface._handle_builtin("index " + str(tmp_path))
    assert interface._handle_builtin("recall auth")
    assert interface._handle_builtin("ask what happened")
    assert interface._handle_builtin("remember a note")
    assert brain.tools.vector_memory.documents == ["a note"]
    assert interface._handle_builtin("generate python hello")
    assert interface._handle_builtin("scaffold demo python-web")
    assert interface._handle_builtin("export latest md")
    assert interface._handle_builtin("monitor /var/log/auth.log 7")
    assert brain.tools.log_monitor.calls[-1][1] == 7
    assert interface._handle_builtin("model other-model")
    assert brain.model == "other-model"
    assert interface._handle_builtin("models")
    assert interface._handle_builtin("memory")
    assert interface._handle_builtin("reports")
    assert interface._handle_builtin("check")
    assert interface._handle_builtin("audit .")
    assert interface._handle_builtin("update")
    assert interface._handle_builtin("doctor")
    assert interface._handle_builtin("reset")
    assert interface._handle_builtin("clear")
    assert interface._handle_builtin("analyze /missing/file")
    assert interface._handle_builtin("review /missing/file")
    assert interface._handle_builtin("refactor /missing/file")
    assert interface._handle_builtin("tests /missing/file")
    assert interface._handle_builtin("scaffold")
    assert interface._handle_builtin("model")
    assert interface._handle_builtin("nmap")
    assert interface._handle_builtin("pcap")
    assert interface._handle_builtin("monitor /var/log/auth.log nope")
    assert interface._handle_builtin("monitor /var/log/auth.log 0")
    assert interface._handle_builtin("analyze")
    assert interface._handle_builtin("cve-recent nope")
    assert interface._handle_builtin("unknown-command") is False


def _capture_builtin(interface, command, capsys):
    assert interface._handle_builtin(command)
    return capsys.readouterr().out


def test_passcheck_prompts_and_reports(monkeypatch, tmp_path, capsys):
    import getpass

    interface, brain = _make_cli(tmp_path)
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "s3cret-password")
    assert interface._handle_builtin("passcheck")
    assert brain.calls[-1] == ("password_checker", {"password": "s3cret-password"})

    monkeypatch.setattr(getpass, "getpass", lambda prompt="": (_ for _ in ()).throw(KeyboardInterrupt()))
    assert interface._handle_builtin("passcheck")
    assert capsys.readouterr().out.endswith("\n")


def test_serve_command_handles_runtime_error_and_stop(monkeypatch, tmp_path, capsys):
    interface, _ = _make_cli(tmp_path)
    calls = []

    def _fake_serve(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr("bastron.web.app.serve", _fake_serve)
    interface._serve()
    assert calls[-1]["host"] == "127.0.0.1"
    assert calls[-1]["port"] == 8000
    assert "Starting dashboard" in capsys.readouterr().out

    monkeypatch.setattr(
        "bastron.web.app.serve",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("missing web deps")),
    )
    interface._serve()
    assert "missing web deps" in capsys.readouterr().out

    monkeypatch.setattr(
        "bastron.web.app.serve",
        lambda **kwargs: (_ for _ in ()).throw(KeyboardInterrupt()),
    )
    interface._serve()
    assert "Dashboard stopped" in capsys.readouterr().out


def test_interactive_loop_handles_chat_blank_and_errors(monkeypatch, tmp_path, capsys):
    interface, brain = _make_cli(tmp_path)
    inputs = iter(["", "hello", "explode", "exit"])

    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))

    def _chat(message):
        if message == "explode":
            raise ValueError("boom")
        return "agent answer"

    brain.chat = _chat
    monkeypatch.setattr(cli_module, "HAS_RICH", False)

    interface.run()
    output = capsys.readouterr().out
    assert "Agent: agent answer" in output
    assert "boom" in output
    assert "Goodbye" in output


def test_interactive_loop_handles_eof_and_keyboard_interrupt(monkeypatch, tmp_path, capsys):
    interface, _ = _make_cli(tmp_path)
    monkeypatch.setattr(cli_module, "HAS_RICH", False)

    def _raise(*args, **kwargs):
        raise EOFError

    monkeypatch.setattr("builtins.input", _raise)
    interface.run()
    assert "Goodbye" in capsys.readouterr().out

    monkeypatch.setattr(
        "builtins.input",
        lambda prompt="": (_ for _ in ()).throw(KeyboardInterrupt()),
    )
    interface.run()
    assert "Goodbye" in capsys.readouterr().out


def test_confirmation_clear_and_completion_helpers(monkeypatch, tmp_path):
    interface, _ = _make_cli(tmp_path)

    monkeypatch.setattr("builtins.input", lambda prompt="": "yes")
    assert interface._confirm_action("rm") is True
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")
    assert interface._confirm_action("rm") is False
    monkeypatch.setattr("builtins.input", lambda prompt="": (_ for _ in ()).throw(EOFError()))
    assert interface._confirm_action("rm") is False

    assert interface._complete_command("he", 0) == "help"
    assert interface._complete_command("he", 99) is None
    interface._enable_line_editing()
    interface._clear_screen()


def test_check_command_no_file_and_valid_defaults(monkeypatch, tmp_path, capsys):
    interface, _ = _make_cli(tmp_path)
    config = _make_config(tmp_path)
    brain = interface.brain
    brain.config = config

    monkeypatch.setattr("bastron.agent.config.find_config_file", lambda: None)
    monkeypatch.setattr("bastron.agent.config.validate_config", lambda current: [])
    interface._cmd_check("")
    output = capsys.readouterr().out
    assert "none" in output
    assert "valid" in output

    monkeypatch.setattr("bastron.agent.config.find_config_file", lambda: config.config_file)
    monkeypatch.setattr("bastron.agent.config.validate_config_file", lambda path: [])
    interface._cmd_check("")
    output = capsys.readouterr().out
    assert str(config.config_file) in output
    assert "valid" in output

    missing = tmp_path / "missing.json"
    interface._cmd_check(str(missing))
    assert "file not found" in capsys.readouterr().out
