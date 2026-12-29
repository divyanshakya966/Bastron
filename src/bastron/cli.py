#!/usr/bin/env python3
"""
Bastron command-line entry point.

This module is the target of the `bastron` console script installed by the
package. It can also be run directly with `python -m bastron.cli`.
"""

import argparse
import contextlib
import json
import logging
import sys

from bastron.agent.brain import AgentBrain
from bastron.agent.config import VERSION, configure_logging, get_config
from bastron.ui.cli import CLI

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_FINDINGS = 2
EXIT_NOT_HANDLED = -1
EXIT_INTERRUPTED = 130

#: Severities that `--fail-on` accepts.
FAIL_ON_CHOICES = ("critical", "high", "medium", "low", "info")

LOGGER = logging.getLogger("bastron")

#: Actions that produce a machine-readable findings document.
MACHINE_ACTIONS = (
    "analyze_log",
    "review_code",
    "refactor",
    "pcap",
    "nmap",
    "deps",
    "sast",
    "check_password",
)


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the `bastron` command."""
    parser = argparse.ArgumentParser(
        prog="bastron",
        description="Bastron - Local security and engineering toolkit",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  bastron                              # Start interactive CLI
  bastron --model codellama            # Use a specific model
  bastron --analyze-log /var/log/auth.log
  bastron --review-code myfile.py
  bastron --cve CVE-2021-44228 --live
  bastron --pcap capture.txt
  bastron --nmap scan.txt
  bastron --deps .
  bastron --sast src/
  bastron --refactor myfile.py
  bastron --export report.md
  bastron --index .
  bastron --monitor /var/log/auth.log --interval 10
  bastron --serve                      # Local web dashboard

CI usage:
  bastron --sast src --json --fail-on high
  bastron --sast src --sarif --output results.sarif
  bastron --deps . --json --output deps.json
  bastron --review-code app.py --json --fail-on critical

Exit codes:
  0   success, no finding reached the --fail-on threshold
  1   the requested action failed
  2   a finding reached the --fail-on threshold
  130 interrupted by the user
        """,
    )
    parser.add_argument("--model", default=None, help="Ollama model to use (default: llama3 or BASTRON_MODEL)")
    parser.add_argument("--analyze-log", metavar="FILE", help="Analyze a log file directly")
    parser.add_argument("--review-code", metavar="FILE", help="Review a code file directly")
    parser.add_argument("--refactor", metavar="FILE", help="Suggest refactoring steps for a file")
    parser.add_argument("--cve", metavar="CVE-ID", help="Explain a CVE or vulnerability")
    parser.add_argument("--live", action="store_true", help="Use the live CVE API for --cve")
    parser.add_argument("--llm", action="store_true", help="Use local LLM to process live CVE data for --cve")
    parser.add_argument("--cve-search", metavar="KEYWORD", help="Search vulnerabilities by keyword")
    parser.add_argument(
        "--cve-recent", type=int, metavar="DAYS", help="Show recent vulnerabilities from the last N days"
    )
    parser.add_argument("--pcap", metavar="FILE", help="Analyze a tshark/Wireshark text export")
    parser.add_argument("--nmap", metavar="FILE", help="Analyze an nmap text scan output")
    parser.add_argument(
        "--check-password",
        action="store_true",
        help="Check a password read securely from stdin (or an interactive prompt)",
    )
    parser.add_argument("--deps", metavar="PATH", help="Audit dependencies in a project directory")
    parser.add_argument("--sast", metavar="PATH", help="Run static analysis on a path")
    parser.add_argument("--export", metavar="FILE", help="Export a report (or 'latest') to md/html/pdf")
    parser.add_argument("--formats", default="md,html,pdf", help="Export formats (default: md,html,pdf)")
    parser.add_argument("--index", metavar="DIR", help="Index a project into the knowledge base")
    parser.add_argument("--monitor", metavar="FILE", help="Watch a log file for new threats")
    parser.add_argument("--interval", type=int, default=5, help="Monitor poll interval in seconds")
    parser.add_argument("--serve", action="store_true", help="Start the local web dashboard")
    parser.add_argument("--host", default=None, help="Dashboard host (default: 127.0.0.1 or BASTRON_HOST)")
    parser.add_argument("--port", type=int, default=None, help="Dashboard port (default: 8000 or BASTRON_PORT)")
    parser.add_argument("--no-memory", action="store_true", help="Disable persistent memory")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose output")
    parser.add_argument("--version", action="version", version=f"Bastron {VERSION}")

    output = parser.add_argument_group("machine-readable output")
    output.add_argument(
        "--json",
        action="store_true",
        help="Emit the findings as JSON instead of a text report",
    )
    output.add_argument(
        "--sarif",
        action="store_true",
        help="Emit the findings as SARIF 2.1.0 (for GitHub code scanning)",
    )
    output.add_argument(
        "--output",
        metavar="FILE",
        help="Write the machine-readable output to a file instead of stdout",
    )
    output.add_argument(
        "--fail-on",
        metavar="SEVERITY",
        choices=FAIL_ON_CHOICES,
        help=("Exit with code 2 when a finding reaches this severity. " "Use with --json or --sarif in a CI gate."),
    )

    parser.add_argument(
        "--list-models",
        action="store_true",
        help="List the models installed on the Ollama server and exit",
    )
    parser.add_argument(
        "--show-config",
        action="store_true",
        help="Print the resolved configuration with secrets masked and exit",
    )
    return parser


