"""Shared fixture boundary for offline tests (ADR-0006).

One fake data source, one history builder — imported by the test modules
so fixture behavior stays consistent everywhere.
"""

import pandas as pd

from stocks_investment.data_source import DataSource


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


def make_closes_history(closes, opens=None, highs=None, lows=None):
    """A daily history from a list of closes, dated from 2024-01-01."""
    closes = [float(c) for c in closes]
    opens = opens or [c - 0.5 for c in closes]
    highs = highs or [c + 1.0 for c in closes]
    lows = lows or [c - 1.0 for c in closes]
    n = len(closes)
    return make_daily(
        pd.date_range("2024-01-01", periods=n, freq="D").strftime("%Y-%m-%d"),
        opens=opens,
        highs=highs,
        lows=lows,
        closes=closes,
        volumes=[100] * n,
    )


class FakeDataSource(DataSource):
    """Fixture boundary: records requests, returns canned daily data."""

    def __init__(self, daily=None):
        self.requests = []
        self.daily = daily if daily is not None else make_closes_history([10, 11])

    def daily_history(self, ticker, start=None, end=None):
        self.requests.append((ticker, start, end))
        return self.daily.copy()
