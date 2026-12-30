# Architecture

## Table of Contents

- [Purpose and Scope](#purpose-and-scope)
- [Architectural Goals](#architectural-goals)
- [Non-Goals](#non-goals)
- [Component Map](#component-map)
- [System Context](#system-context)
- [Request Flows](#request-flows)
- [Data Model](#data-model)
- [Trust Boundaries](#trust-boundaries)
- [Design Decisions](#design-decisions)
- [Extension Points](#extension-points)
- [Known Limitations](#known-limitations)

---

## Purpose and Scope

Bastron is a local-first security and engineering toolkit. It routes
natural-language requests from a terminal or an HTTP client to a fixed
catalogue of security and development tools, and it records tool calls routed
through the agent layer so the work can be audited after the fact.

The system is deliberately single-host. It is designed to run on an analyst
workstation, inside a lab, or as a sidecar next to an Ollama inference server.
It is not a distributed platform and it does not attempt to be one.

## Architectural Goals

| Goal | How it is met |
|------|---------------|
| Local-first operation | The LLM runs through Ollama on the same host or a trusted LAN address. No cloud model provider is contacted. |
| No arbitrary code execution | The LLM can only request one of a fixed set of tools. Tool arguments are data, never code. |
| Auditable actions | Tool calls routed through `AgentBrain.run_tool()` are written to `actions` with the action name, short target detail, redacted parameters, status, approval flag and timestamp. Results are not stored in that table; direct one-shot scanner paths bypass it. |
| Graceful degradation | Optional engines (Bandit, Semgrep, pip-audit, FAISS, ChromaDB) fall back to built-in implementations. |
| Auditable supply chain | Dependency audits, static analysis and report generation are first-class features of the agent itself. |
| Small dependency surface | The core agent requires only `requests` and `rich`. Everything else is optional. |

## Non-Goals

- Multi-tenancy, user management or role-based access control.
- Horizontal scaling or a shared job queue.
- A hosted or cloud-managed service.
- Replacing a SIEM, SOAR platform or vulnerability scanner with certification.
- Autonomous action without a human in the loop for anything destructive.

## Component Map

| Path | Responsibility | Public entry points |
|------|----------------|---------------------|
| `src/bastron/cli.py` | Entry point, argument parsing, one-shot modes, dashboard launcher, JSON and SARIF emission | `main()`, `parse_args()`, `run_one_shot()` |
| `src/bastron/__init__.py` | Version constant and the package, repository and checkout-detection paths | `__version__`, `PACKAGE_ROOT`, `REPO_ROOT`, `IS_SOURCE_CHECKOUT` |
| `src/bastron/agent/approval.py` | Mints and verifies single-purpose, action-bound approval tokens | `ApprovalAuthority.token()`, `.verify()` |
| `src/bastron/agent/findings.py` | Normalises findings into JSON and SARIF 2.1.0 documents | `build_json()`, `build_sarif()` |
| `src/bastron/agent/config.py` | Configuration from defaults, a local file and the environment, plus structured logging and model discovery | `load_config()`, `get_config()`, `configure_logging()`, `discover_models()` |
| `src/bastron/agent/brain.py` | LLM orchestration, tool-call parsing, context management, summarisation | `AgentBrain.chat()`, `AgentBrain.run_tool()` |
| `src/bastron/agent/tools.py` | Tool registry and dispatch table | `ToolController.run()`, `ToolController._dispatch` |
| `src/bastron/agent/memory.py` | SQLite persistence for messages, reports, notes, actions and summaries | `MemoryManager` |
| `src/bastron/agent/service.py` | Managed background dashboard lifecycle (`up`, `status`, `down`) | `start_dashboard()`, `dashboard_status()`, `stop_dashboard()` |
| `src/bastron/agent/http_client.py` | Caching, rate-limited HTTP client used by live vulnerability lookups | `get_http_client()`, `HTTPClient` |
| `src/bastron/agent/vector_memory.py` | Semantic memory with FAISS, ChromaDB or a built-in store | `VectorMemory.add()`, `VectorMemory.search()` |
| `src/bastron/agent/knowledge_base.py` | Project indexing and search over an indexed codebase | `ProjectKnowledgeBase.index_project()`, `.search()` |
| `src/bastron/agent/system_tools.py` | File reading, whitelisted command execution, approval gates | `SystemTools.read_file()`, `.run_command()`, `.requires_confirmation()`, `.is_sensitive_path()` |
| `src/bastron/agent/reporter.py` | Markdown, HTML and dependency-free PDF export | `ReportExporter.export()` |
| `src/bastron/agent/monitor.py` | Scheduled log watching and delta detection | `LogMonitor.watch()`, `.check_once()` |
| `src/bastron/agent/alerts.py` | Console, file and webhook notifier classes plus composite fan-out | `build_notifiers()`, `BaseNotifier` |
| `src/bastron/security/log_analyzer.py` | Threat detection in auth, syslog and web logs | `LogAnalyzer.analyze()` |
| `src/bastron/security/nmap_parser.py` | Nmap output parsing and port risk scoring | `NmapParser.parse()` |
| `src/bastron/security/pcap_parser.py` | tshark/Wireshark text export analysis | `PcapParser.analyze()` |
| `src/bastron/security/vulnerability.py` | Offline vulnerability knowledge base plus optional NVD, OSV, GitHub Advisory and CIRCL lookups | `VulnerabilityExplainer.explain()` |
| `src/bastron/security/password_checker.py` | Password strength and entropy scoring | `PasswordChecker.check()` |
| `src/bastron/dev/code_review.py` | Multi-language static security review | `CodeReviewer.review()` |
| `src/bastron/dev/code_generator.py` | Project and file templates | `CodeGenerator.generate()` |
| `src/bastron/dev/test_generator.py` | Unit-test scaffolding | `TestGenerator.generate()` |
| `src/bastron/dev/project_scaffold.py` | Project structure creation | `ProjectScaffold.create()` |
| `src/bastron/dev/dependency_scanner.py` | `pip-audit`, `npm audit` and a bundled advisory database | `DependencyScanner.scan()` |
| `src/bastron/dev/sast_scanner.py` | Bandit, Semgrep and a built-in pattern scanner | `SastScanner.scan()` |
| `src/bastron/dev/refactor.py` | Heuristic refactoring advisor with an optional LLM pass | `RefactorAdvisor.analyze()` |
| `src/bastron/ui/cli.py` | Interactive terminal interface and command router | `CLI.run()`, `CLI._handle_builtin()` |
| `src/bastron/web/app.py` | FastAPI dashboard with authentication, rate limiting and hardened responses | `create_app()`, `serve()`, `ensure_safe_bind()` |
| `main.py` | Compatibility shim for the legacy `python main.py` invocation | `main()` |

## System Context

```
                    +---------------------------+
                    |        Ollama (LLM)       |
                    |  local inference server   |
                    +-------------+-------------+
                                  |
                    HTTP (chat)  |  no prompts leave the host
                                  v
+---------+      +-------------+-------------+      +-------------------+
|  CLI    | ---> |         AgentBrain         | ---> |  ToolController   |
| (ui/)  |      |  routing, context, logging  |      |  fixed dispatch   |
+---------+      +------+-------------+--------+      +---------+---------+
                     |             |                           |
                     |             |                           +--> security/*
                     |             +--> agent/memory.py <---------+--> dev/*
                     |                    (SQLite)                +--> agent/system_tools.py
                     +--> agent/vector_memory.py                    (whitelist + confirmation)
                     +--> agent/knowledge_base.py
                                                                          |
                                                                          v
                                                            local filesystem / subprocess
```

The only outbound network calls the agent layer makes directly are to the
configured Ollama host and, when explicitly requested, to the NVD, OSV,
GitHub Advisory and CIRCL vulnerability APIs. Optional external scanners
(Bandit/Semgrep, `pip-audit`, `npm audit`) can also contact the network when
installed and invoked.

## Request Flows

### Natural-language chat turn

```mermaid
sequenceDiagram
    participant U as User
    participant C as CLI
    participant B as AgentBrain
    participant L as Ollama
    participant M as MemoryManager
    participant T as ToolController

    U->>C: "find SSH brute force in /var/log/auth.log"
    C->>B: chat(message)
    B->>M: save(user message)
    B->>B: build context (history + injected knowledge base, if configured)
    B->>L: POST /api/chat
    L-->>B: tool call request (JSON)
    B->>B: parse and validate tool name
    B->>T: run(log_analyzer, file_path=...)
    T-->>B: report text
    B->>M: save(report + action record)
    B->>L: POST /api/chat (tool result)
    L-->>B: final answer
    B->>M: save(assistant message)
    B-->>C: answer
    C-->>U: rendered output
```

If the tool requires confirmation (for example `cat` on a sensitive path), the
brain calls the confirmation callback supplied by the CLI and aborts the tool
call when the operator declines.

### Tool call that produces a report

```mermaid
sequenceDiagram
    participant B as AgentBrain
    participant T as ToolController
    participant R as ReportExporter
    participant FS as Filesystem
    participant M as MemoryManager

    B->>T: run(log_analyzer, file_path=...)
    T-->>B: report content
    B->>M: store_report(type, content)
    B->>T: run(report_exporter, content, formats=[md,html,pdf])
    T->>R: export(content, formats)
    R->>FS: write reports/report_<timestamp>.md/.html/.pdf
    R-->>T: list of written paths
    T-->>B: result
    B->>M: save(action record)
```

### Protected dashboard API request

The `/health`, `/ready`, `/api/version` and dashboard page routes skip
authentication and rate limiting; protected `/api/*` routes follow this flow.

```mermaid
sequenceDiagram
    participant H as HTTP client
    participant M as Security middleware
    participant A as Auth dependency
    participant R as Rate limiter
    participant E as FastAPI route
    participant B as AgentBrain

    H->>M: request + X-Request-ID
    M->>A: require_auth
    A-->>M: ok / 401 / 403
    M->>R: enforce_rate_limit
    R-->>M: ok / 429
    M->>E: route handler
    E->>B: brain.chat / brain.run_tool
    B-->>E: result
    E-->>M: response
    M->>M: attach security headers, X-Request-ID, Cache-Control
    M-->>H: response + structured access log
```

## Data Model

### SQLite (`data/memory.db`)

| Table | Purpose | Key columns |
|-------|---------|--------------|
| `messages` | Conversation history (user and assistant turns) | `id`, `role`, `content`, `timestamp` |
| `reports` | Generated analysis reports | `id`, `report_type`, `title`, `content`, `timestamp` |
| `notes` | Explicit key-value notes | `id`, `key`, `value`, `updated_at` |
| `actions` | Audit trail of agent-routed tool calls | `id`, `action`, `detail`, `status`, `timestamp`, `approved`, `parameters` |
| `summaries` | Rolling conversation summaries used for context compression | `id`, `content`, `message_count`, `timestamp` |

The database is opened through a context manager that commits on success and
closes the connection, so a failed tool call cannot leave a half-written
transaction behind.

### Vector memory (`data/vector_index.json`)

Three backends are supported and selected in this order when available:
FAISS, ChromaDB, built-in store. The built-in store keeps documents with token
frequency maps in the JSON index and computes cosine similarity in pure
Python. FAISS maps tokens to a deterministic 256-dimensional hashed bag-of-words
vector and searches with inner product. ChromaDB stores documents and metadata
in a persistent collection under the data directory. The built-in backend has
no extra dependencies, which keeps the core install small.

### Knowledge base

Project indexing walks a directory, selects known text extensions, skips
excluded directories, sensitive paths, empty files and files over 1 MB, and
splits content into 60-line chunks with 10-line overlap. Each chunk records
metadata (`source` relative path, absolute `path`, `kind` and a timestamp).
Search uses the `VectorMemory` instance shared with conversational memory in
`ToolController`. `AgentBrain` injects retrieved knowledge-base excerpts into
chat context only when it is constructed with a `knowledge_base`; the default
CLI wires the shared index through the `index`, `ask` and knowledge tools.

## Trust Boundaries

| Boundary | Untrusted input crossing it | Control |
|----------|----------------------------|---------|
| HTTP client to dashboard | Uploads, chat messages, headers | Bearer-token authentication, rate limiting, upload size cap, strict CSP, no stack traces in responses |
| Analyst to CLI | File paths, pasted command output | Path validation, command whitelist, explicit approval for sensitive paths and commands, approval tokens bound to the exact action |
| Filesystem to scanners | Log files, source files, PCAP exports | Treated as plain text, never executed, size-limited on upload |
| LLM to tool layer | Tool name and JSON arguments | The tool name must exist in the dispatch table; unknown tools are rejected; arguments are passed as data; privileged parameters are stripped from model-issued calls |
| Indexed content to the prompt | Text from indexed project files | The context is fenced, marked untrusted, sent as a user message and stripped of angle brackets, so it cannot be read as an instruction |
| Tool layer to subprocess | Whitelisted commands only | No shell metacharacters, no pipes, no redirection, no privilege escalation |
| Process to network | LLM calls and optional CVE lookups | Explicit Ollama host configuration, live lookups opt-in per request |

The most important invariant is that **LLM output never becomes code**. The
brain parses the model's response into a tool name plus arguments, validates
the name against the dispatch table, and passes the arguments to the tool as
ordinary Python values.

## Design Decisions

**Per-task model routing.** The agent resolves a model per task role
(`default`, `code`, `security`, `fast`, `summarize`, `vision`) rather than
using one model for everything. The mapping comes from the local
configuration file, so an operator can point code work at a code model and
security explanations at a security model without changing code. The role
that explains a tool result follows the tool, not the wording of the request.
See [MODELS.md](MODELS.md).

**Dispatch table instead of dynamic discovery.** `ToolController._dispatch`
maps a stable tool name to `(instance, method)`. Tool names are therefore a
closed vocabulary that can be reviewed, documented and audited. A model cannot
invent a callable.

**Optional extras with built-in fallbacks.** Bandit, Semgrep, pip-audit,
FAISS and ChromaDB are all optional. Each one has a deterministic fallback so
the agent never fails merely because an optional package is missing. This
matters for air-gapped environments where installing new packages is slow or
prohibited.

**Dependency-free PDF writer.** `src/bastron/agent/reporter.py` writes a minimal but valid
PDF itself instead of pulling in ReportLab. Report generation therefore works
on a machine with only `requests` and `rich` installed.

**Local assets only.** The dashboard ships its own CSS and JavaScript and
serves them from `/static`. No CDN, no external font, no analytics beacon.
A strict `Content-Security-Policy` is possible precisely because nothing is
inlined.

**Approval gates for destructive commands.** `SystemTools.requires_confirmation()`
classifies a command as sensitive based on the command name, the presence of
shell metacharacters and the paths it touches. The CLI prompts the operator,
then mints a signed token with `ApprovalAuthority` that is bound to the exact
action and target. The token is verified before the action runs, so an
approval for one command cannot be replayed for another.

**The model cannot approve itself.** Tool calls that originate from the model
go through `AgentBrain.run_model_tool()`, which removes privileged parameters
(`confirmed`, `confirmation`, `approval`, `approve`, `force`, `bypass`)
before dispatch. Only the trusted path, `AgentBrain.run_tool()`, can carry an
approval token.

**Findings are first-class.** Scanners expose structured findings through
`scan_findings()` alongside their human-readable output. The CLI turns them
into JSON or SARIF 2.1.0 with `src/bastron/agent/findings.py`, which keeps
the machine-readable output independent of the presentation layer.

**Structured logging.** Logs are emitted as one JSON object per line by
default (`BASTRON_LOG_FORMAT=json`) so that a container runtime or a log
collector can ingest them without a grok pattern.

## Extension Points

### Add a tool

1. Implement the analysis logic in the appropriate package (`src/bastron/security/`,
   `src/bastron/dev/` or `src/bastron/agent/`).
2. Instantiate it in `ToolController.__init__` and add it to `self.tools`.
3. Register the dispatch entry in `self._dispatch`:

   ```python
   self._dispatch["your_tool"] = ("your_tool", "analyze")
   ```

4. Add the tool to the CLI help table in `src/bastron/ui/cli.py` and to the
   `REPORT_TOOLS` set in `src/bastron/agent/brain.py` if it returns a report.
5. Add tests in `tests/`.

No change to the LLM prompt is required: the tool list is generated from the
dispatch table.

### Add an export format

Extend `ReportExporter.export()` with a new writer that returns a dict with a
`path` key. The web dashboard and the CLI both call the same method, so both
pick the new format up automatically.

### Add a web route

Add the handler to `create_app()` in `src/bastron/web/app.py`. Attach
`Depends(require_auth)` and `Depends(enforce_rate_limit)` to every route that
touches agent state, and return JSON rather than HTML for anything other than
the dashboard page.

### Add an alert channel

Subclass `BaseNotifier` in `src/bastron/agent/alerts.py`, add it to
`build_notifiers()`, and pass the resulting `CompositeNotifier` to
`LogMonitor(notifier=...)` or another caller.

## Known Limitations

- **LLM accuracy.** Tool selection depends on the local model. Small models
  select the wrong tool more often. Most one-shot CLI modes bypass the LLM and
  are deterministic; `--cve --llm` explicitly invokes the local model.
- **Audit trail coverage.** The `actions` table records tool calls routed
  through `AgentBrain.run_tool()`, without tool results. Direct one-shot
  scanner paths (including `--json`/`--sarif` scans) and the dashboard SAST and
  dependency routes call scanners directly and bypass the action audit log.
- **Single process.** SQLite is accessed from one process. The dashboard runs
  with a single worker; running multiple uvicorn workers against the same
  database is not supported.
- **No multi-tenancy.** There is no user model, no per-user isolation and no
  authorisation beyond the shared optional token.
- **Rate limiting is in-memory.** Limits reset when the process restarts and
  are not shared between instances.
- **No scheduler.** `LogMonitor` runs inside the agent process. It is suitable
  for a workstation or a sidecar, not for a cluster-wide scheduler.
- **Detection quality.** The built-in pattern scanners are heuristics. They
  find common issues and miss context-dependent ones. Treat the output as
  triage input, never as a compliance verdict.
- **No provenance for generated code.** Generated projects and reports are not
  signed.
