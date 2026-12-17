# Full-market scans checkpoint and resume

Status: accepted (decided in the grilling session for #35; implemented with ticket #35)

A full-universe scan covers ~7000+ tickers at several data-source calls
each — hours of wall time, with throttling from the data provider. The
scan therefore checkpoints each ticker's verdict to a local file as it
proceeds, and restarting a stopped run resumes after the last
checkpointed ticker instead of re-fetching. Prices are pre-fetched in
batches; per-ticker fundamentals are paced politely, backing off on
throttling rather than crashing.

## Considered Options

- **Aggressive concurrency** — rejected: rate-limit bans risk the whole
  workflow for wall-clock speed nobody is waiting on.
- **Smaller default universe** — rejected: coverage is the goal;
  hours-long unattended runs are acceptable.

## Consequences

- The checkpoint is local and gitignored under `.checkpoints/`.
  It records the initial ticker list, screening options and completed
  verdicts, including the candidate summaries needed for export.
  Updates replace the file atomically; one process holds the checkpoint
  lock while it screens or exports.
- A run is safely killable at any point; "complete" means the universe
  is exhausted, not that the process never stopped.
- Provider exceptions trigger bounded retries with increasing delays.
  If they persist, the scanner stops and leaves that ticker pending
  rather than exporting an incomplete run or recording a rejection.
