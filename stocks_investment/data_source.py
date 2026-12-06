"""The data-source boundary (ADR-0002).

This module is the ONLY place in the package that talks to the network.
Business logic — the stock class, the screener, the portfolio tracker —
consumes data through a :class:`DataSource` and never fetches directly.
Tests inject fixture-backed implementations, so the offline test mandate
(ADR-0006) holds: swapping providers touches this module and nothing
else.

The default implementation wraps yfinance (ADR-0003). Ticket #31 lands
price history here; ticket #32 extends it with fundamentals, profile
info, and dividends.
"""

import pandas as pd
import yfinance


class DataSource:
    """The boundary interface consumed by the rest of the package.

    Implementations fetch data on demand. Methods return plain
    pandas objects normalized to the shapes the business logic expects;
    they do not round, cache, or restructure beyond normalization.
    """

    def daily_history(self, ticker, start=None, end=None):
        """Return the ticker's daily OHLCV history as a DataFrame.

        The index is a DatetimeIndex of trading days; the columns are
        Open, High, Low, Close, Adj Close, and Volume.
        """
        raise NotImplementedError


class YFinanceDataSource(DataSource):
    """The default boundary implementation, backed by yfinance."""

    def daily_history(self, ticker, start=None, end=None):
        raw = yfinance.Ticker(ticker).history(
            start=start, end=end, interval="1d", auto_adjust=False
        )
        history = raw[
            ["Open", "High", "Low", "Close", "Adj Close", "Volume"]
        ].copy()
        history.index = pd.DatetimeIndex(history.index.date)
        history.index.name = "Date"
        return history
