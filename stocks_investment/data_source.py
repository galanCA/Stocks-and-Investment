"""The data-source boundary (ADR-0002).

This module is the ONLY place in the package that talks to the network.
Business logic — the stock class, the screener, the portfolio tracker —
consumes data through a :class:`DataSource` and never fetches directly.
Tests inject fixture-backed implementations, so the offline test mandate
(ADR-0006) holds: swapping providers touches this module and nothing
else.

The default implementation wraps yfinance (ADR-0003). Statement line
items are normalized to the project's canonical keys, and values come
back as plain floats (None for missing), so business logic never sees
provider vocabulary. The canonical representation is a list of per-period
dicts, each row carrying a 'date' key (ADR-0004), most recent first.

The boundary never swallows provider throttling: a rate-limit
rejection propagates to the caller so long scans can back off and
resume (ADR-0010). :func:`is_throttling` is the shared check for
recognizing those errors across yfinance releases.
"""

import io
import re
from collections import OrderedDict
from threading import RLock

import pandas as pd
import requests
import yfinance
from yfinance.exceptions import YFTickerMissingError

# yfinance exposes its rate-limit exception from the exceptions module;
# older releases may not have it, and the classification below falls
# back to message matching.
try:
    from yfinance.exceptions import YFRateLimitError as _YFRateLimitError
    _RATE_LIMIT_ERRORS = (_YFRateLimitError,)
except ImportError:
    _RATE_LIMIT_ERRORS = ()

_THROTTLING_MARKERS = ("too many requests", "rate limit")

# The canonical daily-history columns (the DataSource interface's daily
# history contract), shared by the strict and batched price paths.
_CANONICAL_DAILY_COLUMNS = (
    "Open", "High", "Low", "Close", "Adj Close", "Volume",
)


def is_throttling(error):
    """True when the provider's error is a rate-limit rejection.

    Throttling is never wrapped or masked by the boundary: the error the
    provider raised propagates intact. This predicate lets long-running
    callers (a full-market scan, ADR-0010) recognize those errors and
    back off instead of crashing, covering yfinance's own exception
    class plus plain 429 / Too-Many-Requests failures whose message
    carries the provider's rejection text.
    """
    if isinstance(error, _RATE_LIMIT_ERRORS):
        return True
    message = str(error).lower()
    return any(marker in message for marker in _THROTTLING_MARKERS)


# US exchange tables spell class shares with a dot ('BF.A', 'BRK.A'), and
# preferred depositary shares with a dollar sign ('BFH$A'); Yahoo's chart
# endpoint serves them under a hyphen ('BF-A', 'BFH-A').
_EXCHANGE_CLASS_SYMBOL = re.compile(
    r"^(?P<root>[^.]+)(?P<separator>[.$])(?P<marker>[A-Z])$"
)
_NON_COMMON_SECURITY = re.compile(
    r"\b(?:preferred (?:stock|shares|securities|units)|"
    r"(?:warrants?|rights?|units?|notes?|debentures?)(?:$|,|\s+(?:to|each|consisting)\b))",
    re.IGNORECASE,
)


def yahoo_symbol(ticker):
    """Yahoo's quote symbol for an exchange-table ticker.

    Only single-letter class and preferred-share markers are rewritten
    ('BF.A' -> 'BF-A', 'BFH$A' -> 'BFH-A'); everything else — plain
    symbols, already-hyphenated Yahoo symbols, and Yahoo-native
    multi-letter exchange suffixes such as 'RIO.AX' — passes through
    unchanged, so correct tickers are preserved.

    Intended for symbols coming from the exchange ticker tables; this
    is a pure translation and the caller keeps its own ticker strings
    as data keys.
    """
    match = _EXCHANGE_CLASS_SYMBOL.match(ticker)
    if match:
        return "%s-%s" % (match.group("root"), match.group("marker"))
    return ticker


# yfinance exposes one ConfigMgr singleton at its top level (yfinance
# 1.x and newer); older releases lack it, and the batched adapter then
# serves its per-ticker calls without touching provider configuration.
_PROVIDER_CONFIG = getattr(yfinance, "config", None)
_PROVIDER_CONFIG_LOCK = RLock()


