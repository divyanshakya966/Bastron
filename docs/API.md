# HTTP API Reference

## Table of Contents

- [Overview](#overview)
- [Authentication](#authentication)
- [Rate Limiting](#rate-limiting)
- [Upload Limits](#upload-limits)
- [Security Headers](#security-headers)
- [Error Format](#error-format)
- [Endpoint Summary](#endpoint-summary)
- [Endpoints](#endpoints)
- [Example Session](#example-session)

---

## Overview

The dashboard exposes a small JSON API alongside a single HTML page.

| Property | Value |
|----------|-------|
| Base URL | `http://127.0.0.1:8000` (default bind address) |
| Default port | `8000`, override with `--port` or `BASTRON_PORT` |
| Content type | `application/json` for the API, `multipart/form-data` for uploads |
| OpenAPI schema | Disabled. The routes are not exposed as a browsable schema. |
| Static assets | `GET /static/app.css`, `GET /static/app.js`, `GET /static/bastron-logo.svg` |
| API versioning | Paths are unversioned today. `GET /api/version` returns the build version so clients can detect changes. |

Start the server with:

```bash
bastron --serve
```

Bind it to a specific interface only when you understand the exposure:

```bash
bastron --serve --host 0.0.0.0 --port 8000
```

The server refuses to start on a non-loopback address unless
`BASTRON_API_TOKEN` is set, because an unauthenticated dashboard reachable
from the network would expose the command execution surface to anyone who
can reach the port.

The server has no transport security of its own. Put it behind a TLS
terminating reverse proxy before exposing it beyond localhost. See
[DEPLOYMENT.md](DEPLOYMENT.md).

## Authentication

Authentication is **optional and disabled by default**, because the dashboard
is designed to bind to `127.0.0.1` where only the local user can reach it.

Set `BASTRON_API_TOKEN` to require a bearer token on every protected `/api/*` route (everything except `/api/version`):

```bash
export BASTRON_API_TOKEN="$(openssl rand -hex 32)"
bastron --serve
```

Clients then send:

```
Authorization: Bearer <token>
```

| Condition | Status | Body |
|-----------|--------|------|
| No `Authorization` header, or a scheme other than `Bearer` | `401` | `{"detail":"missing bearer token"}` |
| Token does not match | `403` | `{"detail":"invalid bearer token"}` |
| Token matches | `200` | normal response |
| 5 failed attempts from the same client | `429` | `{"detail":"too many authentication failures"}` |

The `401` response includes a `WWW-Authenticate: Bearer` header.

Repeated failures are throttled independently of the general rate limit:
after 5 failed attempts from the same client the address is blocked for 5
minutes and further attempts return `429` with
`{"detail":"too many authentication failures"}`. A successful authentication
clears the counter.

The dashboard page itself is always served without authentication so the
browser can load it; the token is entered in the UI and stored in
`sessionStorage` for that tab only. `GET /health`, `GET /ready` and
`GET /api/version` are also unauthenticated so orchestrators can probe the
service without holding a credential.

## Rate Limiting

Every protected `/api/*` route is limited per client address; `/health`,
`/ready` and `/api/version` are exempt.

| Setting | Environment variable | Default |
|---------|----------------------|---------|
| Requests per minute per client | `BASTRON_RATE_LIMIT_PER_MINUTE` | `60` |
| `0` disables the limit | | |

Exceeding the limit returns `429` with `{"detail":"rate limit exceeded"}`.
The limiter is in-process and resets when the service restarts.

## Upload Limits

| Setting | Environment variable | Default |
|---------|----------------------|---------|
| Maximum upload size | `BASTRON_MAX_UPLOAD_BYTES` | `5242880` (5 MiB) |

Uploads larger than the limit return `413` with
`{"detail":"upload exceeds <limit> bytes"}`. An upload that contains only
whitespace returns `400`.

## Security Headers

Every response carries the following headers:

| Header | Value |
|--------|-------|
| `X-Content-Type-Options` | `nosniff` |
| `X-Frame-Options` | `DENY` |
| `Referrer-Policy` | `no-referrer` |
| `Cross-Origin-Opener-Policy` | `same-origin` |
| `Cross-Origin-Resource-Policy` | `same-origin` |
| `Permissions-Policy` | `geolocation=(), microphone=(), camera=()` |
| `Content-Security-Policy` | `default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'; img-src 'self' data:` |
| `X-Request-ID` | Echo of the inbound `X-Request-ID`, or a generated identifier |

Responses under `/api` also carry `Cache-Control: no-store`.

Cross-origin requests are refused by default. Setting `BASTRON_CORS_ORIGINS` to a
comma-separated allowlist enables CORS for exactly those origins.

## Error Format

Errors use FastAPI's standard envelope:

```json
{"detail": "message is required"}
```

Unhandled exceptions are converted into a generic response so that stack
traces and internal paths are never returned to a client:

```json
{"detail": "internal server error", "request_id": "9f2c1ab34de5f601"}
```

The same identifier appears in the structured server log, which lets an
operator correlate a client error with a log entry.

## Endpoint Summary

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/` | no | Dashboard page |
| `GET` | `/health` | no | Liveness probe |
| `GET` | `/ready` | no | Readiness probe |
| `GET` | `/api/version` | no | Build and runtime information |
| `GET` | `/api/tools` | yes | List registered tools |
| `POST` | `/api/chat` | yes | Send a natural-language message |
| `POST` | `/api/analyze-log` | yes | Analyse an uploaded log file |
| `POST` | `/api/review-code` | yes | Review an uploaded source file |
| `POST` | `/api/refactor` | yes | Suggest refactoring improvements for an uploaded source file |
| `POST` | `/api/sast` | yes | Run static analysis on an uploaded source file |
| `POST` | `/api/deps` | yes | Audit an uploaded dependency manifest |
| `POST` | `/api/pcap` | yes | Analyse an uploaded tshark/Wireshark text export |
| `POST` | `/api/nmap` | yes | Analyse an uploaded nmap text scan |
| `POST` | `/api/password` | yes | Score a password locally without storing it |
| `POST` | `/api/cve` | yes | Explain a CVE or vulnerability |
| `GET` | `/api/reports` | yes | List stored reports (paginated) |
| `GET` | `/api/reports/{report_id}` | yes | Fetch one stored report with its content |
| `GET` | `/api/stats` | yes | Agent and memory statistics |
| `POST` | `/api/export` | yes | Export a stored report as Markdown, HTML or PDF |
| `GET` | `/api/exports` | yes | List exported report files |
| `GET` | `/api/exports/{filename}` | yes | Download an exported report file |

## Endpoints

### `GET /`

Returns the dashboard HTML page. The page loads its CSS and JavaScript from
`/static`, so the dashboard works with no external network access.

```bash
curl -s http://127.0.0.1:8000/ | head -5
```

### `GET /health`

Liveness probe. Always returns `200` when the process is able to serve
requests, whether or not Ollama is reachable.

```json
{"status": "ok"}
```

### `GET /ready`

Readiness probe for orchestrators. Returns `200` when the agent has a
non-empty configured model name (`bool(brain.model)`) and `503` otherwise. It
is a configuration check, not a live Ollama probe.

```json
{
  "status": "ready",
  "uptime_seconds": 128.42,
  "auth_required": true
}
```

### `GET /api/version`

```json
{
  "name": "bastron",
  "version": "1.0.1",
  "auth_required": false
}
```

The endpoint deliberately does not disclose the configured model or the Ollama
host, because it is reachable without authentication.

### `GET /api/tools`

```bash
curl -s -H "Authorization: Bearer $BASTRON_API_TOKEN" \
  http://127.0.0.1:8000/api/tools
```

```json
{
  "tools": [
    "log_analyzer",
    "nmap_parser",
    "pcap_parser",
    "vulnerability_explainer",
    "password_checker",
    "code_reviewer",
    "code_generator",
    "test_generator",
    "project_scaffold",
    "dependency_scanner",
    "sast_scanner",
    "refactor_advisor",
    "report_exporter",
    "log_monitor",
    "file_reader",
    "command_runner",
    "vector_search",
    "knowledge_index",
    "knowledge_search"
  ]
}
```

### `POST /api/chat`

Request:

```json
{"message": "explain CVE-2021-44228"}
```

Response:

```json
{"response": "Log4Shell is a remote code execution vulnerability ..."}
```

An empty or missing `message` returns `400`.

```bash
curl -s -X POST http://127.0.0.1:8000/api/chat \
  -H "Authorization: Bearer $BASTRON_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"message": "what does the SSH brute force finding mean?"}'
```

### `POST /api/analyze-log`

Accepts a multipart upload with a single `file` field. The file is analysed as
text; it is never executed. The response includes the human-readable report
plus structured `findings` and a severity `summary` whenever the analysis tool
provides them.

```bash
curl -s -X POST http://127.0.0.1:8000/api/analyze-log \
  -H "Authorization: Bearer $BASTRON_API_TOKEN" \
  -F "file=@/var/log/auth.log"
```

```json
{
  "report": "SECURITY LOG ANALYSIS REPORT\n...",
  "findings": [
    {
      "severity": "HIGH",
      "rule": "ssh-brute-force",
      "file": "(raw input)",
      "line": 1,
      "message": "SSH Brute Force: ..."
    }
  ],
  "summary": {"total": 1, "max_severity": "HIGH", "by_severity": {"HIGH": 1}}
}
```

### `POST /api/review-code`

Same multipart contract as `/api/analyze-log`. Returns the review report plus
`findings` and `summary` when the code reviewer returns structured findings.

```bash
curl -s -X POST http://127.0.0.1:8000/api/review-code \
  -H "Authorization: Bearer $BASTRON_API_TOKEN" \
  -F "file=@app.py"
```

```json
{"report": "CODE REVIEW REPORT\n...", "findings": [], "summary": {"total": 0}}
```

### Structured analysis endpoints

Each of these routes accepts the same multipart `file` upload as
`/api/analyze-log` (limit `BASTRON_MAX_UPLOAD_BYTES`) and returns `report`,
`findings` and `summary`. `POST /api/password` instead accepts JSON
`{"password": "..."}`; the value is evaluated locally, never logged, and never
stored.

| Route | File / body | Notes |
|-------|-------------|-------|
| `POST /api/refactor` | source file upload | Maintainability suggestions as findings |
| `POST /api/sast` | source file upload | Bandit/Semgrep when installed, built-in patterns otherwise; scanned in a temporary directory |
| `POST /api/deps` | dependency manifest upload (`requirements.txt`, `package.json`, lockfile) | Audited in a temporary directory |
| `POST /api/pcap` | tshark/Wireshark text export upload | Operates on text exports, not binary captures |
| `POST /api/nmap` | nmap text output upload | Port risk findings |
| `POST /api/password` | `{"password": "..."}` | Returns `rating`, `score`, `length`, `entropy`, `findings` and `report` |

```bash
curl -s -X POST http://127.0.0.1:8000/api/password \
  -H "Authorization: Bearer $BASTRON_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"password": "correct horse battery staple"}'
```

### `POST /api/cve`

Request:

```json
{"cve": "CVE-2021-44228", "live": true}
```

`live` is optional and defaults to `false`. When it is `true` (and online mode
is enabled), the agent queries the available NVD, OSV, GitHub Advisory and
CIRCL sources in addition to the local knowledge base and merges the results.
Besides the configured Ollama service used by `/api/chat`, this is the explicit
live-lookup route; `/api/chat` can route the same vulnerability tool (including
with `live`) when the model chooses it, and optional external scanners invoked
by `/api/deps` and `/api/sast` may also contact the network when those tools
are installed.

```bash
curl -s -X POST http://127.0.0.1:8000/api/cve \
  -H "Authorization: Bearer $BASTRON_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"cve": "CVE-2021-44228", "live": false}'
```

### `GET /api/reports`

| Query parameter | Default | Values |
|-----------------|---------|--------|
| `limit` | `20` | `1` to `100` |
| `offset` | `0` | any non-negative integer |
| `include_content` | `false` | `true` to include the report bodies |

```json
{
  "reports": [
    {
      "id": 1,
      "type": "log_analysis",
      "title": "Security Log Analysis Report",
      "timestamp": "2026-11-30T10:15:00"
    }
  ],
  "total": 3,
  "limit": 20,
  "offset": 0
}
```

The report bodies are omitted by default so a single request cannot return the
entire history. Use `include_content=true`, or fetch one report with
`GET /api/reports/{report_id}`, to read the content of a specific report.

Returns an empty list when memory is disabled.

### `GET /api/reports/{report_id}`

Returns one stored report including its `content`. Responds with `404` when
memory is disabled or the report does not exist.

### `GET /api/stats`

```json
{
  "model": "llama3",
  "memory_enabled": true,
  "conversation_messages": 12,
  "memory": {
    "messages": 48,
    "reports": 3,
    "notes": 1,
    "actions": 17,
    "summaries": 2,
    "db_path": "/app/data/memory.db"
  }
}
```

### `POST /api/export`

Exports a stored report. It defaults to the most recent report when
`report_id` is omitted.

| Body field | Default | Values |
|------------|---------|--------|
| `format` | `md` | `md`, `html`, `pdf` |
| `report_id` | latest | integer report id from `GET /api/reports` |
| `title` | report title or type | any string |

```bash
curl -s -X POST "http://127.0.0.1:8000/api/export" \
  -H "Authorization: Bearer $BASTRON_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"format": "pdf", "title": "Weekly Report", "report_id": 3}'
```

```json
{
  "format": "pdf",
  "filename": "log_analysis-20261229-101500.pdf",
  "size": 48211,
  "download_url": "/api/exports/log_analysis-20261229-101500.pdf"
}
```

The response contains only a safe basename and a download URL; server paths
are never exposed. The export parameters are supplied in a JSON body rather
than the query string, so they do not end up in proxy access logs. Returns
`400` when memory is disabled or the format is unsupported, and `404` when
no report or the requested report does not exist.

### `GET /api/exports`

Lists exported report files in the configured reports directory.

```json
{
  "exports": [
    {
      "name": "log_analysis-20261229-101500.pdf",
      "size": 48211,
      "modified": "2026-12-29T10:15:00",
      "download_url": "/api/exports/log_analysis-20261229-101500.pdf"
    }
  ]
}
```

### `GET /api/exports/{filename}`

Downloads one previously exported report. The API validates that the filename
is a plain basename (rejecting empty names, `.`, `..` and path separators with
`400 {"detail":"invalid filename"}`), then serves it only when the name is
returned by `ReportExporter.list_reports()`. It does not construct a path
directly from the request; unknown names return
`404 {"detail":"export not found"}`. Markdown, HTML and PDF are served with
their matching content types and a `Content-Disposition` attachment header.

## Example Session

```bash
export BASE=http://127.0.0.1:8000
export TOKEN="$(openssl rand -hex 32)"
BASTRON_API_TOKEN="$TOKEN" bastron --serve &

# Wait for the service
until curl -fsS "$BASE/health" > /dev/null; do sleep 1; done

# 1. Check the build
curl -s "$BASE/api/version"; echo

# 2. List the tools
curl -s -H "Authorization: Bearer $TOKEN" "$BASE/api/tools"; echo

# 3. Ask a question
curl -s -X POST "$BASE/api/chat" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"message": "summarise the latest security findings"}'; echo

# 4. Analyse a log file
curl -s -X POST "$BASE/api/analyze-log" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@/var/log/auth.log"; echo

# 5. Export the newest report
curl -s -X POST "$BASE/api/export" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"format": "html"}'; echo
```
