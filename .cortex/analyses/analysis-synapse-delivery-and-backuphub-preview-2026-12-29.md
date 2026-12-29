# Synapse delivery and BackupHub preview

## Publication

On 2026-12-29, the operator authorized a Synapse-only commit and push after the full Cortex gate passed and the active TradeWing gate finished. Cortex job `5e3c07f08fa8` passed 10,149 tests with four skipped. TradeWing job `612c8943d271` finished successfully before publication. No successor or Swift helper was active at the publication check.

The [published Synapse commit](https://github.com/igrechuhin/Synapse/commit/0639ccf34440e464efc4408b4c9dc29ffb49f9a8) has tree `8b37439b6b1912a456e2116d6c06d78f65727fbb`. The remote main branch matched that commit. Only the three rules and the rule manifest changed.

## Startup verification

MEASURED. Both configured Codex launches used their normal Cortex entry points and prompt discovery with synchronization enabled. The runtime revision was `67e7b9ce6cc79f8a994729f4d7fd6327e41ba7a8`. The structure resource identified the correct project in each session. Both indexed 65 files. Each parent index matched its value before startup. The two parent repositories retain unstaged Synapse reference changes.

| Project root | Initial Synapse revision | Revision after startup |
| --- | --- | --- |
| `/Users/igrechuhin/Repo/Cortex` | `0639ccf` | `0639ccf34440e464efc4408b4c9dc29ffb49f9a8` |
| `/Users/igrechuhin/Repo/TradeWing` | `96898ea` | `0639ccf34440e464efc4408b4c9dc29ffb49f9a8` |

Each installed runtime then started a fresh MCP session with the same project root and normal prompt discovery. Only the task description was supplied in memory. This kept the active session files intact. The shared rules from `cortex://rules` matched all three [measured content hashes](analysis-synapse-research-and-operational-presentation-checks-2026-12-29.md#rule-selection) in both projects. The research, chart and dashboard queries used 4,872, 2,019 and 3,732 tokens respectively. Neither the wiki query nor the parser query received any of the three shared rules. The existing duplicate local and shared matches remain possible.

## Browser preview

MEASURED. The [deployed mobile layout](analysis-synapse-research-and-operational-presentation-checks-2026-12-29.md#read-only-dashboard) required scrolling for source state and a maintenance warning. That finding remains open on the live page.

An isolated browser preview moved the existing maintenance notice above the receiver details. It put the active and previous source reports directly below the verification summary. It kept the single refresh control. The only live requests read the dashboard page and its read-only status endpoint. The response at 2026-12-29T14:16:23.057Z showed two verified generations, zero pending and zero retiring. The current source report was six seconds old. The other report was historical. There was no live maintenance alert.

| Browser viewport | End of both source reports | Simulated warning begins | End of reports after simulated HTTP 503 |
| --- | ---: | ---: | ---: |
| 390 × 844 | 514 | 273 | 630 |
| 1440 × 900 | 378 | 233 | 474 |

Positions are CSS pixels from the top of the page. At both sizes the preview showed the two source states and ages, verification summary, receiver timestamp and simulated failures on the first screen without horizontal overflow. A simulated refresh failure marked the current state unknown and retained the previous timestamp. All simulations ran inside the browser. No changes were deployed to BackupHub.
