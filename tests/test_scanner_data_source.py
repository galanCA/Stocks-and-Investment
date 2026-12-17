"""Offline tests for the scanner-facing boundary pieces (ADR-0010).

The batched price source, the strict per-symbol fallback it serves
shortfalls with, the exchange-ticker translation for Yahoo, the shared
throttling check, and the stock module's ticker-universe wrappers.
Every fixture enters through the data-source boundary (ADR-0006) — the
yfinance surfaces themselves are pinned by faking exactly the payload
shapes the provider produces.
"""

import numpy as np
import pandas as pd
import pytest
import requests
import yfinance
from yfinance.exceptions import YFException, YFRateLimitError, YFTzMissingError

from stocks_investment import data_source
from stocks_investment.data_source import (
    BatchedPriceDataSource,
    DataSource,
    ProviderError,
    YFinanceDataSource,
    is_throttling,
    yahoo_symbol,
)

from stocks_investment.stock import (
    getNASDAQTickerList,
    getOtherTickerList,
    getSP500TickerList,
)

from fakes import make_closes_history, make_daily

CANONICAL_COLUMNS = [
    "Open", "High", "Low", "Close", "Adj Close", "Volume",
]


def yahoo_empty_payload():
    """The shape yfinance returns for a missing or delisted ticker
    (utils.empty_df): canonical columns, no rows, a loose plain index —
    the index that crashes naive index normalization."""
    empty = pd.DataFrame(index=[], data={column: np.nan for column in CANONICAL_COLUMNS})
    empty.index.name = "Date"
    return empty


def multi_ticker_payload(frames):
    """A yfinance.multi-ticker download payload: one frame per symbol
    merged under a (Price, Ticker) column MultiIndex, everything
    reindexed to the shared date index — the layout download() produces
    under group_by='column'."""
    index = pd.DatetimeIndex(["2024-01-02", "2024-01-03"])
    aligned = {}
    for symbol, frame in frames.items():
        aligned[symbol] = frame.reindex(index) if not frame.empty else frame
    merged = pd.concat(aligned, axis=1, keys=list(aligned), names=["Ticker", "Price"])
    merged.columns = merged.columns.swaplevel(0, 1)
    return merged



class StrictStub(DataSource):
    """The strict per-symbol path, as an injectable fixture: records
    the calls and serves canned frames, or raises."""

    def __init__(self, frames=None, error=None):
        self.calls = []
        self.frames = frames if frames is not None else {}
        self.error = error

    def daily_history(self, ticker, start=None, end=None):
        self.calls.append((ticker, start, end))
        if self.error is not None:
            raise self.error
        return self.frames.get(ticker, pd.DataFrame()).copy()


def recording_download(result_by_ticker):
    """A chunk-download fixture: returns the canned frames, records
    the (tickers, start, end) it was asked for."""
    calls = []
    receiver = calls

    def download(tickers, start=None, end=None):
        receiver.append((list(tickers), start, end))
        return {
            ticker: frame
            for ticker, frame in result_by_ticker.items()
            if ticker in tickers
        }

    download.calls = calls
    return download


class TestChunkServing:
    def test_a_chunk_downloads_once_and_serves_its_neighbors(self):
        download = recording_download({
            "AAA": make_closes_history([10, 11]),
            "BBB": make_closes_history([20, 21]),
        })
        source = BatchedPriceDataSource(
            ["AAA", "BBB", "CCC"], chunk_size=2,
            download=download, strict_source=StrictStub(),
        )
        assert source.daily_history("AAA")["Close"].iloc[-1] == pytest.approx(11)
        assert source.daily_history("BBB")["Close"].iloc[-1] == pytest.approx(21)
        # one download for the whole chunk, only its two tickers asked
        assert download.calls == [(["AAA", "BBB"], None, None)]

    def test_the_returned_frame_is_a_copy(self):
        download = recording_download({"AAA": make_closes_history([10, 11])})
        source = BatchedPriceDataSource(["AAA"], download=download)
        served = source.daily_history("AAA")
        served["Close"] = 0.0
        assert source.daily_history("AAA")["Close"].iloc[-1] == pytest.approx(11)

    def test_scan_window_stears_the_chunk_download(self):
        download = recording_download({"AAA": make_closes_history([10])})
        BatchedPriceDataSource(
            ["AAA", "BBB"], chunk_size=1, download=download,
            start="2024-06-01", end="2026-12-17",
        ).daily_history("AAA")
        assert download.calls == [(["AAA"], "2024-06-01", "2026-12-17")]

    def test_explicit_window_stears_the_first_chunk_download(self):
        download = recording_download({
            "AAA": make_closes_history([10, 11]),
            "BBB": make_closes_history([20, 21]),
        })
        source = BatchedPriceDataSource(
            ["AAA", "BBB"], chunk_size=2, download=download,
            start="2024-06-01", end="2026-12-17",
        )
        source.daily_history("AAA", start="2024-01-01", end="2024-12-31")
        source.daily_history("BBB")  # already served from the chunk
        assert download.calls == [(
            ["AAA", "BBB"], "2024-01-01", "2024-12-31",
        )]

    def test_off_universe_ticker_is_its_own_chunk(self):
        download = recording_download({"ZZZ": make_closes_history([30, 31])})
        source = BatchedPriceDataSource(
            ["AAA", "BBB"], chunk_size=2, download=download,
        )
        assert source.daily_history("ZZZ")["Close"].iloc[-1] == pytest.approx(31)
        assert download.calls == [(["ZZZ"], None, None)]


