# Project prompt capsule evaluation

**Date:** 2027-01-01. **Scope:** static project source payload only.

The evaluation originally covered 12 representative task cases and 24 literal
required constraint checks from two projects. The public fixture
`tests/fixtures/prompt_capsule_eval.json` contains the six Cortex cases
and 12 literal checks only; the other project's exact inputs remain private.
The public fixture SHA-256 is
`39a80d35310c114cb6a9823cc5044ecaa3e1030253bc478f720c3823c19ea3da`.
Its exact Cortex source revision is
`367b9ef1aee81a1c34f41d2e834be0723479266f`.
The public subset independently reproduced a 55.37% median reduction
and 12/12 required checks.

Baseline: full tracked source documents needed by each task, as specified in
the fixture. Candidate: an explicit, test-only reviewed-reference projection;
when a large project Goals section exceeds the capsule budget, fetch that
specific section with existing context retrieval. Compare exact
`cl100k_base` token counts and presence of the frozen required phrases. These
checks measure source content, not agent understanding, answer accuracy,
actual model-request token usage or cache hits. A capsule does not replace
mandatory host-provided project instructions or dynamic context.

| Evidence | Baseline | Candidate |
| --- | ---: | ---: |
| Cortex common static source tokens | 5,629 | 2,512 |
| Private project common static source tokens | 2,622 | 1,713 |
| Private project case with detailed context fallback | 6,943 | 4,286 |
| Required phrases, 12 cases | 24/24 | 24/24 |
| Median reduction across 12 cases | — | 46.8% |

Measured capsule assembly on M1 was approximately 0.19 seconds for Cortex and
0.17 seconds for the private project. This is local assembly time, not a model response
time. Missing dynamic state and open questions are reported rather than
inferred. The evaluation is not a production manifest and does not turn the
feature on. Keep the feature optional until clients separately establish
benefit in their actual prompt construction.

To reproduce the public subset using the existing Cortex checkout, invoke the evaluator. Source references must still match the pinned revision. Do not reset or replace a working checkout solely to run the benchmark.

```sh
.venv/bin/python -B -m tests.tools.prompt_capsule_evaluation \
  --cortex-root /path/to/cortex
```

The evaluator verifies exact source references and leaves project manifests unchanged. A separate private fixture can be supplied with `--fixture` and `--other-root`.
The unit tests use synthetic isolated Git fixtures, not copies of project data.

## Verification

Two fresh Python processes rendered an unchanged reviewed synthetic project
with different goal environment values. Both serialized capsule results were
byte-identical. The text digest was
`4efdde4bc6ede11250d3632d0097ea326f350cc44832828edefbcd8ec95327b9`.
An uncommitted edit omitted the affected section and changed the digest.
The seven focused tests cover scope and manifest validation, ambiguous
sections, dirty sources, whole-slot budget, and dispatch through the existing
MCP operation. After fixing the test environment and structural checks,
the full Cortex gate passed 10,156 tests with four expected skips and no
errors. The measured benefit remains limited to the static source payload.
