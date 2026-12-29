# Cortex documentation

Cortex keeps project memory in Markdown and exposes it to coding assistants
through the Model Context Protocol (MCP). Start with the [project overview](../README.md)
or choose a task below.

## Use Cortex

| I want to… | Start here |
| --- | --- |
| See a plan move from selection to a local commit | [Run the workflow demo](guides/workflows.md#run-the-workflow-demos) |
| Connect an assistant to a repository | [Getting started](getting-started.md) |
| Create or migrate a Memory Bank | [Setup prompts](prompts/README.md) and [migration guide](guides/migration.md) |
| Install client workflows | [Plugin guide](guides/plugins.md) |
| Review a decision or resume interrupted work | [Workflow guide](guides/workflows.md) |
| Understand which tests will run | [Code quality](guides/code-quality.md) |
| Diagnose startup and connection issues | [Troubleshooting](guides/troubleshooting.md) |

## Integrate or contribute

- [MCP reference](api/tools.md#current-published-mcp-surface-canonical) lists
  the published tools, resources, and prompts. Use the
  [JSON inventory](_generated/tool-inventory.json) for automation.
- [Architecture](architecture.md) explains how requests reach project storage.
- [Configuration](guides/configuration.md) describes project settings.
- [Contributing](development/contributing.md), [testing](development/testing.md),
  and [releasing](development/releasing.md) cover development.
- [Changelog](../CHANGELOG.md) records release changes.
  [Report a problem](https://github.com/igrechuhin/Cortex/issues) with the
  steps to reproduce it and redacted logs.