class TestBatchShortfall:
    def test_a_missing_symbol_falls_back_to_strict_history(self):
        strict = StrictStub({"AAA": make_closes_history([10, 11])})
        source = BatchedPriceDataSource(
            ["AAA", "BBB", "CCC"], chunk_size=2, download=lambda *a, **k: {},
            start="2024-06-01", end="2026-12-17", strict_source=strict,
        )
        served = source.daily_history("AAA")
        assert served["Close"].iloc[-1] == pytest.approx(11)
        # the strict call carries the scan window, under the caller's
        # own ticker string
        assert strict.calls == [("AAA", "2024-06-01", "2026-12-17")]

    def test_the_strict_result_is_cached(self):
        download = recording_download({})
        strict = StrictStub({"AAA": make_closes_history([10, 11])})
        source = BatchedPriceDataSource(
            ["AAA"], download=download, strict_source=strict,
        )
        source.daily_history("AAA")
        source.daily_history("AAA")
        assert len(download.calls) == 1
        assert len(strict.calls) == 1

    def test_strict_throttling_propagates(self):
        strict = StrictStub(error=YFRateLimitError())
        source = BatchedPriceDataSource(
            ["AAA"], chunk_size=1, download=recording_download({}),
            strict_source=strict,
        )
        with pytest.raises(YFRateLimitError) as raised:
            source.daily_history("AAA")
        assert is_throttling(raised.value)

    def test_an_empty_batch_result_counts_as_missing(self):
        strict = StrictStub({"AAA": make_closes_history([10, 11])})
        empty = pd.DataFrame(columns=CANONICAL_COLUMNS)
        source = BatchedPriceDataSource(
            ["AAA"], download=recording_download({"AAA": empty}),
            strict_source=strict,
        )
        assert source.daily_history("AAA")["Close"].iloc[-1] == pytest.approx(11)
        # the empty payload is not treated as usable chunk data
        assert "AAA" not in source._cache or not source._cache["AAA"].empty

    def test_neighbors_stay_cached_when_the_requested_ticker_fails(self):
        # The chunk download carries AAA and BBB, but only BBB made it
        # back; AAA falls through to strict history, which throttles.
        # BBB must survive, because the neighbors are cached before the
        # requested ticker falls back.
        download = recording_download({"BBB": make_closes_history([20, 21])})
        strict = StrictStub(error=YFRateLimitError())
        source = BatchedPriceDataSource(
            ["AAA", "BBB"], chunk_size=2, download=download,
            strict_source=strict,
        )
        with pytest.raises(YFRateLimitError):
            source.daily_history("AAA")
        assert source.daily_history("BBB")["Close"].iloc[-1] == pytest.approx(21)
        assert len(download.calls) == 1


