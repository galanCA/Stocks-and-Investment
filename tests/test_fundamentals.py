"""Fundamentals through the data-source boundary (ADR-0002, ADR-0004).

Statements, profile info, and dividends arrive through an injectable
DataSource; the canonical in-memory representation is a list of
per-period dicts, each row keyed by 'date' (ADR-0004). Screener-critical
metrics — trailing P/E, price-to-book, book value per share, outstanding
shares, market cap — compute on that shape. Unimplemented metrics raise
clean errors; missing data raises clear errors, never sentinel values.
"""

import pandas as pd
import pytest

from stocks_investment.data_source import DataSource
from stocks_investment.stock import stock


INCOME_ANNUAL = [
    {
        "date": "2023-12-31",
        "Revenue": 45_700_000_000.0,
        "EPS": 2.35,
        "netIncome": 10_700_000_000.0,
        "ebit": 13_000_000_000.0,
        "interestExpense": 500_000_000.0,
    },
    {
        "date": "2022-12-31",
        "Revenue": 43_000_000_000.0,
        "EPS": 2.19,
        "netIncome": 9_500_000_000.0,
        "ebit": 11_000_000_000.0,
        "interestExpense": 400_000_000.0,
    },
]

BALANCE_ANNUAL = [
    {
        "date": "2023-12-31",
        "totalStockholderEquity": 25_000_000_000.0,
        "Total current assets": 30_000_000_000.0,
        "Total current liabilities": 25_000_000_000.0,
        "Total debt": 35_000_000_000.0,
        "Cash and cash equivalents": 15_000_000_000.0,
        "Goodwill and Intangible Assets": 12_000_000_000.0,
        "totalLiab": 60_000_000_000.0,
    },
    {
        "date": "2022-12-31",
        "totalStockholderEquity": 23_000_000_000.0,
        "Total current assets": 27_000_000_000.0,
        "Total current liabilities": 22_000_000_000.0,
        "Total debt": 33_000_000_000.0,
        "Cash and cash equivalents": 13_000_000_000.0,
        "Goodwill and Intangible Assets": 11_000_000_000.0,
        "totalLiab": 55_000_000_000.0,
    },
]

PROFILE = {
    "marketCap": 240_000_000_000.0,
    "sharesOutstanding": 4_310_000_000.0,
    "currentRatio": 1.2,
    "trailingEps": 2.35,
    "priceToBook": 9.0,
}

INCOME_QUARTERLY = [
    {
        "date": "2026-09-30",
        "Revenue": 12_000_000_000.0,
        "EPS": 0.78,
        "netIncome": 3_300_000_000.0,
    },
    {
        "date": "2026-06-30",
        "Revenue": 11_500_000_000.0,
        "EPS": 0.74,
        "netIncome": 3_100_000_000.0,
    },
]

PRICE_HISTORY = pd.DataFrame(
    {
        "Open": [54.0, 55.0],
        "High": [55.5, 56.0],
        "Low": [53.5, 54.5],
        "Close": [54.5, 55.0],
        "Adj Close": [54.5, 55.0],
        "Volume": [1_000_000, 1_100_000],
    },
    index=pd.DatetimeIndex(["2026-12-03", "2026-12-04"]),
)


def dividend_series(years):
    dates = [f"{y}-02-15" for y in years]
    return pd.Series(
        [0.10] * len(dates),
        index=pd.DatetimeIndex(dates),
        name="Dividends",
    )


class FakeFundamentalsSource(DataSource):
    """Fixture boundary: canned statements, profile, dividends."""

    def __init__(self, dividends=None, profile=None, income=None):
        self.calls = []
        self.dividends_data = (
            dividends
            if dividends is not None
            else dividend_series(range(2006, 2026))
        )
        self.profile_data = profile if profile is not None else PROFILE
        self.income_data = income if income is not None else INCOME_ANNUAL

    def daily_history(self, ticker, start=None, end=None):
        self.calls.append(("daily", ticker))
        return PRICE_HISTORY.copy()

    def income_statements(self, ticker, timeline="annual"):
        self.calls.append(("income", timeline))
        if timeline == "quarterly":
            return [dict(row) for row in INCOME_QUARTERLY]
        return [dict(row) for row in self.income_data]

    def balance_statements(self, ticker, timeline="annual"):
        self.calls.append(("balance", timeline))
        return [dict(row) for row in BALANCE_ANNUAL]

    def cash_statements(self, ticker, timeline="annual"):
        self.calls.append(("cash", timeline))
        return [{"date": "2023-12-31", "dividendsPaid": -4_000_000_000.0}]

    def profile(self, ticker):
        self.calls.append(("profile", ticker))
        return dict(self.profile_data)

    def dividends(self, ticker):
        self.calls.append(("dividends", ticker))
        return self.dividends_data.copy()


def make_stock(source):
    return stock("KO", data_source=source)


