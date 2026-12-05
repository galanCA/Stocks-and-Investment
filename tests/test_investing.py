"""Tests for the investing math library (compound value, returns grids).

Ported from the legacy expected-requirements script, which exercised
these functions with print statements. The math is pinned to hand-computed
values so regressions surface immediately.
"""

import pytest

from stocks_investment.investing import (
    active_compound_value,
    compound_value,
    linspace,
    optimize_day_return,
)


class TestLinspace:
    def test_basic_range_excludes_endpoint(self):
        # delta = (5 - 0) / 5 = 1 -> 0, 1, 2, 3, 4
        assert linspace(0, 5, 5) == [0, 1, 2, 3, 4]

    def test_default_count_is_one(self):
        assert linspace(0, 5) == [0]

    def test_reversed_range_is_empty(self):
        # while P0 < Pd is false from the start
        assert linspace(5, 0, 5) == []

    def test_returns_floats(self):
        result = linspace(0, 3, 3)
        assert all(isinstance(v, float) for v in result)
        assert result == [0, 1, 2]

    def test_fractional_step(self):
        result = linspace(30, 800, 100)
        assert len(result) == 100
        assert result[0] == 30
        # last point stays below the endpoint
        assert result[-1] < 800


class TestCompoundValue:
    def test_two_periods_at_ten_percent(self):
        assert compound_value(100, 0.1, 2) == pytest.approx(121.0)

    def test_zero_periods_returns_principal(self):
        assert compound_value(100, 0.1, 0) == pytest.approx(100.0)

    def test_zero_rate_returns_principal(self):
        assert compound_value(100, 0.0, 5) == pytest.approx(100.0)


class TestActiveCompoundValue:
    def test_two_contributions_compounded(self):
        # Period 1: 100 * 1.1 = 110
        # Period 2: (110 + 100) * 1.1 = 231
        assert active_compound_value(100, 0.1, 2) == pytest.approx(231.0)

    def test_one_period_matches_compound_value(self):
        assert active_compound_value(100, 0.1, 1) == pytest.approx(110.0)


class TestOptimizeDayReturn:
    def test_grid_shapes_and_values(self):
        # P: linspace(30, 300, 4) -> [30, 97.5, 165, 232.5]
        # r: linspace(1, 5, 2)    -> [1, 3]
        value_return, roi, P, r = optimize_day_return(
            [30, 300], [1, 5], 2, month_income=0, Lp=4, Lr=2
        )
        assert P == [30, 97.5, 165, 232.5]
        assert r == [1, 3]
        assert value_return.shape == (4, 2)
        assert roi.shape == (4, 2)

        # value[0][0] = 30 * 1.01^2
        assert value_return[0][0] == pytest.approx(30.603)
        # value[3][1] = 232.5 * 1.03^2
        assert value_return[3][1] == pytest.approx(232.5 * 1.03**2)

        # ROI is value minus principal
        assert roi[0][0] == pytest.approx(0.603)
        assert roi[3][1] == pytest.approx(value_return[3][1] - 232.5)

    def test_bad_principal_returns_none(self):
        assert optimize_day_return([30], [1, 5], 2, month_income=0) is None

    def test_bad_rate_returns_none(self):
        assert optimize_day_return([30, 300], [1], 2, month_income=0) is None
