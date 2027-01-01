---
title: "Qualify semantic hybrid retrieval for project memory"
component: retrieval
work_type: optimize
status: DONE
priority: Medium
created: 2027-01-01
depends_on: []
execution: agent
acceptance: 1
acceptance_baseline: 3ed27bfa1113654370f41f2435801ebba5eb62cc381f7ef68ba378eef9845b78
---

## Goal

Qualify a lightweight deterministic improvement to project memory retrieval,
using semantic model results exclusively as an offline experimental reference.

## Context

Cortex already has BM25 memory search and L3 deep search, and a deterministic
feature hashing encoder for experience search. The frozen multilingual benchmark
found an English/Russian vocabulary gap. The owner explicitly prohibited models,
weights, heavy data and ML dependencies in Cortex on 1 January 2027. A local
model experiment was authorized solely as a measurement; all downloaded assets
and the temporary runtime were removed. The runtime improvement must use only
lightweight lexical algorithms and preserve exact identifier search.

## Scope

**in_scope**

- Compare existing BM25 and hashing, and the one authorized offline model
  experiment on the frozen 40-query evaluation. Keep research measurements
  separate from production behavior.
- Evaluate one finite deterministic query expansion method using a small,
  explicit technical vocabulary. Preserve the original query and exact
  identifiers, source citations, filters and project boundaries.
- Verify both original and additional 20 frozen Russian paraphrases; report
  recall, MRR, latency and code size. Integrate only if the local algorithm
  meets the gain and exact-match criteria.

**out_of_scope**

- Loading or shipping any model, weights, semantic embedding data, model
  runtime dependency, external API, vector database, heavy index, or cloud service.
- Repeated tuning on the fixed evaluation or changing the source corpus.
- Changing general BM25 ranking outside project memory retrieval.

## Approach

Reuse the existing BM25 implementation and paragraph chunkers. Expand Russian
technical word prefixes into a compact explicit set of English terms. Retain
the original query. When an exact code identifier is present in the selected
corpus, use unchanged BM25. English queries and unknown terms retain current
behavior. Re-read current source chunks for every search; no derived index or
model is necessary. Treat the one model experiment as a diagnostic ceiling,
not a deployment candidate.

## Implementation Steps

1. Freeze the 40-query baseline corpus and labels, compare BM25 and hashing.
2. Run the approved isolated model benchmark only once and remove weights and
   runtime; record its measurements and limitations.
3. Freeze the small deterministic vocabulary and additional phrasing labels,
   evaluate the single lexical expansion candidate against both sets.
4. If the candidate passes, share the helper between existing memory search
   and L3; test identifiers, file filtering, source changes and project
   isolation. If it fails, retain existing BM25 and document the outcome.
5. Record measured results, complete the Cortex checks and publish authorized
   scope only.

## Verification Checklist

- [ ] Both search paths reuse BM25 and preserve original query tokens.
- [ ] Frozen original and additional labels have exact source digests.
- [ ] No model or heavy dependency is installed or referenced by runtime code.
- [ ] Exact identifiers, unknown vocabulary, filtering and current source tested.
- [ ] Document measurements and evidence; no repeated optimization loop.

## Dependencies

Existing Cortex project-scoped Markdown, Git and BM25 infrastructure.

## Success Criteria

- [required] benchmark | Compare BM25, hashing, one offline model reference and the deterministic lexical candidate | Frozen 40 labeled bilingual queries and 20 additional phrasings | Recall@5, MRR@10, latency and size recorded | pass | 40 original and 20 additional frozen phrasings; exact pinned sources, BM25, hashing, offline semantic model and deterministic lexical candidate measured with latency and size. Model assets removed. | [Measurements](../../../../docs/development/project-memory-retrieval-evaluation.md#lightweight-algorithm-delivered)
- [required] exact-match | Candidate does not reduce exact identifier retrieval or source provenance | Exact subset and path filters | No Recall@5 regression and correct current source references | pass | All 20 exact queries retain first relevant rank, Recall@5 remains 85%; source filters, current references and project isolation covered. | [Measurements](../../../../docs/development/project-memory-retrieval-evaluation.md#lightweight-algorithm-delivered)
- [required] gain | Deterministic model-free retrieval improves paraphrase recall | Original and additional frozen phrasing sets | At least 10 percentage-point Recall@5 improvement over BM25 and no overall MRR@10 degradation; else retain existing search | pass | Original paraphrase Recall@5 30% to 60%, additional 10% to 30%; overall MRR 0.4953 to 0.6060 and 0.0708 to 0.2432; no exact regression. | [Measurements](../../../../docs/development/project-memory-retrieval-evaluation.md#lightweight-algorithm-delivered)
- [required] fallback | Model-free runtime with unchanged lexical behavior for exact or unknown terms | Controlled exact, unknown, source edit and project scope fixtures | BM25 preserved; no models, weights, ML dependency, stale index or external calls | pass | 67 focused tests pass; exact identifier, English, unknown query, re-read changed source, project isolation and file filter verified. About 5.8 KB, no model or added dependency. | [Measurements](../../../../docs/development/project-memory-retrieval-evaluation.md#lightweight-algorithm-delivered)

## Testing Strategy

Keep both fixed evaluation fixtures and report separate categories. Test lexical fallback, source references, filters and live source edits. Target at least 95 percent changed coverage and the full Cortex gate. No new index or heavyweight assets.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Hashing mistaken for semantic recall | Separate baselines and actual learned model. |
| Model or heavy data burdens Cortex | Offline reference only; no model or runtime dependency. |
| Expansion buries exact symbols | Preserve the exact lexical match guard. |
| Tuning leaks evaluation | Freeze labels and use held-out queries. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._

### 2027-01-01T11:18:41Z — agent

#### Draft acceptance criteria replaced

- [required] benchmark | Compare BM25, hashing and optional true semantic model | At least 40 frozen labeled bilingual queries | Separate Recall@5, MRR@10 and latency/size measurements published
- [required] exact_match | Candidate does not reduce exact identifier retrieval or source provenance | Exact-match subset and path filters | No Recall@5 regression; correct source references
- [required] gain | Optional semantic retrieval improves paraphrase recall enough to justify cost | Held-out bilingual paraphrase subset | At least 10 percentage-point Recall@5 improvement over BM25 and no overall MRR@10 degradation; else do not enable
- [required] fallback | No model, incompatible index or encoder error returns lexical results | Controlled failure and source change fixtures | Existing behavior available; no stale embeddings or external calls

#### Acceptance criteria added

- [required] benchmark | Compare BM25, hashing, one offline model reference and the deterministic lexical candidate | Frozen 40 labeled bilingual queries and 20 additional phrasings | Recall@5, MRR@10, latency and size recorded
- [required] exact-match | Candidate does not reduce exact identifier retrieval or source provenance | Exact subset and path filters | No Recall@5 regression and correct current source references
- [required] gain | Deterministic model-free retrieval improves paraphrase recall | Original and additional frozen phrasing sets | At least 10 percentage-point Recall@5 improvement over BM25 and no overall MRR@10 degradation; else retain existing search
- [required] fallback | Model-free runtime with unchanged lexical behavior for exact or unknown terms | Controlled exact, unknown, source edit and project scope fixtures | BM25 preserved; no models, weights, ML dependency, stale index or external calls

#### Reason

Owner 2027-01-01 14:15 explicitly prohibits models and heavy data in Cortex runtime; preserve experiment as offline reference and qualify only local deterministic algorithm.
