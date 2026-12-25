# Cortex - AI Memory & Context Management Server

Powered by [Enlighter](https://enlightby.ai) and [Hyperskill](https://hyperskill.org).

[![smithery badge](https://smithery.ai/badge/@igrechuhin/cortex)](https://smithery.ai/server/@igrechuhin/cortex)

[![Cortex MCP server](https://glama.ai/mcp/servers/@igrechuhin/cortex/badge)](https://glama.ai/mcp/servers/@igrechuhin/cortex)

## What it's for

Cortex is an MCP server that helps build and maintain a project Memory Bank so AI assistants always have up-to-date context, plans, and rules.
It follows the [Memory Bank pattern](https://docs.cline.bot/improving-your-prompting-skills/cline-memory-bank) and keeps your `.cortex/` files (roadmap, activeContext, progress, rules) in sync so agents can reliably run a **plan → do → commit** loop instead of ad-hoc edits.
Use Cortex when you want reproducible, high-quality AI-driven development that survives restarts, editor changes, and long-running projects.

## How to use it

1. **Install prerequisites**: Python 3.13+ and the Rust-based `rumdl` Markdown linter (installed via the Python dev environment; see [Prerequisites](#prerequisites)).
2. **Run the server**: Add the config snippet from [Running the Server](#running-the-server) to your `mcp.json` (most users pick **uvx**).
3. **Start with the plan → do → commit loop** (see below).
   In your IDE/assistant, ask the agent to orchestrate these commands:
   - Start a session (get an orientation brief)
   - Load task-specific context
   - Follow the **plan → do → commit** loop

For new projects, use the **initialize** prompt to create the Memory Bank and `.cortex/` structure.

### Plan → do → commit

[Run the workflow demos](docs/guides/workflows.md#run-the-workflow-demos)
to preview decisions, compare recovery options and check which tests Cortex
would run. The examples use a temporary project and simulated agents.

| Step | What happens |
|------|--------------|
| **Plan** | Create or refine plans in `.cortex/plans/` and register them in `roadmap.md`. |
| **Do** | Apply the next eligible roadmap step with tests and quality checks. |
| **Commit** | Verify the authorized scope and create a local commit. Publishing requires separate approval. |

See [docs/prompts](docs/prompts/README.md) for setup/migration prompt details.

If Cortex MCP cannot be reached in your environment, you can still do a **read-only audit** of the repo under the boundaries in [AGENTS.md](AGENTS.md) (**MCP unavailable: read-only audit fallback**) and the runbook [MCP unavailable: read-only audits](docs/guides/troubleshooting.md#mcp-unavailable-read-only-audits).

## Features

- **Memory Bank** — structured project context that persists across sessions
- **Session & Context** — orientation briefs, token-budgeted context loading, end-of-session compaction
- **Validation & Quality** — schema validation, lint/format/type auto-fix, pre-commit checks
- **Plans & Roadmap** — plan lifecycle management tied to a roadmap
- **DRY Linking** — transclusion engine to embed content without duplication
- **Shared Rules (Synapse)** — cross-project rule and prompt sharing via Git submodule
- **Refactoring** — pattern analysis, suggestions, safe execution with rollback
- **Token Optimization** — context summarization and relevance scoring

## Recent changes

### 2026-10-05

- Reviews, analyses, and queries now use canonical directories directly under
  `.cortex/`, shared by filing, search, and recent/deep context retrieval.
  Architectural findings retain their memory-bank destination.
- Added preview-first, digest-approved `manage_file(operation="migrate_artifacts")`
  relocation with reference/index preservation, recoverable byte preimages,
  immutable historical provenance, and unchanged wiki-mirror allocation rules.
  See the [migration guide](docs/guides/migration.md#relocating-misplaced-reports).

## Prerequisites

- **Python 3.13+**
- **rumdl** — Markdown linter/formatter installed into the Python environment (for example via `uv sync --extra dev`, which adds the `rumdl` CLI to `.venv/bin/rumdl`)

## Running the Server

### With uvx (recommended)

```json
{
  "mcpServers": {
    "cortex": {
      "command": "uvx",
      "args": [
        "--from",
        "git+https://github.com/igrechuhin/Cortex.git",
        "cortex"
      ]
    }
  }
}
```

**First run / IDE timeouts:** `uvx --from git+…` must resolve GitHub `HEAD`, download dependencies, and build the package into uv’s cache. That can take minutes on a cold machine or right after `uv cache clean`. Some MCP clients time out during the first Initialize if the server is not ready yet. **Pre-warm once in a terminal** (same command you use in `mcp.json`), then start or reload the MCP client:

```bash
uvx --from git+https://github.com/igrechuhin/Cortex.git cortex --help
```

Details: [Getting started — Stable MCP setup](docs/getting-started.md#stable-mcp-setup-recommended), [Troubleshooting — uvx cold start](docs/guides/troubleshooting.md#issue-uvx-cold-start-mcp-timeout).

**Project-level vs global config:** Place the snippet in your project's `.mcp.json` rather than in the global client config. Project-level config lets Cortex resolve the correct workspace root immediately. A global config makes your client launch Cortex with CWD set to the home directory; Cortex falls back to a heuristic root-finder that can pick up stale `.cortex/` state left in `~/` and show spurious setup prompts.

### With Smithery

```json
{
  "mcpServers": {
    "cortex": {
      "command": "npx",
      "args": [
        "-y",
        "@smithery/cli@latest",
        "run",
        "@igrechuhin/cortex",
        "--key",
        "your_smithery_key"
      ]
    }
  }
}
```

### With Docker

```json
{
  "mcpServers": {
    "cortex": {
      "command": "docker",
      "args": [
        "run",
        "-i",
        "--rm",
        "19283744/cortex:latest"
      ]
    }
  }
}
```

### Manually

Clone the repository, then:

```bash
bash scripts/bootstrap.sh
```

Optionally initialize the Synapse submodule for shared rules:

```bash
git submodule update --init --recursive
```

Add to your `mcp.json`:

```json
{
  "mcpServers": {
    "cortex": {
      "command": "uv",
      "args": ["run", "cortex"]
    }
  }
}
```

## Developer commands

For local development, use these Make targets (after running `bash scripts/bootstrap.sh` once to create the virtualenv and install dependencies):

- **Dependency setup / connectivity triage**: If `uv sync` or installs fail (proxy, SSL, or registry access), use [Dependency and network verification](docs/guides/troubleshooting.md#dependency-and-network-verification) to separate environment setup failures from actual test failures.
- **`make preflight`**: Probe PyPI or `UV_INDEX_URL` before `uv sync` when triaging connectivity; see [Dependency and network verification](docs/guides/troubleshooting.md#dependency-and-network-verification).
- **`make bootstrap`**: Run `scripts/bootstrap.sh` to create or update the `.venv` and install all dependencies.
- **`make check`**: Non-mutating local gate: verify Black on `src/` and `tests/`, Ruff lint, Pyright, then the fast test suite. Does not rewrite files; use `make fix` when checks fail for formatting or auto-fixable lint.
- **`make fix`**: Apply Black, Ruff import sorting (`I`), and Ruff `--fix` on `src/` and `tests/` (mutating).
- **`make check-ci-parity`**: Run a broader subset of the GitHub Actions [Code Quality](.github/workflows/quality.yml) workflow via `uv run` (synapse format/lint scripts, type checks, file/function limits, rumdl, pytest with coverage). Requires `uv` on your `PATH`. Still **not** identical to CI: spell check (`cspell`), the eval suite, Codecov, and health-check upload steps run only in Actions—see [Troubleshooting — Local make check vs CI](docs/guides/troubleshooting.md#local-make-check-vs-ci-parity).
- **`make test`**: Run the default suite in parallel (`-n auto`), skip `@pytest.mark.slow`, no coverage (timeouts). Use `make check-ci-parity` for the full pytest+coverage command that matches CI.
- **`make test-full`**: Run the full test suite (including slower tests) with a longer timeout.
- **`make commit-check`**: Run the same checks as `make check` before using `/cortex/commit` for the full commit pipeline. With Cortex MCP connected, Phase A / Step 12 use the zero-arg tools documented in [docs/api/tools.md](docs/api/tools.md#commit-and-quality-pipeline-zero-arg-mcp-tools).

For Swift Package Manager projects, the native quality gate runs the complete
suite with `swift test --enable-code-coverage --no-parallel`. Test cases are
scheduled serially; concurrent tasks and task groups inside each test remain
concurrent. This native adapter invokes Swift directly, not the Synapse test
script, and records the same arguments in its test transcript.

## Key Tools

<!-- cortex-published-inventory: tools=14 resources=6 prompts-max=4 -->

Cortex exposes **14 MCP tools**, **6 static `cortex://` resources**, and **up to 4 setup prompts** (one always-on plus up to three configuration-dependent). Machine-readable inventory: [docs/_generated/tool-inventory.json](docs/_generated/tool-inventory.json) (must match `cortex.discovery.published_inventory`; CI enforces parity).

Published tools (canonical `TOOL_CATEGORIES` order — see [docs/api/tools.md](docs/api/tools.md#current-published-mcp-surface-canonical)):

| Tool | Purpose |
| ---- | ------- |
| `manage_file()` | Memory bank read/write (zero-arg reads activeContext.md) |
| `plan()` | Plan create/list/get/complete/register/archive_completed |
| `update_memory_bank()` | Roadmap/progress/activeContext mutations |
| `session()` | Session start, orientation, compact |
| `run_quality_gate()` | Phase A quality checks and Step 12 final gate (zero-arg) |
| `autofix()` | Auto-fix lint/format/types/markdown (zero-arg) |
| `think()` | Reasoning scratchpad |
| `ingest()` | Stage raw external sources under memory-bank for `/cortex/ingest` |
| `run_docs_gate()` | Phase B docs validation (zero-arg) |
| `pipeline_handoff()` | Inter-phase state exchange (init/write/read/clear) |
| `write_artifact()` | Allowlisted skill JSON and Synapse rule artifact writes |
| `compress_memory_bank()` | Compress project CLAUDE.md and memory-bank markdown to reduce session tokens |
| `memory_wal()` | Memory-bank WAL read, anomaly hints, snapshot/restore |
| `propose_framework_optimization()` | Draft/self-test a Synapse prompt/rule change in an isolated, always-removed worktree |

Read-only discovery uses **resources** (not in this table): `cortex://health/connection`, `cortex://structure`, `cortex://context`, `cortex://rules`, `cortex://validation`, `cortex://analysis`. Quick “do not” guidance: [AGENTS.md](AGENTS.md) quick reference.

## Prompts

Prompts are for setup and migration; for daily work use **plan → do → commit** tools.

| Situation | Prompt |
|-----------|--------|
| New project, no Memory Bank | `initialize` |
| Legacy Memory Bank under `memory-bank/` or `.memory-bank/` | `migrate` |
| Share rules across projects | `setup_synapse` |
| tiktoken cache missing (local encoding cache setup) | `populate_tiktoken_cache` |

Full prompt list: [docs/prompts](docs/prompts/README.md)

## Memory Bank Structure

The Memory Bank lives under `.cortex/` and works with any editor, LLM, or agent.

- `.cortex/memory-bank/` — core files: projectBrief, productContext, activeContext, systemPatterns, techContext, progress, roadmap
- `.cortex/plans/` — development plans linked to the roadmap
- `.cortex/synapse/` — shared rules and prompts (Git submodule)
- `.cortex/config/`, `.cortex/history/`, `.cortex/index.json` — configuration, history, and metadata

Legacy layouts are migrated by the `migrate` prompt; see [Getting started](docs/getting-started.md).

## Limitations

- Token counts are tiktoken-based; when tiktoken is unavailable offline, a character-count heuristic (~1 token per 4 characters) is used. It tracks English prose closely but **under-counts** source code (~0.6x), Cyrillic (~0.7x), CJK (~0.3x) and emoji (~0.1x), so budgets enforced on such content while offline can overflow.
- Memory-bank summarization never rewrites what it keeps: under the default `extract_key_sections` strategy kept sections are replayed verbatim and dropped sections are disclosed by name or count. It is not lossless — whole sections are removed to meet the budget — and it may miss its target reduction rather than rewrite content. The `compress_verbose` and `headers_only` strategies additionally rewrite lines, elide code blocks and keep partial bodies, so a path, error string or constraint can disappear mid-section. Prefer the default when content must survive intact.
- AS-OF reconstruction is unavailable for WAL entries whose reverse delta was pruned or dropped by compaction; those historical versions cannot be recovered.
- BM25 relevance (`retrieval/bm25.py`) computes IDF over the per-call candidate corpus only — there is no global index, so scores are not comparable across calls.
- The Memory Bank format is deliberately editor/LLM/agent-agnostic; Cortex does not attempt semantic understanding beyond retrieval and summarization heuristics.

## Documentation

- [Getting started](docs/getting-started.md)
- [MCP Tools API](docs/api/tools.md)
- [Prompts](docs/prompts/README.md)
- [Troubleshooting](docs/guides/troubleshooting.md)
- [Advanced tool use](docs/guides/advanced-tool-use.md)
