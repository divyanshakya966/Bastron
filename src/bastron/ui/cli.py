"""
Bastron interactive command-line interface.
"""

import os
import shutil
import sys
from pathlib import Path

try:
    import readline  # noqa: F401
except ImportError:  # pragma: no cover
    readline = None  # type: ignore[assignment]


try:
    from rich.console import Console
    from rich.panel import Panel

    HAS_RICH = True
except ImportError:
    HAS_RICH = False


BANNER = r"""
  B A S T R O N

  Local-first security & engineering
  Private by design | Auditable by default
"""

BUILTIN_COMMANDS = (
    "help",
    "tools",
    "models",
    "model",
    "clear",
    "reset",
    "memory",
    "reports",
    "init",
    "up",
    "status",
    "down",
    "clean",
    "doctor",
    "audit",
    "check",
    "update",
    "analyze",
    "nmap",
    "pcap",
    "vuln",
    "cve",
    "cve-search",
    "cve-recent",
    "passcheck",
    "monitor",
    "review",
    "refactor",
    "generate",
    "tests",
    "scaffold",
    "deps",
    "sast",
    "index",
    "ask",
    "remember",
    "recall",
    "export",
    "read",
    "run",
    "serve",
    "exit",
    "quit",
    "q",
)

COMMAND_USAGE = {
    "analyze": "analyze <file>",
    "nmap": "nmap <file_or_paste_output>",
    "pcap": "pcap <file_or_paste_export>",
    "vuln": "vuln <name-or-cve>",
    "cve": "cve <CVE-ID> [--live] [--llm]",
    "cve-search": "cve-search <keyword>",
    "monitor": "monitor <file> [interval-seconds]",
    "review": "review <file>",
    "refactor": "refactor <file>",
    "tests": "tests <file>",
    "ask": "ask <question>",
    "remember": "remember <text>",
    "recall": "recall <query>",
    "read": "read <file>",
    "run": "run <command>",
    "model": "model <name>",
}

REQUIRED_ARGS = frozenset(
    {
        "analyze",
        "nmap",
        "pcap",
        "vuln",
        "cve",
        "cve-search",
        "monitor",
        "review",
        "refactor",
        "tests",
        "ask",
        "remember",
        "recall",
        "read",
        "run",
        "model",
    }
)


HELP_TEXT = """
BASTRON COMMANDS
================
Lifecycle
  init [--force]        Create the user configuration file
  up                    Start and verify the local dashboard
  status                Show version, services, dashboard and memory state
  down                  Stop the managed dashboard process
  clean [--all]         Clear caches (--all also clears vector memory)
  serve                 Run the dashboard in the foreground

Diagnostics
  doctor                Check dependencies, configuration and permissions
  audit [path]          Run dependency and static-analysis security audits
  check [file]          Validate configuration file syntax and settings
  update                Check whether a newer release is available

Security
  analyze <file>        Analyze a log file
  nmap <file|paste>     Parse nmap scan output
  pcap <file|paste>     Analyze a tshark text export
  vuln <name/cve>       Explain a vulnerability
  cve <CVE-ID> [--live] [--llm]  Explain a CVE
  cve-search <keyword>  Search vulnerability feeds
  cve-recent [days]     Show recent vulnerabilities (default 7)
  passcheck [password]  Check password strength (prompts securely by default)
  monitor <file> [sec]  Watch a log file for new threats

Development
  review <file>         Review code for security issues
  refactor <file>       Suggest refactoring steps
  generate [lang] [desc] Generate a code template
  tests <file>          Generate unit tests
  scaffold [name] [type] Create a project structure
  deps [dir]            Audit dependencies for known vulnerabilities
  sast [dir] [engine]   Run Bandit/Semgrep static analysis

Knowledge & Reports
  index [dir]           Index a project for search
  ask <question>        Ask the indexed project
  remember <text>       Store a note in vector memory
  recall <query>        Search vector memory
  export [file|latest]  Export a report to md, html or pdf
  reports               List stored reports
  memory                Show memory statistics

System
  read <file>           Read a file
  run <command>         Run a whitelisted command (approval may be required)
  tools                 List available tools
  models                Show model routing and installed models
  model <name>          Switch model for this session
  reset                 Clear conversation context
  clear                 Clear the screen
  help                  Show this help
  exit / quit           Exit Bastron

Or just chat naturally — the AI will route your request.
"""


