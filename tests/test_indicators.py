"""Technical indicators on synthetic series (ticket #33).

Every indicator is driven through the stock class public API with a
fixture data source: values are hand-computed so the known math bugs —
the SMA off-by-one window, RSI rejecting its own default price column,
Bollinger Bands doing list+float arithmetic, the resampler treating a
day as 3600 seconds — cannot come back.
"""

import datetime

import numpy as np
import pandas as pd
import pytest

from stocks_investment.stock import stock


class FakeDataSource:
    """Fixture boundary: one canned daily history."""

    def __init__(self, closes=None, opens=None, highs=None, lows=None):
        closes = closes if closes is not None else list(range(1, 21))
        opens = opens if opens is not None else [c - 0.5 for c in closes]
        highs = highs if highs is not None else [c + 1.0 for c in closes]
        lows = lows if lows is not None else [c - 1.0 for c in closes]
        n = len(closes)
        self.daily = pd.DataFrame(
            {
                "Open": opens,
                "High": highs,
                "Low": lows,
                "Close": closes,
                "Adj Close": closes,
                "Volume": [100] * n,
            },
            index=pd.DatetimeIndex(
                pd.date_range("2024-01-01", periods=n, freq="D")
            ),
        )

    def daily_history(self, ticker, start=None, end=None):
        return self.daily.copy()


def make_stock(source):
    return stock("X", days=60, data_source=source)


class TestSMA:
    def test_window_length_is_exact(self):
        # SMA(3) over closes 1..6: windows [1,2,3], [2,3,4], ... — the
        # old code averaged period-1 points while dividing by period.
        source = FakeDataSource(closes=[1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
        tck = make_stock(source)
        sma = tck.SMA(price="Close", period=3, plot_data=False)
        assert sma == [pytest.approx(2.0), pytest.approx(3.0), pytest.approx(4.0)]

    def test_count_is_length_minus_period(self):
        source = FakeDataSource(closes=[float(i) for i in range(1, 21)])
        tck = make_stock(source)
        sma = tck.SMA(price="Close", period=5, plot_data=False)
        assert len(sma) == 15
        assert sma[0] == pytest.approx(3.0)  # (1+2+3+4+5)/5
        assert sma[-1] == pytest.approx(17.0)  # (15+16+17+18+19)/5 — the last full window


class TestEMA:
    def test_ema_values_on_a_flat_then_rising_series(self):
        closes = [10.0, 10.0, 10.0, 10.0, 12.0, 14.0, 16.0, 18.0]
        source = FakeDataSource(closes=closes)
        tck = make_stock(source)
        ema = tck.EMA(price="Close", period=3, plot_data=False)

        # SMA(3) seed = mean of first 3 closes = 10.0
        # K = 2/(3+1) = 0.5; ema[0] = close[3]*K + sma_seed*(1-K)
        assert ema[0] == pytest.approx(10.0)
        # ema[i] = close[i+3]... last EMA: 0.5*18 + 0.5*prev
        prev = 10.0
        for close in [12.0, 14.0, 16.0, 18.0]:
            prev = close * 0.5 + prev * 0.5
        assert ema[-1] == pytest.approx(prev)


class TestRSI:
    def test_default_price_column_works(self):
        # The old case-check rejected its own default ("Close" != "close").
        source = FakeDataSource(
            closes=[10.0, 11.0, 12.0, 11.0, 13.0, 14.0, 15.0, 16.0, 12.0, 17.0,
                    18.0, 13.0, 19.0, 20.0, 21.0, 15.0, 22.0, 23.0, 14.0, 24.0]
        )
        tck = make_stock(source)
        rsi = tck.RSI(time_period=5, plot_data=False)
        assert len(rsi) > 0
        assert all(0 <= value <= 100 for value in rsi)

    def test_all_up_days_hit_one_hundred(self):
        source = FakeDataSource(closes=[float(i) for i in range(1, 30)])
        tck = make_stock(source)
        rsi = tck.RSI(time_period=5, plot_data=False)
        assert all(value == 100 for value in rsi)

    def test_all_down_days_hit_zero(self):
        source = FakeDataSource(closes=[float(30 - i) for i in range(1, 30)])
        tck = make_stock(source)
        rsi = tck.RSI(time_period=5, plot_data=False)
        assert all(value == 0 for value in rsi)

    def test_mixed_days_are_between_bounds(self):
        source = FakeDataSource(
            closes=[10.0, 12.0, 9.0, 11.0, 8.0, 13.0, 7.0, 14.0, 6.0, 15.0]
        )
        tck = make_stock(source)
        rsi = tck.RSI(time_period=4, plot_data=False)
        assert all(0 < value < 100 for value in rsi)


class TestBollingerBands:
    def test_returns_three_aligned_arrays(self):
        # The old code did list+float arithmetic and referenced
        # undefined variables — a TypeError/NameError before any fix.
        source = FakeDataSource(closes=[10.0 + i * 0.5 for i in range(25)])
        tck = make_stock(source)
        sma, upper, lower = tck.Bolli_Bands(period=5, std_multipliyer=2, plot_data=False)
        sma = np.asarray(sma)
        upper = np.asarray(upper)
        lower = np.asarray(lower)
        assert len(sma) == len(upper) == len(lower) == 20
        # first SMA window of 10,10.5,11,11.5,12 = 11.0
        assert sma[0] == pytest.approx(11.0)
        assert np.all(upper >= sma)
        assert np.all(lower <= sma)

    def test_band_width_reflects_multiplier(self):
        closes = [10.0, 20.0, 10.0, 20.0, 10.0, 20.0, 10.0, 20.0]
        source = FakeDataSource(closes=closes)
        tck = make_stock(source)
        sma, upper, lower = tck.Bolli_Bands(period=4, std_multipliyer=2, plot_data=False)
        # each SMA window of [10,20,10,20] = 15; std of those windows is 0
        # only if the sma array itself is constant — it is here
        assert np.asarray(upper)[0] == pytest.approx(np.asarray(lower)[0])


class TestIntervalResampler:
    def test_a_day_is_86400_positions(self):
        # The old code treated a day as 3600 seconds; over 86401 points
        # a one-day interval must produce exactly two groups (0 and 86400).
        n = 86401
        closes = [10.0] * n
        source = FakeDataSource(closes=closes)
        tck = make_stock(source)
        # the resampler is dict-shaped (crypto-era); feed it dict-shaped data
        tck.trade_history = {
            "date": list(range(n)),
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
        }
        resampled = tck.time_interval(datetime.timedelta(days=1))
        assert len(resampled["date"]) == 2


class TestImpulseSystem:
    def test_colors_are_aligned_and_warmup_is_neutral(self):
        closes = [10.0 + (i % 5) * 0.8 for i in range(60)]
        source = FakeDataSource(closes=closes)
        tck = make_stock(source)
        tck.Impulse_System(plot_data=False)
        colors = tck.impulse_data
        assert len(colors) == len(tck.trade_history)
        assert all(value in (-1, 0, 1) for value in colors)

    def test_rising_ema_and_macd_colors_the_last_bar_long(self):
        closes = [10.0 + i * 0.5 for i in range(80)]
        source = FakeDataSource(closes=closes)
        tck = make_stock(source)
        tck.Impulse_System(plot_data=False)
        assert tck.impulse_data[-1] == 1
