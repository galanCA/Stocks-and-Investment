# PR #49 — Fundamentals via yfinance + one canonical data structure

Ticket #32 · Squash-merged as f41caaf

The boundary grew fundamentals — statements (annual + quarterly),
profile, dividends — normalized to canonical keys, floats, all-empty
periods dropped. Fundamental_Analysis rewritten on ADR-0004's
list-of-per-period-dicts: raise-before-cache getters, date-aligned
cross-statement metrics, suspension-proof dividend continuity
(recency guard), clear errors via `__require`, clean
NotImplementedError stubs. Screener-critical metrics live:
outstandingShares, marketCap, trailingEPS/trailingPE,
bookValuePerShare, pricePerBookValue, Graham number. Yahoo realities
recorded in ADR-0003: ~4 dense statement years per ticker, and no EPS
rows (EPS derived from diluted net income over outstanding shares).

Review round: empty-statement cache poisoning (raise before caching),
quarterly fixture tests, marketCap as the canonical profile key,
`fowardPE` → `forwardPE`, the BookValuePerShare per-share bug
(was dividing by market cap), dead helpers deleted.
