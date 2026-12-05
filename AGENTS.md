# AGENTS.md

Guidance for AI agents and automated contributors working in this repository.
Humans are welcome to read it too.

## Project context

A personal finance toolkit built around a `stock` class (price history,
technical indicators, fundamental analysis), a Graham-style value-investing
screener, portfolio tracking, and tradebill momentum scoring. The codebase
was dormant from 2021 and is being revived; the revival spec and its ticket
sequence live in the GitHub issue tracker for this repository.

Target platform: modern Python 3 (3.12+).

## Tests

**All tests live in the `tests/` directory at the repository root.**
Never place test files next to the code they test.

- New work comes with tests in `tests/`, one test module per area,
  named `tests/test_<area>.py`.
- Test fixtures (saved payloads, sample data files) go in `tests/fixtures/`.
- Tests must run offline: no network access. Feed fixture data through the
  data-source boundary instead of calling live APIs.
- Run the full suite from the repository root with `pytest`.
- CI (GitHub Actions) runs the full suite on every pull request and on
  every push to master. Master is protected: a pull request cannot merge
  while its CI check fails — never merge a red PR.

## Running

- Entry-point scripts run from the repository root via
  `python -m stocks_investment.<module>`; the entry-point scripts define
  their own `__main__` blocks (library modules such as `stock` do not).
- The revival is in progress: live data fetching and the Google Sheets
  integration land in later tickets, so scripts that depend on them do
  not yet run end to end.
- Install dependencies with `pip install -r requirements_stock_class.txt`
  (analysis core) or `pip install -r requirements.txt` (everything: core,
  Google Sheets / email integrations, and pytest).

## Conventions

- No Python 2 constructs: no print statements, no `xrange`, no
  string-literal `is` comparisons.
- Module-level code must be side-effect free (no network calls, no plots,
  no file writes on import). Demo and entry code goes under
  `if __name__ == "__main__":`.
- Never commit credentials or personal data. Secrets live in the
  gitignored config file.
- Prefer the project's domain vocabulary — see `GLOSSARY.md` for the
  canonical terms (`trade_history`, the `Book`, `Principal`, the
  Impulse System, the tradebill, the defensive-investor criteria).
- Durable decisions are recorded as ADRs in `docs/adr/`. Read them
  before changing something that looks odd; it is probably deliberate.
  Per-PR change records live in `docs/`.
