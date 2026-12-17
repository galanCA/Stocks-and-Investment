"""The research flow wiring (ticket #36's second half): Candidates from
the screener become summary rows, and a Run appends one dated block to
the research sheet (ADR-0009) when the sheet is configured.
"""

import pandas as pd
import pytest

from stocks_investment.sheets import SheetsClient
from stocks_investment.value_investment_lookup import main, valueStocks

from fakes import FakeDataSource, make_closes_history
from test_screener import ScreenerSource
from test_sheets import FakeSheetsTransport


class TestValueStocks:
    def test_candidate_summary_carries_the_row_schema(self):
        summary = valueStocks("TEST", data_source=ScreenerSource())
        # close 60; BVPS 400e9/4e9 = 100; % to book = (100-60)/60*100
        assert summary["ticker"] == "TEST"
        assert summary["close"] == 60.0
        assert summary["book_value_per_share"] == pytest.approx(100.0)
        assert summary["percent_to_book"] == pytest.approx(66.67, rel=1e-3)
        assert summary["trailing_pe"] == pytest.approx(20.0)
        assert summary["current_ratio"] == pytest.approx(2.5)
        assert summary["revenue"] == pytest.approx(50e9)
        assert summary["eps_growth_percent"] == pytest.approx(40.0)

    def test_missing_fields_degrade_to_none_not_crash(self):
        # No currentRatio, no sharesOutstanding, no trailing EPS in the profile
        source = ScreenerSource(profile={"marketCap": 1e9})
        summary = valueStocks("TEST", data_source=source)
        assert summary["current_ratio"] is None
        assert summary["book_value_per_share"] is None
        assert summary["percent_to_book"] is None


class TestMainWiring:
    def test_a_run_appends_one_dated_block_per_call(self, capsys):
        transport = FakeSheetsTransport()
        client = SheetsClient("sheet-id", "Research", transport=transport)
        source = ScreenerSource()

        passed = main(
            ticker_list=["TEST"],
            data_source=source,
            sheets_client=client,
        )

        assert passed == ["TEST"]
        appends = [call for call in transport.calls if call[0] == "append"]
        assert len(appends) == 1
        _kind, spreadsheet_id, tab, rows = appends[0]
        assert spreadsheet_id == "sheet-id"
        assert tab == "Research"
        # run header, column headers, then the candidate row
        assert rows[0][0].startswith("Run ")
        assert rows[1][0] == "Ticker"
        assert rows[2][0] == "TEST"
        assert rows[2][1] == 60.0

    def test_an_unconfigured_sheet_skips_the_write_gracefully(self, capsys):
        source = ScreenerSource()
        passed = main(
            ticker_list=["TEST"],
            data_source=source,
            config_path="/nonexistent/no-config.init",
        )
        assert passed == ["TEST"]
        assert "not configured" in capsys.readouterr().out

    def test_a_run_with_no_candidates_writes_nothing(self):
        transport = FakeSheetsTransport()
        client = SheetsClient("sheet-id", "Research", transport=transport)
        # A ticker failing the price criterion never becomes a candidate
        source = ScreenerSource(close=99999.0)

        passed = main(
            ticker_list=["TOOEXPENSIVE"],
            data_source=source,
            sheets_client=client,
        )

        assert passed == []
        assert not any(call[0] == "append" for call in transport.calls)
