"""The portfolio tracker (ticket #39): total value vs. Principal, monthly ROI.

The Book arrives through the in-repo sheets boundary — a SheetsClient on
the recording fake transport (the same fake the research-sheet tests
use) carrying the tab's rows — and price history through the fake data
source, so everything here runs offline (ADR-0006). No live Book run is
possible yet (the maintainer's Book sheet and service account are still
being set up); the injected-client flow IS the deliverable. The plots
are never opened (headless): main() runs with plot=False here, and the
assertions cover the data flow — per-date share counts, the investment
column, the Principal accumulation and the month buckets.
"""

import datetime

import pytest

from fakes import FakeDataSource, make_daily
from stocks_investment.Investment_value import (
	Investment_data,
	book_config,
	book_dataframe,
	main,
	month_principals,
	monthly_roi,
	principal_series,
	total_investment,
)
from stocks_investment.sheets import SheetsClient
from stocks_investment.stock import stock
from test_sheets import FakeSheetsTransport


# The fixture price history: daily candles with the gaps a real market
# leaves (the market "closed" on Jan 6-7, Jan 11, Jan 13-14, Jan 17-18,
# Feb 3-4 and everything after Mar 1), so execution-day fallbacks have
# room to work. Adj Close mirrors Close.
INVESTMENT_DATES = [
	"2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05",
	"2024-01-08", "2024-01-09", "2024-01-10", "2024-01-12",
	"2024-01-15", "2024-01-16", "2024-01-19",
	"2024-02-01", "2024-02-02", "2024-02-05",
	"2024-03-01",
	"2024-04-01",
]
INVESTMENT_CLOSES = [10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 21, 22, 30, 31, 34, 25, 40]


def investment_history():
	"""The fixture trade_history for one synthetic market."""
	return make_daily(
		INVESTMENT_DATES,
		opens=[c - 0.5 for c in INVESTMENT_CLOSES],
		highs=[c + 1.0 for c in INVESTMENT_CLOSES],
		lows=[c - 1.0 for c in INVESTMENT_CLOSES],
		closes=INVESTMENT_CLOSES,
		volumes=[100] * len(INVESTMENT_CLOSES),
	)


def tracked(ticker="AAA"):
	"""A stock over the fixture history, through the fake boundary."""
	return stock(ticker, days=30, data_source=FakeDataSource(investment_history()))


# The ticket's synthetic Book: two purchases on different dates and one
# sale mid-history, plus one other ticker — the raw rows exactly as the
# tab holds them (the header row first, mm/dd/yyyy dates, '$' money text).
# The sale is dated 01/17, a closed day: its -5 shares convert back at the
# execution day the fallback finds (01/19's close of $22).
BOOK_ROWS = [
	["Date", "Ticker", "Transaction", "Amount", "Share Price"],
	["01/01/2024", "AAA", "Purchase", "$100.00", "$10.00"],
	["01/09/2024", "AAA", "Purchase", "$120.00", "$10.00"],
	["01/17/2024", "AAA", "Sale", "$110.00", ""],
	["02/05/2024", "BBB", "Purchase", "$340.00", "$34.00"],
]

# A Book spread over three months with an inactive one — the February
# purchase converts exactly at 02/02's close ($31) and the April purchase
# lands on the 1st, so the March bucket carries the April bucket's
# principal the way the tracker does.
BUCKET_ROWS = [
	["Date", "Ticker", "Transaction", "Amount", "Share Price"],
	["01/01/2024", "AAA", "Purchase", "$100.00", "$20.00"],
	["02/02/2024", "AAA", "Purchase", "$62.00", "$31.00"],
	["04/01/2024", "AAA", "Purchase", "$170.00", "$34.00"],
]


def book_client(rows):
	"""The tracker's client on the recording fake transport.

	The Book lives in its own spreadsheet and tab, read via get only.
	"""
	return SheetsClient("BOOK-ID-123", "Portfolio", transport=FakeSheetsTransport(values=rows))


class TestBookFixture:
	def test_the_header_row_becomes_the_columns_and_the_dates_the_index(self):
		Book = book_dataframe(BOOK_ROWS)
		assert list(Book.columns) == ["Ticker", "Transaction", "Amount", "Share Price"]
		assert list(Book.index) == [
			datetime.datetime(2024, 1, 1),
			datetime.datetime(2024, 1, 9),
			datetime.datetime(2024, 1, 17),
			datetime.datetime(2024, 2, 5),
		]

	def test_money_cells_stay_text_and_rows_carry_the_vocabulary(self):
		Book = book_dataframe(BOOK_ROWS)
		assert Book.iloc[0]["Ticker"] == "AAA"
		assert Book.iloc[0]["Amount"] == "$100.00"
		assert Book.iloc[2]["Transaction"] == "Sale"

	def test_iso_sheet_dates_parse_like_slash_dates(self):
		rows = [BOOK_ROWS[0], ["2024-01-01", "AAA", "Purchase", "$5.00", "$1.00"]]
		assert book_dataframe(rows).index[0] == datetime.datetime(2024, 1, 1)

	def test_empty_rows_raise_a_clear_error(self):
		with pytest.raises(ValueError) as info:
			book_dataframe([])
		assert "empty" in str(info.value)


