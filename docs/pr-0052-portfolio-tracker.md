# PR — Portfolio tracker: total value vs. principal and monthly ROI

Ticket #39 · Branch `revival/39-portfolio`

The tracker works again on modern pandas: it reads the purchase/sale
transaction Book from its own Google Sheet, reconstructs share counts
over time, and plots total investment value against Principal plus the
month-over-month ROI.

- `book_config()` reads the Book's OWN keys from the same gitignored
  key=value config file: `book_sheet=` (the spreadsheet id),
  `book_tab=` (the tab name), `google_service_account=` (or env
  `GOOGLE_APPLICATION_CREDENTIALS`). The Book sheet is distinct from
  the research sheet, so it does not reuse `sheet=`/`sheet_tab=`.
  Reads go through the in-repo `SheetsClient` (get only) — the old
  deferred `google_sheet_class` import and its TODO are gone,
  ADR-0007's last stale spot.
- `book_dataframe(rows)` — pure: the tab's rows (header first,
  mm/dd/yyyy dates, `$` money text) become the Book DataFrame, dates
  as the index. ISO dates also parse, since the values API serializes
  real date cells that way and the maintainer's Book sheet is still
  being set up.
- `Investment_data(stock_hist, Book, day_value="Close")` keeps its
  signature and semantics (the tested seam). Purchases convert by the
  Amount and the Book's Share Price; sales convert back to shares at
  the execution day's close — with a next-trading-day (then the day
  after) fallback when the market was closed, located with
  `DatetimeIndex.get_indexer_for` instead of the old hand-rolled scan.
  `Investment_data` now also RETURNS the per-date share count Series
  (added return value, the test seam; callers ignoring it are
  unaffected). An execution day beyond the fallback window raises a
  ValueError naming the date — the predecessor silently dropped such
  purchases and crashed such sales.
- The old money parser's `[1:]` slice is dropped: it mis-parsed a
  `$`-less cell by its first character. The regex strip alone handles
  `$`-prefixed and bare cells identically.
- Replaced pandas APIs, all over the file:
  - the per-ticker `Panel` → `total_investment(histories)`: concat on
    the union of the daily indexes, days before a ticker's first
    candle count as nothing, then a column sum. The old
    length-equalization block died with it.
  - `DataFrame.append` → gone with that block.
  - positional `Series[int]` datetime-index lookups → `.iloc`.
- `principal_series(Book)` — Principal per Book row in sheet order,
  purchases add, sales subtract (first row adds, as the predecessor
  did; the Book never opens with a Sale).
- `month_principals(Book, principal, today=None)` — month buckets
  dated the 1st, taking the Principal from the last Book row before
  the month's first transaction (from it, when it dated the 1st);
  months with no Book activity carry the same principal on; a run
  after the Book's last month carries the final Principal into the
  following month. The first Book month starts no bucket, the way the
  predecessor behaved. `today` is injectable for offline determinism.
- `monthly_roi(total, month_date, month_principal)` — each bucket
  month's first-trading-day investment value minus the carried
  Principal, plus the percent; a bucket without a trading day skips
  instead of crashing the run as the predecessor's index error did.
- `main(data_source=None, sheets_client=None, config_path=...,
  today=None, plot=True)` is offline-testable (ADR-0006): the client
  and data source are injectable; a None client attempts the config
  and skips with a clear message when the Book is not configured or
  the tab empty; plots only build when `plot=True` (the headless
  suite passes False); returns the pieces (totals, Principal, buckets,
  ROI, percent) so tests never touch the plotting. It no longer reads
  the email secrets (the old main pulled five email values and used
  only the sheet link). Tickes deduplicate in sheet order
  (`dict.fromkeys`) instead of the order-varying `list(set(...))`.

`tests/test_portfolio.py` — 25 offline tests: a fixture Book (2
purchases on different dates + 1 sale mid-history + an other-ticker
purchase) against a gap-laden fixture price history asserts per-date
share counts, the `Close Investment` column, execution-day fallbacks
(next-trading-day one and two days out, and the clear error past the
window), the Principal accumulator, month bucketing with the carried
inactive month, monthly ROI, the dict/concat composition (including a
ticker whose history starts late), the `book_config` keys, and the
injected-client `main()` flow plus the unconfigured/empty skips.

No live run is possible yet (the maintainer's Book sheet + service
account are still being set up); the injected-client tests are the
deliverable. The plot path was smoke-checked headless (Agg), figures
built, no windows.
