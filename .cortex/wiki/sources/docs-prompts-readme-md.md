# Setup prompts

Cortex publishes five built-in setup prompts. Your client lists the ones
that apply to the current project. Shared [Synapse](setup-synapse.md)
prompts and plugin commands are separate.

| Prompt | When it appears | Purpose |
| --- | --- | --- |
| [`initialize`](initialize.md) | No initialized Memory Bank, configured structure, or pending migration | Create project files and configure the client |
| [`migrate`](migrate.md) | A legacy Memory Bank is detected | Move existing files into the current layout |
| [`setup_synapse`](setup-synapse.md) | Always | Connect shared rules and workflows |
| `setup_codegraph` | The Memory Bank is initialized and CodeGraph is absent from `.mcp.json` | Configure optional code search |
| `populate_tiktoken_cache` | The tokenizer cache is missing | Prepare the local encoding cache |

## Before requesting a prompt

Check the project root with `cortex://structure`. Requesting `initialize`
or `migrate` can install a post-edit hook in `.claude/settings.json` for a
supported language. Review configuration changes and any optional external
integrations with your team.

The prompt gives the assistant instructions. Verify the actual files and
the result of `session()` after setup. Use `cortex://validation` to check
documentation consistency.

## After setup

- [Start a session](../getting-started.md#start-your-first-session) to recover project context.
- [Preview a workflow](../guides/workflows.md#preview-the-plan) to see which task would run.
- [Check the published interface](../api/tools.md#current-published-mcp-surface-canonical) before writing an integration.