class ProviderError(RuntimeError):
    """A provider-call failure dressed in a data-absence shape.

    The full-universe scan (ADR-0010) must tell data absence apart from
    the provider failing: the screener's verdict guards catch
    (ValueError, KeyError) around the per-ticker calls, so a provider
    failure arriving in one of those shapes — the provider's own
    internals raising them while parsing a broken response — would be
    recorded as a verdict instead of backing off and retrying. The
    batched adapter re-types those failures to this RuntimeError
    subtype and chains the original failure (error.__cause__; its text
    stays in the message, so :func:`is_throttling` still recognizes a
    throttled one). yfinance's own exceptions propagate untouched.
    """



class DataSource:
    """The boundary interface consumed by the rest of the package.

    Implementations fetch data on demand. Methods return plain pandas
    objects or lists of dicts normalized to the shapes the business
    logic expects; they do not round, cache, or restructure beyond
    normalization.
    """

    def daily_history(self, ticker, start=None, end=None):
        """Return the ticker's daily OHLCV history as a DataFrame.

        The index is a DatetimeIndex of trading days; the columns are
        Open, High, Low, Close, Adj Close, and Volume. A clearly
        missing or delisted ticker returns a well-formed empty frame
        (the canonical empty frame); provider throttling raises, so
        callers can back off (ADR-0010).
        """
        raise NotImplementedError

    def income_statements(self, ticker, timeline="annual"):
        """Return income statements as a list of per-period dicts.

        Rows are most recent first, each with a 'date' key ('YYYY-MM-DD')
        and line items under their canonical keys ('Revenue', 'EPS',
        'netIncome', 'ebit', 'interestExpense', ...).
        """
        raise NotImplementedError

    def balance_statements(self, ticker, timeline="annual"):
        """Return balance sheet statements as a list of per-period dicts.

        Canonical keys include 'totalStockholderEquity',
        'Total current assets', 'Total current liabilities', 'Total debt',
        'Cash and cash equivalents', 'Goodwill and Intangible Assets',
        'totalLiab'.
        """
        raise NotImplementedError

    def cash_statements(self, ticker, timeline="annual"):
        """Return cash flow statements as a list of per-period dicts.

        Canonical keys include 'dividendsPaid', 'depreciation'.
        """
        raise NotImplementedError

    def profile(self, ticker):
        """Return the ticker's profile as a flat dict.

        Canonical keys: 'marketCap', 'sharesOutstanding', 'currentRatio',
        'trailingEps', 'trailingPE', 'priceToBook'.
        """
        raise NotImplementedError

    def dividends(self, ticker):
        """Return the ticker's dividend history as a Series.

        DatetimeIndex ascending, values are dividend amounts.
        """
        raise NotImplementedError

    def nasdaq_tickers(self):
        """Return the NASDAQ-listed ticker table as a list of dicts.

        Rows carry the exchange's columns, including 'Symbol' and the
        'ETF' flag used to filter for common stocks.
        """
        raise NotImplementedError

    def other_tickers(self):
        """Return the other-exchanges ticker table as a list of dicts.

        Rows carry 'NASDAQ Symbol' and the 'ETF' flag.
        """
        raise NotImplementedError

    def sp500_tickers(self):
        """Return the S&P 500 constituent table as a list of dicts
        carrying 'Symbol'."""
        raise NotImplementedError

    def listed_tickers(self, universe):
        """Tickers eligible for screening, independent of the feed columns."""
        if universe == "sp500":
            return [row["Symbol"] for row in self.sp500_tickers()]
        tickers = []
        if universe in ("nasdaq", "full"):
            tickers.extend(self._equities(self.nasdaq_tickers(), "Symbol"))
        if universe in ("other", "full"):
            tickers.extend(self._equities(self.other_tickers(), "NASDAQ Symbol"))
        return tickers

    @staticmethod
    def _equities(rows, ticker_column):
        for row in rows:
            security = row.get("Security Name", "").rsplit(" - ", 1)[-1].strip()
            if row.get("ETF") == "N" and row.get("Test Issue") != "Y" and not _NON_COMMON_SECURITY.search(security):
                yield row[ticker_column]


