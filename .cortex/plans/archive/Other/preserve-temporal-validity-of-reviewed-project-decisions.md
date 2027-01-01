---
title: "Preserve temporal validity of reviewed project decisions"
component: memory
work_type: fix
status: DONE
priority: High
created: 2027-01-01
depends_on: []
execution: agent
acceptance: 1
acceptance_baseline: 81115e886d63df9db0d9c1bd4542d7dae4d647812d7159613ba2f3936eaaf7b0
---

## Goal

Make the existing temporal timeline report the reviewed decision that was valid at a given date, including recurring values and explicit supersession.

## Context

Cortex already contains `TemporalFact`, `TemporalMemoryStore`, `TemporalIndexer`, `manage_file(memory_timeline)` and WAL as-of reconstruction. Current categories are status and dependency only. `fact_id` hashes category/subject/predicate/object without an interval; `INSERT OR IGNORE` means a repeated value after invalidation cannot open a new interval. The indexer uses the indexing date for roadmap status, logs contradictions without resolving reviewed transitions, and indexes only memory-bank Markdown in `index_all`. A completion event also uses equal start and end dates despite the half-open query. Second Brain's valid-time and historical recall behavior motivates fixing these concrete limitations, not duplicating the temporal store. The user wants project decisions, not cloud storage. See [Second Brain memory tools](https://github.com/rahilp/second-brain-cloudflare#memory-tools).

## Scope

**in_scope**

- Define explicit reviewed decision, constraint and preference facts with stable subject/predicate, evidence source and validity interval. Distinguish actual effective time, record/observation time, supersession and uncertainty. Preserve repeated equal values as separate nonoverlapping intervals.
- Extend existing timeline query and derived index, integrate with canonical project Markdown changes and existing WAL/Git evidence; idempotent reindex and rebuild on another machine.
- Preserve status/dependency behavior; distinguish point completion events from intervals, reject contradictory or invalid dates without inventing historical facts.

**out_of_scope**

- Automatic inference of effective dates from prose, rewriting older decisions, deleting source material, using local `temporal.db` as the shared canonical source, model or cloud dependency, personal data or approvals outside project scope.

## Approach

Keep a versioned reviewed Markdown fact or transition record as canonical authority and existing local SQLite as rebuildable index. Use interval identity plus logical fact identity; close a prior interval only when an explicit reviewed successor establishes the effective date. Keep multiple legitimate dependency relations distinct from exclusive decision predicates. Surface conflicts and unknown historical dates instead of fabricating precision. Use existing `memory_timeline` contract with backward-compatible extensions and migration/rebuild support.

## Implementation Steps

1. Reproduce A→B→A recurrence, same-day event and stale-open contradiction with the current store, verify explicit authoritative transitions versus inferred dates.
2. Define validation and canonical record format with relative source path, source digest, effective date, recorded date and scope. Specify migration for legacy derived records with no evidence.
3. Extend existing store/indexer/timeline in place; support repeated intervals, deterministic sorting, idempotent indexing and source-backed conflict reporting. Use existing file operations for reviewed updates.
4. Verify as-of queries, transitions and rebuild from tracked documents in the same repository via fixtures; verify no stale facts are promoted to current.
5. Document safe ingestion and query semantics, including the distinction from file-WAL as-of reconstruction. Measure on a fixed set of actual project decisions and complete Cortex gate.

## Verification Checklist

- [ ] Existing temporal implementation and WAL are reused; no parallel runtime database.
- [ ] A→B→A historical queries return correct value at each boundary.
- [ ] Current decision excludes superseded values; contradictions remain explicit.
- [ ] Rebuilt index matches source-backed interval history; no guessed historical dates.
- [ ] Legacy behavior and point completion event remain accessible.

## Dependencies

Reuse existing Cortex project-scoped Markdown, Git and MCP infrastructure. No external service or parallel plan required.

## Success Criteria

- [required] recurrence | Same logical value can recur after invalidation | A→B→A fixture and repeat indexing | All three intervals retained and date queries correct | pass | A-B-A returns all three intervals at boundaries; repeated legacy observations are idempotent; two documented requirements in a private project return at their distinct dates. | [Verification](../../../../docs/development/reviewed-temporal-decisions.md#verification)
- [required] provenance | Only reviewed effective dates determine current/historical decision | Unknown-date, conflict, duplicate and source revision tests | No fabricated history or silent contradiction | pass | Unknown effective date, contradictory successors, duplicate identities, malformed, dirty and untracked source and outside-root reads rejected with explicit review issues; digest and record identity retained. | [Verification](../../../../docs/development/reviewed-temporal-decisions.md#verification)
- [required] rebuild | Derived temporal index is reproducible from tracked sources | Delete fixture index and rebuild via supported tool | Identical known intervals and provenance; unknown legacy history explicit | pass | Deleted fixture temporal index and rebuilt through memory_timeline; complete result identical, schema migration preserved legacy observation without invented provenance. | [Verification](../../../../docs/development/reviewed-temporal-decisions.md#verification)
- [required] compatibility | Existing status/dependency and WAL operations retain their documented behavior | Existing tests and new date validation | No regressions | pass | Full Cortex 10166 passed, 4 skips, zero failures; 18 focused reviewed temporal tests passed; 205/208 changed executable lines covered (98.56% combined). | [Verification](../../../../docs/development/reviewed-temporal-decisions.md#verification)

## Testing Strategy

Target at least 95 percent changed coverage with existing temporal store/indexer/timeline/WAL tests, boundary dates, repeated values, independent project fixture, migration/rebuild, conflicts, same-day events and real redacted decision cases. Full Cortex gate.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Reindex date misrepresented as effective date | Separate observed and effective time; unknown if unsupported. |
| Multiple dependencies are treated as conflicts | Distinguish multivalued and exclusive predicates. |
| Local index drift across machines | Derive from reviewed Git-tracked evidence and rebuild. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