class TestCanonicalDailyHistory:
    def test_a_missing_ticker_yields_the_canonical_empty_frame(self):
        raw = yahoo_empty_payload()
        frame = YFinanceDataSource._canonical_daily_history(raw)
        assert frame.empty
        assert list(frame.columns) == CANONICAL_COLUMNS
        assert frame.index.name == "Date"

    def test_plain_payloads_normalize_to_trading_day_candles(self):
        daily = make_daily(
            ["2024-01-02", "2024-01-03"],
            opens=[10, 11], highs=[12, 13], lows=[9, 10],
            closes=[11, 12], volumes=[100, 110],
        )
        daily.index = daily.index.tz_localize("UTC")  # as Yahoo serves it
        raw = daily.copy()
        raw["Dividends"] = 0.0  # provider extras are dropped
        frame = YFinanceDataSource._canonical_daily_history(raw)
        assert list(frame.columns) == CANONICAL_COLUMNS
        assert list(frame.index) == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]
        assert frame["Close"].iloc[-1] == pytest.approx(12)

    def test_batched_frames_match_the_strict_shape(self):
        merged = multi_ticker_payload({"AAA": make_closes_history([10, 11])})
        sub = merged.xs("AAA", axis=1, level="Ticker")
        sub = sub[CANONICAL_COLUMNS].dropna(how="all")
        frame = YFinanceDataSource._canonical_daily_history(sub)
        assert frame.index.name == "Date"
        assert list(frame.columns) == CANONICAL_COLUMNS
        assert frame["Close"].iloc[-1] == pytest.approx(11)



class TestBoundedCache:
    def test_the_cache_holds_at_most_one_chunk(self):
        download = recording_download({
            f"T{i}": make_closes_history([i + 10.0]) for i in range(5)
        })
        source = BatchedPriceDataSource(
            [f"T{i}" for i in range(5)], chunk_size=3, download=download,
        )
        for i in range(5):
            source.daily_history(f"T{i}")
        assert len(source._cache) == 3

    def test_the_default_retention_is_the_chunk_size(self):
        source = BatchedPriceDataSource(["A", "B", "C"], chunk_size=5)
        assert source.cache_size == 5

    def test_a_smaller_retention_re_downloads_when_visited_again(self):
        download = recording_download({
            "A": make_closes_history([10, 11]),
            "B": make_closes_history([20, 21]),
        })
        source = BatchedPriceDataSource(
            ["A", "B"], chunk_size=2, download=download,
            cache_size=1, strict_source=StrictStub(),
        )
        source.daily_history("A")
        source.daily_history("B")  # A's frame is the one evicted
        assert source.daily_history("B")["Close"].iloc[-1] == pytest.approx(21)
        source.daily_history("A")  # so A is fetched again
        # one download per chunk visit, for only what is missing
        assert [call[0] for call in download.calls] == [
            ["A", "B"], ["B"], ["A"],
        ]



class TestYahooSymbols:
    @pytest.mark.parametrize("ticker,expected", [
        ("BF.A", "BF-A"),
        ("BRK.B", "BRK-B"),
        ("AAC.U", "AAC-U"),
        ("BFH$A", "BFH-A"),
        ("AAPL", "AAPL"),
        ("BRK-B", "BRK-B"),
        ("RIO.AX", "RIO.AX"),
        ("0700.HK", "0700.HK"),
    ])
    def test_class_notation_translates_and_correct_tickers_survive(self, ticker, expected):
        assert yahoo_symbol(ticker) == expected


class TestLiveBatchDownload:
    def test_yahoo_receives_translated_symbols_and_keys_are_kept(self, monkeypatch):
        received = []

        def fake_download(symbols, start=None, end=None, **kwargs):
            received.append(list(symbols))
            return multi_ticker_payload({
                "BF-A": make_closes_history([9, 10]),
                "AAPL": make_closes_history([11, 12]),
            })

        monkeypatch.setattr(yfinance, "download", fake_download)
        source = BatchedPriceDataSource(["BF.A", "AAPL"])
        result = source._download_as_dict(["BF.A", "AAPL"], start=None, end=None)
        assert received == [["BF-A", "AAPL"]]

        assert list(result) == ["BF.A", "AAPL"]
        assert result["BF.A"]["Close"].iloc[-1] == pytest.approx(10)
        assert result["AAPL"]["Close"].iloc[-1] == pytest.approx(12)

    def test_off_universe_symbols_pass_through_untouched(self, monkeypatch):
        received = []

        def fake_download(symbols, start=None, end=None, **kwargs):
            received.append(list(symbols))
            return multi_ticker_payload({"BP.L": make_closes_history([5, 6])})

        monkeypatch.setattr(yfinance, "download", fake_download)
        source = BatchedPriceDataSource(["AAPL"])
        result = source._download_as_dict(["BP.L"])
        assert received == [["BP.L"]]
        assert "BP.L" in result

    def test_an_all_nan_payload_is_not_a_result(self, monkeypatch):
        def fake_download(symbols, start=None, end=None, **kwargs):
            # the shape a rate-limited chunk download returns: an empty,
            # all-NaN subframe per ticker, aligned to the union index
            dates = pd.DatetimeIndex(["2024-01-02", "2024-01-03"])
            hollow = pd.DataFrame(np.nan, index=dates, columns=CANONICAL_COLUMNS)
            return multi_ticker_payload({"AAPL": hollow})

        monkeypatch.setattr(yfinance, "download", fake_download)
        source = BatchedPriceDataSource(["AAPL"])
        assert source._download_as_dict(["AAPL"]) == {}

    def test_a_flat_single_ticker_payload_still_splits(self, monkeypatch):
        def fake_download(symbols, start=None, end=None, **kwargs):
            return make_closes_history([10, 11])

        monkeypatch.setattr(yfinance, "download", fake_download)
        source = BatchedPriceDataSource(["AAA", "BBB"])
        result = source._download_as_dict(["AAA"])
        assert ["AAA"] == list(result)
        assert result["AAA"]["Close"].iloc[-1] == pytest.approx(11)