class TestStatementLoading:
    def test_income_statements_are_lists_of_period_dicts(self):
        tck = make_stock(FakeFundamentalsSource())
        rows = tck.income("annual")
        assert isinstance(rows, list)
        assert rows[0]["date"] == "2023-12-31"
        assert rows[0]["Revenue"] == 45_700_000_000.0
        assert rows[1]["date"] == "2022-12-31"

    def test_balance_and_cash_load_the_same_way(self):
        tck = make_stock(FakeFundamentalsSource())
        assert tck.balance("annual")[0]["totalStockholderEquity"] == 25_000_000_000.0
        assert tck.cash("annual")[0]["dividendsPaid"] == -4_000_000_000.0

    def test_profile_loads_normalized_fields(self):
        tck = make_stock(FakeFundamentalsSource())
        profile = tck.profile()
        assert profile["marketCap"] == 240_000_000_000.0
        assert profile["sharesOutstanding"] == 4_310_000_000.0
        assert profile["currentRatio"] == 1.2

    def test_timeline_switch_invalidates_cached_statements(self):
        source = FakeFundamentalsSource()
        tck = make_stock(source)
        tck.income("annual")
        tck.income("annual")  # cached, no new fetch
        assert source.calls.count(("income", "annual")) == 1
        tck.income("quarterly")
        assert source.calls.count(("income", "quarterly")) == 1

    def test_quarterly_income_rows_load(self):
        tck = make_stock(FakeFundamentalsSource())
        rows = tck.income("quarterly")
        assert rows[0]["date"] == "2026-09-30"
        assert rows[0]["EPS"] == 0.78
        assert rows[1]["date"] == "2026-06-30"

    def test_empty_statements_raise_and_do_not_poison_the_cache(self):
        class EmptyIncomeSource(FakeFundamentalsSource):
            def income_statements(self, ticker, timeline="annual"):
                return []

        tck = make_stock(EmptyIncomeSource())
        with pytest.raises(ValueError, match="income statements"):
            tck.income("annual")
        # the failed fetch must not cache: it raises again, not returns []
        with pytest.raises(ValueError, match="income statements"):
            tck.income("annual")

    def test_invalid_timeline_raises(self):
        tck = make_stock(FakeFundamentalsSource())
        with pytest.raises(ValueError, match="timeline"):
            tck.income("biennial")


class TestScreenerCriticalMetrics:
    def test_outstanding_shares_and_market_cap(self):
        tck = make_stock(FakeFundamentalsSource())
        assert tck.outstandingShares() == 4_310_000_000.0
        assert tck.marketCap() == 240_000_000_000.0

    def test_book_value_per_share_from_equity_and_shares(self):
        tck = make_stock(FakeFundamentalsSource())
        bvps = tck.bookValuePerShare()
        assert bvps == pytest.approx(25_000_000_000.0 / 4_310_000_000.0)

    def test_price_per_book_value(self):
        tck = make_stock(FakeFundamentalsSource())
        result = tck.pricePerBookValue()
        expected = 55.0 / (25_000_000_000.0 / 4_310_000_000.0)
        assert result == pytest.approx(expected)

    def test_trailing_eps_and_pe(self):
        tck = make_stock(FakeFundamentalsSource())
        assert tck.trailingEPS() == pytest.approx(2.35)
        assert tck.trailingPE() == pytest.approx(55.0 / 2.35)

    def test_missing_profile_data_raises_clearly(self):
        source = FakeFundamentalsSource(profile={"mktCap": 1.0})
        tck = make_stock(source)
        with pytest.raises(ValueError, match="sharesOutstanding"):
            tck.bookValuePerShare()


class TestDividends:
    def test_dividend_continuity_passes_with_unbroken_history(self):
        source = FakeFundamentalsSource(dividends=dividend_series(range(2006, 2026)))
        tck = make_stock(source)
        assert tck.dividendHist(20) is True

    def test_dividend_continuity_fails_on_a_gap(self):
        years = [y for y in range(2006, 2026) if y != 2015]
        source = FakeFundamentalsSource(dividends=dividend_series(years))
        tck = make_stock(source)
        assert tck.dividendHist(20) is False

    def test_suspended_payer_fails_continuity(self):
        # Paid 2004-2023, then stopped: the most recent dividend is too
        # old, so a suspension cannot hide inside old history.
        source = FakeFundamentalsSource(dividends=dividend_series(range(2004, 2024)))
        tck = make_stock(source)
        assert tck.dividendHist(20) is False


class TestUnimplementedMetrics:
    @pytest.mark.parametrize(
        "method", ["forwardPE", "PEG", "ROTS", "EBITDA", "beta"]
    )
    def test_stubs_raise_not_implemented(self, method):
        tck = make_stock(FakeFundamentalsSource())
        with pytest.raises(NotImplementedError):
            getattr(tck, method)()
