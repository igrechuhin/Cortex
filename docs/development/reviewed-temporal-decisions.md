# Reviewed temporal project decisions

The existing `manage_file(operation="memory_timeline")` operation can report
reviewed project decisions, constraints and preferences as of a specified
calendar date. Cortex stores derived records in the existing temporal SQLite
index; Git remains the authority.

## Explicit source

Use one project-owned Markdown document,
`.cortex/memory-bank/reviewed-decisions.md`, with one top-level
`cortex-temporal` fenced JSON block. Commit the reviewed source before relying
on it. Do not change the generated SQLite index to publish a decision.

Example (illustrative dates and values only):

```cortex-temporal
{
  "records": [
    {
      "id": "mode-first",
      "category": "decision",
      "subject": "example",
      "predicate": "mode",
      "object": "A",
      "effective_on": "2026-01-01",
      "recorded_on": "2026-01-03",
      "supersedes": null
    },
    {
      "id": "mode-second",
      "category": "decision",
      "subject": "example",
      "predicate": "mode",
      "object": "B",
      "effective_on": "2026-02-01",
      "recorded_on": "2026-02-05",
      "supersedes": "mode-first"
    },
    {
      "id": "mode-third",
      "category": "decision",
      "subject": "example",
      "predicate": "mode",
      "object": "A",
      "effective_on": "2026-03-01",
      "recorded_on": "2026-03-02",
      "supersedes": "mode-second"
    }
  ]
}
```

Record identifiers are unique within the document. One combination of
category, subject and predicate names one exclusive reviewed relation.
A successor must explicitly name the preceding record. All intervals are
half-open: the first date is included and the next effective date is excluded.
The first and third records retain separate identities even with the same
value. A recorded date is not an effective date; it does not change validity,
and an unknown effective date must be `null`, not today's date.

Unknown dates, duplicate identifiers, conflicting successors, ambiguous dates,
dirty or untracked source bytes are reported in `review_issues`. The affected
decision is omitted instead of guessing which value is authoritative.
Other valid relations remain available. A missing document provides no
reviewed facts; the feature is optional.

## Queries and provenance

Request `{"subject":"example","as_of":"2026-02-01"}` through
`memory_timeline`. This returns B in the example. Add
`"show_invalidated":true` to view all known intervals. Every reviewed record
includes its source path, SHA-256, explicit record ID and recorded date.
The current result is reconstructed from the reviewed document and replaces
only derived reviewed records; an unchanged document is not rewritten.
Legacy status and dependency observations retain their original semantics.
Their absence of explicit recorded date, source digest and record ID means
they are **not** reviewed effective-date evidence. Legacy point completion
events are visible on the completion date only. The existing
`invalidate_fact` operation cannot edit reviewed records; publish an explicit
reviewed successor instead.

This is valid-time history based on currently reviewed source, not a
transaction-time reconstruction of what an agent knew on a past date.
Use the existing file-WAL history for as-of file bytes. No external service or
new database is required.

## Verification

The reviewed decision fixture includes two separately dated requirements.
The example values are redacted for public distribution. The fixture queries
the day before the first decision and both boundary dates. It does not publish
operational decisions to the Cortex project.

The full Cortex gate `dd53494338bd` passed 10,166 tests with four skips,
zero failures, all nine checks passed and 92.22% overall coverage.
After that gate, eight additional regression cases exercised an older SQLite
schema, repeated legacy observations, malformed committed source and boundary
validation. All 18 reviewed-temporal cases passed, with no source change.
Combining the full and focused executable-line coverage gives 205 of 208
changed lines (98.56%) for the four temporal modules and their shared
reviewed-source reader. Existing data, source authority and runtime behavior
remain unchanged when no explicit document exists.