class TestThrottling:
    def test_the_provider_rate_limit_error_is_recognized(self):
        assert is_throttling(YFRateLimitError()) is True

    def test_rejection_text_is_recognized(self):
        assert is_throttling(
            ValueError("Too Many Requests. Rate limited. Try after a while.")
        ) is True

    def test_a_plain_http_429_is_recognized(self):
        assert is_throttling(
            RuntimeError("429 Client Error: Too Many Requests for url")
        ) is True

    def test_other_failures_are_not_throttling(self):
        assert is_throttling(ValueError("no timezone found")) is False
        assert is_throttling(KeyError("Open")) is False

    def test_the_plain_source_propagates_throttling(self, monkeypatch):
        class ThrottledTicker:
            def __init__(self, ticker):
                pass

            def history(self, start=None, end=None, interval="1d", auto_adjust=False):
                raise YFRateLimitError()

        monkeypatch.setattr(yfinance, "Ticker", ThrottledTicker)
        with pytest.raises(YFRateLimitError):
            YFinanceDataSource().daily_history("AAPL")


class TestStrictFallbackPath:
    def patch_ticker(self, monkeypatch, payload, fetched):
        class FakeTicker:
            def __init__(self, ticker):
                fetched.append(ticker)

            def history(self, start=None, end=None, interval="1d", auto_adjust=False):
                if isinstance(payload, Exception):
                    raise payload
                return payload() if callable(payload) else payload.copy()

        monkeypatch.setattr(data_source.yfinance, "Ticker", FakeTicker)

    def test_a_clearly_missing_symbol_yields_the_canonical_empty_frame(self, monkeypatch):
        fetched = []
        self.patch_ticker(monkeypatch, YFTzMissingError("DEAD"), fetched)
        source = BatchedPriceDataSource(
            ["DEAD"], download=recording_download({}),
            strict_source=None,
        )
        frame = source.daily_history("DEAD")
        assert frame.empty
        assert list(frame.columns) == CANONICAL_COLUMNS
        assert frame.index.name == "Date"
        # the universe class-dotted ticker went out in Yahoo's form
        assert fetched == ["DEAD"]

    def test_the_strict_path_translates_universe_class_tickers(self, monkeypatch):
        fetched = []
        self.patch_ticker(monkeypatch, yahoo_empty_payload, fetched)
        source = BatchedPriceDataSource(
            ["BF.A", "AAPL"], download=recording_download({}),
        )
        source.daily_history("BF.A")
        assert fetched == ["BF-A"]  # 'BF.A' in Yahoo's own class notation

    @pytest.mark.parametrize(
        ("ticker", "exchange_tickers", "expected"),
        [("BF.A", True, "BF-A"), ("VOD.L", False, "VOD.L")],
    )
    def test_profile_uses_the_same_ticker_dialect_as_prices(
        self, monkeypatch, ticker, exchange_tickers, expected,
    ):
        fetched = []

        def provider_ticker(name):
            fetched.append(name)
            return _StatementLess(name)

        monkeypatch.setattr(yfinance, "Ticker", provider_ticker)
        source = BatchedPriceDataSource([ticker], exchange_tickers=exchange_tickers)
        source.profile(ticker)
        assert fetched == [expected]


    def test_strict_throttling_propagates_through_the_missing_call(self, monkeypatch):
        fetched = []
        self.patch_ticker(monkeypatch, YFRateLimitError(), fetched)
        source = BatchedPriceDataSource(
            ["DEAD"], download=recording_download({}),
        )
        with pytest.raises(YFRateLimitError) as raised:
            source.daily_history("DEAD")
        assert is_throttling(raised.value)

    def test_real_strict_data_reaches_the_caller_and_the_cache(self, monkeypatch):
        fetched = []
        self.patch_ticker(
            monkeypatch, lambda: make_closes_history([40, 41]), fetched,
        )
        source = BatchedPriceDataSource(
            ["AAA"], download=recording_download({}),
        )
        assert source.daily_history("AAA")["Close"].iloc[-1] == pytest.approx(41)
        # and a second visit does not touch the provider again
        assert source.daily_history("AAA")["Close"].iloc[-1] == pytest.approx(41)
        assert fetched == ["AAA"]


