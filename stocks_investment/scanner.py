"""Checkpointed screening over ticker universes (ADR-0010)."""

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
from uuid import uuid4

from filelock import FileLock

from .data_source import BatchedPriceDataSource, YFinanceDataSource
from .sheets import SheetsClient, write_run_block
from .value_investment_lookup import screen_candidate

UNIVERSES = ("watchlist", "nasdaq", "other", "sp500", "full")
BASE_PAUSE = 0.5
RETRY_DELAYS = (2, 4, 8)
NON_COMMON_SECURITY = re.compile(
    r"\b(?:preferred (?:stock|shares|securities|units)|"
    r"(?:warrants?|rights?|units?|notes?|debentures?)(?:$|,|\s+(?:to|each|consisting)\b))",
    re.IGNORECASE,
)


class ScanPaused(RuntimeError):
    """The Run can be resumed using its checkpoint."""


class Checkpoint:
    def __init__(self, path, state):
        self.path = path
        self.state = state
        self.results = state["results"]

    @classmethod
    def open(cls, path, options, resolve_tickers):
        if path.exists():
            with path.open(encoding="utf-8") as handle:
                state = json.load(handle)
            if state.get("version") != 1:
                raise ValueError(f"Unsupported checkpoint format: {path}; use a new path")
            if state["options"] != options:
                raise ValueError(f"Scan options differ from {path}; use the original options or a new path")
            return cls(path, state)

        state = {
            "version": 1,
            "date": datetime.date.today().isoformat(),
            "run_id": uuid4().hex,
            "options": options,
            "tickers": list(dict.fromkeys(resolve_tickers())),
            "results": {},
        }
        checkpoint = cls(path, state)
        checkpoint.save()
        return checkpoint

    def save(self):
        # A sibling temporary file keeps replacement atomic on the same disk.
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete=False
        )
        temporary = Path(handle.name)
        try:
            with handle:
                json.dump(self.state, handle, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)


def _exchange_tickers(rows, symbol_key):
    return [
        row[symbol_key] for row in rows
        if row.get("ETF") == "N" and row.get("Test Issue") != "Y"
        and not NON_COMMON_SECURITY.search(row.get("Security Name", "").strip().rsplit(" - ", 1)[-1])
    ]


def _resolve_universe(universe, tickers, source):
    if universe == "watchlist":
        return tickers
    if universe == "sp500":
        return [row["Symbol"] for row in source.sp500_tickers()]
    listed_tickers = []
    if universe in ("nasdaq", "full"):
        listed_tickers.extend(_exchange_tickers(source.nasdaq_tickers(), "Symbol"))
    if universe in ("other", "full"):
        listed_tickers.extend(_exchange_tickers(source.other_tickers(), "NASDAQ Symbol"))
    return listed_tickers


def _default_checkpoint_path(options):
    digest = hashlib.sha256(json.dumps(options, sort_keys=True).encode()).hexdigest()[:16]
    return Path(".checkpoints") / f"{options['universe']}-{datetime.date.today()}-{digest}.json"


def _screen_with_backoff(ticker, source, criteria, sleeper, checkpoint_path):
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            return screen_candidate(ticker, source, **criteria)
        except Exception as error:
            if attempt == len(RETRY_DELAYS):
                raise ScanPaused(
                    f"{ticker}: {error}. Resume with --checkpoint {checkpoint_path}"
                ) from error
            delay = RETRY_DELAYS[attempt]
            print(f"{ticker}: {error}; retrying in {delay}s")
            sleeper(delay)


def _export(checkpoint, client, candidates):
    state = checkpoint.state
    destination = [client.spreadsheet_id, client.tab]
    if "sheet" in state and state["sheet"] != destination:
        raise ValueError("This checkpoint is already bound to a different research sheet")
    if state.get("exported"):
        return

    # Pin the destination before sending so a retry uses the same tab and ID.
    if "sheet" not in state:
        state["sheet"] = destination
        checkpoint.save()
    write_run_block(client, candidates, run_date=state["date"], run_id=state["run_id"])
    print("Run block saved to the research sheet")
    state["exported"] = True
    checkpoint.save()


