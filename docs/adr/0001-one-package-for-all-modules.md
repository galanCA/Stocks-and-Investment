# All modules live in one package

Status: accepted (implemented in PR #42, ticket #30)

The codebase was split across `mainCode/` and `Functions and Libs/` — a
spaced, unimportable directory — stitched together by `sys.path` hacks and
Windows-only paths. All modules now form one importable package,
`stocks_investment`, with relative imports; entry scripts run from the
repo root via `python -m stocks_investment.<module>`.

## Considered Options

- **Keep the two directories and fix the path hacks** — rejected: the
  spaced directory name forces path manipulation forever, and nothing
  imports cleanly without it.
- **Rename files to PEP 8 snake_case during the move** — rejected: the
  mixed-case names (the `Investment_value`, `Algotrading`,
  `Tradebill_Library` modules) are stable identifiers the later revival
  tickets already reference; renames are churn with no behavioral gain.