def parse_args(argv=None):
    """Parse the command-line arguments."""
    return build_parser().parse_args(argv)


def _selected_actions(args) -> list[str]:
    """Return the names of every one-shot action selected on the command line."""
    names = (
        "analyze_log",
        "review_code",
        "refactor",
        "cve",
        "cve_search",
        "cve_recent",
        "pcap",
        "nmap",
        "check_password",
        "deps",
        "sast",
        "export",
        "index",
        "monitor",
        "serve",
        "list_models",
        "show_config",
    )
    selected = []
    for name in names:
        value = getattr(args, name, None)
        if name == "cve_recent":
            if value is not None:
                selected.append(name)
        elif value:
            selected.append(name)
    return selected


def validate_args(parser: argparse.ArgumentParser, args) -> None:
    """Reject conflicting or meaningless flag combinations."""
    actions = _selected_actions(args)
    if len(actions) > 1:
        parser.error(f"conflicting actions: {', '.join('--' + item.replace('_', '-') for item in actions)}; choose one")

    if args.json and args.sarif:
        parser.error("--json and --sarif are mutually exclusive")
    if args.output and not (args.json or args.sarif):
        parser.error("--output requires --json or --sarif")
    if args.fail_on and not (args.json or args.sarif):
        parser.error("--fail-on requires --json or --sarif")

    machine = any(args.__dict__.get(name) for name in ("json", "sarif", "output", "fail_on"))
    if machine:
        enabled = actions[0] if actions else None
        if enabled is None:
            parser.error("--json/--sarif/--output/--fail-on require a scan or analysis action")
        if enabled not in MACHINE_ACTIONS:
            parser.error(f"--json/--sarif are not supported for --{enabled.replace('_', '-')}")
    if (args.live or args.llm) and args.cve is None:
        parser.error("--live and --llm are only valid with --cve")
    if args.interval < 1:
        parser.error("--interval must be at least 1 second")
    if args.cve_recent is not None and args.cve_recent < 1:
        parser.error("--cve-recent must be at least 1 day")


def _read_password_stdin() -> str | None:
    """Read a password without placing it in process arguments."""
    if sys.stdin.isatty():
        try:
            import getpass

            return getpass.getpass("Password: ")
        except (EOFError, KeyboardInterrupt):
            print()
            return None
    value = sys.stdin.readline()
    return value.rstrip("\r\n") if value else None


def _open_text(path: str) -> str:
    with open(path, errors="replace") as handle:
        return handle.read()


def _machine_findings(args, tool: str, findings: list[dict], target: str, extra=None) -> int:
    payload = [dict(item) for item in findings]
    if args.sarif:
        from bastron.agent.findings import build_sarif

        document_payload = build_sarif(tool, payload, target)
    else:
        from bastron.agent.findings import build_json

        document_payload = build_json(tool, payload, target, extra=extra)
    document = json.dumps(document_payload, indent=2, default=str)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(document)
            handle.write("\n")
        print(f"Wrote {len(payload)} finding(s) to {args.output}", file=sys.stderr)
    else:
        print(document)
    from bastron.agent.findings import meets_threshold

    return EXIT_FINDINGS if meets_threshold(payload, args.fail_on) else EXIT_OK


def _emit_findings(args, tool: str, findings, target: str) -> int:
    """Emit findings as JSON or SARIF and apply the severity gate.

    The exit code is non-zero when a finding reaches the threshold set with
    `--fail-on`, which is what turns the tool into a CI gate.
    """
    return _machine_findings(args, tool, list(findings or []), target)