def run_scan(universe, tickers=None, data_source=None, sleeper=time.sleep,
             checkpoint_path=None, sheets_client=None, **criteria):
    """Run or resume a scan and return its passing tickers in universe order."""
    if universe not in UNIVERSES:
        raise ValueError(f"unknown universe: {universe}")
    watchlist = list(dict.fromkeys(tickers)) if tickers is not None else []
    if universe == "watchlist" and not watchlist:
        raise ValueError("the watchlist universe needs tickers")
    if universe != "watchlist" and watchlist:
        raise ValueError("tickers can only be specified for the watchlist universe")

    options = {"universe": universe, "watchlist": watchlist, "criteria": criteria}
    path = Path(checkpoint_path) if checkpoint_path is not None else _default_checkpoint_path(options)
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock", timeout=0):
        listing_source = data_source if data_source is not None else YFinanceDataSource()
        checkpoint = Checkpoint.open(
            path, options, lambda: _resolve_universe(universe, watchlist, listing_source)
        )
        run_tickers = checkpoint.state["tickers"]
        print(f"Run {checkpoint.state['date']} over {universe}: {len(run_tickers)} tickers (checkpoint: {path})")
        remaining = [ticker for ticker in run_tickers if ticker not in checkpoint.results]
        source = data_source if data_source is not None else BatchedPriceDataSource(tickers=remaining)
        for position, ticker in enumerate(run_tickers, start=1):
            if ticker in checkpoint.results:
                continue
            candidate = _screen_with_backoff(ticker, source, criteria, sleeper, path)
            checkpoint.results[ticker] = candidate
            checkpoint.save()
            verdict = "candidate" if candidate is not None else "rejected"
            print(f"{position}/{len(run_tickers)} {ticker}: {verdict}")
            sleeper(BASE_PAUSE)

        candidates = [checkpoint.results[ticker] for ticker in run_tickers
                      if checkpoint.results[ticker] is not None]
        passed = [candidate["ticker"] for candidate in candidates]
        print(f"Candidates: {len(passed)} of {len(run_tickers)} — {passed}")
        if sheets_client is not None:
            _export(checkpoint, sheets_client, candidates)
        return passed


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the Screener over a ticker universe")
    parser.add_argument("universe", choices=UNIVERSES)
    parser.add_argument("--tickers", nargs="+", help="the watchlist universe's tickers")
    parser.add_argument("--checkpoint", help="path for a new Run or an existing Run to resume")
    parser.add_argument("--highprice", type=float, default=10000)
    parser.add_argument("--max-pe", "--min-pe", type=float, default=26.5,
                        dest="min_price_earnings", metavar="PE")
    parser.add_argument("--max-pb", type=float, default=1.0, dest="max_price_book_value")
    parser.add_argument("--min-ratio", "--max-ratio", type=float, default=2.0,
                        dest="max_current_ratio", metavar="RATIO")
    parser.add_argument("--min-revenue", type=float, default=500000, dest="min_total_revenue")
    parser.add_argument("--min-earnings", type=float, default=0, dest="min_earnings_stability")
    parser.add_argument("--earnings-years", type=int, default=10, dest="years_earnings_stability")
    parser.add_argument("--min-growth", type=float, default=26, dest="min_earnings_growth")
    parser.add_argument("--no-dividends", action="store_true", help="disable the dividend criterion")
    args = parser.parse_args(argv)

    sheets_client = None
    try:
        sheets_client = SheetsClient.from_config("email_passwd.init")
    except ValueError as error:
        print(f"Research sheet not configured ({error}); candidates will only print")

    run_scan(
        args.universe, tickers=args.tickers, checkpoint_path=args.checkpoint,
        sheets_client=sheets_client, highprice=args.highprice,
        min_price_earnings=args.min_price_earnings, max_price_book_value=args.max_price_book_value,
        max_current_ratio=args.max_current_ratio, min_earnings_growth=args.min_earnings_growth,
        min_total_revenue=args.min_total_revenue, min_earnings_stability=args.min_earnings_stability,
        years_earnings_stability=args.years_earnings_stability,
        dividends_on=not args.no_dividends,
    )


if __name__ == "__main__":
    try:
        main()
    except ScanPaused as error:
        raise SystemExit(str(error)) from error
