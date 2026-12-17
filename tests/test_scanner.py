"""The scanner: Runs over ticker universes (ticket #35, ADR-0010).

Universe fetching goes through the data-source boundary; a Run
checkpoints each ticker's verdict as it proceeds and resumes after the
last checkpointed ticker; prices are pre-fetched in batches; the scan
paces itself politely and backs off on throttling instead of crashing.
All tests are offline through fixture boundaries and injected sleeps.
"""

import datetime
from pathlib import Path

import pandas as pd
import pytest

from stocks_investment.data_source import (
    BatchedPriceDataSource,
    DataSource,
)
from stocks_investment.scanner import ScanPaused, run_scan
from stocks_investment.sheets import SheetsClient, SheetsTransport
from test_sheets import FakeSheetsTransport


UNIVERSE = ["TEST1", "TEST2", "TEST3", "TEST4"]


class FakeUniverseSource(DataSource):
    """Fixture boundary with universe lists and per-ticker data."""

    def __init__(self, passing=("TEST1", "TEST3")):
        self.passing = passing
        self.fetched = []

    def daily_history(self, ticker, start=None, end=None):
        self.fetched.append(ticker)
        return pd.DataFrame(
            {"Open": [10.0], "High": [10.0], "Low": [10.0], "Close": [10.0],
             "Adj Close": [10.0], "Volume": [1]},
            index=pd.DatetimeIndex(["2026-12-16"]),
        )

    def nasdaq_tickers(self):
        return [{"Symbol": "TEST1", "ETF": "N"}, {"Symbol": "TEST2", "ETF": "Y"},
                {"Symbol": "TEST3", "ETF": "N"},
                {"Symbol": "TEST0", "ETF": "N", "Test Issue": "Y"},
                {"Symbol": "TESTW", "ETF": "N", "Security Name": "Issuer - Warrants"}]

    def other_tickers(self):
        return [{"NASDAQ Symbol": "TEST4", "ETF": "N"},
                {"NASDAQ Symbol": "TEST-D", "ETF": "N",
                 "Security Name": "Issuer 7% Series D Preferred Stock"}]

    def sp500_tickers(self):
        return [{"Symbol": "TEST5"}, {"Symbol": "TEST6"}]

    # screener support: candidates get the passing fixture; everything
    # else fails on the current-ratio criterion
    def income_statements(self, ticker, timeline="annual"):
        return [
            {"date": "2023-12-31", "Revenue": 50e9, "EPS": 3.0, "netIncome": 13e9},
            {"date": "2022-12-31", "Revenue": 45e9, "EPS": 2.6, "netIncome": 11e9},
            {"date": "2021-12-31", "Revenue": 40e9, "EPS": 2.2, "netIncome": 10e9},
            {"date": "2020-12-31", "Revenue": 36e9, "EPS": 1.8, "netIncome": 8e9},
        ]

    def balance_statements(self, ticker, timeline="annual"):
        return [{"date": "2023-12-31", "totalStockholderEquity": 400e9,
                 "Total current assets": 32e9, "Total current liabilities": 16e9}]

    def cash_statements(self, ticker, timeline="annual"):
        return [{"date": "2023-12-31", "dividendsPaid": -2e9}]

    def profile(self, ticker):
        if ticker in self.passing:
            return {"marketCap": 240e9, "sharesOutstanding": 4e9,
                    "currentRatio": 2.5, "trailingEps": 3.0}
        return {"marketCap": 240e9, "sharesOutstanding": 4e9,
                "currentRatio": 0.5, "trailingEps": 3.0}

    def dividends(self, ticker):
        today = datetime.date.today()
        return pd.Series(
            0.5, index=pd.DatetimeIndex(
                [f"{y}-01-01" for y in range(today.year - 20, today.year + 1)]
            )
        )


def no_sleep(_seconds):
    """An injected sleeper that never actually waits."""


class TestUniversesThroughTheBoundary:
    def test_nasdaq_universe_filters_etfs(self, tmp_path, capsys):
        passed = run_scan(
            "nasdaq", data_source=FakeUniverseSource(passing=("TEST1",)),
            sleeper=no_sleep, checkpoint_path=str(tmp_path / "run.json"),
        )
        # TEST2 is an ETF: filtered before any screening
        assert passed == ["TEST1"]

    def test_other_universe(self, tmp_path, capsys):
        passed = run_scan(
            "other", data_source=FakeUniverseSource(passing=("TEST4",)),
            sleeper=no_sleep, checkpoint_path=str(tmp_path / "run.json"),
        )
        assert passed == ["TEST4"]

    def test_sp500_universe(self, tmp_path, capsys):
        passed = run_scan(
            "sp500", data_source=FakeUniverseSource(passing=("TEST5",)),
            sleeper=no_sleep, checkpoint_path=str(tmp_path / "run.json"),
        )
        assert passed == ["TEST5"]

    def test_watchlist_universe(self, tmp_path, capsys):
        passed = run_scan(
            "watchlist", tickers=UNIVERSE,
            data_source=FakeUniverseSource(passing=("TEST1", "TEST3")),
            sleeper=no_sleep, checkpoint_path=str(tmp_path / "run.json"),
        )
        assert passed == ["TEST1", "TEST3"]

    def test_unknown_universe_raises(self, tmp_path):
        with pytest.raises(ValueError, match="universe"):
            run_scan("galaxy", sleeper=no_sleep,
                     checkpoint_path=str(tmp_path / "run.json"))

    def test_full_universe_combines_listings_without_repeating_tickers(self, tmp_path):
        class OverlappingListings(FakeUniverseSource):
            def other_tickers(self):
                return super().other_tickers() + [{"NASDAQ Symbol": "TEST1", "ETF": "N"}]

        source = OverlappingListings(passing=("TEST1", "TEST4"))
        assert run_scan("full", data_source=source, sleeper=no_sleep,
                        checkpoint_path=tmp_path / "full.json") == ["TEST1", "TEST4"]
        assert source.fetched == ["TEST1", "TEST3", "TEST4"]


