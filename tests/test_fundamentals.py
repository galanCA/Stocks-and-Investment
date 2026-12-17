"""Fundamentals through the data-source boundary (ADR-0002, ADR-0004).

Statements, profile info, and dividends arrive through an injectable
DataSource; the canonical in-memory representation is a list of
per-period dicts, each row keyed by 'date' (ADR-0004). Screener-critical
metrics — trailing P/E, price-to-book, book value per share, outstanding
shares, market cap — and the derived metrics — enterprise value, EV per
revenue, book value, the current ratio, debt-to-current, revenue per
share, EPS, and the Graham number — compute on that shape. Unimplemented
metrics raise clean errors; missing data raises clear errors, never
sentinel values. The sparse statement tail (ADR-0003) is skipped, not
fatal: a metric raises only when no period carries its inputs.
"""

from math import sqrt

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
        "Total debt": 32_000_000_000.0,
        "Cash and cash equivalents": 13_000_000_000.0,
        "Goodwill and Intangible Assets": 11_000_000_000.0,
        "totalLiab": 55_000_000_000.0,
    },
]

BALANCE_QUARTERLY = [
    {
        "date": "2026-09-30",
        "totalStockholderEquity": 25_000_000_000.0,
        "Total current assets": 31_000_000_000.0,
        "Total current liabilities": 20_000_000_000.0,
        "Total debt": 34_000_000_000.0,
        "Cash and cash equivalents": 16_000_000_000.0,
        "Goodwill and Intangible Assets": 12_500_000_000.0,
        "totalLiab": 58_000_000_000.0,
    },
    {
        "date": "2026-06-30",
        "totalStockholderEquity": 24_600_000_000.0,
        "Total current assets": 29_000_000_000.0,
        "Total current liabilities": 21_000_000_000.0,
        "Total debt": 33_500_000_000.0,
        "Cash and cash equivalents": 15_000_000_000.0,
        "Goodwill and Intangible Assets": 12_200_000_000.0,
        "totalLiab": 57_000_000_000.0,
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

    def __init__(self, dividends=None, profile=None, income=None, balance=None):
        self.calls = []
        self.dividends_data = (
            dividends
            if dividends is not None
            else dividend_series(range(2006, 2026))
        )
        self.profile_data = profile if profile is not None else PROFILE
        self.income_data = income if income is not None else INCOME_ANNUAL
        self.balance_data = balance if balance is not None else BALANCE_ANNUAL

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
        if timeline == "quarterly":
            return [dict(row) for row in BALANCE_QUARTERLY]
        return [dict(row) for row in self.balance_data]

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


def blank_periods(rows, missing, every_period=False):
    """Rows with chosen line items blanked to None — the sparse-tail
    shape the boundary delivers for late statements (ADR-0003): each
    period carries some lines, the missing ones are None. By default
    only the trailing period is blanked; `every_period` blanks them
    all, to exercise the "no period carries the lines" error."""
    blanked = []
    for index, row in enumerate(rows):
        if not every_period and index < len(rows) - 1:
            blanked.append(dict(row))
        else:
            blanked.append({**row, **{line: None for line in missing}})
    return blanked


class SparseStatementSource(FakeFundamentalsSource):
    """Fixture boundary blanking chosen statement lines to None,
    mirroring the sparse statement tail yfinance delivers (ADR-0003)."""

    def __init__(self, missing_balance=(), missing_income=(), every_period=False):
        super().__init__()
        self.missing_balance = set(missing_balance)
        self.missing_income = set(missing_income)
        self.every_period = every_period

    def income_statements(self, ticker, timeline="annual"):
        self.calls.append(("income", timeline))
        rows = INCOME_QUARTERLY if timeline == "quarterly" else INCOME_ANNUAL
        return blank_periods(rows, self.missing_income, self.every_period)

    def balance_statements(self, ticker, timeline="annual"):
        self.calls.append(("balance", timeline))
        rows = BALANCE_QUARTERLY if timeline == "quarterly" else BALANCE_ANNUAL
        return blank_periods(rows, self.missing_balance, self.every_period)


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
        # the latest quarterly stockholder equity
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


class TestEnterpriseValue:
    def test_ev_equals_market_cap_plus_debt_minus_cash(self):
        tck = make_stock(FakeFundamentalsSource())
        valuations = tck.enterpriseValue("annual")
        assert valuations[0]["EV"] == pytest.approx(
            240_000_000_000.0 + 35_000_000_000.0 - 15_000_000_000.0  # 260e9
        )
        assert valuations[1]["EV"] == pytest.approx(
            240_000_000_000.0 + 32_000_000_000.0 - 13_000_000_000.0  # 259e9
        )

    def test_ev_rows_mirror_the_balance_periods(self):
        tck = make_stock(FakeFundamentalsSource())
        valuations = tck.enterpriseValue("annual")
        assert [row["date"] for row in valuations] == [
            "2023-12-31", "2022-12-31",
        ]
        assert all(isinstance(row, dict) for row in valuations)

    def test_ev_refetches_the_quarterly_timeline_on_switch(self):
        source = FakeFundamentalsSource()
        tck = make_stock(source)
        tck.enterpriseValue("annual")
        valuations = tck.enterpriseValue("quarterly")
        assert source.calls.count(("balance", "quarterly")) == 1
        assert valuations[0]["date"] == "2026-09-30"
        assert valuations[0]["EV"] == pytest.approx(
            240_000_000_000.0 + 34_000_000_000.0 - 16_000_000_000.0  # 258e9
        )
        assert valuations[1]["EV"] == pytest.approx(
            240_000_000_000.0 + 33_500_000_000.0 - 15_000_000_000.0  # 258.5e9
        )

    def test_ev_skips_periods_without_the_debt_lines(self):
        # Sparse tail (ADR-0003): the trailing period lacks Total debt
        # and Cash. It is skipped — the metric stays usable over the
        # periods that carry the lines.
        tck = make_stock(
            SparseStatementSource(
                missing_balance=("Total debt", "Cash and cash equivalents")
            )
        )
        valuations = tck.enterpriseValue("annual")
        assert valuations[0]["EV"] == pytest.approx(260_000_000_000.0)
        assert "EV" not in valuations[1]
        assert valuations[1]["date"] == "2022-12-31"

    def test_ev_raises_when_no_period_carries_the_debt_lines(self):
        tck = make_stock(SparseStatementSource(
            missing_balance=("Total debt", "Cash and cash equivalents"),
            every_period=True,
        ))
        with pytest.raises(ValueError, match="Total debt"):
            tck.enterpriseValue("annual")

    def test_ev_raises_without_market_cap_in_the_profile(self):
        source = FakeFundamentalsSource(profile={"sharesOutstanding": 1.0})
        tck = make_stock(source)
        with pytest.raises(ValueError, match="marketCap"):
            tck.enterpriseValue("annual")

    def test_ev_per_revenue_is_ev_over_revenue(self):
        tck = make_stock(FakeFundamentalsSource())
        valuations = tck.EVperRevenue("annual")
        assert valuations[0]["ev_revenue"] == pytest.approx(
            260_000_000_000.0 / 45_700_000_000.0
        )
        assert valuations[1]["ev_revenue"] == pytest.approx(
            259_000_000_000.0 / 43_000_000_000.0
        )

    def test_ev_per_revenue_on_the_quarterly_timeline(self):
        tck = make_stock(FakeFundamentalsSource())
        valuations = tck.EVperRevenue("quarterly")
        assert valuations[0]["ev_revenue"] == pytest.approx(
            258_000_000_000.0 / 12_000_000_000.0
        )
        assert valuations[1]["ev_revenue"] == pytest.approx(
            258_500_000_000.0 / 11_500_000_000.0
        )

    def test_ev_per_revenue_skips_periods_without_revenue(self):
        tck = make_stock(SparseStatementSource(missing_income=("Revenue",)))
        valuations = tck.EVperRevenue("annual")
        assert "ev_revenue" in valuations[0]
        assert "ev_revenue" not in valuations[1]

    def test_ev_per_revenue_raises_when_no_period_has_both_inputs(self):
        tck = make_stock(SparseStatementSource(
            missing_income=("Revenue",),
            every_period=True,
        ))
        with pytest.raises(ValueError, match="Revenue"):
            tck.EVperRevenue("annual")


class TestBookValue:
    def test_book_value_is_current_assets_minus_goodwill_minus_current_liabilities(self):
        tck = make_stock(FakeFundamentalsSource())
        valuations = tck.bookValue("annual")
        assert valuations[0]["Book value"] == pytest.approx(
            30_000_000_000.0 - 12_000_000_000.0 - 25_000_000_000.0  # -7e9
        )
        assert valuations[1]["Book value"] == pytest.approx(
            27_000_000_000.0 - 11_000_000_000.0 - 22_000_000_000.0  # -6e9
        )

    def test_book_value_per_share_divides_by_outstanding_shares(self):
        tck = make_stock(FakeFundamentalsSource())
        valuations = tck.BookValuePerShare("annual")
        assert valuations[0]["BVpS"] == pytest.approx(
            (30_000_000_000.0 - 12_000_000_000.0 - 25_000_000_000.0)
            / 4_310_000_000.0
        )
        assert valuations[1]["BVpS"] == pytest.approx(
            (27_000_000_000.0 - 11_000_000_000.0 - 22_000_000_000.0)
            / 4_310_000_000.0
        )

    def test_book_value_and_per_share_skip_sparse_periods(self):
        tck = make_stock(SparseStatementSource(
            missing_balance=("Goodwill and Intangible Assets",)
        ))
        valuations = tck.BookValuePerShare("annual")
        assert "Book value" in valuations[0]
        assert "BVpS" in valuations[0]
        assert "Book value" not in valuations[1]
        assert "BVpS" not in valuations[1]
        assert valuations[1]["date"] == "2022-12-31"

    def test_book_value_raises_when_no_period_carries_the_lines(self):
        tck = make_stock(SparseStatementSource(
            missing_balance=("Goodwill and Intangible Assets",),
            every_period=True,
        ))
        with pytest.raises(ValueError, match="Goodwill"):
            tck.bookValue("annual")

    def test_book_value_per_share_raises_without_shares(self):
        source = FakeFundamentalsSource(profile={"mktCap": 1.0})
        tck = make_stock(source)
        with pytest.raises(ValueError, match="sharesOutstanding"):
            tck.BookValuePerShare("annual")


class TestFinancialRatios:
    def test_current_ratio_is_current_assets_over_current_liabilities(self):
        tck = make_stock(FakeFundamentalsSource())
        financial = tck.currentRatio("annual")
        assert financial[0]["Current-ratio"] == pytest.approx(
            30_000_000_000.0 / 25_000_000_000.0
        )
        assert financial[1]["Current-ratio"] == pytest.approx(
            27_000_000_000.0 / 22_000_000_000.0
        )

    def test_current_ratio_refetches_the_quarterly_timeline_on_switch(self):
        source = FakeFundamentalsSource()
        tck = make_stock(source)
        tck.currentRatio("annual")
        financial = tck.currentRatio("quarterly")
        assert source.calls.count(("balance", "quarterly")) == 1
        assert financial[0]["Current-ratio"] == pytest.approx(
            31_000_000_000.0 / 20_000_000_000.0
        )
        assert financial[0]["date"] == "2026-09-30"

    def test_current_ratio_skips_sparse_periods(self):
        tck = make_stock(SparseStatementSource(
            missing_balance=("Total current liabilities",)
        ))
        financial = tck.currentRatio("annual")
        assert "Current-ratio" in financial[0]
        assert "Current-ratio" not in financial[1]
        assert financial[1]["date"] == "2022-12-31"

    def test_current_ratio_raises_when_no_period_carries_the_lines(self):
        tck = make_stock(SparseStatementSource(
            missing_balance=("Total current liabilities",),
            every_period=True,
        ))
        with pytest.raises(ValueError, match="current ratio"):
            tck.currentRatio("annual")

    def test_debt_per_current_ratio_is_total_liab_over_current_ratio(self):
        tck = make_stock(FakeFundamentalsSource())
        financial = tck.debtPerCurrentRatio("annual")
        assert financial[0]["Debt-current-ratio"] == pytest.approx(
            60_000_000_000.0 / (30_000_000_000.0 / 25_000_000_000.0)
        )
        assert financial[1]["Debt-current-ratio"] == pytest.approx(
            55_000_000_000.0 / (27_000_000_000.0 / 22_000_000_000.0)
        )

    def test_debt_per_current_ratio_skips_sparse_periods(self):
        tck = make_stock(SparseStatementSource(missing_balance=("totalLiab",)))
        financial = tck.debtPerCurrentRatio("annual")
        assert "Debt-current-ratio" in financial[0]
        assert "Debt-current-ratio" not in financial[1]

    def test_debt_per_current_ratio_raises_without_any_liabilities(self):
        tck = make_stock(SparseStatementSource(
            missing_balance=("totalLiab",),
            every_period=True,
        ))
        with pytest.raises(ValueError, match="totalLiab"):
            tck.debtPerCurrentRatio("annual")

    def test_debt_per_current_ratio_aligns_onto_income_seeded_financial(self):
        # The financial container is shared: seeded by EPS from the
        # income periods, then the balance sheet aligns onto it by date.
        tck = make_stock(FakeFundamentalsSource())
        tck.EPS("annual")
        financial = tck.debtPerCurrentRatio("annual")
        assert [row["date"] for row in financial] == [
            "2023-12-31", "2022-12-31",
        ]
        assert financial[0]["EPS"] == pytest.approx(
            10_700_000_000.0 / 4_310_000_000.0
        )
        assert financial[0]["Current-ratio"] == pytest.approx(1.2)
        assert financial[0]["Debt-current-ratio"] == pytest.approx(
            60_000_000_000.0 / (30_000_000_000.0 / 25_000_000_000.0)
        )


class TestPerShareMetrics:
    def test_revenue_per_share_is_revenue_over_outstanding_shares(self):
        tck = make_stock(FakeFundamentalsSource())
        financial = tck.RevenuePerShare("annual")
        assert financial[0]["Revenue per share"] == pytest.approx(
            45_700_000_000.0 / 4_310_000_000.0
        )
        assert financial[1]["Revenue per share"] == pytest.approx(
            43_000_000_000.0 / 4_310_000_000.0
        )

    def test_revenue_per_share_refetches_the_quarterly_timeline_on_switch(self):
        source = FakeFundamentalsSource()
        tck = make_stock(source)
        tck.RevenuePerShare("annual")
        financial = tck.RevenuePerShare("quarterly")
        assert source.calls.count(("income", "quarterly")) == 1
        assert financial[0]["date"] == "2026-09-30"
        assert financial[0]["Revenue per share"] == pytest.approx(
            12_000_000_000.0 / 4_310_000_000.0
        )
        assert financial[1]["Revenue per share"] == pytest.approx(
            11_500_000_000.0 / 4_310_000_000.0
        )

    def test_revenue_per_share_skips_sparse_periods(self):
        tck = make_stock(SparseStatementSource(missing_income=("Revenue",)))
        financial = tck.RevenuePerShare("annual")
        assert "Revenue per share" in financial[0]
        assert "Revenue per share" not in financial[1]
        assert financial[1]["date"] == "2022-12-31"

    def test_revenue_per_share_raises_when_no_period_carries_revenue(self):
        tck = make_stock(SparseStatementSource(
            missing_income=("Revenue",),
            every_period=True,
        ))
        with pytest.raises(ValueError, match="Revenue"):
            tck.RevenuePerShare("annual")

    def test_revenue_per_share_raises_without_shares(self):
        source = FakeFundamentalsSource(profile={"mktCap": 1.0})
        tck = make_stock(source)
        with pytest.raises(ValueError, match="sharesOutstanding"):
            tck.RevenuePerShare("annual")

    def test_eps_is_net_income_over_outstanding_shares(self):
        tck = make_stock(FakeFundamentalsSource())
        financial = tck.EPS("annual")
        # The statement rows carry an EPS line (2.35 / 2.19), but the
        # method derives EPS from net income, exactly as the boundary
        # derives it for yahoo statements (ADR-0003).
        assert financial[0]["EPS"] == pytest.approx(
            10_700_000_000.0 / 4_310_000_000.0
        )
        assert financial[1]["EPS"] == pytest.approx(
            9_500_000_000.0 / 4_310_000_000.0
        )

    def test_eps_refetches_the_quarterly_timeline_on_switch(self):
        source = FakeFundamentalsSource()
        tck = make_stock(source)
        tck.EPS("annual")
        financial = tck.EPS("quarterly")
        assert source.calls.count(("income", "quarterly")) == 1
        assert financial[0]["date"] == "2026-09-30"
        assert financial[0]["EPS"] == pytest.approx(
            3_300_000_000.0 / 4_310_000_000.0
        )
        assert financial[1]["EPS"] == pytest.approx(
            3_100_000_000.0 / 4_310_000_000.0
        )

    def test_eps_skips_sparse_periods(self):
        tck = make_stock(SparseStatementSource(missing_income=("netIncome",)))
        financial = tck.EPS("annual")
        assert "EPS" in financial[0]
        assert "EPS" not in financial[1]
        assert financial[1]["date"] == "2022-12-31"

    def test_eps_raises_when_no_period_carries_net_income(self):
        tck = make_stock(SparseStatementSource(
            missing_income=("netIncome",),
            every_period=True,
        ))
        with pytest.raises(ValueError, match="netIncome"):
            tck.EPS("annual")

    def test_price_sales_ratio_is_last_close_over_latest_revenue_per_share(self):
        tck = make_stock(FakeFundamentalsSource())
        assert tck.priceSalesRatio("annual") == pytest.approx(
            55.0 / (45_700_000_000.0 / 4_310_000_000.0)
        )

    def test_price_sales_ratio_on_the_quarterly_timeline(self):
        tck = make_stock(FakeFundamentalsSource())
        assert tck.priceSalesRatio("quarterly") == pytest.approx(
            55.0 / (12_000_000_000.0 / 4_310_000_000.0)
        )

    def test_price_sales_ratio_stays_on_the_periods_that_carry_revenue(self):
        # The trailing period lacks revenue: the ratio falls back to the
        # most recent period that carries revenue per share.
        tck = make_stock(SparseStatementSource(missing_income=("Revenue",)))
        assert tck.priceSalesRatio("annual") == pytest.approx(
            55.0 / (45_700_000_000.0 / 4_310_000_000.0)
        )

    def test_price_sales_ratio_propagates_the_revenue_error(self):
        tck = make_stock(SparseStatementSource(
            missing_income=("Revenue",),
            every_period=True,
        ))
        with pytest.raises(ValueError, match="Revenue"):
            tck.priceSalesRatio("annual")


class TestGrahamMethods:
    def test_graham_number_is_sqrt_of_22p5_times_trailing_eps_times_bvps(self):
        tck = make_stock(FakeFundamentalsSource())
        bvps = 25_000_000_000.0 / 4_310_000_000.0
        assert tck.grahamNumber() == pytest.approx(
            sqrt(15.0 * 1.5 * 2.35 * bvps)
        )

    def test_graham_number_respects_custom_ceiling_multipliers(self):
        tck = make_stock(FakeFundamentalsSource())
        bvps = 25_000_000_000.0 / 4_310_000_000.0
        assert tck.grahamNumber(PE_max=20.0, PB_max=2.0) == pytest.approx(
            sqrt(20.0 * 2.0 * 2.35 * bvps)
        )

    def test_price_graham_is_price_over_graham_number_in_percent(self):
        tck = make_stock(FakeFundamentalsSource())
        graham = tck.grahamNumber()
        assert tck.priceGraham() == pytest.approx(55.0 / graham * 100)

    def test_graham_number_raises_without_the_profile_fields(self):
        source = FakeFundamentalsSource(profile={"mktCap": 1.0})
        tck = make_stock(source)
        # book value per share is computed first, so its requirement
        # fails first
        with pytest.raises(ValueError, match="sharesOutstanding"):
            tck.grahamNumber()