def run_one_shot(args, brain) -> int:
    """Run the requested one-shot action and return an exit code."""
    if args.analyze_log:
        analyzer = brain.tools.tools.get("log_analyzer")
        if hasattr(analyzer, "scan_findings"):
            result = analyzer.scan_findings(file_path=args.analyze_log)
            if result.get("error"):
                print(result["error"], file=sys.stderr)
                return EXIT_ERROR
            if args.json or args.sarif:
                return _machine_findings(
                    args, "log-analyzer", result["findings"], result["source"], extra={"ips": result.get("ips", {})}
                )
        print(brain.run_tool("log_analyzer", file_path=args.analyze_log))
        return EXIT_OK

    if args.review_code:
        code = _open_text(args.review_code)
        findings = brain.tools.tools["code_reviewer"].scan(code, args.review_code)
        if args.json or args.sarif:
            return _emit_findings(args, "code-reviewer", findings, args.review_code)
        print(brain.run_tool("code_reviewer", code=code, filename=args.review_code))
        return EXIT_OK

    if args.refactor:
        code = _open_text(args.refactor)
        advisor = brain.tools.tools.get("refactor_advisor")
        if (args.json or args.sarif) and hasattr(advisor, "suggestions"):
            suggestions = advisor.suggestions(code, args.refactor)
            findings = [
                {
                    "severity": item.get("severity", "LOW"),
                    "rule": "refactor",
                    "file": args.refactor,
                    "line": item.get("line", 0),
                    "message": item.get("title", "Refactoring suggestion"),
                    "detail": item.get("detail", ""),
                }
                for item in suggestions
            ]
            return _emit_findings(args, "refactor-advisor", findings, args.refactor)
        print(brain.run_tool("refactor_advisor", code=code, filename=args.refactor))
        return EXIT_OK

    if args.cve:
        print(brain.run_tool("vulnerability_explainer", cve_or_name=args.cve, live=args.live, use_llm=args.llm))
        return EXIT_OK

    if args.cve_search:
        vuln_tool = brain.tools.tools["vulnerability_explainer"]
        results = vuln_tool.search_by_keyword(args.cve_search)
        if results:
            lines = [f"Vulnerabilities matching '{args.cve_search}':"]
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
        return EXIT_OK

    if args.cve_recent is not None:
        vuln_tool = brain.tools.tools["vulnerability_explainer"]
        recent = vuln_tool.get_recent_vulnerabilities(days=args.cve_recent)
        if recent:
            lines = [f"Recent vulnerabilities (last {args.cve_recent} days):"]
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
        return EXIT_OK

    if args.pcap:
        parser_tool = brain.tools.tools.get("pcap_parser")
        if (args.json or args.sarif) and hasattr(parser_tool, "analyze_findings"):
            result = parser_tool.analyze_findings(file_path=args.pcap)
            if result.get("error"):
                print(result["error"], file=sys.stderr)
                return EXIT_ERROR
            return _machine_findings(args, "pcap-parser", result["findings"], args.pcap)
        print(brain.run_tool("pcap_parser", file_path=args.pcap))
        return EXIT_OK

    if args.nmap:
        parser_tool = brain.tools.tools.get("nmap_parser")
        if (args.json or args.sarif) and hasattr(parser_tool, "parse_findings"):
            result = parser_tool.parse_findings(file_path=args.nmap)
            if result.get("error"):
                print(result["error"], file=sys.stderr)
                return EXIT_ERROR
            return _machine_findings(args, "nmap-parser", result["findings"], result.get("target") or args.nmap)
        print(brain.run_tool("nmap_parser", file_path=args.nmap))
        return EXIT_OK

    if args.check_password:
        password = _read_password_stdin()
        if password is None or password == "":
            print("No password provided on stdin.", file=sys.stderr)
            return EXIT_ERROR
        checker = brain.tools.tools.get("password_checker")
        if (args.json or args.sarif) and hasattr(checker, "check_findings"):
            result = checker.check_findings(password)
            return _machine_findings(
                args,
                "password-checker",
                result["findings"],
                "(stdin)",
                extra={key: value for key, value in result.items() if key != "findings"},
            )
        print(brain.run_tool("password_checker", password=password))
        return EXIT_OK

    if args.deps:
        scanner = brain.tools.tools["dependency_scanner"]
        result = scanner.scan_findings(args.deps)
        if args.json or args.sarif:
            return _emit_findings(args, "dependency-scanner", result["findings"], result["root"])
        print(scanner.scan(args.deps))
        return EXIT_OK

    if args.sast:
        scanner = brain.tools.tools["sast_scanner"]
        result = scanner.scan_findings(args.sast)
        if args.json or args.sarif:
            return _emit_findings(args, "sast-scanner", result["findings"], result["target"])
        print(scanner.scan(args.sast))
        return EXIT_OK

    if args.export:
        formats = [f.strip() for f in args.formats.split(",") if f.strip()]

        if args.export in ("latest", ""):
            if not brain.memory:
                print("❌ Memory is disabled — cannot export the latest report.")
                return EXIT_ERROR
            reports = brain.memory.get_reports()
            if not reports:
                print("❌ No reports stored yet.")
                return EXIT_ERROR
            latest = reports[0]
            content = latest["content"]
            title = latest.get("title") or latest.get("type", "Security Report")
            report_type = latest.get("type", "report")
        else:
            content = _open_text(args.export)
            title = args.export
            report_type = "file"

        print(
            brain.run_tool(
                "report_exporter",
                content=content,
                title=title,
                report_type=report_type,
                formats=formats,
            )
        )
        return EXIT_OK

    if args.index:
        print(brain.run_tool("knowledge_index", directory=args.index))
        return EXIT_OK

    if args.monitor:
        monitor = brain.tools.tools["log_monitor"]
        monitor.watch([args.monitor], interval=args.interval)
        return EXIT_OK

    return EXIT_NOT_HANDLED


