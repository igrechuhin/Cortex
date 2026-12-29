# Synapse research and operational presentation checks

## Scope

On 2026-12-29 Cortex started at `67e7b9ce`. Cortex and TradeWing had separate Synapse directories at `96898eac1aa93014706e54ec17cb4aa3e7d1e296`. The initial Cortex changes were the roadmap and the new plan. Only the Cortex copy of Synapse changed. The TradeWing candidate and its active Swift test process remained untouched.

The three sources are Google Gemini Demolab's [Deep Research](https://github.com/google-gemini/demolab/blob/main/skills/deep-research/SKILL.md), [Research Visuals](https://github.com/google-gemini/demolab/blob/main/skills/research-visuals/SKILL.md) and [Frontend Design](https://github.com/google-gemini/demolab/blob/main/skills/gemini-frontend-design/SKILL.md). The adaptations use independent questions, source-backed graphics and inspection of the rendered interface. They require no new dependency or automatic delegation. The four prompts `ask`, `ingest`, `explore` and `roadmap-page` and the rules `claim-evidence-discipline` and `never-guess` have no changes.

## Rule selection

MEASURED. The actual hybrid selector uses task words in rule content. The default relevance threshold was 0.3 and the budget was 5,000 tokens. The focused run covered 33 tests, including 12 new cases in `tests/integration/test_evidence_guidance.py`. The repeated selected gate passed after spelling and formatting fixes. Full Cortex job `5e3c07f08fa8` passed 10,149 tests with four skipped and 92.22% overall coverage. No production code changed. These checks do not certify publication.

| Task | New shared rule selected | Total delivered tokens |
| --- | --- | ---: |
| What does our wiki say about commit pipeline phases? | None | 645 |
| Compare primary sources in a broad external research survey on accessibility | Bounded external research | 4,872 |
| Visualize verified evidence in a chart with units and coverage | Evidence visualization | 2,019 |
| Inspect operational dashboard status, freshness and failures | Operational dashboard | 3,732 |
| Refactor the Python date parser | None | 0 |

A separate local FastMCP process read `cortex://rules` once for each task above. Only the session task description was supplied in memory. The returned rule hashes and token totals matched the direct selector. The process skipped startup sync to avoid touching shared state.

The project indexes the Synapse folder as a local source too. The selector can include duplicate local copies and the manifest. Short tasks can match more than one rule. The explicit scope in each rule limits application. The selector itself is unchanged.

| Registered file in the general category | SHA-256 of loaded UTF-8 content |
| --- | --- |
| `bounded-external-research.mdc` | `c9baae15843f1ae4f06503cf582c51a73edce1fb0fef39e47520d6f192ba4227` |
| `evidence-visualization.mdc` | `ed8e54ff0fcd278ce8b250a8fb3db1ab4f1f0f2874054817c775f2af01016294` |
| `operational-dashboard.mdc` | `0943302232471a4641878b88e4472cf1c0a16bc8d670261a4200f4d575b90274` |

## Research examples

MEASURED. The wiki lookup followed `ask` to `workflows/commit-pipeline-phases.md` and its source `sources/commit-pipeline-phases.md`. The source lists four phases, from preflight through session analysis. This describes the wiki entry only.

The external question covered two independent accessibility checks. The budget was one W3C reference per question, two total. Each track stopped at the applicable threshold or the read limit.

- The [reflow guidance](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html) specifies 320 CSS pixels for vertical scrolling content, subject to exceptions.
- The [minimum contrast guidance](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) gives a 4.5 to 1 minimum for normal text, subject to exceptions.

UNRESOLVED. This example establishes the thresholds only. A conformance assessment would require a separate reflow check at 320 CSS pixels and measured contrast for the applicable text.

## Validation chart

MEASURED. Input was TradeWing `research/corrected-indicators-corpus-20261103/validation-metrics.json` with SHA-256 `c5ebf57bceee256129ff846656653ff78997d0409a87ad06dcfaa99b7dd11979`. The adjacent `native_utility_models.py` defines the relative score. The 2023 Val split and `real_sequence` variant have 1,016 observations per group, 23 purged and zero censored. The mean loss ratio to baseline B is unitless.

| Group | Source and rendered ratio |
| --- | ---: |
| B | 1.0 |
| B+TRIX | 0.998013550136377 |
| B+ARFIMA | 0.9988756303114088 |
| B+bicoherence | 1.0012792812400262 |
| B+all3 | 0.998119466772869 |

The browser rendered the five SVG markers and their exact values. Each marker used `x = 400 + (ratio - 1) * 93000`. The inverse ratio error was below 0.000000001. A separate replay removed the third value. The result showed “Missing” and omitted its marker. The original series has no gaps. The local `validation-ratios.html` has SHA-256 `cdf1291d33ebd287d3abb25e099c00440319b4069524276ef8140b290114c037`. No model ran and no Test data was read.

## Read-only dashboard

MEASURED. The private BackupHub receiver reported at 2026-12-29T13:55:57.897Z. Its HTTPS dashboard and `GET /v1/dashboard` agreed on two visible verified managed generations, zero pending and zero retiring. One source report was historical. The current report was 23 seconds old with zero lag. No live maintenance warning was present.

| Browser viewport | Receiver timestamp and summary | First source row | Simulated maintenance warning | Simulated HTTP 503 alert |
| --- | --- | ---: | ---: | ---: |
| 1440 × 900 | Visible | y = 481 | y = 371 | y = 175 |
| 390 × 844 | Visible | y = 1084 | y = 914 | y = 211 |

All positions use CSS pixels from the top of the page. Neither page had horizontal overflow. On mobile, source freshness and the maintenance warning require vertical scrolling. Desktop table labels can wrap within a word. The failure replay retained the previous receiver timestamp and labeled the current status unknown at both widths. Stale, maintenance and 503 responses came from browser interception only. The service, controls and backup process did not change.

## Partial Progress Log

- 2026-12-29: Implemented and checked the local guidance and read-only examples — files: `rules/rules-manifest.json`, `rules/general/bounded-external-research.mdc`, `rules/general/evidence-visualization.mdc`, `rules/general/operational-dashboard.mdc` in Synapse and `tests/integration/test_evidence_guidance.py` in Cortex.

UNRESOLVED. Review the mobile visibility gap with the operator. Wait for the active TradeWing gate to finish. The operator authorized a Synapse-only commit and push after both the Cortex gate passes and the TradeWing gate finishes. After publication, verify the root, Synapse revision and loaded content hashes in fresh normal sessions for both projects.
