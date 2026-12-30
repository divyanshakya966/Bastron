# Operations

## Table of Contents

- [Running the Agent](#running-the-agent)
- [Observability](#observability)
- [Log Format](#log-format)
- [Health and Readiness](#health-and-readiness)
- [Backup and Restore](#backup-and-restore)
- [Audit Trail](#audit-trail)
- [Scheduled Monitoring](#scheduled-monitoring)
- [Alerting](#alerting)
- [Log Rotation](#log-rotation)
- [Troubleshooting](#troubleshooting)
- [Performance Notes](#performance-notes)

---

## Running the Agent

### Interactive session

```bash
bastron
```

Type `help` for the command list. `exit` ends the session.

### One-shot analysis

One-shot modes other than `--cve --llm` do not involve the LLM. They are
deterministic, fast and suitable for scripting:

```bash
bastron --analyze-log /var/log/auth.log
bastron --review-code app.py
bastron --refactor app.py
bastron --cve CVE-2021-44228
bastron --cve CVE-2021-44228 --live
bastron --pcap capture.txt
bastron --deps .
bastron --sast src/
bastron --index .
bastron --export latest --formats md,html,pdf
```

### Dashboard

Run the dashboard in the foreground:

```bash
bastron --serve --host 127.0.0.1 --port 8000
```

Or manage a background dashboard from an interactive session:

```text
You: up       # start and verify the dashboard, state in data_dir/dashboard.json
You: status   # show version, dashboard, Ollama and memory health
You: down     # stop only the process started by this data directory
```

`serve` respects `BASTRON_HOST`/`BASTRON_PORT` (or config) and prints the
reachable URL. Background logs go to `<data_dir>/logs/dashboard.log`.

### Exit behaviour

| Situation | Exit code |
|-----------|-----------|
| One-shot action completed, no findings above the threshold | `0` |
| Interactive session ended normally | `0` |
| Findings detected at or above `--fail-on` | `2` |
| Optional dependency missing for `--serve` | `1` |
| Error, including an unhandled error or an action that could not complete | `1` |
| No action selected (internal sentinel; the interactive CLI then starts) | `-1` |
| Interrupted with `Ctrl-C` | `130` |

`--fail-on` requires `--json` or `--sarif`, and those machine-readable flags
are accepted only by the scan/analysis actions that emit findings. The exit
codes are stable, so a pipeline can distinguish a clean scan from a failed
one:

```bash
bastron --sast src/ --json --fail-on high
case $? in
  0) echo "clean" ;;
  2) echo "findings above the threshold" ;;
  *) echo "scan failed" ;;
esac
```

## Observability

The agent emits structured logs to stderr for one-shot commands and the
dashboard, and to `BASTRON_LOG_FILE` when configured. Interactive sessions are
quiet by default: no log output is printed to the terminal and records go to
the configured log file. In an interactive session, `--verbose` enables
console diagnostics in text format at DEBUG level; the log file continues to
follow `log_format` and `log_level`. In JSON mode each line is a self-contained
object, which means a container runtime, `journald` or a log collector can
ingest the output without a parser.

### Log events

| `event` | Emitted by | Meaning |
|---------|------------|---------|
| `startup` | `src/bastron/cli.py` | The agent process started |
| `request` | `src/bastron/web/app.py` | One HTTP request was served |
| `request_error` | `src/bastron/web/app.py` | An unhandled error occurred while serving a request |

### Request fields

| Field | Meaning |
|-------|---------|
| `request_id` | Correlates the log entry with the `X-Request-ID` response header |
| `path` | Request path |
| `method` | HTTP method |
| `status_code` | Response status code |
| `duration_ms` | Wall-clock handling time |
| `client` | Client address used for rate limiting |

### Example

```json
{"timestamp": "2026-11-30T10:15:00+0000", "level": "INFO", "logger": "bastron.web", "message": "request", "event": "request", "request_id": "9f2c1ab34de5f601", "path": "/api/analyze-log", "method": "POST", "status_code": 200, "duration_ms": 41.77, "client": "127.0.0.1"}
```

## Log Format

JSON is the default because it is machine-readable without configuration.

```bash
export BASTRON_LOG_FORMAT=json
```

Human-readable output for interactive debugging:

```bash
export BASTRON_LOG_FORMAT=text
export BASTRON_LOG_LEVEL=DEBUG
```

```text
2026-11-30 10:15:00 INFO    bastron.web: request | event=request request_id=9f2c1ab34de5f601 path=/api/chat status_code=200 duration_ms=812.44
```

The `uvicorn.access` logger is disabled so that requests appear exactly once,
in the agent's own format.

## Health and Readiness

| Probe | Endpoint | Meaning |
|-------|----------|---------|
| Liveness | `GET /health` | The process is up and able to serve requests |
| Readiness | `GET /ready` | The agent is configured and ready for traffic |

Both are unauthenticated so that orchestrators and load balancers can use them
without holding a credential.

```bash
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/ready
```

A readiness failure returns `503`. The readiness response includes
`uptime_seconds`, which is useful for detecting silent restarts.

Neither probe discloses the configured model or the Ollama host, because both
are reachable without authentication.

## Backup and Restore

### What to back up

Use the configured `BASTRON_DATA_DIR` and `BASTRON_REPORTS_DIR`. Defaults are
`~/.local/share/bastron` (or `$XDG_DATA_HOME/bastron`) for an installed
package, `<project>/data` in a source checkout, and `/var/lib/bastron` for the
packaged systemd service. Reports default to `<cwd>/reports`, or
`/var/lib/bastron/reports` for the packaged service.

| Path | Contents | Required |
|------|----------|----------|
| `$BASTRON_DATA_DIR/memory.db` | Conversations, reports, notes, action audit trail | yes |
| `$BASTRON_DATA_DIR/vector_index.json` | Vector memory index | optional, regenerable |
| `$BASTRON_REPORTS_DIR/` | Exported reports | optional |

### Backup

Stop the agent, or use the SQLite backup command while it runs. Adjust the
variables for your installation; the packaged service uses
`/var/lib/bastron` and `/var/lib/bastron/reports`.

```bash
DATA_DIR="${BASTRON_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/bastron}"
REPORTS_DIR="${BASTRON_REPORTS_DIR:-$PWD/reports}"
sqlite3 "$DATA_DIR/memory.db" ".backup '/backup/bastron-memory-$(date +%F).db'"
tar czf "/backup/bastron-reports-$(date +%F).tar.gz" "$REPORTS_DIR"
```

For the packaged service:

```bash
sqlite3 /var/lib/bastron/memory.db ".backup '/backup/bastron-memory-$(date +%F).db'"
tar czf "/backup/bastron-reports-$(date +%F).tar.gz" /var/lib/bastron/reports
```

### Restore

```bash
sudo systemctl stop bastron
sudo cp /backup/bastron-memory-2026-11-30.db /var/lib/bastron/memory.db
sudo chown bastron:bastron /var/lib/bastron/memory.db
sudo systemctl start bastron
```

For a pip installation, restore the backup into your data directory (for
example `~/.local/share/bastron/memory.db`) instead. Backups contain
conversation content. Encrypt them and restrict access in the same way as the
live data.

## Audit Trail

Tool calls routed through the agent layer are recorded in the `actions` table
with the action (tool) name, a short target `detail`, status, timestamp,
approval flag and redacted parameters. The table does not have a result column
and does not store tool results; report-producing tools routed through the
agent save their report content in the `reports` table separately. Direct
one-shot scanner paths (including `--json`/`--sarif` scans) and the dashboard
SAST and dependency routes call scanners directly and bypass the `actions`
audit log.

```sql
sqlite3 -header -column /var/lib/bastron/memory.db \
  "SELECT id, action, detail, status, timestamp, approved FROM actions ORDER BY id DESC LIMIT 20;"
```

```sql
sqlite3 -header -column /var/lib/bastron/memory.db \
  "SELECT action, detail, status, timestamp, approved, parameters FROM actions WHERE action = 'command_runner' ORDER BY id DESC LIMIT 20;"
```

Secret-looking parameters are redacted before they are written, so the trail
records that a token was supplied without recording the token. Parameter values
are also truncated at 500 characters.

In an interactive session, `memory` prints the counts per table and `reports`
lists the stored reports.

## Scheduled Monitoring

`LogMonitor` watches one or more log files and reports only the findings that
are new since the previous poll, so an operator is not re-reading the same
findings on every cycle.

```bash
bastron --monitor /var/log/auth.log --interval 10
```

The CLI `--monitor` command uses the log monitor's default console notifier.
For a system-wide deployment, run it under systemd with a timer, or as a
supervised container service. The monitor is intentionally simple: it is not a
replacement for a SIEM collector.

## Alerting

`src/bastron/agent/alerts.py` provides `ConsoleNotifier`, `FileNotifier`,
`WebhookNotifier`, `CompositeNotifier` and `build_notifiers()`. The webhook
channel posts a JSON payload and is suitable for a chat webhook or an
automation platform. Notifier channels are configured programmatically through
a specification string rather than environment variables:

```python
from bastron.agent.alerts import build_notifiers
from bastron.agent.monitor import LogMonitor

notifier = build_notifiers(
    "console,file:/var/log/bastron/alerts.log,webhook:https://example.invalid/hook"
)
monitor = LogMonitor(notifier=notifier)
monitor.watch(["/var/log/auth.log"], interval=10)
```

`build_notifiers()` accepts comma-separated `console`, `file:<path>` and
`webhook:<url>` entries, ignores unrecognised entries, and falls back to the
console notifier when the specification is empty. Keep webhook URLs out of the
repository and rotate them as you would any credential.

## Log Rotation

When `BASTRON_LOG_FILE` is used, rotate with `logrotate`:

```text
# /etc/logrotate.d/bastron
/var/log/bastron/*.log {
    daily
    rotate 14
    compress
    delaycompress
    missingok
    notifempty
    copytruncate
    su bastron bastron
}
```

`copytruncate` is used because the agent holds the file open.

## Troubleshooting

| Symptom | Cause | Action |
|---------|-------|--------|
| `Ollama not reachable` at startup | The Ollama server is not running or `OLLAMA_HOST` is wrong | Start Ollama, or check `OLLAMA_HOST` |
| `Model 'llama3' not found` | The model is not pulled | `ollama pull llama3` |
| Chat replies with text instead of using a tool | The model produced prose rather than a tool call | Use a one-shot command, or a model with better tool-use ability |
| Dashboard returns `429` (`rate limit exceeded`) | The client exceeded `BASTRON_RATE_LIMIT_PER_MINUTE` | Wait, or raise the limit |
| Dashboard returns `429` (`too many authentication failures`) | Five failed authentication attempts triggered the 5-minute lockout | Wait for the cooldown or restart the service |
| Dashboard returns `401` | `BASTRON_API_TOKEN` is set and the token was not sent | Send `Authorization: Bearer <token>` |
| Dashboard returns `403` | The token does not match | Check the token value on the server |
| Upload returns `413` | The file is larger than `BASTRON_MAX_UPLOAD_BYTES` | Split the file or raise the limit |
| Export returns `404` | No report has been stored yet | Run an analysis first |
| Export returns `400` | Memory is disabled (`--no-memory`) | Enable memory |
| Dashboard dependency message | Optional web dependencies are missing | `pip install "bastron[web]"` (or `pip install -e ".[web]"` from a checkout) |
| Reports are missing after a restart | `BASTRON_DATA_DIR` changed between runs | Keep the data directory stable |

## Performance Notes

| Operation | Typical cost |
|-----------|--------------|
| Log analysis of a 10 MB file | Under a second |
| Code review of a single file | Under a second |
| Dependency audit without `pip-audit` | Uses the bundled advisory database, no network call |
| Knowledge base indexing | Depends on project size; dominated by file reads |
| Natural-language routing | Dominated by inference latency, typically seconds |
| Report export to PDF | Under a second, no external dependency |

The SQLite database is accessed through a short-lived connection per
operation, so a long-running process does not hold a lock between requests.
Do not run multiple dashboard workers against the same database file.