class TestCheckpointResume:
    def test_a_stopped_run_resumes_without_refetching_completed_tickers(self, tmp_path):
        class InterruptedSource(FakeUniverseSource):
            def daily_history(self, ticker, start=None, end=None):
                if ticker == "TEST3":
                    raise KeyboardInterrupt
                return super().daily_history(ticker, start, end)

        options = dict(tickers=UNIVERSE, sleeper=no_sleep, checkpoint_path=tmp_path / "run.json")
        with pytest.raises(KeyboardInterrupt):
            run_scan("watchlist", data_source=InterruptedSource(passing=("TEST1",)), **options)

        source = FakeUniverseSource(passing=())
        assert run_scan("watchlist", data_source=source, **options) == ["TEST1"]
        assert source.fetched == ["TEST3", "TEST4"]

        with pytest.raises(ValueError, match="Scan options differ"):
            run_scan("watchlist", data_source=source, min_earnings_growth=5, **options)

    def test_failed_checkpoint_replacement_preserves_last_verdict(self, tmp_path, monkeypatch):
        original_replace = Path.replace
        writes = 0

        def fail_third_write(path, target):
            nonlocal writes
            writes += 1
            if writes == 3:
                raise OSError("cannot replace checkpoint")
            return original_replace(path, target)

        options = dict(tickers=UNIVERSE[:2], sleeper=no_sleep, checkpoint_path=tmp_path / "run.json")
        with monkeypatch.context() as patch:
            patch.setattr(Path, "replace", fail_third_write)
            with pytest.raises(OSError, match="cannot replace checkpoint"):
                run_scan("watchlist", data_source=FakeUniverseSource(), **options)

        source = FakeUniverseSource(passing=())
        assert run_scan("watchlist", data_source=source, **options) == ["TEST1"]
        assert source.fetched == ["TEST2"]

    def test_resume_batches_only_remaining_symbols_and_reuses_the_saved_listing(self, tmp_path, monkeypatch):
        class InterruptedSource(FakeUniverseSource):
            def daily_history(self, ticker, start=None, end=None):
                if ticker == "TEST3":
                    raise KeyboardInterrupt
                return super().daily_history(ticker, start, end)

        options = dict(sleeper=no_sleep, checkpoint_path=tmp_path / "run.json")
        with pytest.raises(KeyboardInterrupt):
            run_scan("full", data_source=InterruptedSource(), **options)

        def unexpected_listing():
            pytest.fail("resume fetched the listing again")

        def batch_source(tickers):
            assert tickers == ["TEST3", "TEST4"]
            return FakeUniverseSource()

        monkeypatch.setattr("stocks_investment.scanner.YFinanceDataSource", lambda: None)
        monkeypatch.setattr("stocks_investment.scanner.BatchedPriceDataSource", batch_source)
        monkeypatch.setattr("stocks_investment.scanner._resolve_universe",
                            lambda *args: unexpected_listing())
        assert run_scan("full", **options) == ["TEST1", "TEST3"]

    def test_export_recovers_a_committed_append_with_a_lost_response(self, tmp_path):
        class LostResponse(SheetsTransport):
            rows = []
            appends = 0

            def get(self, spreadsheet_id, tab):
                return self.rows

            def append(self, spreadsheet_id, tab, rows):
                self.appends += 1
                self.rows.extend(rows)
                raise ConnectionError("append committed, response lost")

        transport = LostResponse()
        client = SheetsClient("sheet-id", "Research", transport=transport)
        source = FakeUniverseSource(passing=("TEST1",))
        options = dict(tickers=UNIVERSE, sleeper=no_sleep, checkpoint_path=tmp_path / "run.json",
                       sheets_client=client)
        with pytest.raises(ConnectionError):
            run_scan("watchlist", data_source=source, **options)
        assert source.fetched == UNIVERSE
        assert transport.rows[0][0] == f"Run {datetime.date.today()}"
        assert transport.rows[2][:2] == ["TEST1", 10.0]

        resumed = FakeUniverseSource(passing=())
        assert run_scan("watchlist", data_source=resumed, **options) == ["TEST1"]
        assert run_scan("watchlist", data_source=resumed, **options) == ["TEST1"]
        assert resumed.fetched == []
        assert transport.appends == 1

    def test_can_export_saved_candidates_after_configuring_the_sheet(self, tmp_path):
        options = dict(tickers=["TEST1"], sleeper=no_sleep, checkpoint_path=tmp_path / "run.json")
        assert run_scan("watchlist", data_source=FakeUniverseSource(), **options) == ["TEST1"]

        transport = FakeSheetsTransport()
        client = SheetsClient("sheet-id", "Research", transport=transport)
        source = FakeUniverseSource(passing=())
        assert run_scan("watchlist", data_source=source, sheets_client=client, **options) == ["TEST1"]
        assert source.fetched == []
        [(operation, spreadsheet, tab, rows)] = [call for call in transport.calls if call[0] == "append"]
        assert (operation, spreadsheet, tab) == ("append", "sheet-id", "Research")
        assert rows[2][:2] == ["TEST1", 10.0]

    def test_separate_runs_append_distinct_blocks_even_with_no_candidates(self, tmp_path):
        transport = FakeSheetsTransport()
        client = SheetsClient("sheet-id", "Research", transport=transport)
        for name in ("first.json", "second.json"):
            assert run_scan(
                "watchlist", tickers=["TEST1"], data_source=FakeUniverseSource(passing=()),
                sleeper=no_sleep, checkpoint_path=tmp_path / name, sheets_client=client,
            ) == []

        blocks = [call[3] for call in transport.calls if call[0] == "append"]
        assert [len(block) for block in blocks] == [2, 2]
        assert blocks[0][0][0] == blocks[1][0][0]
        assert blocks[0][0][1] != blocks[1][0][1]