class TestBookConfig:
	# The Book's own config keys: book_sheet= (the spreadsheet id) and
	# book_tab= (the tab), with the service-account keys of the same
	# gitignored file.
	FULL_BOOK_CONFIG = (
		"from_email=x@y.com\n"
		"pwd_email=not-a-secret-anymore\n"
		"book_sheet=BOOK-ID-123\n"
		"book_tab=Portfolio\n"
		"google_service_account=/home/me/keys/service-account.json\n"
	)

	def write_config(self, tmp_path, text):
		path = tmp_path / "config.init"
		path.write_text(text)
		return str(path)

	def test_reads_the_book_keys(self, tmp_path):
		spreadsheet_id, tab, credentials_path = book_config(
			self.write_config(tmp_path, self.FULL_BOOK_CONFIG))
		assert spreadsheet_id == "BOOK-ID-123"
		assert tab == "Portfolio"
		assert credentials_path == "/home/me/keys/service-account.json"

	def test_the_service_account_falls_back_to_the_environment(self, tmp_path, monkeypatch):
		monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/env/keys/sa.json")
		path = self.write_config(tmp_path, "book_sheet=BOOK-ID-123\nbook_tab=Portfolio\n")
		_spreadsheet_id, _tab, credentials_path = book_config(path)
		assert credentials_path == "/env/keys/sa.json"

	def test_missing_book_keys_raise_a_clear_error(self, tmp_path, monkeypatch):
		monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
		path = self.write_config(tmp_path, "book_sheet=BOOK-ID-123\n")
		with pytest.raises(ValueError) as info:
			book_config(path)
		assert "book_sheet" in str(info.value)
		assert "book_tab" in str(info.value)

	def test_no_credentials_raise_a_clear_error(self, tmp_path, monkeypatch):
		monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
		path = self.write_config(tmp_path, "book_sheet=BOOK-ID-123\nbook_tab=Portfolio\n")
		with pytest.raises(ValueError) as info:
			book_config(path)
		assert "google_service_account" in str(info.value)
		assert "GOOGLE_APPLICATION_CREDENTIALS" in str(info.value)


class TestInvestmentData:
	def test_share_counts_step_on_the_transaction_dates(self):
		# Purchases convert the Amount at the Share Price (10 and 12
		# shares); the sale converts back at the execution day's close
		# (-110/22 = -5 from 01-19); the BBB row never touches AAA.
		shares = Investment_data(tracked(), book_dataframe(BOOK_ROWS))
		assert list(shares) == [
			10, 10, 10, 10, 10, 10,   # 01-01 .. 01-08 (10 shares)
			22, 22, 22, 22, 22,       # 01-09 .. 01-16 (+12 from the 01-09 purchase)
			17, 17, 17, 17, 17, 17,   # 01-19 onward (-5 from the executed sale)
		]

	def test_a_sale_dated_a_closed_day_falls_back_one_trading_day(self):
		# 01/11 is not in the history (the market was closed); the next
		# trading day (01-12, close $18) converts the sale: -90/18 = -5.
		rows = [
			BOOK_ROWS[0],
			["01/01/2024", "AAA", "Purchase", "$100.00", "$10.00"],
			["01/11/2024", "AAA", "Sale", "$90.00", ""],
		]
		shares = Investment_data(tracked(), book_dataframe(rows))
		assert list(shares)[:8] == [10] * 8    # through 01-10
		assert list(shares)[8:] == [5] * 9     # from 01-12

	def test_a_sale_dated_two_closed_days_falls_back_two_trading_days(self):
		# 01/17 and 01/18 are both closed; 01-19 (close $22) converts the
		# sale: -110/22 = -5 from 01-19.
		rows = [
			BOOK_ROWS[0],
			["01/01/2024", "AAA", "Purchase", "$100.00", "$10.00"],
			["01/17/2024", "AAA", "Sale", "$110.00", ""],
		]
		shares = Investment_data(tracked(), book_dataframe(rows))
		assert list(shares)[:11] == [10] * 11  # through 01-16
		assert list(shares)[11:] == [5] * 6    # from 01-19

	def test_an_execution_day_beyond_the_fallback_raises_a_clear_error(self):
		# The market stays closed past the two-day fallback window.
		rows = [
			BOOK_ROWS[0],
			["01/01/2024", "AAA", "Purchase", "$100.00", "$10.00"],
			["01/25/2024", "AAA", "Sale", "$44.00", ""],
		]
		with pytest.raises(ValueError) as info:
			Investment_data(tracked(), book_dataframe(rows))
		assert "2024-01-25" in str(info.value)
		assert "closed" in str(info.value)

	def test_the_close_investment_column_is_shares_times_close(self):
		hist = tracked()
		Investment_data(hist, book_dataframe(BOOK_ROWS))
		assert list(hist.trade_history["Close Investment"]) == [
			100, 110, 120, 130, 140, 150,
			352, 374, 396, 440, 462,
			374, 510, 527, 578, 425, 680,
		]

	def test_the_day_value_parameter_names_the_column(self):
		hist = tracked()
		Investment_data(hist, book_dataframe(BOOK_ROWS), day_value="Adj Close")
		assert "Close Investment" not in hist.trade_history.columns
		# the fixture's Adj Close mirrors Close
		assert list(hist.trade_history["Adj Close Investment"]) == [
			100, 110, 120, 130, 140, 150,
			352, 374, 396, 440, 462,
			374, 510, 527, 578, 425, 680,
		]


