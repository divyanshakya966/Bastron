# Configuration

## Table of Contents

- [Sources and Precedence](#sources-and-precedence)
- [The Local Configuration File](#the-local-configuration-file)
- [Environment Variables](#environment-variables)
- [Command-line Overrides](#command-line-overrides)
- [Directory Layout](#directory-layout)
- [Persistent Data](#persistent-data)
- [Logging](#logging)
- [Ollama](#ollama)
- [Container Configuration](#container-configuration)
- [Examples](#examples)

---

## Sources and Precedence

Settings are resolved in this order, highest priority first:

1. Explicit overrides: command-line flags (`--model`, `--host`, `--port`) or
   keyword arguments passed to `load_config()`
2. Environment variables (`BASTRON_MODEL`, `BASTRON_HOST`, `BASTRON_PORT`, ...)
3. The local configuration file (`config.json` or `config.local.json`)
4. Built-in defaults

`BASTRON_CONFIG_FILE` selects which configuration file is loaded; it does not
itself override individual settings.

Invalid values are rejected safely: an unparsable integer, an out-of-range
value or a value of the wrong type logs a warning and falls back to the
default instead of failing the process. An invalid `log_format` falls back to
`json`. A configuration file that cannot be parsed or whose root is not a JSON
object is ignored entirely. The only exception is an unknown option name
passed programmatically, which raises `AttributeError`.

## The Local Configuration File

The canonical per-user file is `~/.config/bastron/config.json`. Inside an
interactive session, `init` creates it with the default settings and
owner-only permissions (directory `0700`, file `0600`). If a legacy
`~/.config/bastron/config.local.json` exists and the canonical file does not,
`init` migrates it automatically. For a single checkout you can instead copy
`config.example.json` to `config.local.json`, which is git-ignored.

```bash
# Inside an interactive session
bastron
You: init

# Or project-local configuration
cp config.example.json config.local.json
```

The file is searched in this order:

| Order | Path |
|-------|------|
| 1 | the path in `BASTRON_CONFIG_FILE` (or an explicit path passed to the API) |
| 2 | `<project>/config.local.json` (only when running from a source checkout) |
| 3 | `<cwd>/config.local.json` |
| 4 | `~/.config/bastron/config.json` |
| 5 | `~/.config/bastron/config.local.json` (legacy, still read) |
| 6 | `~/.bastron/config.json` |

It accepts the same settings as the environment plus a `models` mapping:

```json
{
  "_comment": "Personal settings, ignored by the loader.",
  "model": "qwen3:4b",
  "models": {
    "default": "qwen3:4b",
    "code": "qwen2.5-coder:7b",
    "security": "qwen3:4b",
    "fast": "qwen3:1.7b",
    "summarize": "qwen3:1.7b",
    "vision": "qwen2.5-vl:7b"
  },
  "ollama_host": "http://localhost:11434"
}
```

Keys starting with `_` are treated as comments. Any other unknown key is
reported in the log and skipped.

The file accepts the same settings as the environment, using the key names
below:

| Key | Type | Meaning |
|-----|------|---------|
| `model` | string | Primary model, used when a role has no entry |
| `models` | object | Role to model mapping |
| `ollama_host` | string | Base URL of the Ollama server |
| `api_token` | string | Bearer token for the dashboard API |
| `data_dir` | string | Directory for the database, vector index and dashboard state |
| `reports_dir` | string | Directory for exported reports |
| `cors_origins` | array | Allowed cross-origin list |
| `max_upload_bytes` | integer | Upload size limit in bytes |
| `rate_limit_per_minute` | integer | Per-client request budget |
| `log_level` | string | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `log_format` | string | `json` or `text` |
| `log_file` | string | Path of an additional log file |
| `host` | string | Dashboard bind address |
| `port` | integer | Dashboard bind port |
| `online_mode` | boolean | Enable external API lookups (default: true) |
| `http_timeout` | integer | HTTP request timeout in seconds (default: 30) |
| `http_cache_ttl` | integer | HTTP cache TTL in seconds (default: 3600) |
| `nvd_api_key` | string | NVD API key for higher rate limits |
| `github_token` | string | GitHub token for advisory API access |
| `osv_api_key` | string | OSV API key (if required) |

`data_dir` defaults to `<project>/data` in a source checkout and to
`$XDG_DATA_HOME/bastron` (or `~/.local/share/bastron` when `XDG_DATA_HOME` is
unset) for an installed package. `reports_dir` defaults to `<cwd>/reports`.

Inspect what was resolved, with secrets masked:

```bash
bastron --show-config
```

Validate the active file and effective settings from an interactive session
with `check` (or `check path/to/config.json` for a specific file):

```text
You: check
✅ Configuration is valid.
```

The full model routing guide is in [MODELS.md](MODELS.md).

## Environment Variables

### Model and inference

| Variable | Default | Purpose |
|----------|---------|---------|
| `BASTRON_MODEL` | `llama3` | Model passed to Ollama |
| `OLLAMA_MODEL` | unset | Fallback for `BASTRON_MODEL`, for compatibility with existing setups |
| `OLLAMA_HOST` | `http://localhost:11434` | Base URL of the Ollama server. A trailing slash is stripped. |
| `BASTRON_MODEL_ROLE` | unset | Comma-separated `role=model` pairs that override the file, for example `code=qwen2.5-coder:7b,security=qwen3:4b` |

### Storage

| Variable | Default | Purpose |
|----------|---------|---------|
| `BASTRON_DATA_DIR` | `<project>/data` in a checkout, `~/.local/share/bastron` once installed (`$XDG_DATA_HOME/bastron` when set) | Directory holding `memory.db`, `vector_index.json` and managed dashboard state |
| `BASTRON_REPORTS_DIR` | `<cwd>/reports` | Directory where exported reports are written |

### Web dashboard

| Variable | Default | Purpose |
|----------|---------|---------|
| `BASTRON_API_TOKEN` | unset | When set, all protected `/api/*` routes except `/api/version` require `Authorization: Bearer <token>` |
| `BASTRON_HOST` | `127.0.0.1` | Bind address for the dashboard |
| `BASTRON_PORT` | `8000` | Bind port for the dashboard |
| `BASTRON_CORS_ORIGINS` | unset | Comma-separated origin allowlist. Unset means cross-origin requests are refused. |
| `BASTRON_MAX_UPLOAD_BYTES` | `5242880` | Maximum upload size in bytes. Values below 1024 are rejected in favour of the default. |
| `BASTRON_RATE_LIMIT_PER_MINUTE` | `60` | Requests per minute per client address. `0` disables the limit. |

### Observability

| Variable | Default | Purpose |
|----------|---------|---------|
| `BASTRON_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. `LOG_LEVEL` is accepted as a fallback. |
| `BASTRON_LOG_FORMAT` | `json` | `json` for one object per line, `text` for human-readable output; invalid values fall back to `json` |
| `BASTRON_LOG_FILE` | unset | Path of an additional log file. Parent directories are created automatically. |

### Online Data Fetching

| Variable | Default | Purpose |
|----------|---------|---------|
| `BASTRON_ONLINE_MODE` | `true` | Enable external API lookups for vulnerability data |
| `BASTRON_HTTP_TIMEOUT` | `30` | HTTP request timeout in seconds |
| `BASTRON_HTTP_CACHE_TTL` | `3600` | HTTP response cache TTL in seconds |
| `NVD_API_KEY` | unset | NVD API key for higher rate limits (100 req/min vs 5 req/min) |
| `GITHUB_TOKEN` | unset | GitHub token for GitHub Advisory Database access |
| `OSV_API_KEY` | unset | OSV API key (if required by the service) |

## Command-line Overrides

| Flag | Overrides | Notes |
|------|-----------|-------|
| `--model` | `BASTRON_MODEL`, `OLLAMA_MODEL` | |
| `--host` | `BASTRON_HOST` | Dashboard bind address |
| `--port` | `BASTRON_PORT` | Dashboard bind port |
| `--formats` | none | Export formats for `--export` |
| `--interval` | none | Poll interval in seconds for `--monitor` |
| `--no-memory` | none | Disables SQLite persistence for the run |
| `--verbose` | none | Enables verbose agent output; in interactive sessions also enables console logging |
| `--json` | none | Emits findings as JSON on stdout (only for supported scan/analysis actions) |
| `--sarif` | none | Emits findings as SARIF 2.1.0 on stdout (only for supported scan/analysis actions) |
| `--output` | none | Writes the machine-readable report to a file instead of stdout; requires `--json` or `--sarif` |
| `--fail-on` | none | Exit with code 2 when findings meet the threshold (`critical`, `high`, `medium`, `low`, `info`); requires `--json` or `--sarif` |
| `--version` | none | Prints the version and exits |

`--json` and `--sarif` are mutually exclusive. `--json`, `--sarif`, `--output`
and `--fail-on` are accepted only with `--analyze-log`, `--review-code`,
`--refactor`, `--pcap`, `--nmap`, `--deps`, `--sast` or `--check-password`.

## Directory Layout

```text
<project root>/
├── src/bastron/
│   ├── agent/        LLM orchestration, tools, memory, reporting, approvals
│   ├── security/     Log, nmap, pcap, vulnerability and password analysis
│   ├── dev/          Code review, generation, scaffolding, dependency and SAST scanning
│   ├── ui/           Interactive CLI
│   ├── web/          FastAPI dashboard, templates and static assets
│   ├── cli.py        Argument parsing and the `bastron` entry point
│   └── __init__.py   Version and path constants
├── data/             Persistent state (git-ignored contents)
├── reports/          Exported reports (git-ignored contents)
├── main.py           Compatibility shim, calls `bastron.cli:main`
└── pyproject.toml    Package metadata, dependencies and tooling configuration
```

Once installed, the package lives under `site-packages/bastron` and the
data directory moves to `$XDG_DATA_HOME/bastron` (or `~/.local/share/bastron`)
unless `BASTRON_DATA_DIR` says otherwise. The data directory and reports
directory are created with mode `0700`; the SQLite database and exported report
files are written with mode `0600`.

## Persistent Data

The following files are created under `BASTRON_DATA_DIR`:

| File | Contents | Backup notes |
|------|----------|--------------|
| `memory.db` | SQLite database with messages, reports, notes, actions and summaries | Copy the file while the agent is stopped, or use `sqlite3 memory.db ".backup out.db"` while it runs |
| `vector_index.json` | Vector memory index (and documents) | Regenerable; the knowledge base can be rebuilt with `bastron --index <dir>` |
| `chroma/` | Persistent ChromaDB collection when the Chroma backend is active | Regenerable; only present if ChromaDB is used |
| `dashboard.json` | Managed dashboard PID/state written by `up` | Safe to remove when no dashboard is running |
| `logs/dashboard.log` | Background dashboard stdout/stderr written by `up` | Rotate or truncate when needed |

All of these are excluded from version control. They contain conversation
content and may contain sensitive material, so treat them as confidential. The
audit trail inside `memory.db` stores the action name, short target detail,
status, timestamp, redacted parameters and approval flag for tool calls routed
through the agent layer. It does not store tool results, and direct one-shot
scanner paths bypass the action audit log.

## Logging

One-shot commands and the dashboard log to stderr (and to `BASTRON_LOG_FILE`
when set). Interactive sessions are quiet by default: no log records are
written to the terminal, and records go only to the configured log file.
In an interactive session, `--verbose` enables console diagnostics (text
format at DEBUG level); the log file, when configured, continues to use
`log_format` and `log_level`. This keeps default startup output clean so the
banner is printed first. With `BASTRON_LOG_FORMAT=text` one-shot and
dashboard console output uses the human-readable format; an invalid value
falls back to `json`.

With the default `json` format each line is a complete JSON object:

```json
{"timestamp": "2026-11-30T10:15:00+0000", "level": "INFO", "logger": "bastron.web", "message": "request", "event": "request", "request_id": "9f2c1ab34de5f601", "path": "/api/chat", "method": "POST", "status_code": 200, "duration_ms": 812.44, "client": "127.0.0.1"}
```

With `BASTRON_LOG_FORMAT=text` the same records are rendered for humans:

```text
2026-11-30 10:15:00 INFO    bastron.web: request | event=request request_id=9f2c1ab34de5f601 path=/api/chat status_code=200
```

The `request_id` is returned to the client in the `X-Request-ID` header, so a
client-visible error can always be traced to a log line.

## Ollama

The agent talks to Ollama over HTTP:

| Endpoint | Purpose | Timeout |
|----------|---------|---------|
| `GET {OLLAMA_HOST}/api/tags` | Model discovery during startup | 5 seconds |
| `POST {OLLAMA_HOST}/api/chat` | Inference | 120 seconds |

If Ollama is unreachable the agent still starts. The one-shot CLI modes and
every tool that does not need the model keep working; only natural-language
routing is unavailable.

## Container Configuration

The container image reads the same variables. `docker-compose.yml` sets the
following and expects a `.env` file containing `BASTRON_API_TOKEN`:

```bash
cat > .env <<'EOF'
BASTRON_API_TOKEN=replace-with-a-long-random-value
EOF
docker compose up -d
```

Inside a container, `localhost` refers to the container, so `OLLAMA_HOST` must
point at the host or at a sidecar. The supplied compose file uses
`http://host.docker.internal:11434` and adds the matching `extra_hosts` entry.

## Examples

Local analysis with a separate data directory:

```bash
export BASTRON_DATA_DIR=/srv/bastron/state
export BASTRON_MODEL=codellama
bastron --analyze-log /var/log/auth.log
```

Hardened dashboard behind a reverse proxy:

```bash
export BASTRON_HOST=127.0.0.1
export BASTRON_PORT=8000
export BASTRON_API_TOKEN="$(openssl rand -hex 32)"
export BASTRON_LOG_FORMAT=json
export BASTRON_LOG_FILE=/var/log/bastron/bastron.log
export BASTRON_RATE_LIMIT_PER_MINUTE=30
bastron --serve
```

Verbose local debugging:

```bash
export BASTRON_LOG_FORMAT=text
export BASTRON_LOG_LEVEL=DEBUG
bastron --verbose
```