class TestPacingAndErrors:
    def test_temporary_price_error_is_retried_instead_of_becoming_a_rejection(self, tmp_path):
        class FlakySource(FakeUniverseSource):
            attempts = 0

            def daily_history(self, ticker, start=None, end=None):
                self.attempts += 1
                if self.attempts == 1:
                    raise RuntimeError("throttled")
                return super().daily_history(ticker, start, end)

        sleeps = []
        passed = run_scan(
            "watchlist", tickers=["TEST1"], data_source=FlakySource(),
            sleeper=sleeps.append, checkpoint_path=tmp_path / "run.json",
        )
        assert passed == ["TEST1"]
        assert sleeps == [2, 0.5]

    def test_persistent_throttling_pauses_and_leaves_ticker_for_resume(self, tmp_path):
        sleeps = []

        class ThrottledSource(FakeUniverseSource):
            def profile(self, ticker):
                if ticker == "TEST2":
                    raise ValueError("throttled")
                return super().profile(ticker)

        options = dict(tickers=UNIVERSE[:2], sleeper=sleeps.append, checkpoint_path=tmp_path / "run.json")
        with pytest.raises(ScanPaused, match="Resume with --checkpoint"):
            run_scan("watchlist", data_source=ThrottledSource(), **options)
        assert sleeps == [0.5, 2, 4, 8]
        recovered = FakeUniverseSource(passing=("TEST2",))
        assert run_scan("watchlist", data_source=recovered, **options) == ["TEST1", "TEST2"]
        assert recovered.fetched == ["TEST2"]


class TestBatchedPriceSource:
    def test_prices_are_prefetched_per_chunk_and_served_from_memory(self):
        downloads = []

        def fake_download(tickers, start=None, end=None, **kwargs):
            downloads.append(list(tickers))
            data = {}
            for ticker in tickers:
                data[ticker] = pd.DataFrame(
                    {"Open": [1.0], "High": [2.0], "Low": [0.5], "Close": [1.5],
                     "Adj Close": [1.5], "Volume": [10]},
                    index=pd.DatetimeIndex(["2026-12-16"]),
                )
            return data

        source = BatchedPriceDataSource(
            tickers=["A", "B", "C", "D"], chunk_size=2, download=fake_download
        )
        first = source.daily_history("A")
        second = source.daily_history("B")
        third = source.daily_history("C")

        # A and B share a chunk: one download for both; C pulls the next chunk
        assert downloads == [["A", "B"], ["C", "D"]]
        assert first["Close"].iloc[0] == 1.5
        assert second["Close"].iloc[0] == 1.5
        assert third["Close"].iloc[0] == 1.5

    def test_unknown_ticker_falls_back_to_a_live_fetch(self):
        def fake_download(tickers, start=None, end=None, **kwargs):
            assert tickers == ["ZZZ"]
            return {"ZZZ": pd.DataFrame(
                {"Open": [3.0], "High": [3.0], "Low": [3.0], "Close": [3.0],
                 "Adj Close": [3.0], "Volume": [1]},
                index=pd.DatetimeIndex(["2026-12-16"]),
            )}

        source = BatchedPriceDataSource(
            tickers=["A"], chunk_size=2, download=fake_download
        )
        assert source.daily_history("ZZZ")["Close"].iloc[0] == 3.0
