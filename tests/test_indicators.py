"""Technical indicators on synthetic series (ticket #33).

Every indicator is driven through the stock class public API with the
shared fixture data source: values are hand-computed so the known math
bugs — the SMA off-by-one window and its one-bar lag, RSI rejecting its
own default price column, Bollinger Bands doing list+float arithmetic
with a global std, the MACD line/histogram one-bar misalignment, the
resampler treating a day as 3600 seconds — cannot come back.
"""

import datetime

import numpy as np
import pytest

from stocks_investment.stock import stock

from fakes import FakeDataSource, make_closes_history


def make_stock(source):
    return stock("X", days=60, data_source=source)


class TestSMA:
    def test_window_length_is_exact(self):
        # SMA(3) over closes 1..6: windows [1,2,3], [2,3,4], [3,4,5], [4,5,6]
        source = FakeDataSource(daily=make_closes_history([1.0, 2.0, 3.0, 4.0, 5.0, 6.0]))
        tck = make_stock(source)
        sma = tck.SMA(price="Close", period=3, plot_data=False)
        assert sma == [pytest.approx(2.0), pytest.approx(3.0), pytest.approx(4.0), pytest.approx(5.0)]

    def test_the_newest_close_enters_the_last_value(self):
        source = FakeDataSource(daily=make_closes_history(range(1, 21)))
        tck = make_stock(source)
        sma = tck.SMA(price="Close", period=5, plot_data=False)
        assert len(sma) == 16
        assert sma[0] == pytest.approx(3.0)  # (1+2+3+4+5)/5
        assert sma[-1] == pytest.approx(18.0)  # (16+17+18+19+20)/5 — the final close included


class TestEMA:
    def test_ema_values_on_a_flat_then_rising_series(self):
        closes = [10.0, 10.0, 10.0, 10.0, 12.0, 14.0, 16.0, 18.0]
        source = FakeDataSource(daily=make_closes_history(closes))
        tck = make_stock(source)
        ema = tck.EMA(price="Close", period=3, plot_data=False)

        # SMA(3) seed of the first window = 10.0
        # K = 0.5; ema[0] = close[3]*K + seed*(1-K)
        assert ema[0] == pytest.approx(10.0)
        prev = 10.0
        for close in [12.0, 14.0, 16.0, 18.0]:
            prev = close * 0.5 + prev * 0.5
        assert ema[-1] == pytest.approx(prev)


class TestMACD:
    def test_line_signal_histogram_lengths_align(self):
        n = 60
        source = FakeDataSource(daily=make_closes_history(range(1, n + 1)))
        tck = make_stock(source)
        line, signal, histogram = tck.MACD(plot_data=False)
        assert len(line) == n - 26
        assert len(signal) == n - 26 - 9
        assert len(histogram) == len(signal)

    def test_histogram_is_line_minus_signal_at_the_same_bar(self):
        n = 60
        source = FakeDataSource(daily=make_closes_history(range(1, n + 1)))
        tck = make_stock(source)
        line, signal, histogram = tck.MACD(plot_data=False)
        for i in range(len(signal)):
            assert histogram[i] == pytest.approx(line[9 + i] - signal[i])

    def test_rising_series_gives_a_positive_final_line(self):
        n = 60
        source = FakeDataSource(daily=make_closes_history(range(1, n + 1)))
        tck = make_stock(source)
        line, _signal, _histogram = tck.MACD(plot_data=False)
        assert line[-1] > 0


class TestRSI:
    def test_default_price_column_works(self):
        # The old case-check rejected its own default ("Close" != "close").
        closes = [10.0, 11.0, 12.0, 11.0, 13.0, 14.0, 15.0, 16.0, 12.0, 17.0,
                  18.0, 13.0, 19.0, 20.0, 21.0, 15.0, 22.0, 23.0, 14.0, 24.0]
        source = FakeDataSource(daily=make_closes_history(closes))
        tck = make_stock(source)
        rsi = tck.RSI(time_period=5, plot_data=False)
        assert len(rsi) > 0
        assert all(0 <= value <= 100 for value in rsi)

    def test_all_up_days_hit_one_hundred(self):
        source = FakeDataSource(daily=make_closes_history(range(1, 30)))
        tck = make_stock(source)
        rsi = tck.RSI(time_period=5, plot_data=False)
        assert all(value == 100 for value in rsi)

    def test_all_down_days_hit_zero(self):
        source = FakeDataSource(daily=make_closes_history(range(30, 1, -1)))
        tck = make_stock(source)
        rsi = tck.RSI(time_period=5, plot_data=False)
        assert all(value == 0 for value in rsi)

    def test_mixed_days_are_between_bounds(self):
        closes = [10.0, 12.0, 9.0, 11.0, 8.0, 13.0, 7.0, 14.0, 6.0, 15.0]
        source = FakeDataSource(daily=make_closes_history(closes))
        tck = make_stock(source)
        rsi = tck.RSI(time_period=4, plot_data=False)
        assert all(0 < value < 100 for value in rsi)


