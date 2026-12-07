# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [1.0.0] — 2026-12-07

### Added
- **Core Architecture**: Local-first security and engineering toolkit with LLM orchestration via Ollama
- **Interactive CLI**: Rich terminal interface with readline support, command completion, and structured help
- **Core Lifecycle Commands**: `init`, `up`, `status`, `down`, `clean` — standard industry patterns
- **Diagnostics & Maintenance**: `doctor`, `audit`, `check`, `update` — health checks and self-maintenance
- **Security Analysis**: Log threat detection (`analyze`), nmap parsing (`nmap`), PCAP analysis (`pcap`), vulnerability explanation (`vuln`, `cve`), password strength checking (`passcheck`), log monitoring (`monitor`)
- **Live Vulnerability Data**: Multi-source CVE lookups (NVD, OSV, GitHub Advisory, CIRCL) with intelligent caching, rate limiting, and LLM summarization (`--llm`)
- **Development Tools**: Code review (`review`), refactoring advice (`refactor`), code generation (`generate`), test generation (`tests`), project scaffolding (`scaffold`), dependency auditing (`deps`), SAST scanning (`sast`)
- **Knowledge Management**: Project indexing (`index`), semantic search (`ask`, `recall`), vector memory (`remember`), report export (`export`)
- **System Operations**: Safe file reading (`read`), whitelisted command execution (`run`), local web dashboard (`serve`)
- **Model Routing**: Per-task model assignment (default, code, security, fast, summarize, vision) via local config
- **Persistence**: SQLite-backed memory (messages, reports, notes, actions, summaries), vector memory with FAISS/ChromaDB/builtin fallbacks
- **Packaging**: Debian (.deb), RPM (.rpm), and container (ghcr.io) distributions with systemd units and shell completions
- **Security Hardening**: Approval gates with HMAC-signed tokens, command whitelist, sensitive path protection, CSP headers, rate limiting, bearer-token auth

### Security
- Command execution restricted to explicit whitelist with shell metacharacter blocking
- Sensitive commands and paths require explicit human confirmation via signed approval tokens
- Model cannot self-approve: privileged parameters stripped from all model-issued tool calls
- Knowledge-base content fenced, marked untrusted, and sanitized to prevent prompt injection
- Dashboard: CSP, security headers, rate limiting, constant-time token comparison, no root bind without token
- Audit trail records every tool invocation with redacted parameters and approval state

---

## Versioning Policy

This project follows [Semantic Versioning 2.0.0](https://semver.org/):

| Version | Meaning |
|---------|---------|
| **MAJOR** | Incompatible API/CLI changes, breaking changes |
| **MINOR** | Backward-compatible new functionality |
| **PATCH** | Backward-compatible bug fixes |

**Release Cadence:**
- Patch releases: As needed for bug/security fixes
- Minor releases: Quarterly or when meaningful feature set completes
- Major releases: When breaking changes are unavoidable (30-day advance notice)

**Support Policy:**
| Series | Support | Security Fixes |
|--------|---------|----------------|
| Latest minor | Full | Yes |
| Previous minor | Maintenance | Critical only (3 months) |
| Older | End of life | No |

**Release Artifacts:**
- Source archives (GitHub-generated)
- Multi-arch container images (ghcr.io/divyanshakya966/bastron)
- Debian packages (.deb) and RPM packages (.rpm)
- SPDX SBOMs and cosign signatures
- Build provenance attestations