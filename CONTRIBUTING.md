# Contributing to Bastron

Thank you for your interest in contributing. This document describes the
development environment, the standards the code must meet, and the review
process.

## Table of Contents

- [Getting Started](#getting-started)
- [Development Environment](#development-environment)
- [Running the Checks](#running-the-checks)
- [Code Standards](#code-standards)
- [Security Rules](#security-rules)
- [Adding a Tool](#adding-a-tool)
- [Adding an HTTP Route](#adding-an-http-route)
- [Commit Messages](#commit-messages)
- [Pull Request Checklist](#pull-request-checklist)
- [Review Process](#review-process)
- [Reporting Bugs](#reporting-bugs)
- [Suggesting Features](#suggesting-features)
- [Security Issues](#security-issues)
- [License](#license)

---

## Getting Started

```bash
git clone https://github.com/divyanshakya966/Bastron.git
cd Bastron
git checkout -b feature/your-feature-name
```

## Development Environment

```bash
python3 -m venv venv
source venv/bin/activate            # Windows: venv\Scripts\activate
pip install --upgrade pip
pip install -e ".[dev,web]"

pre-commit install
```

`pyproject.toml` is the single source of dependency truth. The extras are
`web` (dashboard), `sast` (Bandit and Semgrep), `audit` (pip-audit),
`vector` (faiss-cpu; ChromaDB is detected if installed but is not listed in an
extra), `dev` (test and lint tooling) and `all` (`web`, `sast` and `audit`;
it does not include `vector` or `dev`).

Python 3.10 or newer is required. CI runs the test suite on Ubuntu with Python
3.10, 3.11, 3.12, 3.13 and 3.15, and on macOS and Windows with Python 3.12.

## Running the Checks

```bash
pytest tests/ -v                                        # tests
pytest tests/ --cov=src/bastron --cov-report=term-missing
pytest tests/ --cov=src/bastron --cov-fail-under=65   # the CI gate
ruff check .                                            # lint
black --check --line-length 120 src tests main.py        # format
mypy                                                   # type check
pre-commit run --all-files
```

All of these checks must pass before a pull request is merged. CI installs
`ruff`, `mypy` and `black` explicitly and runs the same checks plus security
scans, package builds, a container build and an end-to-end smoke test.
`pre-commit` is not included in the `dev` extra; install it separately if you
want to run the hooks locally.

## Code Standards

- PEP 8 with a maximum line length of 120 characters.
- Type hints on every public function signature.
- Docstrings on every public class and function. They state what the function
  does, not how it works.
- Descriptive names. Avoid single-letter names outside short loops.
- No inline comments restating the code. Explain *why* in the docstring or in
  the commit message, not what the next line does.
- No decorative emoji in source, output strings or documentation. The
  functional status icons `✅ ❌ ⚠ ⚪ 🔴 🟠 🟡 🟢 🔵 🚨 ℹ` and the structural
  arrows `→ ↔ ▼` are acceptable where they convey state.
- New behaviour needs a test. Bug fixes need a test that fails before the fix.
- Update the documentation in the same pull request. The documents in `docs/`
  describe current behaviour, so a behavioural change without a documentation
  update is incomplete.

## Security Rules

These are non-negotiable. A pull request that violates them will not be
merged.

- **Never** add raw shell execution, `eval()`, `exec()` or `pickle` on
  untrusted input.
- **Never** execute, import or compile content produced by the model.
- Every new capability goes through the tool dispatch table in
  `src/bastron/agent/tools.py`. A tool that is not in `_dispatch` cannot be selected.
- Validate and size-limit every input that crosses a trust boundary: HTTP
  uploads, file paths, pasted output and model arguments.
- Add unit tests for security-sensitive code, including the rejection paths.
- Never log secrets, tokens or raw sensitive file contents.
- Never commit credentials, tokens, private keys or real incident data. The
  secret scanner will block the pull request if you do.
- Prefer dependency-free implementations for core features so the agent keeps
  working in air-gapped environments.

## Adding a Tool

1. Implement the analysis logic in `src/bastron/security/`, `src/bastron/dev/` or `src/bastron/agent/`.
2. Write a class with a clear public method.
3. Register the instance in `ToolController.__init__` in `src/bastron/agent/tools.py`.
4. Add the dispatch entry in `ToolController._dispatch`.
5. Add the tool to `REPORT_TOOLS` in `src/bastron/agent/brain.py` if it returns a report.
6. Add a CLI shortcut in `src/bastron/ui/cli.py`.
7. Add tests in `tests/`.
8. Update the command table in `README.md` and the relevant document in
   `docs/`.

The tool list sent to the model is generated from the dispatch table, so no
system prompt change is needed.

## Adding an HTTP Route

1. Add the handler in `create_app()` in `src/bastron/web/app.py`.
2. Attach `Depends(require_auth)` and `Depends(enforce_rate_limit)` to every
   route that touches agent state or accepts input.
3. Return JSON for API routes. Only the dashboard page returns HTML.
4. Enforce a size limit on uploads.
5. Raise `HTTPException` with a clear message rather than returning a raw
   exception.
6. Add a test in `tests/test_config_and_hardening.py` or
   `tests/test_cli_and_web.py`.
7. Update `docs/API.md`.

## Commit Messages

Use the conventional commit format:

```text
feat: add CVE live API lookup
fix: handle empty log files gracefully
docs: update README with new commands
test: add tests for the nmap parser
refactor: simplify tool dispatch logic
build: update the container base image
ci: add the dependency review workflow
```

Keep the subject line under 72 characters and in the imperative mood. Explain
the motivation in the body when the reason is not obvious from the diff.

## Pull Request Checklist

- [ ] The change is described in the pull request, with the reason, not only the implementation.
- [ ] Tests cover the new behaviour and the failure paths.
- [ ] `pytest`, `ruff check .`, `black --check`, `mypy` and `pre-commit run --all-files` pass.
- [ ] Coverage does not fall below 65 percent.
- [ ] Documentation in `README.md` and `docs/` is updated.
- [ ] User-visible changes are recorded in `CHANGELOG.md` under the current release section.
- [ ] No secrets, tokens or real incident data are included.

## Review Process

- Every pull request requires at least one approving review.
- Changes to `src/bastron/agent/system_tools.py`, `src/bastron/security/`, the workflows or the
  `Dockerfile` require review from a code owner, as configured in
  `.github/CODEOWNERS`.
- Branch protection should require the `CI`, `Security` and `CodeQL` checks to
  pass.
- Discussion happens in the pull request. Keep the conversation attached to the
  change.

## Reporting Bugs

Open an issue with:

- A clear description of the problem and its impact
- Steps to reproduce
- Expected versus actual behaviour
- The output of `bastron --version`
- Your operating system, Python version and Ollama model
- Relevant log output, with sensitive values removed

## Suggesting Features

Open an issue labelled `enhancement` with the problem you are trying to solve,
the use case, and any constraints you are working under. Describe the outcome
you want rather than the implementation.

## Security Issues

Do not open a public issue. Follow the process in [SECURITY.md](SECURITY.md).

## License

By contributing you agree that your contributions are licensed under the MIT
License.
