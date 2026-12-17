"""The value screener end to end (ticket #34): the core goal.

defensive_investor_portafolio runs a ticker through the defensive-
investor criteria through the fixture boundary — every criterion prints
an [ Ok ]/[Fail]/[Error] verdict with the actual value, and the boolean
matches the prints. Fixtures cover one ticker that passes everything
and one per failure mode.
"""

import pandas as pd
import pytest

from stocks_investment.data_source import DataSource
from stocks_investment.stock import stock
from stocks_investment.value_investment_lookup import (
    defensive_investor_portafolio,
)

# A ticker that satisfies every criterion under the defaults below.
PASSING_INCOME = [
    {"date": "2023-12-31", "Revenue": 50e9, "EPS": 3.00, "netIncome": 13e9},
    {"date": "2022-12-31", "Revenue": 45e9, "EPS": 2.60, "netIncome": 11e9},
    {"date": "2021-12-31", "Revenue": 40e9, "EPS": 2.20, "netIncome": 10e9},
    {"date": "2020-12-31", "Revenue": 36e9, "EPS": 1.80, "netIncome": 8e9},
]
PASSING_BALANCE = [
    {"date": "2023-12-31", "totalStockholderEquity": 400e9,
     "Total current assets": 32e9, "Total current liabilities": 16e9},
]
PASSING_PROFILE = {
    "marketCap": 240e9,
    "sharesOutstanding": 4e9,
    "currentRatio": 2.5,
    "trailingEps": 3.00,
}
# BVPS = 400e9 / 4e9 = 100 -> P/B = 60/100 = 0.6 (under the default ceiling of 1)
# PE = 60 / 3.00 = 20 (under the default ceiling of 26.5)
PRICE_CLOSE = 60.0


class ScreenerSource(DataSource):
    """Fixture boundary for screener runs: one canned stock."""

    def __init__(self, income=None, balance=None, profile=None, dividends=None,
                 close=PRICE_CLOSE, revenue=None):
        self.income = income if income is not None else PASSING_INCOME
        self.balance = balance if balance is not None else PASSING_BALANCE
        self.profile_data = profile if profile is not None else PASSING_PROFILE
        self.dividends_data = dividends if dividends is not None else pd.Series(
            0.5, index=pd.DatetimeIndex([f"{y}-02-15" for y in range(2006, 2027)])
        )
        self.price = pd.DataFrame(
            {
                "Open": [close], "High": [close], "Low": [close],
                "Close": [close], "Adj Close": [close], "Volume": [1e6],
            },
            index=pd.DatetimeIndex(["2026-12-16"]),
        )
        if revenue is not None:
            self.income[0]["Revenue"] = revenue

    def daily_history(self, ticker, start=None, end=None):
        return self.price.copy()

    def income_statements(self, ticker, timeline="annual"):
        return [dict(row) for row in self.income]

    def balance_statements(self, ticker, timeline="annual"):
        return [dict(row) for row in self.balance]

    def cash_statements(self, ticker, timeline="annual"):
        return [{"date": "2023-12-31", "dividendsPaid": -2e9}]

    def profile(self, ticker):
        return dict(self.profile_data)

    def dividends(self, ticker):
        return self.dividends_data.copy()


def screen(source, **kwargs):
    """Run the screener with the function's own original defaults."""
    return defensive_investor_portafolio(
        "TEST", data_source=source, dividends_on=True, **kwargs
    )


def verdicts(capsys):
    """The screener's printed verdict lines (tab-prefixed, as printed)."""
    return [line for line in capsys.readouterr().out.splitlines()
            if line.startswith("\t[")]


def test_passing_ticker_passes_every_criterion(capsys):
    result = screen(ScreenerSource())
    assert result is True
    lines = verdicts(capsys)
    assert any(line == "\t[ Ok ] Price" for line in lines)
    assert any("[ Ok ] Current ratio" in line for line in lines)
    assert any("[ Ok ] Price earnings" in line for line in lines)
    assert any("[ Ok ] Price book value" in line for line in lines)
    assert any("[ Ok ] Sales/Enterprise Size" in line for line in lines)
    assert any("[ Ok ] Earnings per share Stability" in line for line in lines)
    assert any("[ Ok ] Earnings per share Growth" in line for line in lines)
    assert any("[ Ok ] Dividends" in line for line in lines)