class YFinanceDataSource(DataSource):
    """The default boundary implementation, backed by yfinance.

    Known statement line items are mapped to the project's canonical
    keys; unmapped provider line items pass through under their provider
    names, so consumers must treat unknown keys as optional.
    """

    INCOME_KEY_MAP = {
        "Total Revenue": "Revenue",
        "Diluted EPS": "EPS",
        "Net Income": "netIncome",
        "EBIT": "ebit",
        "Interest Expense": "interestExpense",
    }

    BALANCE_KEY_MAP = {
        "Stockholders Equity": "totalStockholderEquity",
        "Current Assets": "Total current assets",
        "Current Liabilities": "Total current liabilities",
        "Total Debt": "Total debt",
        "Cash And Cash Equivalents": "Cash and cash equivalents",
        "Goodwill And Intangible Assets": "Goodwill and Intangible Assets",
        "Goodwill And Other Intangible Assets": "Goodwill and Intangible Assets",
        "Total Liabilities Net Minority Interest": "totalLiab",
    }

    CASH_KEY_MAP = {
        "Depreciation And Amortization": "depreciation",
        "Cash Dividends Paid": "dividendsPaid",
    }

    PROFILE_KEYS = (
        "marketCap",
        "sharesOutstanding",
        "currentRatio",
        "trailingEps",
        "trailingPE",
        "priceToBook",
    )

    def daily_history(self, ticker, start=None, end=None):
        raw = yfinance.Ticker(ticker).history(
            start=start, end=end, interval="1d", auto_adjust=False
        )
        return self._canonical_daily_history(raw)

    @staticmethod
    def _canonical_daily_history(raw):
        """The canonical daily-history frame. A missing or delisted
        ticker surfaces as the canonical empty frame — well-formed
        columns over an empty DatetimeIndex — instead of the provider's
        empty payload, whose loose index shape is not a DataFrame of
        trading-day candles. Throttling, by contrast, raises on the
        fetch itself and never reaches this normalization.
        """
        columns = list(_CANONICAL_DAILY_COLUMNS)
        if raw is None or raw.empty:
            empty = pd.DataFrame(columns=columns)
            empty.index = pd.DatetimeIndex([])
            empty.index.name = "Date"
            return empty
        history = raw[columns].copy()
        history.index = pd.DatetimeIndex(history.index.date)
        history.index.name = "Date"
        return history

    def income_statements(self, ticker, timeline="annual"):
        api = yfinance.Ticker(ticker)
        frame = self._statement_frame(api, timeline, "income_stmt", "quarterly_income_stmt")
        rows = self._statement_rows(frame, self.INCOME_KEY_MAP)
        rows = self._revenue_fallback(rows)
        shares = api.info.get("sharesOutstanding")
        return self._derive_eps(rows, shares)

    def balance_statements(self, ticker, timeline="annual"):
        api = yfinance.Ticker(ticker)
        frame = self._statement_frame(api, timeline, "balance_sheet", "quarterly_balance_sheet")
        return self._statement_rows(frame, self.BALANCE_KEY_MAP)

    def cash_statements(self, ticker, timeline="annual"):
        api = yfinance.Ticker(ticker)
        frame = self._statement_frame(api, timeline, "cashflow", "quarterly_cashflow")
        return self._statement_rows(frame, self.CASH_KEY_MAP)

    def profile(self, ticker):
        info = yfinance.Ticker(ticker).info
        return {
            key: float(info[key])
            for key in self.PROFILE_KEYS
            if info.get(key) is not None
        }

    def dividends(self, ticker):
        return yfinance.Ticker(ticker).dividends

    @staticmethod
    def _nasdaq_trader_lines(filename):
        """The NASDAQ trader FTP directory listing, split into rows."""
        from ftplib import FTP

        ftp = FTP("ftp.nasdaqtrader.com", timeout=30)
        try:
            ftp.login()
            ftp.cwd("SymbolDirectory")
            lines = []
            ftp.retrlines("RETR %s" % filename, lines.append)
        finally:
            ftp.quit()
        return [line.split("|") for line in lines]

    def _symbol_rows(self, filename):
        """The directory listing as dicts, one per listed ticker.

        The listing ends with a 'File Creation Time' footer line and may
        carry blank padding; short rows and the footer are dropped so a
        row that is not a ticker never enters the table.
        """
        rows = self._nasdaq_trader_lines(filename)
        if not rows:
            return []
        header = rows[0]
        return [
            dict(zip(header, row))
            for row in rows[1:]
            if len(row) == len(header)
            and not row[0].startswith("File Creation Time")
        ]

    def nasdaq_tickers(self):
        return self._symbol_rows("nasdaqlisted.txt")

    def other_tickers(self):
        return self._symbol_rows("otherlisted.txt")

    def sp500_tickers(self):
        # Wikipedia rejects the default pandas user-agent with 403;
        # fetch with our own and parse the HTML in memory
        response = requests.get(
            "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
            headers={
                "User-Agent": "stocks-and-investment/revival (personal research screener)"
            },
            timeout=30,
        )
        response.raise_for_status()
        table = pd.read_html(io.StringIO(response.text))[0]
        return table.to_dict("records")

    @staticmethod
    def _statement_frame(api, timeline, annual_name, quarterly_name):
        return getattr(
            api, annual_name if timeline == "annual" else quarterly_name
        )

    @staticmethod
    def _revenue_fallback(rows):
        """Yahoo serves revenue under drifting row names — 'Total
        Revenue' on some days, 'Operating Revenue' on others. Normalize
        the canonical 'Revenue' from whichever synonym is populated."""
        for row in rows:
            if row.get("Revenue") is None:
                operating = row.get("Operating Revenue")
                if operating is not None:
                    row["Revenue"] = operating
        return rows

    @staticmethod
    def _derive_eps(rows, shares):
        """Yahoo income statements do not carry EPS rows; derive EPS per
        period from diluted net income available to common stockholders
        over outstanding shares. Share-count changes over the years are
        accepted as screening noise. Rows that already carry EPS, or a
        missing share count, are left untouched.
        """
        if not rows or "EPS" in rows[0] or not shares:
            return rows
        for row in rows:
            diluted_ni = row.get("Diluted NI Availto Com Stockholders")
            if diluted_ni is None:
                diluted_ni = row.get("netIncome")
            if diluted_ni is not None:
                row["EPS"] = diluted_ni / shares
        return rows

    @staticmethod
    def _statement_rows(frame, key_map):
        """Normalize a statements frame (items x periods) to per-period
        dicts with canonical keys, most recent first."""
        if frame is None or frame.empty:
            return []

        rows = []
        for date, column in frame.items():
            row = {"date": str(pd.Timestamp(date).date())}
            for item, value in column.items():
                key = key_map.get(item, item)
                if pd.isna(value):
                    row[key] = None
                else:
                    row[key] = float(value)
            if all(value is None for key, value in row.items() if key != "date"):
                continue
            rows.append(row)
        return rows


