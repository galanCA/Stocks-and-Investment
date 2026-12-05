# Two-tier requirements with lower-bound floors

Status: accepted (implemented in PR #42, ticket #30)

The old exact pins (TensorFlow 1.15 era) cannot install on Python 3.12 —
GitHub reports roughly 495 vulnerabilities from them. Requirements are
now two tiers with `>=` floors: a core tier for the analysis modules and
a full tier adding the Sheets/email integrations and pytest. This is a
personal toolkit, not a published library: installability on a current
Python beats reproducibility of a dead environment.

## Consequences

- `lxml` stays in requirements although no module imports it directly —
  it is the `pandas.read_html` parsing engine for the S&P 500
  ticker-list scrape. Do not "clean" it away.
- The old `==` pins are not coming back unless the project becomes a
  published library with consumers.