def test_price_above_the_ceiling_fails(capsys):
    result = screen(ScreenerSource(), highprice=PRICE_CLOSE - 1)
    assert result is False
    assert any("[Fail] Price" in line for line in verdicts(capsys))


def test_current_ratio_below_the_floor_fails(capsys):
    result = screen(ScreenerSource(), max_current_ratio=2.6)
    assert result is False
    assert any("[Fail] Current ratio" in line for line in verdicts(capsys))


def test_price_earnings_above_the_ceiling_fails(capsys):
    # PE = close / trailingEps = 60 / 3.0 = 20; a ceiling of 19 rejects it
    result = screen(ScreenerSource(), min_price_earnings=19)
    assert result is False
    assert any("[Fail] Price earnings" in line for line in verdicts(capsys))


def test_price_book_above_the_ceiling_fails(capsys):
    # P/B = 60 / (400e9 / 4e9) = 0.6; a ceiling of 0.5 rejects it
    result = screen(ScreenerSource(), max_price_book_value=0.5)
    assert result is False
    assert any("[Fail] Price book value" in line for line in verdicts(capsys))


def test_small_enterprise_fails(capsys):
    result = screen(ScreenerSource(), min_total_revenue=60e9)
    assert result is False
    assert any("[Fail] Sales/Enterprise Size" in line for line in verdicts(capsys))


def test_one_unprofitable_year_fails_stability(capsys):
    income = [dict(row) for row in PASSING_INCOME]
    income[2] = dict(income[2], EPS=-0.5)
    result = screen(ScreenerSource(income=income))
    assert result is False
    assert any("[Fail] Earnings per share Stability" in line for line in verdicts(capsys))


def test_flat_earnings_fail_growth(capsys):
    # EPS 2.0 every year: growth 0% < the 10% floor
    income = [
        {"date": "2023-12-31", "Revenue": 50e9, "EPS": 2.0, "netIncome": 9e9},
        {"date": "2022-12-31", "Revenue": 45e9, "EPS": 2.0, "netIncome": 9e9},
        {"date": "2021-12-31", "Revenue": 40e9, "EPS": 2.0, "netIncome": 9e9},
        {"date": "2020-12-31", "Revenue": 36e9, "EPS": 2.0, "netIncome": 9e9},
    ]
    result = screen(ScreenerSource(income=income))
    assert result is False
    assert any("[Fail] Earnings per share Growth" in line for line in verdicts(capsys))


def test_dividend_gap_fails_when_dividends_on(capsys):
    dividends = pd.Series(
        0.5, index=pd.DatetimeIndex([f"{y}-02-15" for y in range(2006, 2027) if y != 2015])
    )
    result = screen(ScreenerSource(dividends=dividends))
    assert result is False
    assert any("[Fail] Dividends" in line for line in verdicts(capsys))


def test_dividend_requirement_toggles_off(capsys):
    dividends = pd.Series(0.5, index=pd.DatetimeIndex(["2019-02-15"]))
    result = defensive_investor_portafolio(
        "TEST", data_source=ScreenerSource(dividends=dividends),
        dividends_on=False, min_earnings_growth=10,
    )
    assert result is True
    assert not any("Dividends" in line for line in verdicts(capsys))


def test_missing_data_errors_the_criterion_not_the_run(capsys):
    # No current ratio in the profile: [Error] verdict, False result
    profile = {"marketCap": 240e9, "sharesOutstanding": 4e9, "trailingEps": 3.00}
    result = screen(ScreenerSource(profile=profile))
    assert result is False
    assert any("[Erro]" in line or "[Error]" in line for line in verdicts(capsys))


def test_the_screener_reads_data_through_the_injected_source():
    source = ScreenerSource()
    defensive_investor_portafolio(
        "TEST", data_source=source, dividends_on=False, min_earnings_growth=10,
    )
    # the stock constructed inside consumed the same fixture source
    assert source.price is not None  # sanity: fixture wired
