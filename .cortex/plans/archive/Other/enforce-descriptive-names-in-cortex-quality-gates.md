---
title: "Enforce descriptive names in Cortex quality gates"
component: "quality-gates"
work_type: fix
status: DONE
priority: High
created: 2026-12-01
depends_on: []
execution: agent
---

## Goal

Prevent newly introduced or renamed identifiers and files from carrying internal tracking codes in Cortex quality workflows, and require a concrete review check for whether each new name describes its domain role.

## Context

A TradeWing change introduced the Swift types `TW05PhotosSource` and `TW05PhotosBrokerArchive`. The `TW05` prefix represented a plan item. The user requested descriptive names for all new or renamed identifiers and filenames, with legitimate domain designations, external compatibility contracts, real schema versions, and tickers preserved. TradeWing is repairing its own names in a separate chat.

## Scope

**in_scope**

- Add a mandatory shared naming standard for identifiers and filenames across languages.
- Reject newly introduced or renamed, high-confidence tracking-code names in a shared quality gate before acceptance.
- Require reviewers to verify that names communicate domain roles and to record the justification for necessary compatibility or domain designations.

**out_of_scope**

- Changes to TradeWing, Intel, remote branches, installation, deployment, worktrees, and additional checkouts.
- Rewriting legacy names, naming conventions for existing contracts, and guessing arbitrary internal code formats.

## Approach

Use a diff-aware deterministic check for high-confidence tracking markers, including both reported examples. A prose-only rule cannot block an automated acceptance path. A general letters-and-digits heuristic would flag valid tickers, schema versions, and identifiers. Inspect the shared detached quality worker and its regular and ordered dispatch for an early failing check. Use an exact, narrowly scoped exception if a supported marker overlaps a legitimate contract or domain name.

Use the relevant Git comparison for each path. Evaluate staged Commit candidates against HEAD and working Do candidates against HEAD, including nonignored untracked files, wherever these paths use different candidate semantics. Preserve existing unchanged names and ignore comments, strings, and other non-name text. Use review to verify meaning where the automated check cannot determine it.

## Implementation Steps

1. Add the shared rule and a blocking review criterion. For each new or renamed name, a reviewer must identify its role from the name and immediate code or directory context, or cite the existing domain term, versioned schema, or external contract that requires it.
2. Implement and wire the naming check into the common quality gate. Verify regular Do and ordered Commit routing, including any staged-final route reached by the shared worker. Use `# AI:` comments for non-obvious decisions.
3. Exercise rejection and acceptance through the closest available real entry point on M1, run the Cortex gate, review the results, and archive this plan only after acceptance.

## Verification Checklist

- Read the shared Synapse naming rule and Do or Commit review instructions. Verify that the language-independent test of a name's role and its exception evidence are explicit.
- Follow the quality-gate worker dispatch and the Git candidate source in each covered mode. Verify that a naming violation fails the gate with an affected name and path.
- Read the worker-level regression results and confirm both Swift examples, good names, unchanged names, affected filenames, and legitimate digit-bearing or external names are covered.
- Verify Cortex MCP quality and lifecycle results before reporting closure. State any entry point or environment that could not be exercised.

## Dependencies

- Healthy Cortex MCP and the existing M1 Cortex checkout.
- Existing Git and configured native quality tools.

## Success Criteria

- Shared Cortex rules require identifiers and filenames to explain their roles, with documented reasons for legitimate exceptions.
- A real Cortex quality gate or its closest worker entry rejects both reported Swift types and reports a matching newly added or renamed filename.
- Descriptive names, unchanged baseline names, and legitimate domain or external names pass the naming check.
- The workflow records review and quality evidence, removes the completed roadmap entry, and archives this plan.

## Testing Strategy

Target 95% coverage of naming logic with arrange, act, assert cases. Use ordinary temporary fixture repositories without creating or cloning a checkout of Cortex or TradeWing. Exercise failure and success through the relevant worker entry and route existing tests through the Cortex MCP quality gate.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Numeric names have legitimate meanings | Match a narrow set of clearly attributable patterns and document any exact exception. |
| Existing names fail when surrounding code changes | Compare names against the Git baseline and include a regression case. |
| Ordered and regular gates inspect different inputs | Test the relevant staged and working candidate behavior through worker dispatch. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