class CLI:
    def __init__(self, brain):
        self.brain = brain
        self.console = Console() if HAS_RICH else None
        self.running = False

        if getattr(self.brain, "confirm_callback", None) is None:
            self.brain.confirm_callback = self._confirm_action

    def _print(self, text: str, style: str = ""):
        if HAS_RICH and self.console and style:
            self.console.print(text, style=style)
        else:
            print(text)

    def _print_banner(self):
        if HAS_RICH:
            self.console.print(BANNER, style="bold cyan")
            self.console.print(
                Panel(
                    f"Model: [bold]{self.brain.model}[/bold] | "
                    f"Memory: {'✅ ON' if getattr(self.brain, 'memory', None) else '❌ OFF'}",
                    style="dim",
                )
            )
        else:
            print(BANNER)
            print(f"  Model: {self.brain.model} | Memory: {'ON' if getattr(self.brain, 'memory', None) else 'OFF'}\n")

    def _confirm_action(self, command: str) -> bool:
        """Ask the user to approve a sensitive action."""
        self._print(f"\n⚠️  Sensitive command requires approval:\n   {command}", "bold yellow")
        try:
            answer = input("Proceed? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return False
        return answer in ("y", "yes")

    @staticmethod
    def _clear_screen() -> None:
        """Clear the terminal without spawning a shell."""
        if not sys.stdout.isatty():
            return
        try:
            sys.stdout.write("\033[2J\033[H")
            sys.stdout.flush()
        except (OSError, ValueError):
            pass

    def _enable_line_editing(self):
        """Enable readline editing and command completion when available."""
        if readline is None:
            return
        readline.set_completer(self._complete_command)
        readline.parse_and_bind("tab: complete")

    @staticmethod
    def _complete_command(text: str, state: int):
        """Return the built-in command that matches the prefix and completion state."""
        matches = [name for name in BUILTIN_COMMANDS if name.startswith(text)]
        if state < len(matches):
            return matches[state]
        return None

    def _config(self):
        from bastron.agent.config import get_config

        return getattr(self.brain, "config", None) or get_config()

    def _show_models(self):
        """Display the model routing and the models installed locally."""
        from bastron.agent.config import MODEL_ROLES, discover_models

        self._print("\nModel routing:", "bold cyan")
        models = getattr(self.brain, "models", {}) or {}
        for role in MODEL_ROLES:
            selected = models.get(role) or getattr(self.brain, "model", "?")
            marker = " *" if role == "default" else "  "
            self._print(f"{marker} {role:10} {selected}")

        config_file = getattr(getattr(self.brain, "config", None), "config_file", None)
        if config_file:
            self._print(f"\nConfig file: {config_file}", "dim")
        else:
            self._print("\nConfig file: none (using defaults and environment)", "dim")

        available = discover_models(getattr(self.brain, "ollama_host", None))
        if not available:
            self._print("\nNo models found. Is Ollama running?", "yellow")
            return

        self._print("\nInstalled models:", "bold cyan")
        for entry in available:
            capabilities = ", ".join(entry["capabilities"]) or "completion"
            self._print(
                f"   {entry['name']:38} {entry['parameters']:>7}  "
                f"{entry['size_gb']:>5} GB  ctx={entry['context_length']:<7} {capabilities}"
            )
        self._print("\nSwitch the default model with: model <name>", "dim")

    def _set_model(self, name: str):
        """Change the default model for the current session."""
        if not name:
            self._print("Usage: model <name>", "yellow")
            return
        self.brain.model = name
        models = getattr(self.brain, "models", None)
        if isinstance(models, dict):
            models["default"] = name
        self._print(f"Default model set to {name}", "green")

    def _read_file(self, path: str) -> str:
        """Read a file for analysis."""
        with open(path, errors="replace") as f:
            return f.read()

    @staticmethod
    def _read_password(argument: str):
        """Read a password without putting it in the process list."""
        if argument:
            import warnings

            warnings.warn(
                "Passing password as argument is deprecated and insecure. Use interactive input instead.",
                DeprecationWarning,
                stacklevel=2,
            )
            return argument

        try:
            import getpass

            return getpass.getpass("Password: ")
        except (EOFError, KeyboardInterrupt):
            print()
            return None

    def _handle_builtin(self, user_input: str) -> bool:
        """Handle built-in commands. Returns True if handled."""
        parts = user_input.strip().split(None, 1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd in ("exit", "quit", "q"):
            self._print("\nGoodbye!", "bold green")
            self.running = False
            return True

        if cmd in REQUIRED_ARGS and not arg and cmd != "passcheck":
            self._print(f"Usage: {COMMAND_USAGE.get(cmd, cmd + ' <argument>')}", "yellow")
            return True

        if cmd == "help":
            print(HELP_TEXT)
            return True

        if cmd == "tools":
            print(self.brain.tools.list_tools())
            return True

        if cmd == "models":
            self._show_models()
            return True

        if cmd == "model":
            self._set_model(arg)
            return True

        if cmd == "clear":
            self._clear_screen()
            self._print_banner()
            return True

        if cmd == "reset":
            self.brain.reset_conversation()
            self._print("✅ Conversation context cleared.", "green")
            return True

        if cmd == "memory":
            if getattr(self.brain, "memory", None):
                stats = self.brain.memory.stats()
                print(
                    f"Memory stats:\n"
                    f"  Messages:  {stats['messages']}\n"
                    f"  Reports:   {stats['reports']}\n"
                    f"  Notes:     {stats['notes']}\n"
                    f"  Actions:   {stats['actions']}\n"
                    f"  Summaries: {stats['summaries']}\n"
                    f"  DB:        {stats['db_path']}"
                )
            else:
                self._print("⚠ Memory is disabled.", "yellow")
            return True

        if cmd == "reports":
            self._show_reports()
            return True

        # Core Lifecycle Commands
        if cmd == "init":
            self._cmd_init(arg)
            return True

        if cmd == "up":
            self._cmd_up(arg)
            return True

        if cmd == "status":
            self._cmd_status()
            return True

        if cmd == "down":
            self._cmd_down()
            return True

        if cmd == "clean":
            self._cmd_clean(arg)
            return True

        # Diagnostics & Maintenance
        if cmd == "doctor":
            self._cmd_doctor()
            return True

        if cmd == "audit":
            self._cmd_audit(arg)
            return True

        if cmd == "check":
            self._cmd_check(arg)
            return True

        if cmd == "update":
            self._cmd_update()
            return True

        # Security Commands
        if cmd == "analyze":
            print(self.brain.run_tool("log_analyzer", file_path=arg))
            return True

        if cmd == "vuln":
            print(self.brain.run_tool("vulnerability_explainer", cve_or_name=arg))
            return True

        if cmd == "cve":
            pieces = arg.split()
            cve = pieces[0]
            live = any(flag in ("--live", "-l") for flag in pieces[1:])
            use_llm = any(flag in ("--llm",) for flag in pieces[1:])
            print(self.brain.run_tool("vulnerability_explainer", cve_or_name=cve, live=live, use_llm=use_llm))
            return True

        if cmd == "cve-search":
            vuln_tool = self.brain.tools.tools["vulnerability_explainer"]
            results = vuln_tool.search_by_keyword(arg)
            if results:
                lines = [f"Vulnerabilities matching '{arg}':"]
                for v in results:
                    cve_id = v.get("id", "Unknown")
                    summary = v.get("summary", "No summary")
                    severity = "UNKNOWN"
                    for sev in v.get("severity", []):
                        if sev.get("type") == "CVSS_V3":
                            severity = sev.get("score", "UNKNOWN")
                            break
                    lines.append(f"  • {cve_id} [{severity}]: {summary[:100]}")
                print("\n".join(lines))
            else:
                print("ℹ No vulnerabilities found or online mode disabled.")
            return True

        if cmd == "cve-recent":
            if arg and not arg.isdigit():
                self._print("Usage: cve-recent [days]", "yellow")
                return True
            days = int(arg) if arg.isdigit() else 7
            vuln_tool = self.brain.tools.tools["vulnerability_explainer"]
            recent = vuln_tool.get_recent_vulnerabilities(days=days)
            if recent:
                lines = [f"Recent vulnerabilities (last {days} days):"]
                for v in recent:
                    cve_id = v.get("id", "Unknown")
                    summary = v.get("summary", "No summary")
                    severity = "UNKNOWN"
                    for sev in v.get("severity", []):
                        if sev.get("type") == "CVSS_V3":
                            severity = sev.get("score", "UNKNOWN")
                            break
                    lines.append(f"  • {cve_id} [{severity}]: {summary[:100]}")
                print("\n".join(lines))
            else:
                print("ℹ No recent vulnerabilities found or online mode disabled.")
            return True

        if cmd == "passcheck":
            password = self._read_password(arg)
            if password is None:
                return True
            print(self.brain.run_tool("password_checker", password=password))
            return True

        if cmd == "review":
            try:
                code = self._read_file(arg)
                print(self.brain.run_tool("code_reviewer", code=code, filename=arg))
            except FileNotFoundError:
                self._print(f"❌ File not found: {arg}", "red")
            return True

        if cmd == "refactor":
            try:
                code = self._read_file(arg)
                print(self.brain.run_tool("refactor_advisor", code=code, filename=arg))
            except FileNotFoundError:
                self._print(f"❌ File not found: {arg}", "red")
            return True

        if cmd == "read":
            print(self.brain.run_tool("file_reader", file_path=arg))
            return True

        if cmd == "run":
            print(self.brain.run_tool("command_runner", command=arg))
            return True

        if cmd == "scaffold":
            parts2 = arg.split() if arg else []
            name = parts2[0] if parts2 else ""
            ptype = parts2[1] if len(parts2) > 1 else "python-cli"
            if name:
                print(self.brain.run_tool("project_scaffold", name=name, project_type=ptype))
            else:
                self._print("Usage: scaffold <project-name> [type]", "yellow")
                print(self.brain.tools.tools["project_scaffold"].list_types())
            return True

        if cmd == "generate":
            parts2 = arg.split(None, 1) if arg else []
            lang = parts2[0] if parts2 else "python"
            desc = parts2[1] if len(parts2) > 1 else ""
            print(self.brain.run_tool("code_generator", language=lang, description=desc))
            return True

        if cmd == "tests":
            try:
                code = self._read_file(arg)
                print(self.brain.run_tool("test_generator", code=code, filename=arg))
            except FileNotFoundError:
                self._print(f"❌ File not found: {arg}", "red")
            return True

        if cmd == "nmap":
            if arg and os.path.exists(arg):
                print(self.brain.run_tool("nmap_parser", file_path=arg))
            elif arg:
                print(self.brain.run_tool("nmap_parser", raw_output=arg))
            else:
                self._print("Usage: nmap <file_or_paste_output>", "yellow")
            return True

        if cmd == "pcap":
            if arg and os.path.exists(arg):
                print(self.brain.run_tool("pcap_parser", file_path=arg))
            elif arg:
                print(self.brain.run_tool("pcap_parser", raw_output=arg))
            else:
                self._print("Usage: pcap <file_or_paste_export>", "yellow")
            return True

        if cmd == "deps":
            target = arg or "."
            print(self.brain.run_tool("dependency_scanner", path=target))
            return True

        if cmd == "sast":
            pieces = arg.split() if arg else []
            target = pieces[0] if pieces else "."
            engine = pieces[1] if len(pieces) > 1 else "auto"
            print(self.brain.run_tool("sast_scanner", path=target, engine=engine))
            return True

        if cmd == "index":
            target = arg or "."
            print(self.brain.run_tool("knowledge_index", directory=target))
            return True

        if cmd == "ask":
            print(self.brain.tools.tools["knowledge_base"].ask(arg))
            return True

        if cmd == "remember":
            doc_id = self.brain.tools.tools["vector_memory"].add(arg, {"source": "note"})
            self.brain.tools.tools["vector_memory"].save()
            self._print(f"✅ Stored in vector memory (id {doc_id}).", "green")
            return True

        if cmd == "recall":
            print(self.brain.run_tool("vector_search", query=arg, k=5))
            return True

        if cmd == "export":
            self._export_report(arg)
            return True

        if cmd == "monitor":
            self._monitor(arg)
            return True

        if cmd == "serve":
            self._serve()
            return True

        return False

    # Core Lifecycle Command Implementations
    def _cmd_init(self, arg: str):
        """Create the canonical per-user configuration file."""
        from bastron.agent import config as config_module

        force = "--force" in arg.split() or "-f" in arg.split()
        explicit = [piece for piece in arg.split() if not piece.startswith("-")]
        target = Path(explicit[0]).expanduser() if explicit else config_module.GLOBAL_CONFIG_PATH
        target = target.expanduser()

        legacy = getattr(config_module, "LEGACY_GLOBAL_CONFIG_PATH", None)
        if legacy and legacy.exists() and not target.exists() and legacy != target:
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                if target == config_module.GLOBAL_CONFIG_PATH.expanduser():
                    os.chmod(target.parent, 0o700)
                shutil.copyfile(legacy, target)
                os.chmod(target, 0o600)
                os.chmod(legacy, 0o600)
            except OSError as error:
                self._print(f"❌ Could not migrate legacy config: {error}", "red")
                return
            self._print(f"✅ Migrated legacy config to {target}", "green")
            return

        if target.exists() and not force:
            self._print(f"Config already exists at {target} (use 'init --force' to replace it)", "yellow")
            return

        try:
            written = config_module.write_default_config(target, force=force)
        except OSError as error:
            self._print(f"❌ Could not write config: {error}", "red")
            return
        self._print(f"✅ Created default config at {written}", "green")
        self._print("   Config directory is private (0700) and the file is owner-only (0600).", "dim")

    def _cmd_up(self, arg: str):
        """Start the managed local dashboard and report service health."""
        from bastron.agent.service import start_dashboard

        config = self._config()
        self._print("Starting Bastron services...", "bold cyan")
        try:
            result = start_dashboard(config)
        except RuntimeError as error:
            self._print(f"❌ Dashboard failed to start: {error}", "red")
        else:
            url = result.get("url") or f"http://{config.host}:{config.port}"
            if result.get("already_running"):
                self._print(f"✅ Dashboard already running at {url} (pid {result.get('pid')})")
            else:
                self._print(f"✅ Dashboard ready at {url} (pid {result.get('pid')})")
            self._print(f"   Log file: {result.get('log_file')}", "dim")

        ollama_host = getattr(self.brain, "ollama_host", config.ollama_host)
        try:
            import requests

            resp = requests.get(f"{ollama_host}/api/tags", timeout=3)
            if resp.status_code == 200:
                models = [m["name"] for m in resp.json().get("models", [])]
                self._print(f"✅ Ollama reachable at {ollama_host}")
                self._print(f"   Available models: {', '.join(models) if models else 'none'}")
            else:
                self._print("⚠ Ollama is not responding", "yellow")
        except Exception:
            self._print("⚠ Ollama not reachable. Start with: ollama serve", "yellow")

        if getattr(self.brain, "memory", None):
            stats = self.brain.memory.stats()
            self._print(f"✅ Memory database: {stats['db_path']}")
        else:
            self._print("⚠ Memory disabled", "yellow")

    def _cmd_status(self):
        """Show running state, versions, and health."""
        from bastron import __version__
        from bastron.agent.service import dashboard_status

        config = self._config()
        self._print(f"Bastron v{__version__}", "bold cyan")
        self._print(f"Model: {self.brain.model}")
        self._print(f"Ollama: {getattr(self.brain, 'ollama_host', config.ollama_host)}")
        if config.config_file:
            self._print(f"Config: {config.config_file}")
        else:
            self._print("Config: defaults and environment")

        dashboard = dashboard_status(config)
        if dashboard.get("running"):
            state = "ready" if dashboard.get("ready") else "starting"
            self._print(f"Dashboard: ✅ running ({state}) at {dashboard.get('url')} " f"(pid {dashboard.get('pid')})")
        else:
            self._print(f"Dashboard: stopped ({dashboard.get('reason', 'not_started')})")

        if getattr(self.brain, "memory", None):
            stats = self.brain.memory.stats()
            self._print(f"Memory: ✅ ({stats['messages']} messages, {stats['reports']} reports)")
        else:
            self._print("Memory: ❌ disabled")

        try:
            import requests

            resp = requests.get(f"{getattr(self.brain, 'ollama_host', config.ollama_host)}/api/tags", timeout=3)
            if resp.status_code == 200:
                self._print("Ollama health: ✅ healthy")
            else:
                self._print("Ollama health: ⚠️  unhealthy", "yellow")
        except Exception:
            self._print("Ollama health: ❌ unreachable", "yellow")

    def _cmd_down(self):
        """Stop the managed dashboard without closing the active session."""
        from bastron.agent.service import stop_dashboard

        config = self._config()
        result = stop_dashboard(config)
        if result.get("stopped"):
            self._print(f"✅ Dashboard stopped (pid {result.get('pid')})", "green")
        elif result.get("was_running"):
            self._print(f"❌ Could not stop dashboard pid {result.get('pid')}", "red")
        elif result.get("reason") == "stale_state_removed":
            self._print("✅ Removed stale dashboard state; no process was running", "green")
        else:
            self._print("Dashboard is not running.", "yellow")
        self._print("Interactive session and memory remain active.", "dim")

    def _cmd_clean(self, arg: str):
        """Clear caches; only clear vector data with explicit --all."""
        self._print("Cleaning caches...", "bold cyan")
        from bastron.agent.http_client import get_http_client

        http_client = get_http_client()
        http_client.clear_cache()
        self._print("✅ HTTP cache cleared")

        if "--all" in arg.split():
            if not self._confirm_action("clear all vector memory documents"):
                self._print("Aborted; vector memory was not changed.", "yellow")
                return
            vector_memory = self.brain.tools.tools.get("vector_memory")
            if vector_memory is not None:
                vector_memory.clear()
                if hasattr(vector_memory, "save"):
                    vector_memory.save()
                self._print("✅ Vector memory cleared")
        else:
            self._print("ℹ Vector memory and conversation history were left untouched (use 'clean --all').", "dim")
        self._print("Cleanup complete.", "bold green")

    # Diagnostics & Maintenance Command Implementations
    def _cmd_doctor(self):
        """Check dependencies, permissions, and environment compatibility."""
        from bastron.agent.config import validate_config

        self._print("Running diagnostics...", "bold cyan")
        warnings: list[str] = []
        config = self._config()

        self._print(f"✅ Python {sys.version_info.major}.{sys.version_info.minor}")

        try:
            import requests

            resp = requests.get(f"{self.brain.ollama_host}/api/tags", timeout=3)
            if resp.status_code == 200:
                self._print(f"✅ Ollama reachable at {self.brain.ollama_host}")
            else:
                warnings.append(f"Ollama returned {resp.status_code} at {self.brain.ollama_host}")
        except Exception:
            warnings.append(f"Ollama not reachable at {getattr(self.brain, 'ollama_host', config.ollama_host)}")

        optional = [
            ("bandit", "SAST scanning"),
            ("semgrep", "SAST scanning"),
            ("pip_audit", "Dependency auditing"),
            ("faiss", "Vector memory (FAISS)"),
            ("chromadb", "Vector memory (ChromaDB)"),
            ("fastapi", "Web dashboard"),
            ("uvicorn", "Web dashboard"),
        ]
        for mod, desc in optional:
            try:
                __import__(mod.replace("-", "_"))
                self._print(f"✅ {mod} ({desc})")
            except ImportError:
                warnings.append(f"{mod} not installed ({desc})")

        config_file = getattr(config, "config_file", None)
        if config_file and config_file.exists():
            self._print(f"✅ Config file: {config_file}")
        else:
            warnings.append("No config file found (run 'bastron init' or 'init')")

        for problem in validate_config(config):
            warnings.append(problem)

        if warnings:
            self._print("\nWarnings:", "yellow")
            for warning in warnings:
                self._print(f"  ⚠️  {warning}", "yellow")
        else:
            self._print("\nAll checks passed! ✅", "bold green")

    def _cmd_check(self, arg: str):
        """Validate configuration file syntax and effective settings."""
        from bastron.agent.config import find_config_file, validate_config, validate_config_file

        self._print("Checking configuration...", "bold cyan")
        explicit_path = None
        if arg:
            candidate = os.path.expanduser(arg.split()[0])
            explicit_path = os.path.abspath(candidate)
            path = validate_config_file(Path(explicit_path))
            if explicit_path and not os.path.isfile(explicit_path):
                path = [f"{explicit_path}: file not found"]
        else:
            resolved = find_config_file()
            path = validate_config_file(resolved) if resolved else []
            if resolved:
                self._print(f"Config file: {resolved}")
            else:
                self._print("Config file: none (using defaults and environment)")

        problems = list(path)
        if not explicit_path:
            try:
                problems.extend(validate_config(self._config()))
            except Exception as error:  # pragma: no cover - defensive
                problems.append(str(error))

        if problems:
            self._print(f"❌ Configuration has {len(problems)} problem(s):", "red")
            for problem in problems:
                self._print(f"   • {problem}", "red")
            return
        self._print("✅ Configuration is valid.", "green")

    def _cmd_audit(self, arg: str):
        """Verify security posture or config syntax."""
        target = arg or "."
        self._print(f"Running security audit on {target}...", "bold cyan")
        print(self.brain.run_tool("dependency_scanner", path=target))
        print(self.brain.run_tool("sast_scanner", path=target, engine="auto"))

    def _cmd_update(self):
        """Check PyPI for a newer release without silently modifying the installation."""
        from bastron import __version__

        self._print("Checking for updates...", "bold cyan")
        latest = None
        try:
            import requests

            response = requests.get("https://pypi.org/pypi/bastron/json", timeout=5)
            if response.status_code == 200:
                latest = response.json().get("info", {}).get("version")
        except Exception:
            latest = None

        if latest is None:
            self._print("⚠ Could not check PyPI (offline or package not published).", "yellow")
            self._print("Update manually with: pip install --upgrade bastron", "dim")
            return

        if latest == __version__:
            self._print(f"✅ Bastron {__version__} is up to date.")
        else:
            self._print(f"Latest release: {latest} (installed: {__version__})", "bold yellow")
            self._print("Update with: pip install --upgrade 'bastron[web]'")

    def _show_reports(self):
        """List the reports stored in the agent memory."""
        if not getattr(self.brain, "memory", None):
            self._print("⚠ Memory is disabled.", "yellow")
            return
        reports = self.brain.memory.get_reports()
        if not reports:
            self._print("ℹ No reports stored yet.", "yellow")
            return
        print(f"Stored reports ({len(reports)}):")
        for report in reports[:20]:
            report_id = report.get("id", "?")
            print(
                f"  • #{report_id} [{report.get('type', 'report')}] "
                f"{report.get('title', '')} — {report.get('timestamp', '')}"
            )

    def _export_report(self, arg: str):
        """Export a report to Markdown, HTML or PDF."""
        pieces = arg.split() if arg else []
        formats = ["md", "html", "pdf"]
        source = pieces[0] if pieces else "latest"
        if len(pieces) > 1:
            formats = [item.strip().lower() for item in pieces[1].split(",") if item.strip()]

        if source in ("latest", ""):
            if not getattr(self.brain, "memory", None):
                self._print("❌ Memory is disabled — cannot export the latest report.", "red")
                return
            reports = self.brain.memory.get_reports()
            if not reports:
                self._print("❌ No reports stored yet.", "red")
                return
            latest = reports[0]
            content = latest["content"]
            title = latest.get("title") or latest.get("type", "Security Report")
            report_type = latest.get("type", "report")
        elif os.path.isfile(source):
            content = self._read_file(source)
            title = os.path.splitext(os.path.basename(source))[0]
            report_type = "file"
        else:
            self._print(f"❌ File not found: {source}", "red")
            return

        result = self.brain.run_tool(
            "report_exporter",
            content=content,
            title=title,
            report_type=report_type,
            formats=formats,
        )
        print(result)

    def _monitor(self, arg: str):
        """Watch a log file for new threats."""
        pieces = arg.split()
        path = pieces[0]
        try:
            interval = int(pieces[1]) if len(pieces) > 1 else 5
        except ValueError:
            self._print("Usage: monitor <file> [interval-seconds]", "yellow")
            return
        if interval < 1:
            self._print("Interval must be at least 1 second.", "yellow")
            return
        monitor = self.brain.tools.tools["log_monitor"]
        monitor.watch([path], interval=interval)

    def _serve(self):
        """Start the local web dashboard."""
        try:
            from bastron.web.app import serve

            config = self._config()
            host = config.host
            port = config.port
            url_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
            self._print(f"Starting dashboard on http://{url_host}:{port} — press Ctrl+C to stop.", "bold cyan")
            serve(brain=self.brain, host=host, port=port, config=config)
        except RuntimeError as e:
            self._print(str(e), "red")
        except KeyboardInterrupt:
            self._print("\nDashboard stopped.", "bold green")

    def run(self):
        """Start the interactive CLI loop."""
        self._print_banner()
        print("  Type 'help' for commands or just chat naturally.\n")
        self._enable_line_editing()
        self.running = True

        while self.running:
            try:
                user_input = input("You: ").strip()
            except (KeyboardInterrupt, EOFError):
                self._print("\nGoodbye!", "bold green")
                break

            if not user_input:
                continue

            try:
                if self._handle_builtin(user_input):
                    continue

                print()
                if HAS_RICH:
                    with self.console.status("[bold cyan]Thinking...[/bold cyan]"):
                        response = self.brain.chat(user_input)
                else:
                    print("Thinking...")
                    response = self.brain.chat(user_input)

                print(f"\nAgent: {response}\n")
                print("-" * 60)
            except KeyboardInterrupt:
                self._print("\nInterrupted.", "yellow")
            except Exception as error:
                self._print(f"❌ {error}", "red")