class _InfoRefuser:
    """A yfinance Ticker whose profile fetch fails like the provider's
    does: swallowed into an empty info dict under the default
    configuration, raised while the boundary asks for failures."""

    def __init__(self, ticker):
        pass

    @property
    def info(self):
        if yfinance.config.debug.hide_exceptions:
            return {}
        raise requests.exceptions.HTTPError(
            "404 Client Error: Not Found for url"
        )


class _InfoKeyError:
    """A provider response that parses into a KeyError — the
    extraordinary failure the retyping exists for."""

    def __init__(self, ticker):
        pass

    @property
    def info(self):
        raise KeyError("quote field missing from provider response")


class _RefusingStatements:
    """A yfinance Ticker whose statement fetch is refused: swallowed
    to None under the default configuration, raised while the boundary
    asks for failures."""

    def __init__(self, ticker):
        pass

    @property
    def info(self):
        return {}

    @property
    def income_stmt(self):
        if yfinance.config.debug.hide_exceptions:
            return None
        raise YFException("Empty fundamentals-timeseries result")


class _StatementLess:
    """A healthy ticker the provider serves an empty statement table
    for, which is data absence, not a failure."""

    def __init__(self, ticker):
        pass

    @property
    def info(self):
        return {}

    @property
    def income_stmt(self):
        return pd.DataFrame()


class _ThrottledStatements:
    """A statement fetch where the provider's own rate-limit error
    reaches the boundary untouched."""

    def __init__(self, ticker):
        pass

    @property
    def info(self):
        return {}

    @property
    def income_stmt(self):
        raise YFRateLimitError()


class TestProviderFailureContract:
    def patch_ticker(self, monkeypatch, ticker_class):
        monkeypatch.setattr(data_source.yfinance, "Ticker", ticker_class)

    def test_provider_error_is_a_runtime_error_subtype(self):
        assert issubclass(ProviderError, RuntimeError)
        assert not issubclass(ProviderError, (ValueError, KeyError))

    def test_a_provider_internal_key_error_is_retitled(self, monkeypatch):
        self.patch_ticker(monkeypatch, _InfoKeyError)
        source = BatchedPriceDataSource(["AAPL"])
        with pytest.raises(ProviderError) as raised:
            source.profile("AAPL")
        assert "profile for AAPL" in str(raised.value)
        assert isinstance(raised.value.__cause__, KeyError)

    def test_a_verdict_guard_cannot_swallow_a_provider_failure(self, monkeypatch):
        # the shape the scanner wires: a (ValueError, KeyError) guard
        # around the call must not record a provider failure as a
        # missing-data verdict
        self.patch_ticker(monkeypatch, _InfoKeyError)
        source = BatchedPriceDataSource(["AAPL"])
        try:
            source.profile("AAPL")
        except (ValueError, KeyError):
            pytest.fail("the provider failure slipped into data absence")
        except ProviderError:
            pass

    def test_the_provider_s_own_failures_stay_their_own(self, monkeypatch):
        self.patch_ticker(monkeypatch, _InfoRefuser)
        source = BatchedPriceDataSource(["AAPL"])
        with pytest.raises(requests.exceptions.HTTPError) as raised:
            source.profile("AAPL")
        assert type(raised.value) is requests.exceptions.HTTPError

    def test_a_throttled_provider_call_propagates_its_rate_limit_error(
            self, monkeypatch):
        self.patch_ticker(monkeypatch, _ThrottledStatements)
        source = BatchedPriceDataSource(["AAPL"])
        with pytest.raises(YFRateLimitError) as raised:
            source.income_statements("AAPL")
        assert is_throttling(raised.value)

    def test_a_hidden_statement_failure_is_raised_not_silenced(self, monkeypatch):
        # the default configuration turns a refused statement fetch
        # into a None frame; the adapter asks the provider to raise
        self.patch_ticker(monkeypatch, _RefusingStatements)
        source = BatchedPriceDataSource(["AAPL"])
        with pytest.raises(YFException):
            source.income_statements("AAPL")

    def test_a_statement_less_ticker_is_data_absence_not_a_failure(
            self, monkeypatch):
        # an empty statement table from a healthy response stays on the
        # missing-data path: [] out, business ValueError later
        self.patch_ticker(monkeypatch, _StatementLess)
        source = BatchedPriceDataSource(["AAPL"])
        assert source.income_statements("AAPL") == []

    def test_daily_history_re_types_internal_provider_value_errors(self):
        def failing_download(tickers, start=None, end=None):
            raise KeyError("Open missing in provider payload")

        source = BatchedPriceDataSource(["AAPL"], download=failing_download)
        with pytest.raises(ProviderError) as raised:
            source.daily_history("AAPL")
        assert isinstance(raised.value.__cause__, KeyError)

    def test_the_provider_configuration_is_restored(self, monkeypatch):
        self.patch_ticker(monkeypatch, _StatementLess)
        source = BatchedPriceDataSource(["AAPL"])
        assert source.income_statements("AAPL") == []  # a call that succeeds
        assert yfinance.config.debug.hide_exceptions is True
        self.patch_ticker(monkeypatch, _RefusingStatements)
        with pytest.raises(YFException):  # and a call that fails
            source.income_statements("AAPL")
        assert yfinance.config.debug.hide_exceptions is True


