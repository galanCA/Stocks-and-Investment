"""Tradebill (wsbMomentum) scoring end to end on synthetic series (ticket #40).

Every component's contribution is pinned with synthetic trade_histories fed
through the fixture data source (ADR-0006) — no network. The divergence
fixtures are built from a designed weekly close path (weekly_to_daily) so
the weekly MACD-histogram pivots are planned, not stumbled upon.

Fixture note: 602 daily closes make 86 full ISO weeks. A partial final
week would shrink the last weekly advance and dip the weekly histogram
spuriously, so every fixed-length series here is a multiple of 7.
"""

import matplotlib.pyplot as plt
import numpy as np

import pytest

from stocks_investment.Tradebill_Library import wsbMomentum
from stocks_investment.stock import stock

from fakes import FakeDataSource, make_closes_history


@pytest.fixture(autouse=True)
def _close_figures():
    """Impulse_System builds its candlestick figures even un-plotted
    (stock.py internals); release them so the pyplot figure cache does
    not grow across the suite."""
    yield
    plt.close("all")


def weekly_to_daily(weekly_slopes, base=1000.0):
    """
    A daily history whose weekly closes advance by each slope in turn: the
    seven daily candles of each ISO week interpolate linearly from the
    previous weekly close to the new one.
    """
    weekly = [base]
    for step in weekly_slopes:
        weekly.append(weekly[-1] + step)
    daily = [weekly[0]] * 7
    for week in range(1, len(weekly)):
        previous, current = weekly[week - 1], weekly[week]
        daily += [previous + (current - previous) * (day + 1) / 7.0 for day in range(7)]
    return daily


# An accelerating rise: long coloring on both charts, price above both
# value-zone EMAs, both closes up. 602 = 86 * 7.
RISING = [100.0 + 0.5 * i + 0.05 * i * i for i in range(602)]

# An accelerating fall (cubic, so the histogram keeps falling — a quadratic
# settles to an exactly flat histogram tail): short coloring on both
# charts, price below both value-zone EMAs, both closes down.
FALLING = [400.0 - 0.3 * i - 0.00035 * i ** 3 for i in range(602)]

# A quadratic fall: its daily histogram settles to an exactly flat tail,
# which Impulse_System reads as a neutral bar.
FLAT_TAIL = [400.0 - 0.4 * i - 0.06 * i * i for i in range(602)]

# A long linear rise that briefly plateaus and fades: the last close lands
# inside the value zone (below the fast EMA, above the slow EMA).
IN_VALUE_ZONE = (
    [100.0 + 0.45 * i for i in range(520)]
    + [100.0 + 0.45 * 531] * 5
    + [100.0 + 0.45 * 531 - 0.5 * j for j in range(1, 8)]
)

# Weekly close path: long ramp, shallow dip (histogram trough -24), strong
# recovery (histogram peak +10), deep dip (histogram trough -48), then a
# short final run and a closing kick that keeps both impulses long. The
# last three histogram pivots are negative-positive-negative and the older
# trough sits ABOVE the newest one: pattern earns 1, no improving-lows bonus.
DIVERGENCE_PLAIN = weekly_to_daily(
    [45.0] * 50
    + [-10.0] * 4
    + [60.0] * 10
    + [-25.0] * 8
    + [45.0] * 2
    + [90.0]
)

# Same shape but the first trough is the deep one (-67 vs -8): the older
# trough is BELOW the newest one — improving lows — so the pattern earns
# the extra point.
DIVERGENCE_IMPROVING = weekly_to_daily(
    [45.0] * 45
    + [-25.0] * 12
    + [50.0] * 8
    + [-15.0] * 5
    + [45.0] * 4
    + [90.0]
)


def score(closes):
    """The tradebill of a synthetic close series through the boundary."""
    source = FakeDataSource(daily=make_closes_history(closes))
    return wsbMomentum("X", n_days=len(closes), data_source=source)


class TestSeriesScores:
    def test_an_accelerating_rise_scores_every_bullish_reading(self):
        total, breakdown = score(RISING)
        assert dict(breakdown) == {
            "weekly impulse": 2,
            "daily impulse": 2,
            "value zone": 0,
            "weekly MACD-H divergence": 0,
            "perfection (daily close)": 1,
            "perfection (weekly close)": 1,
        }
        assert total == 6

    def test_an_accelerating_fall_scores_nothing_but_the_value_zone(self):
        total, breakdown = score(FALLING)
        assert dict(breakdown) == {
            "weekly impulse": 0,
            "daily impulse": 0,
            "value zone": 2,
            "weekly MACD-H divergence": 0,
            "perfection (daily close)": 0,
            "perfection (weekly close)": 0,
        }
        assert total == 2


