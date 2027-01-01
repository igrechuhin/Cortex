# Project memory retrieval evaluation

## Frozen corpus

Forty labeled queries cover twenty existing plans: ten Cortex and ten in
a private project. Each project is evaluated separately against every
paragraph chunk from its ten plans. Expected references are the Goal or
Context chunks of the specified plan. This small, fixed evaluation is not
a claim about the entire project memory.

The published fixture `tests/fixtures/project_memory_retrieval_eval.json`
contains only the 20 public Cortex queries and source references. Its
SHA-256 is `30f7c557f0dde3a5ad736e480250c5ea390aa5bd36e8425284de9417f7e4d2bf`.
The original 40-query fixture and private source references remain private.
The evaluator verifies every source digest before ranking. Do not change
labels after measuring.

Reproduce the public subset with the existing Cortex virtual environment:

```sh
python -m tests.tools.project_memory_retrieval_evaluation \
  --cortex-root /path/to/cortex
```

A separately supplied private fixture can use `--fixture` and `--other-root`.
The reports below include aggregate measurements from both projects,
with public-subset results separately identified.

## Baseline measurements

Measured on M1, 1 January 2027. There are 144 Cortex and 149 private-project
chunks; 20 exact-term queries, eight English paraphrases and 12 Russian
paraphrases against English documents. The metrics count the first expected
chunk within five or ten results. Fusion uses the existing weight of 0.6
for vector similarity. No semantic model is used in these three rows.

| Method | Recall@5 | MRR@10 | Exact Recall@5 | Paraphrase Recall@5 | RU Recall@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 | 57.5% | 0.4953 | 85% | 30% | 0% |
| Hashing | 35% | 0.2456 | 50% | 20% | 0% |
| BM25 + hashing | 57.5% | 0.4748 | 90% | 25% | 0% |

Warm query p50/p95 in milliseconds: BM25 6.64/10.47, hashing 1.81/1.84,
fusion 8.59/12.30. Loading pinned documents took approximately 152 and
154 ms. Building the 128-dimensional hashing vectors took 12 ms per
project; packed vectors totaled 150,016 bytes, excluding Python objects
or citations. Timing is observational, not a guaranteed service bound.

The existing hashing fusion does not pass the proposed gain criterion.
Its paraphrase recall and overall reciprocal rank are lower than BM25.
The Russian queries expose a meaningful lexical retrieval limitation.
Keep BM25 unchanged.

## Offline model experiment

The model is an experimental reference only. Cortex must not load models,
weights or machine learning dependencies. The owner confirmed this
constraint on 1 January 2027.

Measured the MIT-licensed [Multilingual E5 Small](https://huggingface.co/intfloat/multilingual-e5-small)
at revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, with the official
ONNX CPU artifact in a disposable environment. The model SHA-256 is
`ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665`,
the tokenizer SHA-256 is
`0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39`.
ONNX Runtime 1.32.0, tokenizers 0.22.2, NumPy 2.6.0, two CPU threads.
Input uses the documented query and passage prefixes, a 512-token
limit, masked average pooling and L2 normalization. No project text
was transmitted outside the machine.

Before scoring, fixed cosine ranking and existing 0.6 score fusion with
a lexical guard: use BM25 unchanged for specific code identifiers
present literally in the corpus, or when all lexical query tokens
appear together in a chunk. Otherwise use the existing hybrid score.
The guard activated on 19 of 40 queries.

| Experimental method | Recall@5 | MRR@10 | Exact Recall@5 | Paraphrase Recall@5 | RU Recall@5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Semantic only | 82.5% | 0.6152 | 85% | 80% | 91.7% |
| Guarded hybrid | 87.5% | 0.7098 | 90% | 85% | 91.7% |

The guarded hybrid met the research threshold: paraphrase recall rose
55 percentage points, exact recall rose five points and MRR increased.
Warm p50/p95 including query encoding and ranking was 19.03/24.40 ms.
Model initialization was 451 ms. Building vectors for 293 chunks took
37.75 seconds. The model and tokenizer occupied 465 MiB, and packed
vectors would occupy 450,048 bytes, excluding runtime objects.
This cost is not appropriate for Cortex. No model integration is
authorized. Use the result to guide lightweight lexical optimization;
retain BM25 as fallback and measure the deterministic algorithm
independently.

## Lightweight algorithm delivered

The offline experiment isolated a vocabulary mismatch. A deterministic
technical query expansion now uses explicit Russian word prefixes to append
English aliases to the original query. The shared helper is used by memory
search and L3 only. Existing BM25 handles scoring. An exact code identifier
found in the selected corpus uses unchanged BM25; ordinary English or
unrecognized queries also use unchanged BM25. Source selection precedes
ranking. Every request reads current source chunks, so no cache, stale
embedding, model or additional data store is needed.

The vocabulary was fixed before scoring (JSON SHA-256
`6ceae4fe688698923f13ce1ac91c6ff98405cdefb4e0b88ddd7cb2d9c47edb1a`).
The original 40-query fixture was unchanged. A further 20 Russian phrasings for the same source plans were fixed before evaluation. The public subset of ten additional phrasings is in
`tests/fixtures/project_memory_retrieval_holdout.json` (SHA-256
`49f7b8e8e75728f7a869306a11040b0bf3f8e965751189c6cce332d98925bc28`).
These validate new phrasings, not a statistically independent corpus.

| Evaluation | BM25 Recall@5 | Expanded Recall@5 | BM25 MRR@10 | Expanded MRR@10 |
| --- | ---: | ---: | ---: | ---: |
| Original 40 queries | 57.5% | 72.5% | 0.4953 | 0.6060 |
| Original 20 exact | 85% | 85% | 0.7225 | 0.7225 |
| Original 20 paraphrases | 30% | 60% | 0.2681 | 0.4896 |
| Original 12 Russian | 0% | 50% | 0.0000 | 0.3692 |
| Additional 20 Russian | 10% | 30% | 0.0708 | 0.2432 |

The local algorithm passes the predefined gain and non-regression
criteria. All 20 English exact queries retain their previous first
relevant rank. On the original fixture warm query p50/p95 was
6.61/10.48 ms before and 6.94/12.42 ms after. On the additional
phrasing fixture p50/p95 was 7.44/8.57 ms before and 10.02/11.92
ms after. These are small-corpus measurements. The implementation
adds about 5.8 KB of source, including the vocabulary, and has no
model, added dependency, cache or downloaded runtime data.

Run the same evaluator with
`--fixture tests/fixtures/project_memory_retrieval_holdout.json` for
the additional set. All 67 focused retrieval, L3 and artifact reference
tests passed. New tests exercise exact identifier fallback, unknown
terms, cross-project isolation, file filters and changed source bytes.

The public Cortex subset was independently reproduced after removing
private-project inputs from the published fixtures:

| Public subset | BM25 Recall@5 | Expanded Recall@5 | BM25 MRR@10 | Expanded MRR@10 |
| --- | ---: | ---: | ---: | ---: |
| Original 20 queries | 65% | 80% | 0.5167 | 0.6410 |
| Original ten exact | 90% | 90% | 0.7083 | 0.7083 |
| Original ten paraphrases | 40% | 70% | 0.3250 | 0.5736 |
| Additional ten Russian | 10% | 30% | 0.0417 | 0.2086 |
