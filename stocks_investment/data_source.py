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
"""

import pandas as pd
import yfinance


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
        Open, High, Low, Close, Adj Close, and Volume.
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
        history = raw[
            ["Open", "High", "Low", "Close", "Adj Close", "Volume"]
        ].copy()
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
