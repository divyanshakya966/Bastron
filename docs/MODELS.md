# Local Model Configuration

## Table of Contents

- [Why Per-Task Models](#why-per-task-models)
- [The Local Configuration File](#the-local-configuration-file)
- [Model Roles](#model-roles)
- [Choosing Models](#choosing-models)
- [Checking What You Have](#checking-what-you-have)
- [Configuring for Other Users](#configuring-for-other-users)
- [Precedence](#precedence)
- [Task Assignment](#task-assignment)
- [Model Requirements](#model-requirements)
- [Troubleshooting](#troubleshooting)

---

## Why Per-Task Models

A single model rarely does everything well. Code review benefits from a model
trained on code, while a security summary benefits from a model with a large
context window and a security-tuned vocabulary. Routing the work is also a
latency and memory decision: a large model for every keystroke is wasteful.

Bastron therefore resolves a model per task role. The routing table lives in
a local configuration file that is excluded from version control, so your
choices, and any token you keep beside them, never reach the repository.

## The Local Configuration File

Copy the template and edit it (project-local), or create the canonical
per-user file with `init` inside an interactive session:

```bash
cp config.example.json config.local.json
```

`config.local.json` is git-ignored. The canonical per-user file is
`~/.config/bastron/config.json` (mode `0600`); a legacy
`~/.config/bastron/config.local.json` is also still read and is migrated by
`init`. Files are searched in this order:

| Order | Path | Use |
|-------|------|-----|
| 1 | the path in `BASTRON_CONFIG_FILE` (or an explicit API path) | an explicit override |
| 2 | `<project>/config.local.json` | per-checkout settings (only when running from a source checkout) |
| 3 | `<cwd>/config.local.json` | current-directory settings |
| 4 | `~/.config/bastron/config.json` | per-user settings for every checkout |
| 5 | `~/.config/bastron/config.local.json` | legacy per-user settings |
| 6 | `~/.bastron/config.json` | legacy per-user settings |

A key that starts with `_` is treated as a comment and ignored. Any other
unknown key is reported in the log and skipped, so a typo never stops the
agent from starting.

### File format

```json
{
  "_comment": "Personal settings. This file is git-ignored.",
  "model": "qwen3:4b",
  "models": {
    "default": "qwen3:4b",
    "code": "qwen2.5-coder:7b",
    "security": "qwen3:4b",
    "fast": "qwen3:1.7b",
    "summarize": "qwen3:1.7b",
    "vision": "Qwen3.5-4B-Qwensploit:latest"
  },
  "ollama_host": "http://localhost:11434"
}
```

Every key is optional. The file accepts the same settings as the environment
plus the `models` mapping:

| Key | Type | Meaning |
|-----|------|---------|
| `model` | string | The primary model, used when a role has no entry |
| `models` | object | Role to model mapping |
| `ollama_host` | string | Base URL of the Ollama server |
| `api_token` | string | Bearer token for the dashboard API |
| `data_dir` | string | Directory for the database, vector index and dashboard state |
| `reports_dir` | string | Directory for exported reports |
| `cors_origins` | array | Allowed cross-origin list |
| `max_upload_bytes` | integer | Upload size limit |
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

## Model Roles

| Role | Used for | Falls back to |
|------|----------|---------------|
| `default` | Chat, tool selection, general answers | the primary `model` |
| `code` | Code review, refactoring advice, code and test generation | `default` |
| `security` | Explaining the result of a security tool | `default` |
| `fast` | Short, latency-sensitive work | `default` |
| `summarize` | Compressing long conversations | `default` |
| `vision` | Image and screenshot analysis | `default` |

The role that explains a tool result is chosen from the tool itself, not from
the wording of the request. `log_analyzer`, `nmap_parser`, `pcap_parser`,
`vulnerability_explainer`, `password_checker`, `dependency_scanner` and
`sast_scanner` use `security`. `code_reviewer`, `refactor_advisor`,
`code_generator`, `test_generator` and `project_scaffold` use `code`.
Everything else uses `default`.

The `fast` role is not used automatically. It is available for you to assign
and to select from a script, for example when you want a small model for a
quick lookup.

## Choosing Models

The most important property is not benchmark performance. It is **whether the
model emits a tool call in the format the agent expects**.

The agent asks for:

```json
{"tool": "<tool_name>", "params": {"<parameter>": "<value>"}}
```

A model that answers in prose instead will still work, because every tool can
also be run directly from the command line, but the conversation loses its
automation.

### What to look for

| Property | Why it matters |
|----------|----------------|
| Tool calling in the `tools` capability list | Strong signal that the model can drive the agent |
| Instruction following | The model must follow the JSON contract in the system prompt |
| Context length | Longer logs and code files are handled better with a larger window |
| Parameter count | Usually correlates with reliability above 3B parameters |
| Reasoning support | Useful for code review, but the reasoning tokens consume the output budget |

### Measuring your own models

Run the same check against every model you have. The agent's own prompt is
used, so the result reflects real behaviour:

```bash
for model in $(ollama list | tail -n +2 | awk '{print $1}'); do
  echo "=== $model ==="
  ollama run "$model" "Reply with only this JSON and nothing else:
  {\"tool\": \"log_analyzer\", \"params\": {\"file_path\": \"/var/log/auth.log\"}}"
done
```

A model that returns the JSON unchanged is following the contract. A model
that explains what it would do is answering in prose.

### A measured example

The following table was produced on one machine by sending four realistic
requests to each model with the agent's system prompt and counting the
correct tool call. It is an example of how to run the evaluation, not a
universal ranking.

| Model | Tool calls chosen correctly | Notes |
|-------|----------------------------|-------|
| `qwen3:4b` | 8 of 8 | Large context, reasoning support |
| `qwen3:1.7b` | 8 of 8 | Small and fast |
| `qwen2.5-coder:7b` | 7 of 8 | Best for code tasks |
| `qwen2.5-coder-7b-lite:latest` | 7 of 8 | Faster code model |
| `llama3.2:3b` | 5 of 8 | Weaker tool selection |
| A base model without tool support | 0 of 8 | Answers in prose |

### A note on security facts

Small models frequently misidentify a CVE. In one measurement, only two of
five models correctly named the affected component of `CVE-2021-44228`, and
one confidently described it as an SMB vulnerability. This is why the agent
instructs the model never to state vulnerability details from memory and
always to call `vulnerability_explainer`, which answers from a curated
knowledge base or from live lookups against NVD, OSV, GitHub Advisory and
CIRCL.

Do not route factual security questions to a model you have not checked.

## Checking What You Have

```bash
bastron --list-models
```

```text
Ollama host: http://localhost:11434

MODEL                                   PARAMS     SIZE  CONTEXT   CAPABILITIES
qwen3:4b                                  4.0B   2.33 GB  262144    completion,tools,thinking
qwen2.5-coder:7b                         7.6B   4.36 GB  32768     completion,tools,insert
Qwen3.5-4B-Qwensploit:latest             4.21B  3.15 GB  262144    completion,vision,tools,thinking

Configured routing:
 * default    qwen3:4b
   code       qwen2.5-coder:7b
   security   qwen3:4b
   fast       qwen3:1.7b
   summarize  qwen3:1.7b
   vision     Qwen3.5-4B-Qwensploit:latest
```

Inside an interactive session the same information is available:

```text
models        Show the model routing and the models installed locally
model <name>  Switch the default model for this session
```

And the resolved configuration, with secrets masked:

```bash
bastron --show-config
```

## Configuring for Other Users

The steps for a new user are:

1. Install Ollama and pull at least one model that supports tool calling.

   ```bash
   ollama pull qwen3:4b
   ollama pull qwen2.5-coder:7b
   ```

2. Copy the template.

   ```bash
   cp config.example.json config.local.json
   ```

3. Run the discovery command and pick a model for each role.

   ```bash
   bastron --list-models
   ```

4. Edit `config.local.json` and set the `models` mapping.

5. Verify.

   ```bash
   bastron --show-config
   printf 'models\nexit\n' | bastron
   ```

A minimal file that works for most people:

```json
{
  "model": "<your best general model>",
  "models": {
    "default": "<your best general model>",
    "code": "<your best code model>"
  }
}
```

Users who prefer not to keep a file can set the same values in the
environment:

```bash
export BASTRON_MODEL=qwen3:4b
export BASTRON_MODEL_ROLE="code=qwen2.5-coder:7b,security=qwen3:4b,fast=qwen3:1.7b"
```

## Precedence

From lowest to highest:

1. Built-in defaults
2. The local configuration file
3. Environment variables, including `BASTRON_MODEL_ROLE`
4. Command-line flags

`BASTRON_MODEL_ROLE` accepts a comma-separated list of `role=model` pairs and
overrides only the roles it names:

```bash
export BASTRON_MODEL_ROLE="code=qwen2.5-coder:7b-lite"
```

## Task Assignment

To use a specific model for a specific job without changing the defaults, set
the role you need for that run:

```bash
# Use the code model for this one-off review
BASTRON_MODEL_ROLE="default=qwen2.5-coder:7b" bastron --review-code app.py
```

To run the whole session on another model:

```bash
bastron --model qwen2.5-coder:7b
```

Inside an interactive session:

```text
model qwen2.5-coder:7b
```

## Model Requirements

| Task | Minimum capability |
|------|--------------------|
| Natural-language routing | Tool calling, instruction following |
| Code review and generation | Tool calling, code training, 32k context |
| Long log or file analysis | 64k or more context |
| Image analysis | A model with the `vision` capability |
| One-shot CLI commands | None, except that `--cve --llm` explicitly calls the local model |

Models without tool support still work for one-shot commands, because those
paths do not contact Ollama except for the explicit `--cve --llm` option.
`--cve --live` without `--llm` fetches live vulnerability data over HTTP and
does not call the model.

## Troubleshooting

| Symptom | Cause | Action |
|---------|-------|--------|
| `Ollama not reachable` | The server is not running, or `ollama_host` is wrong | Start Ollama, or set `ollama_host` in the config file |
| `Model 'x' not found` | The model is not pulled | `ollama pull x` |
| The agent answers in prose instead of using a tool | The model does not follow the JSON contract | Use a model with tool support, or run the tool directly from the CLI |
| The answer is empty | A reasoning model consumed the whole output budget | The agent retries automatically; raise the model's context or use a faster one |
| `ignoring unknown configuration key` | A typo in the config file | Correct the key name; the valid list is in this document |
| The config file is not picked up | Wrong path | Check `bastron --show-config`, which prints the file it used |
| A role resolves to the wrong model | The role is absent from the mapping | Add the role, or set `default` so the fallback is explicit |