class TestPrincipal:
	def test_purchases_add_sales_subtract_cumulatively(self):
		# Principal (see GLOSSARY): cumulative net money put in, one
		# value per Book row in sheet order — purchases add, the sale
		# subtracts, and the other ticker's purchase adds to the same
		# portfolio total.
		principal = principal_series(book_dataframe(BOOK_ROWS))
		assert list(principal) == [100.0, 220.0, 110.0, 450.0]
		assert list(principal.index) == list(book_dataframe(BOOK_ROWS).index)


class TestTotalInvestment:
	def test_tickers_sum_on_their_shared_daily_index(self):
		# The dict-of-DataFrames composition that replaced the old
		# per-ticker Panel: each "Close Investment" column joined on the
		# shared daily index and summed. BBB owns nothing before 02-05.
		Book = book_dataframe(BOOK_ROWS)
		aa = tracked("AAA")
		bb = tracked("BBB")
		Investment_data(aa, Book)
		Investment_data(bb, Book)
		total = total_investment({"AAA": aa.trade_history, "BBB": bb.trade_history})
		assert list(total) == [
			100, 110, 120, 130, 140, 150,
			352, 374, 396, 440, 462,
			374, 510, 527, 918, 675, 1080,
		]

	def test_a_tickers_missing_early_days_contribute_zero_there(self):
		# CCC's history starts late (a ticker listed after the Book's
		# first day): its column joins on the union index and the days
		# it has no data for count as nothing, not as a hole.
		Book = book_dataframe(BOOK_ROWS + [["03/01/2024", "CCC", "Purchase", "$250.00", "$25.00"]])
		cc = stock("CCC", days=30, data_source=FakeDataSource(investment_history().iloc[-3:]))
		aa = tracked("AAA")
		bb = tracked("BBB")
		for hist in (aa, bb, cc):
			Investment_data(hist, Book)
		total = total_investment({"AAA": aa.trade_history, "BBB": bb.trade_history, "CCC": cc.trade_history})
		# Feb 1-2 keep finite totals (510 and 527) even though CCC has no
		# candles there; CCC's 10 shares join the sum from 03-01.
		assert list(total) == [
			100, 110, 120, 130, 140, 150,
			352, 374, 396, 440, 462,
			374, 510, 527, 918, 925, 1480,
		]


class TestMonthBuckets:
	def test_months_without_activity_carry_the_principal(self):
		# Principal [100, 162, 332]: February's bucket carries the row
		# before the 02-02 purchase (the 1st-of-month rule only applies
		# to transactions dated the 1st); March is inactive and carries
		# the April bucket's principal (the April purchase dated the 1st
		# counts its own principal, 332, the way the tracker does).
		Book = book_dataframe(BUCKET_ROWS)
		principal = principal_series(Book)
		month_date, month_principal = month_principals(
			Book, principal, today=datetime.datetime(2026, 1, 15))
		assert list(zip(month_date, month_principal)) == [
			(datetime.datetime(2024, 2, 1), 100.0),
			(datetime.datetime(2024, 3, 1), 332.0),
			(datetime.datetime(2024, 4, 1), 332.0),
		]

	def test_a_run_after_the_book_carries_the_last_month_forward(self):
		Book = book_dataframe(BUCKET_ROWS)
		principal = principal_series(Book)
		month_date, month_principal = month_principals(
			Book, principal, today=datetime.datetime(2026, 5, 20))
		assert list(zip(month_date, month_principal)) == [
			(datetime.datetime(2024, 2, 1), 100.0),
			(datetime.datetime(2024, 3, 1), 332.0),
			(datetime.datetime(2024, 4, 1), 332.0),
			(datetime.datetime(2024, 5, 1), 332.0),   # the carried month
		]

	def test_a_single_month_book_starts_no_bucket_until_the_run_later(self):
		rows = [
			BOOK_ROWS[0],
			["01/01/2024", "AAA", "Purchase", "$100.00", "$10.00"],
			["01/09/2024", "AAA", "Purchase", "$120.00", "$10.00"],
		]
		Book = book_dataframe(rows)
		principal = principal_series(Book)
		month_date, month_principal = month_principals(
			Book, principal, today=datetime.datetime(2026, 1, 15))
		assert month_date == [] and month_principal == []
		# a run in February carries the final Principal into the next month
		month_date, month_principal = month_principals(
			Book, principal, today=datetime.datetime(2026, 2, 15))
		assert list(zip(month_date, month_principal)) == [
			(datetime.datetime(2024, 2, 1), 220.0),
		]


