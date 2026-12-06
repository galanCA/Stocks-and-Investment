"""Price history through the data-source boundary (ADR-0002).

The stock class must fetch its trade_history exclusively through an
injectable data source: the default wraps yfinance; tests inject a
fixture source, so everything here runs offline. Pins the acceptance
criteria of ticket #31: requested date ranges are honored (the days
parameter and explicit from/to dates), weekly candles aggregate
correctly — first partial week included, each candle labeled with its
week's opening trading day — and history is rounded to two decimals.
"""

import datetime

import numpy as np
import pandas as pd
import pytest

from stocks_investment.data_source import DataSource
from stocks_investment.stock import stock


class FakeDataSource(DataSource):
    """Fixture boundary: records requests, returns canned daily data."""

    def __init__(self, daily=None):
        self.requests = []
        self.daily = daily if daily is not None else make_daily(
            ["2024-01-01", "2024-01-02"],
            opens=[10, 11],
            highs=[12, 13],
            lows=[9, 10],
            closes=[11, 12],
            volumes=[100, 110],
        )

    def daily_history(self, ticker, start=None, end=None):
        self.requests.append((ticker, start, end))
        return self.daily.copy()


def make_daily(dates, opens, highs, lows, closes, volumes, adj_closes=None):
    return pd.DataFrame(
        {
            "Open": opens,
            "High": highs,
            "Low": lows,
            "Close": closes,
            "Adj Close": adj_closes if adj_closes is not None else closes,
            "Volume": volumes,
        },
        index=pd.DatetimeIndex(dates),
    )


TWO_WEEKS_DAILY = make_daily(
    [
        "2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05",
        "2024-01-08", "2024-01-09", "2024-01-10", "2024-01-11", "2024-01-12",
    ],
    opens=[10, 11, 12, 13, 14, 15, 16, 17, 18, 19],
    highs=[12, 13, 14, 15, 16, 17, 18, 19, 20, 21],
    lows=[9, 10, 11, 12, 13, 14, 15, 16, 17, 18],
    closes=[11, 12, 13, 14, 15, 16, 17, 18, 19, 20],
    volumes=[100, 110, 120, 130, 140, 200, 210, 220, 230, 240],
)


class TestDailyHistory:
    def test_daily_history_comes_from_the_boundary(self):
        source = FakeDataSource()
        tck = stock("X", days=30, data_source=source)
        assert len(source.requests) == 1
        assert source.requests[0][0] == "X"
        pd.testing.assert_frame_equal(tck.trade_history, source.daily)

    def test_days_parameter_bounds_the_fetch(self):
        source = FakeDataSource()
        stock("X", days=400, data_source=source)
        ticker, start, end = source.requests[0]
        assert end - start == datetime.timedelta(days=400)

    def test_explicit_from_to_dates_are_passed_through(self):
        source = FakeDataSource()
        stock(
            "X",
            from_date=datetime.datetime(2024, 1, 1),
            to_date=datetime.datetime(2024, 2, 1),
            data_source=source,
        )
        assert source.requests[0] == (
            "X",
            datetime.datetime(2024, 1, 1),
            datetime.datetime(2024, 2, 1),
        )

    def test_history_is_rounded_to_two_decimals(self):
        daily = make_daily(
            ["2024-01-01"],
            opens=[10.123456],
            highs=[11.129999],
            lows=[9.987654],
            closes=[10.555555],
            volumes=[100],
        )
        tck = stock("X", days=10, data_source=FakeDataSource(daily))
        assert tck.trade_history["Close"].iloc[0] == pytest.approx(10.56)
        assert tck.trade_history["Open"].iloc[0] == pytest.approx(10.12)
        assert tck.trade_history["Low"].iloc[0] == pytest.approx(9.99)