class TickerStub(DataSource):
    """A boundary fake serving canned ticker-table rows verbatim."""

    NASDAQ = [
        {"Symbol": "AAPL", "Security Name": "Apple Inc.", "ETF": "N"},
        {"Symbol": "AAAA", "Security Name": "An ETF", "ETF": "Y"},
    ]
    OTHER = [
        {"ACT Symbol": "BF.A", "Exchange": "N", "ETF": "N",
         "NASDAQ Symbol": "BF.A"},
        {"ACT Symbol": "AAAA", "Exchange": "N", "ETF": "Y",
         "NASDAQ Symbol": "AAAA"},
    ]
    SP500 = [{"Symbol": "BRK.B", "Security": "Berkshire Hathaway"},
             {"Symbol": "AAPL", "Security": "Apple Inc."}]

    def __init__(self):
        self.calls = []

    def nasdaq_tickers(self):
        self.calls.append("nasdaq_tickers")
        return [dict(row) for row in self.NASDAQ]

    def other_tickers(self):
        self.calls.append("other_tickers")
        return [dict(row) for row in self.OTHER]

    def sp500_tickers(self):
        self.calls.append("sp500_tickers")
        return [dict(row) for row in self.SP500]


class TestTickerUniverseWrappers:
    def test_the_nasdaq_table_wraps_the_boundary_rows_as_pandas(self):
        stub = TickerStub()
        table = getNASDAQTickerList(stub)
        assert isinstance(table, pd.DataFrame)
        pd.testing.assert_frame_equal(table, pd.DataFrame(TickerStub.NASDAQ))
        # rows stay verbatim: flags intact for the scanner's filters,
        # and no symbol is rewritten here
        assert list(table["ETF"]) == ["N", "Y"]
        assert stub.calls == ["nasdaq_tickers"]

    def test_the_other_exchanges_table_wraps_the_boundary_rows(self):
        stub = TickerStub()
        table = getOtherTickerList(stub)
        assert isinstance(table, pd.DataFrame)
        pd.testing.assert_frame_equal(table, pd.DataFrame(TickerStub.OTHER))
        assert table.iloc[0]["ACT Symbol"] == "BF.A"

    def test_the_sp500_table_wraps_the_boundary_rows(self):
        stub = TickerStub()
        table = getSP500TickerList(stub)
        assert isinstance(table, pd.DataFrame)
        pd.testing.assert_frame_equal(table, pd.DataFrame(TickerStub.SP500))

    def test_the_wrappers_accept_the_class_defaults(self):
        # without an injected source the wrappers use the live boundary;
        # offline, only the injection seam is pinned here
        assert callable(getNASDAQTickerList)
        assert callable(getOtherTickerList)
        assert callable(getSP500TickerList)