class TestImpulseComponents:
    def test_neutral_daily_impulse_reading_scores_one(self):
        # The flat histogram tail of the quadratic fall reads neutral.
        _total, breakdown = score(FLAT_TAIL)
        assert dict(breakdown)["daily impulse"] == 1


class TestValueZoneComponent:
    def test_close_below_both_emas_scores_two(self):
        _total, breakdown = score(FALLING)
        assert dict(breakdown)["value zone"] == 2

    def test_close_inside_the_value_zone_scores_one(self):
        source = FakeDataSource(daily=make_closes_history(IN_VALUE_ZONE))
        daily = stock("X", days=len(IN_VALUE_ZONE), data_source=source)
        slow = daily.EMA(period=22, plot_data=False)[-1]
        fast = daily.EMA(period=11, plot_data=False)[-1]
        close = daily.trade_history["Close"].iloc[-1]
        assert slow < close < fast  # the fixture truly brackets the value zone

        _total, breakdown = score(IN_VALUE_ZONE)
        assert dict(breakdown)["value zone"] == 1

    def test_close_above_both_emas_scores_zero(self):
        _total, breakdown = score(RISING)
        assert dict(breakdown)["value zone"] == 0


class TestWeeklyMacdDivergenceComponent:
    def test_negative_positive_negative_pivots_score_one(self):
        # Histogram pivots (-24, +10, -48): pattern holds, older trough above
        # the newest one, so no improving-lows bonus.
        total, breakdown = score(DIVERGENCE_PLAIN)
        assert dict(breakdown) == {
            "weekly impulse": 2,
            "daily impulse": 2,
            "value zone": 0,
            "weekly MACD-H divergence": 1,
            "perfection (daily close)": 1,
            "perfection (weekly close)": 1,
        }
        assert total == 7

    def test_improving_lows_earn_the_extra_point(self):
        # Histogram pivots (-67, +4, -8): the first trough is deeper
        # (lower) than the last one.
        total, breakdown = score(DIVERGENCE_IMPROVING)
        assert dict(breakdown) == {
            "weekly impulse": 2,
            "daily impulse": 2,
            "value zone": 0,
            "weekly MACD-H divergence": 2,
            "perfection (daily close)": 1,
            "perfection (weekly close)": 1,
        }
        assert total == 8

    def test_fewer_than_three_pivots_scores_zero(self):
        # The cubic fall's histogram never turns: no pivot pattern exists,
        # and the check must not index into missing pivots.
        _total, breakdown = score(FALLING)
        assert dict(breakdown)["weekly MACD-H divergence"] == 0


class TestBreakdownContract:
    def test_breakdown_names_cover_every_component(self):
        for series in (RISING, FALLING, DIVERGENCE_PLAIN, IN_VALUE_ZONE):
            _total, breakdown = score(series)
            assert set(name for name, _points in breakdown) == {
                "weekly impulse",
                "daily impulse",
                "value zone",
                "weekly MACD-H divergence",
                "perfection (daily close)",
                "perfection (weekly close)",
            }

    def test_breakdown_sums_to_the_total(self):
        for series in (RISING, FALLING, DIVERGENCE_IMPROVING, FLAT_TAIL):
            total, breakdown = score(series)
            assert total == sum(points for _name, points in breakdown)

    def test_the_total_is_an_integer(self):
        for series in (RISING, FALLING, DIVERGENCE_PLAIN):
            total, _breakdown = score(series)
            assert isinstance(total, int)

    def test_breakdown_points_are_integers(self):
        _total, breakdown = score(DIVERGENCE_IMPROVING)
        assert all(isinstance(points, int) for _name, points in breakdown)


class TestBoundary:
    def test_scoring_fetches_only_through_the_injected_data_source(self):
        source = FakeDataSource(daily=make_closes_history(RISING))
        wsbMomentum("X", n_days=len(RISING), data_source=source)
        assert {ticker for ticker, _start, _end in source.requests} == {"X"}
        assert len(source.requests) >= 2  # one daily and one weekly request
