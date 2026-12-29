# Cortex

Cortex gives AI coding assistants a shared project memory. It runs as a
[Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server and
keeps plans, decisions, and progress in Markdown files in your repository.
Once you share those files through Git, a teammate can pick up the next task
in a fresh chat, even in a different editor.

[Get started](docs/getting-started.md) · [Try the demo](docs/guides/workflows.md#run-the-workflow-demos) · [Browse the docs](docs/index.md) · [Changelog](CHANGELOG.md)

## How it works

Suppose your team is adding CSV export. One developer agrees on the columns
with the product owner. Another picks up the implementation the next day.

| Step | What the team does | What the next session can see |
| --- | --- | --- |
| **Plan** | Record the column order and acceptance criteria. | A Markdown plan linked from the roadmap. |
| **Do** | Ask the assistant to implement the export and test the column order. | Test results, remaining work, and decisions that need a person. |
| **Commit** | Review the diff and explicitly authorize a local commit. | The checked change in Git. Publishing requires separate approval. |

The assistant writes the code. Cortex supplies context, tracks workflow state,
and runs project checks. The [workflow commands](docs/guides/workflows.md)
are available through [client integrations](docs/guides/plugins.md).

## Try the demo

From a [development setup](#development), run the scripted walkthrough.

```sh
.venv/bin/python -B -m tests.workflows.walkthrough
```

Watch for `selected_plan=example`, then `scope=staged tests=yes`.
The demo also interrupts and resumes a run. It uses temporary projects,
scripted agents, and simulated Git operations. It needs no model credentials
and makes no commits. [Follow the demo output step by step](docs/guides/workflows.md#run-the-workflow-demos).

## Quick start

Use [uv](https://docs.astral.sh/uv/) with Git and Python 3.13 or newer.
For an MCP client that reads a project-level `.mcp.json`, add the following
entry and launch the server from the project root.

```json
{
  "mcpServers": {
    "cortex": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/igrechuhin/Cortex.git", "cortex"]
    }
  }
}
```

1. Reload the client. Read `cortex://structure` and check that the root
   points to the project's `.cortex/` directory.
2. Review the [setup prompts](docs/prompts/README.md) before requesting
   `initialize` for a new project or `migrate` for a legacy layout. Both
   can install an edit hook in `.claude/settings.json` when requested.
3. Ask your assistant to start a session.

> Use Cortex to summarize the project, show the next eligible task, and
> explain what might block it. Wait before making changes.

See [Getting started](docs/getting-started.md) for connection checks and
[other launch options](docs/getting-started.md#other-launch-options).

## Project files

The **Memory Bank** is a set of Markdown files in `.cortex/memory-bank/`.
Review these files alongside code changes. Check the
[storage and retrieval limits](docs/architecture.md#storage-and-retrieval-limits)
before relying on a summary or restoring an older version.

| Location | What belongs there |
| --- | --- |
| `.cortex/memory-bank/projectBrief.md` | Project goals and scope |
| `.cortex/memory-bank/roadmap.md` | Upcoming work and links to plans |
| `.cortex/memory-bank/activeContext.md` and `progress.md` | Completed work and milestones |
| `.cortex/plans/` | Plans, dependencies, and acceptance criteria |
| `.cortex/synapse/` | Shared rules and workflows, when configured |

## Key Tools

<!-- cortex-published-inventory: tools=14 resources=6 prompts-max=5 -->

The [MCP reference](docs/api/tools.md#current-published-mcp-surface-canonical)
lists **14 tools**, **6 resources**, and **5 built-in setup prompts**.
Your client may show a subset of the [inventory](docs/_generated/tool-inventory.json).
The project determines which setup prompts apply. [Connection settings](docs/api/tools.md#overview)
can also affect tool visibility.

| Task | Tools |
| --- | --- |
| Start a session and organize work | `session`, `plan`, `pipeline_handoff` |
| Read and update project memory | `manage_file`, `update_memory_bank`, `ingest` |
| Check code and documentation | `run_quality_gate`, `run_docs_gate`, `autofix` |
| Maintain history and manage context size | `memory_wal`, `compress_memory_bank` |
| Support agent workflows | `think`, `write_artifact`, `propose_framework_optimization` |

## Development

From a Cortex checkout, use `make bootstrap` (runs `bash scripts/bootstrap.sh`)
to install Python 3.13, dependencies, and missing Synapse scripts. The demo
also needs Node.js. Run `uv run cortex` for the local stdio server.

| Command | Purpose |
| --- | --- |
| `make test` | Run the regular suite in parallel |
| `make check` | Check formatting, lint, types, and tests |
| `make fix` | Apply formatting and automatic lint fixes |
| `make check-ci-parity` | Include structural checks, Markdown lint, and coverage |

See [Contributing](docs/development/contributing.md) for prerequisites and
[read-only audits](docs/guides/troubleshooting.md#mcp-unavailable-read-only-audits)
for what to check when MCP is unavailable.

## License and credits

[MIT](LICENSE) · Powered by [Enlighter](https://enlightby.ai) and
[Hyperskill](https://hyperskill.org). Inspired by the
[Memory Bank pattern](https://docs.cline.bot/improving-your-prompting-skills/cline-memory-bank).
