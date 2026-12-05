# PR #42 — Python 3 skeleton

Ticket #30 · Branch `revival/30-python3-skeleton` · Base `master`

The foundation ticket of the revival (spec #29): the repository becomes a
clean Python 3.12 project that a fresh machine can set up in one command.
Behavior is unchanged beyond importability — data-source and bug-fix work
belongs to later tickets.

## What changed

- **Package layout**: all seven modules moved from `mainCode/` and
  `Functions and Libs/` into the importable `stocks_investment` package;
  relative imports; `sys.path` hacks and Windows-only paths removed
  (ADR-0001).
- **Python 3 syntax**: print statements, `xrange`, string-literal `is`
  comparisons, and the stray backtick in the tradebill function signature
  are gone.
- **The stock module**: `from pylab import *` replaced with explicit
  imports; dead imports dropped (argparse, itertools, lxml, duplicated
  `sleep`, unused `time`/`OrderedDict`/`isnan`); the trailing dead
  test-case section removed.
- **Sheets dependency**: the missing wrapper import is deferred to run
  time in the two entry scripts that use it (ADR-0007).
- **Demo code**: the Algotrading module's fetch-at-import demo moved
  under a main guard.
- **Dead weight removed**: the loose `Test/` exploration scripts deleted
  (their live behavior is superseded by the pytest suite; the investing
  math script became `tests/test_investing.py`); the saved Yahoo response
  moved to `tests/fixtures/` as the fixture precedent.
- **Requirements**: two modern tiers with `>=` floors; TensorFlow/Keras
  era pins and unused dependencies dropped; `lxml` kept as the
  `pandas.read_html` engine (ADR-0005).
- **Tests**: `tests/` at the repo root with an offline pytest suite —
  investing math pinned to hand-computed values, plus a subprocess import
  guard for every package module, discovered via `pkgutil` (ADR-0006).
- **AGENTS.md**: tests-placement rule, running and install instructions,
  conventions.
- **Security**: the demo credentials in the email module redacted — it
  now reads the gitignored config file like production code. The full
  email work is #37; credential rotation stays with the maintainer
  (#27).
- **`.gitignore`:** rewritten for Python (the old entries ignored a
  future `README.txt`); `email_passwd.init` and `TOKEN` stay ignored.

## Evidence

- Fresh clone + Python 3.12 venv: both requirement tiers install with
  pip; `pytest` passes 21 tests offline.
- Before: four files failed to parse at all; there was no test suite.

## Decisions

Recorded as ADRs in `docs/adr/`: 0001 (package layout), 0002
(data-source boundary — upcoming tickets), 0003 (yfinance — upcoming
tickets), 0004 (list-of-dicts — upcoming ticket #32), 0005
(requirements), 0006 (offline tests), 0007 (deferred Sheets import).

## Review

Two-axis review (standards + spec) ran against the branch; its findings
shaped the follow-up commit: credential redaction, honest AGENTS.md
wording, `pkgutil` test discovery, and the `beautifulsoup4` drop.