class TestMonthlyRoi:
	def test_roi_uses_each_bucket_months_first_trading_day(self):
		# Monthly buckets land on the 1st; the investment value comes
		# from that month's first trading day in the history, and the
		# carried months (March) report against the carried Principal.
		hist = tracked()
		Book = book_dataframe(BUCKET_ROWS)
		Investment_data(hist, Book)
		total = total_investment({"AAA": hist.trade_history})
		month_date, month_principal = month_principals(
			Book, principal_series(Book), today=datetime.datetime(2026, 1, 15))
		roi, percent = monthly_roi(total, month_date, month_principal)
		# 5 shares x $30 - $100; 7 x $25 vs the carried $332; 12 x $40 - $332
		assert roi == [50.0, -157.0, 148.0]
		assert percent == pytest.approx([50.0, -157.0 / 332 * 100.0, 148.0 / 332 * 100.0])


class TestMainFlow:
	def test_the_run_reads_the_book_and_tracks_the_portfolio_offline(self):
		source = FakeDataSource(investment_history())
		client = book_client(BOOK_ROWS)
		result = main(
			data_source=source,
			sheets_client=client,
			today=datetime.datetime(2026, 1, 15),
			plot=False,
		)
		# the Book read went to its own spreadsheet and tab, read only
		assert client.transport.calls == [("get", "BOOK-ID-123", "Portfolio")]
		# each Book ticker's history came through the boundary, from the
		# Book's first day to the run date
		assert [request[0] for request in source.requests] == ["AAA", "BBB"]
		assert source.requests[0][1] == datetime.datetime(2024, 1, 1)
		assert source.requests[0][2] == datetime.datetime(2026, 1, 15)
		assert list(result["total_investment"]) == [
			100, 110, 120, 130, 140, 150,
			352, 374, 396, 440, 462,
			374, 510, 527, 918, 675, 1080,
		]
		assert list(result["principal"]) == [100.0, 220.0, 110.0, 450.0]
		assert result["month_date"] == [datetime.datetime(2024, 2, 1)]
		assert result["month_principal"] == [110.0]
		assert result["roi"] == [400.0]  # 17 x $30 + 0 x $30 - $110
		assert result["percent"] == pytest.approx([400.0 / 110.0 * 100.0])

	def test_the_bucketing_run_reflects_the_carried_months(self):
		source = FakeDataSource(investment_history())
		client = book_client(BUCKET_ROWS)
		result = main(
			data_source=source,
			sheets_client=client,
			today=datetime.datetime(2026, 1, 15),
			plot=False,
		)
		assert list(result["principal"]) == [100.0, 162.0, 332.0]
		assert result["month_date"] == [
			datetime.datetime(2024, 2, 1),
			datetime.datetime(2024, 3, 1),
			datetime.datetime(2024, 4, 1),
		]
		assert result["roi"] == [50.0, -157.0, 148.0]
		assert result["percent"] == pytest.approx([50.0, -157.0 / 332 * 100.0, 148.0 / 332 * 100.0])

	def test_the_unconfigured_book_skips_with_a_message(self, tmp_path, monkeypatch, capsys):
		monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
		path = tmp_path / "config.init"
		path.write_text("from_email=x@y.com\npwd_email=secret\n")
		assert main(data_source=FakeDataSource(), config_path=str(path)) is None
		skipped = capsys.readouterr().out
		assert "Portfolio Book not configured" in skipped
		assert "book_sheet" in skipped

	def test_an_empty_book_sheet_skips_with_a_message(self, capsys):
		client = book_client([])
		assert main(data_source=FakeDataSource(), sheets_client=client, plot=False) is None
		assert "Portfolio Book empty" in capsys.readouterr().out