class BatchedPriceDataSource(YFinanceDataSource):
    """Serves daily history from batch-prefetched chunks of a scan's
    ticker universe (ADR-0010): a chunk of prices lands one download
    per scan step and per-ticker requests are served from memory.
    Everything else — statements, profile, dividends, universes — goes
    through the live per-ticker path inherited from YFinanceDataSource.

    When the batch comes up short for a ticker — dropped by the chunk
    download, or absent from the universe — it falls back to strict
    per-symbol history. That keeps the provider's real throttling
    visible: a rate-limit error propagates so a scan can back off and
    resume (ADR-0010), while a clearly missing or delisted ticker
    yields the canonical empty frame and is cached, so the scan never
    re-fetches it.

    The cache holds at most one chunk of frames (by default, keep the
    most recently used otherwise): a full-market scan must not hold
    every prefetched universe ticker in memory at once. Pass
    cache_size to change the retention; a size below chunk_size
    re-downloads part of the chunk when it is visited again.

    The download callable is injectable for offline tests; it receives
    (tickers, start, end) — the not-yet-cached slice of the chunk
    being served, in the caller's own ticker strings — and returns
    {ticker: canonical daily frame} keyed by those same strings. The
    optional strict_source replaces the built-in strict per-symbol
    fallback (also for offline tests); an injected source is consulted
    with the caller's ticker strings, while the built-in strict path
    translates universe tickers from exchange class notation ('BF.A')
    into Yahoo's form ('BF-A') for the fetch and keeps the caller's
    ticker strings as keys, so correct tickers are preserved.
    Off-universe tickers pass through verbatim, in Yahoo's own symbol
    dialect.

    The chunked serving ignores which window a request carries once
    its chunk is downloaded: scanning assumes one universe under one
    scan window (the constructor's start/end), with any per-call
    window only steering that chunk's first download.

    Per-ticker provider calls (daily history, statements, profile,
    dividends) raise the provider's failures visibly, for the scan to
    back off on: throttling keeps its recognizable exception, other
    provider failures keep yfinance's exceptions, and only a
    ValueError or KeyError arriving from inside a provider call is
    re-typed to ProviderError — a data-absence guard in the screener
    must not record an extraordinary provider failure as a verdict.
    Data absence itself stays exception-free at this layer (an empty
    history frame, empty statement rows, an empty profile); the
    business logic raises its own errors for it.
    """

    def __init__(self, tickers=None, chunk_size=100, start=None, end=None,
            download=None, strict_source=None, cache_size=None, exchange_tickers=True):
        super().__init__()
        self.tickers = list(tickers) if tickers is not None else []
        self.chunk_size = max(1, chunk_size)
        self.start = start
        self.end = end
        self.download = download if download is not None else self._download_as_dict
        self.strict_source = strict_source
        self.exchange_tickers = exchange_tickers
        self.cache_size = (
            self.chunk_size if cache_size is None else max(1, cache_size)
        )
        self._cache = OrderedDict()

    def _chunk_for(self, ticker):
        index = self.tickers.index(ticker)
        start = (index // self.chunk_size) * self.chunk_size
        return self.tickers[start:start + self.chunk_size]

    def daily_history(self, ticker, start=None, end=None):
        try:
            if ticker not in self._cache:
                self._prefetch(ticker, start=start, end=end)
            return self._cached_copy(ticker)
        except (ValueError, KeyError) as failure:
            raise ProviderError(
                "provider failure in daily history for %s (%s: %s)" % (
                    ticker, type(failure).__name__, failure,
                )
            ) from failure

    def _prefetch(self, ticker, start=None, end=None):
        start = start if start is not None else self.start
        end = end if end is not None else self.end
        try:
            chunk = self._chunk_for(ticker)
        except ValueError:  # off-universe: the ticker is its own chunk
            chunk = [ticker]
        missing = [t for t in chunk if t not in self._cache]
        downloaded = self.download(missing, start=start, end=end) or {}
        for chunk_ticker in missing:
            if chunk_ticker == ticker:
                continue  # the requested ticker is cached below, last
            frame = downloaded.get(chunk_ticker)
            if frame is not None and not frame.empty:
                self._remember(chunk_ticker, frame)
        frame = downloaded.get(ticker)
        if frame is not None and not frame.empty:
            self._remember(ticker, frame)
        else:
            # The chunk download came up short for this ticker: strict
            # per-symbol history. Throttling propagates (ADR-0010); a
            # clearly missing ticker yields the canonical empty frame.
            self._remember(ticker, self._strict_history(ticker, start=start, end=end))

    def _strict_history(self, ticker, start=None, end=None):
        """Strict per-symbol history for a batch shortfall.

        Throttling and other provider errors propagate untouched
        (ADR-0010); a clearly missing ticker comes back as the
        canonical empty frame.
        """
        if self.strict_source is not None:
            return self.strict_source.daily_history(ticker, start=start, end=end)
        try:
            return self._provider_call(
                f"daily history for {ticker}",
                lambda: YFinanceDataSource.daily_history(
                    self, self._yahoo_ticker(ticker), start=start, end=end),
            )
        except YFTickerMissingError:
            return self._canonical_daily_history(None)

    def _yahoo_ticker(self, ticker):
        if self.exchange_tickers and ticker in self.tickers:
            return yahoo_symbol(ticker)
        return ticker

    def _provider_call(self, label, call):
        """One strict per-ticker provider call, with its failures
        visible.

        yfinance hides provider failures by default: a rejected
        request stands in as an empty profile dict or a None
        statements frame, and a throttled fetch would surface to the
        screener as an ordinary missing-data error — a failure the
        scan must back off on (ADR-0010) recorded as a verdict
        instead. Inside this call the provider raises its failures
        instead. Throttling keeps its recognizable exception and other
        provider failures keep yfinance's own exceptions; only a
        ValueError or KeyError from the provider's internals is
        re-typed, to ProviderError, with the original chained.

        Data absence needs no exception: a healthy ticker without the
        line simply comes back empty, and the business logic raises
        for it.
        """
        with _PROVIDER_CONFIG_LOCK:
            if _PROVIDER_CONFIG is not None:
                restore = _PROVIDER_CONFIG.debug.hide_exceptions
                _PROVIDER_CONFIG.debug.hide_exceptions = False
            try:
                return call()
            except (ValueError, KeyError) as failure:
                raise ProviderError(
                    f"provider failure in {label} ({type(failure).__name__}: {failure})"
                ) from failure
            finally:
                if _PROVIDER_CONFIG is not None:
                    _PROVIDER_CONFIG.debug.hide_exceptions = restore

    def profile(self, ticker):
        return self._provider_call(
            "profile for %s" % ticker,
            lambda: YFinanceDataSource.profile(self, self._yahoo_ticker(ticker)),
        )

    def income_statements(self, ticker, timeline="annual"):
        return self._provider_call(
            "income statements for %s (%s)" % (ticker, timeline),
            lambda: YFinanceDataSource.income_statements(
                self, self._yahoo_ticker(ticker), timeline=timeline),
        )

    def balance_statements(self, ticker, timeline="annual"):
        return self._provider_call(
            "balance statements for %s (%s)" % (ticker, timeline),
            lambda: YFinanceDataSource.balance_statements(
                self, self._yahoo_ticker(ticker), timeline=timeline),
        )

    def cash_statements(self, ticker, timeline="annual"):
        return self._provider_call(
            "cash statements for %s (%s)" % (ticker, timeline),
            lambda: YFinanceDataSource.cash_statements(
                self, self._yahoo_ticker(ticker), timeline=timeline),
        )

    def dividends(self, ticker):
        return self._provider_call(
            "dividends for %s" % ticker,
            lambda: YFinanceDataSource.dividends(self, self._yahoo_ticker(ticker)),
        )

    def _remember(self, ticker, frame):
        self._cache[ticker] = frame
        self._cache.move_to_end(ticker)
        while len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)

    def _cached_copy(self, ticker):
        self._cache.move_to_end(ticker)
        return self._cache[ticker].copy()

    def _download_as_dict(self, tickers, start=None, end=None):
        """Batch download through yfinance, split per ticker into the
        canonical daily-history frames, keyed by the requested tickers.

        Exchange class notation is translated for the fetch — universe
        tickers only ('BF.A' to Yahoo's 'BF-A'); anything else passes
        through, so off-universe symbols keep Yahoo's own notation. The
        result keys keep the requested tickers. Tickers absent from
        the download, or with no usable candle rows, are simply not
        returned: the batched source then serves them through strict
        per-symbol history. Rate-limit failures surface per ticker the
        same way inside the batch download, so they still reach the
        strict path and propagate.
        """
        requested = list(tickers)
        symbols = [self._yahoo_ticker(ticker) for ticker in requested]

        with _PROVIDER_CONFIG_LOCK:
            frame = yfinance.download(
                symbols, start=start, end=end, interval="1d",
                auto_adjust=False, threads=4, progress=False,
            )
        if frame is None or frame.empty:
            return {}
        result = {}
        for ticker, symbol in zip(requested, symbols):
            try:
                if isinstance(frame.columns, pd.MultiIndex):
                    sub = frame.xs(symbol.upper(), axis=1, level="Ticker")
                else:
                    sub = frame
            except KeyError:
                continue
            sub = sub[list(_CANONICAL_DAILY_COLUMNS)].dropna(subset=["Close"])
            if sub.empty:
                continue
            result[ticker] = YFinanceDataSource._canonical_daily_history(sub)
        return result
