# PR #47 — Live price history through the yfinance data-source boundary

Ticket #31 · Squash-merged as 1c986c9

The data-source boundary (ADR-0002) landed for price history: a
`DataSource` interface plus the `YFinanceDataSource` wrapper is the
package's only network-facing module; the stock class takes an
injectable `data_source` (fixture-backed in tests, live by default).
The date-range bugs fixed: the `days` parameter flows through (it was
silently a 60-day default), and the explicit from/to branch no longer
drops the `period` parameter. Weekly aggregation rewritten on ISO
weeks with opening-trading-day labels, partial weeks handled, and
year-boundary weeks unsplit. Dead price fetchers removed (Google
Finance, Yahoo HTML scraping, pandas-datareader).

Review round: the period-dropping from/to branch fixed; the dead
Method-2 block removed; the unreachable cryptocompare fetch in the
cryptocurrency class disclosed and tracked in #48.
