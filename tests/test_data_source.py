"""Offline tests for the boundary's pure normalization helpers.

The YFinanceDataSource network calls themselves are exercised by live
smoke checks, never by pytest (ADR-0006); the derivation logic here is
pure and pinned exactly.
"""

import pandas as pd
import pytest

from stocks_investment.data_source import YFinanceDataSource


class TestEPSDerivation:
    def test_revenue_falls_back_to_operating_revenue(self):
        rows = [{"date": "2025-12-31", "Operating Revenue": 47.9e9}]
        out = YFinanceDataSource._revenue_fallback(rows)
        assert out[0]["Revenue"] == pytest.approx(47.9e9)

    def test_existing_revenue_is_not_overwritten(self):
        rows = [
            {
                "date": "2025-12-31",
                "Revenue": 48.0e9,
                "Operating Revenue": 47.0e9,
            }
        ]
        out = YFinanceDataSource._revenue_fallback(rows)
        assert out[0]["Revenue"] == pytest.approx(48.0e9)

    def test_derived_from_diluted_ni_over_shares(self):
        rows = [
            {"date": "2023-12-31", "Diluted NI Availto Com Stockholders": 10.0e9}
        ]
        out = YFinanceDataSource._derive_eps(rows, shares=4.0e9)
        assert out[0]["EPS"] == pytest.approx(2.5)

    def test_falls_back_to_net_income(self):
        rows = [{"date": "2023-12-31", "netIncome": 8.0e9}]
        out = YFinanceDataSource._derive_eps(rows, shares=4.0e9)
        assert out[0]["EPS"] == pytest.approx(2.0)

    def test_missing_income_leaves_no_eps(self):
        rows = [{"date": "2023-12-31", "Revenue": 1.0e9}]
        out = YFinanceDataSource._derive_eps(rows, shares=4.0e9)
        assert "EPS" not in out[0]

    def test_no_shares_leaves_rows_untouched(self):
        rows = [{"date": "2023-12-31", "netIncome": 8.0e9}]
        out = YFinanceDataSource._derive_eps(rows, shares=None)
        assert "EPS" not in out[0]

    def test_existing_eps_is_not_recomputed(self):
        rows = [{"date": "2023-12-31", "EPS": 2.35, "netIncome": 10.0e9}]
        out = YFinanceDataSource._derive_eps(rows, shares=4.0e9)
        assert out[0]["EPS"] == 2.35

    def test_empty_rows_pass_through(self):
        assert YFinanceDataSource._derive_eps([], shares=4.0e9) == []


class TestStatementRows:
    def test_normalizes_keys_and_none_for_missing(self):
        frame = pd.DataFrame(
            {
                pd.Timestamp("2023-12-31"): {"Total Revenue": 45.0, "EBIT": None},
            }
        )
        rows = YFinanceDataSource._statement_rows(frame, {"Total Revenue": "Revenue"})
        assert rows[0]["date"] == "2023-12-31"
        assert rows[0]["Revenue"] == 45.0
        assert rows[0]["EBIT"] is None

    def test_empty_frame_gives_empty_rows(self):
        assert YFinanceDataSource._statement_rows(None, {}) == []

    def test_all_empty_periods_are_dropped(self):
        frame = pd.DataFrame(
            {
                pd.Timestamp("2023-12-31"): {"Total Revenue": 45.0, "EBIT": None},
                pd.Timestamp("2022-12-31"): {"Total Revenue": None, "EBIT": None},
            }
        )
        rows = YFinanceDataSource._statement_rows(frame, {"Total Revenue": "Revenue"})
        assert [row["date"] for row in rows] == ["2023-12-31"]

    def test_goodwill_renames_both_map_to_the_canonical_key(self):
        # Yahoo has served the goodwill line under two spellings; each
        # provider release uses one, so each spelling must normalize to
        # the same canonical key (issue #54).
        old_spelling = pd.DataFrame(
            {pd.Timestamp("2023-12-31"): {"Goodwill And Intangible Assets": 10.0}}
        )
        new_spelling = pd.DataFrame(
            {pd.Timestamp("2022-12-31"): {"Goodwill And Other Intangible Assets": 11.0}}
        )
        rows_old = YFinanceDataSource._statement_rows(
            old_spelling, YFinanceDataSource.BALANCE_KEY_MAP
        )
        rows_new = YFinanceDataSource._statement_rows(
            new_spelling, YFinanceDataSource.BALANCE_KEY_MAP
        )
        assert rows_old[0]["Goodwill and Intangible Assets"] == 10.0
        assert rows_new[0]["Goodwill and Intangible Assets"] == 11.0