class TestWeeklyHistory:
    def test_full_weeks_aggregate_with_opening_day_labels(self):
        tck = stock(
            "X", period="weekly", days=30, data_source=FakeDataSource(TWO_WEEKS_DAILY)
        )
        weekly = tck.trade_history
        assert list(weekly.index) == [
            pd.Timestamp("2024-01-01"),
            pd.Timestamp("2024-01-08"),
        ]
        first = weekly.iloc[0]
        assert first["Open"] == 10
        assert first["Close"] == 15
        assert first["High"] == 16
        assert first["Low"] == 9
        assert first["Volume"] == 600
        assert first["Adj Close"] == 15
        second = weekly.iloc[1]
        assert second["Open"] == 15
        assert second["Close"] == 20
        assert second["Volume"] == 1100

    def test_explicit_from_to_with_weekly_period(self):
        source = FakeDataSource(TWO_WEEKS_DAILY)
        tck = stock(
            "X",
            period="weekly",
            from_date=datetime.datetime(2024, 1, 1),
            to_date=datetime.datetime(2024, 1, 31),
            data_source=source,
        )
        assert list(tck.trade_history.index) == [
            pd.Timestamp("2024-01-01"),
            pd.Timestamp("2024-01-08"),
        ]
        assert tck.trade_history["Close"].iloc[-1] == 20

    def test_first_partial_week_is_its_own_candle(self):
        # Trading starts Wednesday: Jan 1-2 missing, Jan 3-5 present.
        partial_head = TWO_WEEKS_DAILY.iloc[2:]
        tck = stock(
            "X", period="weekly", days=30, data_source=FakeDataSource(partial_head)
        )
        weekly = tck.trade_history
        assert list(weekly.index) == [
            pd.Timestamp("2024-01-03"),
            pd.Timestamp("2024-01-08"),
        ]
        first = weekly.iloc[0]
        assert first["Open"] == 12  # Wednesday's open
        assert first["Close"] == 15
        assert first["High"] == 16
        assert first["Low"] == 11
        assert first["Volume"] == 390

    def test_last_partial_week_is_its_own_candle(self):
        # Week 2 only has Monday-Wednesday.
        partial_tail = TWO_WEEKS_DAILY.iloc[:8]
        tck = stock(
            "X", period="weekly", days=30, data_source=FakeDataSource(partial_tail)
        )
        weekly = tck.trade_history
        assert list(weekly.index) == [
            pd.Timestamp("2024-01-01"),
            pd.Timestamp("2024-01-08"),
        ]
        second = weekly.iloc[1]
        assert second["Open"] == 15
        assert second["Close"] == 18  # Wednesday's close
        assert second["High"] == 19
        assert second["Low"] == 14
        assert second["Volume"] == 630

    def test_year_boundary_weeks_do_not_split(self):
        # Dec 30-31 2024 (Mon-Tue) + Jan 1-3 2025 (Wed-Fri) = one ISO week.
        spanning = make_daily(
            ["2024-12-30", "2024-12-31", "2025-01-01", "2025-01-02", "2025-01-03"],
            opens=[10, 11, 12, 13, 14],
            highs=[11, 12, 13, 14, 15],
            lows=[9, 10, 11, 12, 13],
            closes=[10.5, 11.5, 12.5, 13.5, 14.5],
            volumes=[100, 110, 120, 130, 140],
        )
        tck = stock(
            "X", period="weekly", days=30, data_source=FakeDataSource(spanning)
        )
        assert len(tck.trade_history) == 1
        assert tck.trade_history.index[0] == pd.Timestamp("2024-12-30")
        assert tck.trade_history["Close"].iloc[0] == pytest.approx(14.5)
        assert tck.trade_history["Volume"].iloc[0] == 600


class TestBoundaryContract:
    def test_fake_is_a_data_source(self):
        assert isinstance(FakeDataSource(), DataSource)

    def test_base_class_daily_history_is_abstract(self):
        with pytest.raises(NotImplementedError):
            DataSource().daily_history("X")
