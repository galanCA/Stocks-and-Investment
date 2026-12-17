# The research sheet is append-only run blocks

Status: accepted (decided in the grilling session for #35/#36; implemented with tickets #34–#36)

The screener's output is a research record the maintainer and other AI
agents will query later, so the Google Sheet accumulates history instead
of tracking current state. Each run appends one dated block to the
single, config-named tab: a run header with the date, column headers,
then one row per passing ticker carrying its close price, book value
per share, percent to book value, and criterion values. Existing rows
are never modified.

## Considered Options

- **Update one row per ticker in place** — rejected: loses the history
  that makes the sheet researchable.
- **One tab per run** — rejected: tab proliferation; a dated block per
  run in a single tab reads chronologically and queries easily.

The sheet identity — spreadsheet ID and tab name — comes from the
gitignored config file; nothing personal or credential-like lives in
code.

The checkpointed scanner adds a stable Run ID next to the date and
binds the checkpoint to the configured destination before appending.
Google Sheets reserves the ID as a unique named range in the same
atomic batch that appends the cells. A plain read-before-append could
miss a request still in flight and append the same block twice.
Keep the original checkpoint and the named range to resume safely.
An empty completed Run still appends its date and column headers.
