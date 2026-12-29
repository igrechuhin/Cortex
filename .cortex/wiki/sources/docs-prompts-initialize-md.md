# Initialize a project

Use `initialize` for a new project with no Memory Bank. If project memory
already exists, check the [setup guide](../getting-started.md#choose-the-right-starting-point)
before proceeding.

## Before you start

Check `cortex://structure` in the connected client. Requesting this prompt
can install a language-specific post-edit hook in `.claude/settings.json`.
Review the [prompt source](../../src/cortex/setup/prompts.py) and decide
which integrations your team wants.

## What the assistant sets up

1. Create `.cortex/memory-bank/`, `.cortex/plans/`, and `.cortex/config/`.
2. Populate the seven core files, initialize metadata, and create initial snapshots.
3. Merge the Cortex entry into `.mcp.json`. Review the suggested Serena and
   CodeGraph entries, indexing commands, and permissions before enabling them.
4. Optionally add [Synapse](setup-synapse.md) as a Git submodule for shared rules.
5. Update `.gitignore` for session data, caches, history, and backups.
   Review the post-edit checks and confirm existing settings are preserved.

## Verify the result

| File in `.cortex/memory-bank/` | What to check |
| --- | --- |
| `projectBrief.md` | Goals and scope |
| `productContext.md` | Users and problems the project addresses |
| `systemPatterns.md` | Architecture and conventions |
| `techContext.md` | Stack, constraints, and technical decisions |
| `activeContext.md` | Completed work |
| `progress.md` | Milestones and progress |
| `roadmap.md` | Upcoming work and links to plans |

Read `cortex://validation`, inspect the generated changes, then
[start your first session](../getting-started.md#start-your-first-session).
