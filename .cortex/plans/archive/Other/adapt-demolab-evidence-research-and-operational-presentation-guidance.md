---
title: "Adapt Demolab evidence research and operational presentation guidance"
component: synapse
work_type: feature
status: DONE
priority: Medium
created: 2026-12-29
depends_on: []
execution: agent
acceptance: 1
acceptance_baseline: e07ed13fa252eac19e8b88a91d96e445b84ed5b0b9d5f47c6b5aae2fad3ea69d
---

## Goal

Add one scoped Synapse guidance package for bounded external research, evidence visualizations, and operational dashboards. Verify that fresh Cortex sessions in Cortex and TradeWing receive the guidance and apply it only to relevant tasks.

## Context

On 2026-12-28 the operator requested these three Demolab approaches after BackupHub and Intel backup start. On 2026-12-29 an automatic Intel-to-NAS record backup restored 23,642 records with the same typed-record hash. The pilot is active; do not interfere with its expansion or the TradeWing research plan. The existing Synapse checkout is the Cortex-owned Git submodule at `.cortex/synapse`, on main at 96898eac1aa93014706e54ec17cb4aa3e7d1e296. No new checkout or worktree is permitted.

Source ideas: [Deep research](https://github.com/google-gemini/demolab/blob/main/skills/deep-research/SKILL.md), [Research visuals](https://github.com/google-gemini/demolab/blob/main/skills/research-visuals/SKILL.md), and [Frontend design](https://github.com/google-gemini/demolab/blob/main/skills/gemini-frontend-design/SKILL.md). Adapt principles, not the upstream plug-in. The existing `ask`, `ingest`, `explore`, and `roadmap-page` prompts retain their ownership of wiki answers, source filing, plan option comparison, and roadmap rendering. The existing `claim-evidence-discipline` and `never-guess` rules retain their evidence semantics.

## Scope

**in_scope**

- Research tasks: distinguish a simple question from broad external research. Bound independent questions by an explicit search budget and stop condition; prefer primary sources and identify unresolved claims.
- Evidence visualizations: use exact checked values with provenance, split, units, and coverage; prefer native tables or HTML/SVG charts; compare rendered values against data.
- Operational dashboards: place essential current state, freshness, and failures first; use accessible, responsive layouts; inspect desktop and mobile output.
- Use ASD-STE100 Issue 9 principles for technical communication. Keep one term per concept and separate measured, inferred, and unresolved facts.
- Verify selection and actual startup propagation for Cortex and TradeWing without modifying an active task.

**out_of_scope**

- Installing Demolab, adding Gemini or other model dependencies, new external services or decorative UI.
- Changing TradeWing training, testing or production BackupHub behavior; reading Test data or fitting a model.
- Replacing existing workflow owners, creating another checkout, using worktrees, or changing an in-flight TradeWing commit candidate.
- Automatic publication before explicit commit and push authorization, or changing shared runtime while another commit gate depends on it.

## Approach

Use the existing indexed Synapse rules as the single cross-project guidance mechanism. Prefer narrow task-scoped rules rather than a new command suite. Reuse existing evidence labels and workflow boundaries. Inspect the actual Cortex rule selection, token bounds, and update workflow before choosing exact placement. Preserve user language for responses and use STE for English technical prose; do not change unrelated language policies.

## Implementation Steps

1. Compare the three source ideas with current rules and prompts. Identify the remaining guidance and the relevant selection keywords.
2. Implement the minimum rule and manifest changes in the existing Synapse submodule. Do not modify unrelated prompt owners. Add source attribution.
3. Test registration, relevant selection, and unrelated/simple-query routing through the actual Cortex rule-loading entry point; assert no unconditional worker launch and no new dependencies.
4. Exercise a wiki-only question versus a broad external question, render one chart from an existing verified Val-only series, and check the current BackupHub read-only status at desktop and mobile widths. Record evidence or explicit unavailable checks; do not modify production services.
5. Request explicit authorization for committing and publishing the shared changes. After authorized publication, verify fresh normal startup and the exact rule content and revision in Cortex and TradeWing. Do not run or replace an active TradeWing gate.

## Verification Checklist

- [ ] Record current Synapse revision, parent git state, rule selection behavior, and active task constraints before edits.
- [ ] Re-read changed rules and manifest; compare to the existing prompt owners and confirm that they do not change.
- [ ] Run targeted rule-loader tests against relevant and unrelated task descriptions, plus the normal applicable gate.
- [ ] Check rendered values and state handling with the bounded existing examples; cite exact inputs.
- [ ] Confirm authorized commit and publication, then exact new rule content from fresh sessions in both projects.

## Dependencies

- Actual automatic Intel backup and independent NAS restore: met by the working pilot (full archive protection not implied).
- Existing Cortex/Synapse canonical checkout and normal startup propagation.
- TradeWing commit gate must not be interrupted; publish shared rules only after coordination.
- Explicit authorization to commit and push shared rules.

## Success Criteria

- [ ] **Research routing**: a simple wiki-only question remains on the existing ask workflow; a broad external question has independent bounded tracks, primary-source evidence, explicit stop and unresolved-item conditions.
- [ ] **Visual accuracy**: an existing Val-only chart has exact matching numeric values, source run and split, appropriate units, and missing points remain missing; it makes no profit claim.
- [ ] **Operational presentation**: BackupHub status is checked at desktop and mobile dimensions; current verification state, freshness and failure states are visible and no new controls or production changes are introduced. Report any actual gap without inventing evidence.
- [ ] **Selection**: new rules appear under relevant task descriptions, and existing prompt owners remain unchanged. Unrelated questions are not forced into research or UI work.
- [ ] **Propagation**: new rule text is returned in fresh normal Cortex and TradeWing sessions after authorized publication. The project root and Synapse revision are verified for both.
- [required] research-routing | Preserve wiki lookup and bound broad external research | Exercise a simple wiki question and a broad external question | The wiki question stays with ask. Independent research tracks have budgets, primary sources, a stop condition and explicit unresolved items. | pass | The wiki lookup stayed with ask. Two W3C questions stopped after one primary source each. Applicability remains explicitly unverified. | [Measurements](../../../analyses/analysis-synapse-research-and-operational-presentation-checks-2026-12-29.md#research-examples)
- [required] visual-accuracy | Plot an existing verified Val-only series without a profit claim | Compare rendered values, gaps, units, coverage, source run and split to the input | Values match exactly. Gaps remain missing. The chart identifies its source run, Val split, units and coverage and makes no profit claim. | pass | All five exact Val labels matched. All plotted ratios differed by less than 0.000000001. A missing point in a separate replay had no marker. | [Measurements](../../../analyses/analysis-synapse-research-and-operational-presentation-checks-2026-12-29.md#validation-chart)
- [required] operational-presentation | Inspect the read-only BackupHub status at desktop and mobile widths | Check current verification state, freshness and failures at both sizes and record any gap | The states are visible at both sizes. Report actual gaps without inventing evidence. No controls or production changes are introduced. | pass | The operator accepted the browser-only preview. Verification, source ages and simulated failures fit the first screen at 390 × 844 and 1440 × 900 with the existing control. The deployed mobile page still requires scrolling for the source report and maintenance warning. No production change. | [Preview and separate live gap](../../../analyses/analysis-synapse-delivery-and-backuphub-preview-2026-12-29.md#browser-preview)
- [required] selection | Scope new rules to relevant tasks and preserve existing workflow owners | Check registration and real rule loading for relevant, simple and unrelated queries and compare prompt owners | Relevant tasks receive the guidance. Unrelated questions trigger no research or UI work. Existing prompt owners stay unchanged. | pass | Local `cortex://rules` returned the three expected hashes for the matching tasks and none for wiki or parser queries. All four prompt owners are unchanged. | [Measurements](../../../analyses/analysis-synapse-research-and-operational-presentation-checks-2026-12-29.md#rule-selection)
- [required] propagation | Verify delivery in Cortex and TradeWing after authorized commit and publication | Start fresh normal sessions in both projects after coordination and compare returned text, roots and revisions | Both correct project roots load the exact published rules at the verified Synapse revision without disrupting an active gate. | pass | After the authorized Synapse-only push, both normal startups found the correct project root and revision 0639ccf34440e464efc4408b4c9dc29ffb49f9a8. Both installed runtimes returned all three exact shared rule hashes for the matching tasks. The parent indexes stayed unchanged. | [Startup verification](../../../analyses/analysis-synapse-delivery-and-backuphub-preview-2026-12-29.md#startup-verification)

## Testing Strategy

Use targeted deterministic loader and manifest tests with Arrange, Act, Assert. Cover positive and negative task routing and registration. Aim for at least 95% executable changed-line coverage if executable code must change; guidance-only changes use content and runtime selection verification. Verify each example against the authoritative data or live output. Do not rerun training or read Test data.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Existing prompts conflict or duplicate behavior | Preserve owners and reuse evidence rules; check exact changes before publication. |
| Shared rule update changes an active gate | Stage locally and defer publication until the active gate is terminal. |
| Search or report rules inflate token cost | Use narrow task-scoped matching, search budget and stopping conditions. |
| False claims from charts or UI tests | Check values and rendered output against evidence; label unavailable observations. |

## Partial Progress Log

- 2026-12-29: Added three scoped rules and checked their registration, routing, Val-only chart and read-only dashboard. The full gate passed 10,149 tests with four skipped and 92.22% coverage. On mobile the source state and simulated maintenance warning require scrolling. See [measurements and rule hashes](../../../analyses/analysis-synapse-research-and-operational-presentation-checks-2026-12-29.md). After the TradeWing gate finishes, publish only the authorized Synapse changes and verify normal startup in both projects — files: `.cortex/synapse/rules/rules-manifest.json`, `.cortex/synapse/rules/general/bounded-external-research.mdc`, `.cortex/synapse/rules/general/evidence-visualization.mdc`, `.cortex/synapse/rules/general/operational-dashboard.mdc`, `tests/integration/test_evidence_guidance.py`

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._

### 2026-12-29T13:47:59Z — agent

## Acceptance criteria added

- [required] research-routing | Preserve wiki lookup and bound broad external research | Exercise a simple wiki question and a broad external question | The wiki question stays with ask. Independent research tracks have budgets, primary sources, a stop condition and explicit unresolved items.
- [required] visual-accuracy | Plot an existing verified Val-only series without a profit claim | Compare rendered values, gaps, units, coverage, source run and split to the input | Values match exactly. Gaps remain missing. The chart identifies its source run, Val split, units and coverage and makes no profit claim.
- [required] operational-presentation | Inspect the read-only BackupHub status at desktop and mobile widths | Check current verification state, freshness and failures at both sizes and record any gap | The states are visible at both sizes. Report actual gaps without inventing evidence. No controls or production changes are introduced.
- [required] selection | Scope new rules to relevant tasks and preserve existing workflow owners | Check registration and real rule loading for relevant, simple and unrelated queries and compare prompt owners | Relevant tasks receive the guidance. Unrelated questions trigger no research or UI work. Existing prompt owners stay unchanged.
- [required] propagation | Verify delivery in Cortex and TradeWing after authorized commit and publication | Start fresh normal sessions in both projects after coordination and compare returned text, roots and revisions | Both correct project roots load the exact published rules at the verified Synapse revision without disrupting an active gate.

## Reason

Register all five original success criteria as required checks so Cortex can select the draft and verify each result. Preserve the original checklist and scope.