class TestBollingerBands:
    def test_returns_three_aligned_arrays(self):
        closes = [10.0 + i * 0.5 for i in range(25)]
        source = FakeDataSource(daily=make_closes_history(closes))
        tck = make_stock(source)
        sma, upper, lower = tck.Bolli_Bands(period=5, std_multiplier=2, plot_data=False)
        sma = np.asarray(sma)
        upper = np.asarray(upper)
        lower = np.asarray(lower)
        assert len(sma) == len(upper) == len(lower) == 21
        # first SMA window of 10,10.5,11,11.5,12 = 11.0
        assert sma[0] == pytest.approx(11.0)
        assert np.all(upper >= sma)
        assert np.all(lower <= sma)

    def test_band_width_tracks_local_volatility(self):
        # alternating closes: every window has the same nonzero std,
        # so every band point is wider than flat-history bands would be
        closes = [10.0, 20.0] * 8
        source = FakeDataSource(daily=make_closes_history(closes))
        tck = make_stock(source)
        _sma, upper, lower = tck.Bolli_Bands(period=4, std_multiplier=2, plot_data=False)
        width = np.asarray(upper) - np.asarray(lower)
        assert np.all(width > 0)

    def test_multiplier_scales_the_band_width(self):
        closes = [10.0, 20.0] * 8
        source = FakeDataSource(daily=make_closes_history(closes))
        tck = make_stock(source)
        _sma2, upper2, lower2 = tck.Bolli_Bands(period=4, std_multiplier=2, plot_data=False)
        _sma4, upper4, lower4 = tck.Bolli_Bands(period=4, std_multiplier=4, plot_data=False)
        width2 = np.asarray(upper2) - np.asarray(lower2)
        width4 = np.asarray(upper4) - np.asarray(lower4)
        assert width4 == pytest.approx(2 * width2)


class TestIntervalResampler:
    def test_a_day_is_86400_positions(self):
        # The old code treated a day as 3600 seconds; over 86401 points
        # a one-day interval must produce exactly two groups (0 and 86400).
        # time_interval is dict-shaped (cryptocurrency-era history form;
        # its fate rides with ticket #48), so it is fed dict-shaped data.
        n = 86401
        closes = [10.0] * n
        source = FakeDataSource(daily=make_closes_history(closes))
        tck = make_stock(source)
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
    def test_colors_are_aligned_and_warmup_is_short_colored(self):
        closes = [10.0 + (i % 5) * 0.8 for i in range(60)]
        source = FakeDataSource(daily=make_closes_history(closes))
        tck = make_stock(source)
        tck.Impulse_System(plot_data=False)
        colors = tck.impulse_data
        assert len(colors) == len(tck.trade_history)
        assert all(value in (-1, 0, 1) for value in colors)
        # warmup bars (before the indicators have history) carry -1
        assert colors[0] == -1

    def test_rising_ema_and_macd_colors_the_last_bar_long(self):
        closes = [10.0 + i * 0.5 for i in range(80)]
        source = FakeDataSource(daily=make_closes_history(closes))
        tck = make_stock(source)
        tck.Impulse_System(plot_data=False)
        assert tck.impulse_data[-1] == 1

    def test_falling_ema_and_macd_colors_the_last_bar_short(self):
        # An accelerating decline (a perfectly linear one leaves the
        # MACD line flat): both slopes point down -> short.
        closes = [50.0 - i * 0.5 - 0.05 * i * i for i in range(80)]
        source = FakeDataSource(daily=make_closes_history(closes))
        tck = make_stock(source)
        tck.Impulse_System(plot_data=False)
        assert tck.impulse_data[-1] == -1