def print_available_models(config):
    """Print the models available on the configured Ollama server."""
    from bastron.agent.config import MODEL_ROLES, discover_models

    print(f"Ollama host: {config.ollama_host}\n")
    available = discover_models(config.ollama_host)
    if not available:
        print("No models found. Start Ollama and pull a model with: ollama pull <name>")
        return

    print(f"{'MODEL':38} {'PARAMS':>7} {'SIZE':>8}  {'CONTEXT':<9} CAPABILITIES")
    for entry in available:
        capabilities = ",".join(entry["capabilities"]) or "completion"
        print(
            f"{entry['name']:38} {entry['parameters']:>7} {entry['size_gb']:>6} GB  "
            f"{entry['context_length']:<9} {capabilities}"
        )

    print("\nConfigured routing:")
    for role in MODEL_ROLES:
        marker = "*" if role == "default" else " "
        print(f" {marker} {role:10} {config.model_for(role)}")
    print("\n* default role. Edit config.local.json or set BASTRON_MODEL_ROLE to change.")


def _use_console_safe_encoding():
    """Avoid UnicodeEncodeError when the console cannot represent a symbol."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(AttributeError, ValueError, OSError):
                reconfigure(errors="replace")


def main(argv=None) -> int:
    """Run the command-line interface and return a process exit code."""
    _use_console_safe_encoding()
    parser = build_parser()
    args = parser.parse_args(argv)
    validate_args(parser, args)

    actions = _selected_actions(args)
    interactive = not actions
    # Loading configuration can emit warnings for malformed values. On an
    # interactive terminal those must not appear before the banner, so keep a
    # temporary null handler installed until logging has been configured.
    bootstrap_handler = None
    root_logger = logging.getLogger()
    if interactive and not root_logger.handlers:
        bootstrap_handler = logging.NullHandler()
        root_logger.addHandler(bootstrap_handler)
    try:
        config = get_config()
    finally:
        if bootstrap_handler is not None:
            root_logger.removeHandler(bootstrap_handler)

    if args.model:
        config.model = args.model
    if args.host:
        config.host = args.host
    if args.port:
        config.port = args.port

    if args.list_models:
        print_available_models(config)
        return EXIT_OK

    if args.show_config:
        print(json.dumps(config.redacted(), indent=2, default=str))
        return EXIT_OK

    if interactive:
        # Interactive sessions stay quiet on the terminal unless --verbose is
        # requested. Log records still go to BASTRON_LOG_FILE when configured.
        configure_logging(
            config,
            force=True,
            console_level=logging.DEBUG if args.verbose else logging.CRITICAL + 1,
            console_format="text",
        )
        LOGGER.debug("starting interactive bastron %s", VERSION, extra={"event": "startup", "model": config.model})
    else:
        configure_logging(config, force=True)
        LOGGER.info("starting bastron %s", VERSION, extra={"event": "startup", "model": config.model})

    try:
        brain = AgentBrain(
            model=config.model,
            use_memory=not args.no_memory,
            verbose=args.verbose,
            check_ollama=not interactive,
        )

        if args.serve:
            try:
                from bastron.web.app import serve

                serve(brain=brain, host=config.host, port=config.port, config=config)
            except RuntimeError as e:
                print(str(e), file=sys.stderr)
                return EXIT_ERROR
            return EXIT_OK

        one_shot = run_one_shot(args, brain)
        if one_shot != EXIT_NOT_HANDLED:
            return one_shot

        CLI(brain).run()
        return EXIT_OK

    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        with contextlib.suppress(Exception):
            sys.stdout.close()
        return EXIT_OK
    except FileNotFoundError as error:
        print(f"bastron: file not found: {error.filename or error}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as error:
        logging.getLogger("bastron").exception("unhandled failure", extra={"event": "fatal"})
        print(f"bastron: {error}", file=sys.stderr)
        print("bastron: set BASTRON_LOG_LEVEL=DEBUG for the full traceback.", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
