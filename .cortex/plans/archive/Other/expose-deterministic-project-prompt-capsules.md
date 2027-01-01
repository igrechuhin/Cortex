---
title: "Expose deterministic project prompt capsules"
component: context
work_type: feature
status: DONE
priority: High
created: 2027-01-01
depends_on: []
execution: agent
acceptance: 1
acceptance_baseline: a8b2720011bfb64de439f3139b1ee7a1cfb7f6ea1d39c1a8556c902124d42428
---

## Goal

Expose an optional compact project context projection for agent startup, with deterministic bytes and exact source references.

## Context

Second Brain defines [Prompt Capsules](https://github.com/rahilp/second-brain-cloudflare#prompt-capsules) with fixed, reviewed slots and content digests. The user asked to add this idea to Cortex. Cortex already has byte-stability and cache-payload audits, layered context L0 to L3, and scoped evidence (`tools/context/scoped_snapshot.py`, `source_revision.py`). L0 includes the session goal and latest commit; L1 selects paragraphs by heuristic, so neither is a stable explicit slot projection. Reuse existing context providers, do not introduce a second source of truth or claim MCP controls a host prompt cache.

## Scope

**in_scope**

- Define a read-only project capsule drawn from explicit canonical Git-tracked Markdown references. Fixed slots: identity, preferences, constraints, principles, current state, decisions and open questions.
- Include exact source references and digest of prompt-ready text; deterministic order, measured token/character budget, whole-slot omissions, conflict/missing status. Keep user-authorized project rules distinct from untrusted research content and session-specific approvals.
- Expose through an existing scoped context path or clearly named operation/resource after compatibility review. Add opt-in documented startup usage and evaluate actual context savings.

**out_of_scope**

- Automatic publication of inferred facts, new canonical database, cloud service, secret or cross-project personal data capture, global memory synchronization, changing agent confirmation policy or bypassing workflow gates.
- Claims of actual provider cache hits without host evidence. No mandatory integration into every client before compatibility and benefit are demonstrated.

## Approach

Use a typed slot projection whose canonical references are reviewed project documents, not generated summaries silently replacing those documents. Freeze stable text order and content hash; report timestamps, revision and diagnostics separately from prompt text. Include complete slots only, and explicitly report required constraints that cannot fit rather than silently omitting them. Ambiguous canonical definitions are not resolved by guessing. Maintain existing context retrieval for dynamic goal, current execution state and detailed source reading.

## Implementation Steps

1. Audit existing layered context, scoped snapshot/revision and prompt-prefix tests; define what is missing and choose one existing MCP entry point without expanding tool inventory unnecessarily.
2. Define canonical slot/reference schema, exact text serialization, deterministic order, digest and explicit missing/conflict/overflow states. Keep reviewed Markdown and Git authoritative.
3. Implement opt-in read-only capsule generation and invalidation by exact source digest. Do not include runtime timestamps, session IDs or changing task goals in stable text.
4. Test multiple fresh sessions, changed source, duplicate/conflicting definitions, oversized slots, missing and stale sources, untrusted input, cross-project boundary and deterministic token budget.
5. Compare capsule-assisted and current startup on a fixed representative set of at least 12 real redacted tasks from Cortex and a private project. Record context tokens, correct constraints/decisions and first useful response time; document opt-in usage and actual measured results.

## Verification Checklist

- [ ] Map existing context and cache-stability capabilities; avoid duplicate builders.
- [ ] Assert byte-for-byte repeatability across fresh processes with unchanged source.
- [ ] Assert source edits change the digest; omitted/conflicting slots are visible.
- [ ] Assert no unreviewed facts, secrets, cross-project data or runtime approvals are elevated to canonical rules.
- [ ] Compare baseline and candidate for identical task set and budget.

## Dependencies

Reuse existing Cortex project-scoped Markdown, Git and MCP infrastructure. No external service or parallel plan required.

## Success Criteria

- [required] deterministic | Unchanged reviewed sources yield identical capsule text and digest | Fresh process and different session goal fixtures | Byte-identical; source change invalidates output | pass | Two fresh process results byte-identical, different goal environment values; dirty source omitted and digest changed. | [Measurements and verification](../../../../docs/development/prompt-capsule-evaluation.md#verification)
- [required] safe-context | Required constraints, source references and completeness are explicit | Conflict, missing, untrusted, oversized and cross-project fixtures | No silent truncation or canonization | pass | Seven focused tests pass, including conflict, dirty/untrusted source, budget, Markdown heading, and real operation dispatch; required omissions remain explicit. | [Measurements and verification](../../../../docs/development/prompt-capsule-evaluation.md#verification)
- [required] value | Capsule reduces project startup context without loss of relevant rules | At least 12 fixed tasks with labeled expected constraints | At least 20 percent median token reduction, no reduction in correct required constraints; otherwise retain opt-in and report the result | pass | 12 fixed cases, 46.821% median static token reduction, 24/24 literal required checks in both arms. No actual model accuracy or response time claim; opt-in retained. | [Fixed task evaluation](../../../../docs/development/prompt-capsule-evaluation.md)

## Testing Strategy

Use existing L0/L1 and scoped context suites plus unit and integration tests, target 95 percent changed coverage, full Cortex gate. Freeze evaluation prompts and expected constraints before comparing; report accurate token measurement and separately any available actual provider cache evidence.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Stale or conflicting decision appears authoritative | Explicit canonical references, digest and conflict status. |
| Prompt truncation loses critical rule | Whole-slot budget, required omission flag and fallback. |
| Cache savings overstated | Separate payload bytes and tokens from provider cache-hit measurement. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._

### 2027-01-01T09:01:04Z — agent

#### Draft acceptance criteria replaced

- [required] deterministic | Unchanged reviewed sources yield identical capsule text and digest | Fresh process and different session goal fixtures | Byte-identical; source change invalidates output
- [required] safe_context | Required constraints, source references and completeness are explicit | Conflict, missing, untrusted, oversized and cross-project fixtures | No silent truncation or canonization
- [required] value | Capsule reduces project startup context without loss of relevant rules | At least 12 fixed tasks with labeled expected constraints | At least 20 percent median token reduction, no reduction in correct required constraints; otherwise retain opt-in and report the result

#### Acceptance criteria added

- [required] deterministic | Unchanged reviewed sources yield identical capsule text and digest | Fresh process and different session goal fixtures | Byte-identical; source change invalidates output
- [required] safe-context | Required constraints, source references and completeness are explicit | Conflict, missing, untrusted, oversized and cross-project fixtures | No silent truncation or canonization
- [required] value | Capsule reduces project startup context without loss of relevant rules | At least 12 fixed tasks with labeled expected constraints | At least 20 percent median token reduction, no reduction in correct required constraints; otherwise retain opt-in and report the result

#### Reason

Normalize invalid draft criterion ID safe_context to safe-context; preserve all acceptance definitions.
