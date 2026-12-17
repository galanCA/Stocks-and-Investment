# PR — Google Sheets wrapper in-repo: config-driven, run-block writes

Ticket #36 (module half) · Branch `revival/36-sheets`

The wrapper that Py2GoogleDrive used to provide now lives in-repo, on the
modern google-api-python-client + google-auth stack, and the research
sheet is append-only run blocks (ADR-0009):

- `stocks_investment/sheets.py` — the research-sheet boundary. Two
  operations on `SheetsClient`: `get_values()` reads the config-named tab,
  `append_rows()` appends after its last used row. Nothing else exists on
  the boundary, so no code path can modify existing rows.
- `build_run_block(run_date, candidates)` — pure: run header carrying the
  date (`Run 2026-12-16`), the column headers (Ticker, Close, Book value
  per share, Percent to book value, Trailing PE, Current ratio, Revenue,
  EPS growth percent), then one row per Candidate in run order; missing
  values render as `""`, never None. `write_run_block()` builds and
  appends it in one append — one dated block per run — with the run date
  defaulting to today.
- `sheet_config()` reads the gitignored key=value file the email module
  already reads (`sheet=`, `sheet_tab=`, `google_service_account=`, env
  `GOOGLE_APPLICATION_CREDENTIALS` as fallback); missing/malformed
  anything raises a ValueError naming it. Missing service-account file
  likewise. `SheetsClient.from_config()` is the factory over it.
- The Google API transport is injectable (`SheetsTransport` boundary:
  `get`/`append`), mirroring the data-source boundary (ADR-0002). The
  default transport builds the real service from service-account
  credentials; tests inject a recording fake (ADR-0006). No live write is
  possible yet — the maintainer's service account is still being set up —
  so the injection IS the deliverable; wiring the real write is the lead's
  part of the ticket (`valueStocks` still raises NotImplementedError).
- The google libraries import lazily inside the default transport, so the
  module imports cleanly on the slim tier (ADR-0005) and under the
  import-guard test (ADR-0007, whose status is now superseded).

Value-investment_lookup.py and stock.py untouched — the lead wires the
screener to `write_run_block` later.
