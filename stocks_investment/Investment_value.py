"""
The portfolio tracker (ticket #39): total value vs. Principal and the
monthly ROI, on modern pandas.

The Book (see GLOSSARY) is read from its own spreadsheet tab — the
portfolio's own spreadsheet, distinct from the research sheet — through
the in-repo SheetsClient (ADR-0009), keyed from the same gitignored
key=value config file the other entries use: ``book_sheet=`` (the
spreadsheet id), ``book_tab=`` (the tab name) and the service-account
keys (``google_service_account=`` or the GOOGLE_APPLICATION_CREDENTIALS
environment variable).

``Investment_data`` reconstructs the share counts over time from the
Book against the ticker's trade_history (pure logic, the tested seam):
a Purchase converts its Amount at the Book's Share Price, a Sale
converts back to shares at the execution day's Close, and the position
steps on the execution date — with a next-trading-day (then the day
after that) fallback when the market was closed.

The 2021 dependencies on pandas APIs that no longer exist are gone:
the old per-ticker Panel is a dict of trade_histories combined with
ordinary composition (concat on the union index, nothing-before-first-
candle counts as zero, then a sum), rows are joined with concat rather
than append, and the positional datetime-index lookups are ``.iloc``.

main() runs offline (ADR-0006): the sheets client and the data source
(ADR-0002) are injectable; a None client attempts the gitignored
config and skips with a clear message when the Book is not configured;
plots are only built when ``plot=True`` (the headless suite passes
False).
"""

# Libraries
import datetime
import os

import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.dates import DateFormatter
from re import sub

# The boundaries (ADR-0002, ADR-0009): data through the data source,
# the Book through the in-repo sheets wrapper. The Google libraries
# import lazily inside the wrapper's default transport, so this module
# imports cleanly without them (ADR-0005, ADR-0007's surviving rule).
from .sheets import (
	ENV_CREDENTIALS,
	SERVICE_ACCOUNT_KEY,
	SheetsClient,
	_read_config,
)
from .stock import stock

# The Book sheet identity keys: the portfolio's OWN spreadsheet and tab
# (the research sheet's sheet=/sheet_tab= pair is a different sheet).
BOOK_SHEET_KEY = "book_sheet"
BOOK_TAB_KEY = "book_tab"


def book_config(config_path):
	"""Read the Book sheet identity from the gitignored config file.

	Returns (spreadsheet id, tab name, service-account JSON path) from
	the keys ``book_sheet=`` and ``book_tab=``; the service-account
	path falls back to the GOOGLE_APPLICATION_CREDENTIALS environment
	variable. A missing file or an empty/missing key raises a
	ValueError naming what is missing.
	"""
	pairs = _read_config(config_path)
	missing = [
		key for key in (BOOK_SHEET_KEY, BOOK_TAB_KEY) if not pairs.get(key)
	]
	if missing:
		raise ValueError(
			"config file '%s' is missing %s: the portfolio Book needs "
			"'%s=' (the spreadsheet id) and '%s=' (the tab name)"
			% (config_path, " and ".join("'%s='" % key for key in missing),
				BOOK_SHEET_KEY, BOOK_TAB_KEY)
		)
	credentials_path = pairs.get(SERVICE_ACCOUNT_KEY) or os.environ.get(
		ENV_CREDENTIALS
	)
	if not credentials_path:
		raise ValueError(
			"no Google service-account credentials: set '%s=' in the "
			"config file (pointing to the service-account JSON, kept "
			"outside the repo) or the %s environment variable"
			% (SERVICE_ACCOUNT_KEY, ENV_CREDENTIALS)
		)
	return pairs[BOOK_SHEET_KEY], pairs[BOOK_TAB_KEY], credentials_path


def book_dataframe(rows):
	"""The Book (see GLOSSARY) from the Book tab's rows — a pure function.

	The first row is the column header (its first cell names the date
	column), and each later row is one entry: the date cell becomes the
	index (in sheet order), the rest the columns. Money cells stay as
	their ``$123.45`` sheet text. Dates parse as mm/dd/yyyy (the layout
	the Book has always held) or, for real date cells, as ISO.
	"""
	if not rows:
		raise ValueError(
			"the Book sheet is empty: expected a column header row of "
			"'Date, Ticker, Transaction, Amount, Share Price' and one "
			"row per entry"
		)
	header = [str(cell) for cell in rows[0][1:]]
	entry_rows = [[str(cell) for cell in row] for row in rows[1:]]
	return pd.DataFrame(
		[row[1:] for row in entry_rows],
		index=[_sheet_date(row[0]) for row in entry_rows],
		columns=header,
	)


def _sheet_date(text):
	"""The Book's date cell: mm/dd/yyyy first, then ISO (real date
	cells reach the values API as ISO text)."""
	text = str(text)
	try:
		return datetime.datetime.strptime(text, "%m/%d/%Y")
	except ValueError:
		return datetime.datetime.strptime(text, "%Y-%m-%d")


def _dollar(text):
	"""The Book's money cell (``$123.45``) as a number: everything but
	digits and the decimal point stripped away."""
	return float(sub(r"[^\d.]", "", str(text)))


def _execution_position(index, date):
	"""The trade_history position of a Book transaction's execution day.

	The date itself first; when the market was closed, the next trading
	day's session, then the day after that. Returns None when none of
	the three exists in the history.
	"""
	for days_ahead in (0, 1, 2):
		probe = date + datetime.timedelta(days=days_ahead)
		matches = index.get_indexer_for([probe])
		if matches[0] != -1:
			return int(matches[0])
	return None


def Investment_data(stock_hist, Book, day_value="Close"):
	"""Reconstruct the share counts over time from the Book.

	Goes through one ticker's trade_history: each Purchase adds its
	Amount converted at the Book's Share Price, each Sale converts back
	to shares at the execution day's Close, and the count steps on the
	execution day (market-closed days fall back one, then two days,
	see GLOSSARY: a Sale converts at the execution day's close). Holds
	after. Writes the ``<day_value> Investment`` column — the market
	value of the held shares per day — onto the trade_history and
	returns the per-date share count Series (the tested seam; earlier
	revivals wrote the column and returned nothing).
	"""
	ticker = stock_hist.ticker
	trade_history = stock_hist.trade_history
	shares = pd.Series(0.0, index=trade_history.index)

	for date, row in Book.iterrows():
		if row["Ticker"] in ticker and (
				"Sale" in row["Transaction"] or "Purchase" in row["Transaction"]):
			position = _execution_position(trade_history.index, date)
			if position is None:
				raise ValueError(
					"%s %s of %s: the market was closed that day and the "
					"next two, so no execution day exists in the history" % (
						ticker, row["Transaction"],
						datetime.datetime(date.year, date.month, date.day),
					)
				)
			if "Purchase" in row["Transaction"]:
				change = _dollar(row["Amount"]) / _dollar(row["Share Price"])
			else:
				# the execution day's close converts the sale back to shares
				change = -_dollar(row["Amount"]) / trade_history[day_value].iloc[position]
			shares.iloc[position:] = shares.iloc[position:] + change

	trade_history[day_value + " Investment"] = shares * trade_history[day_value]
	return shares


def total_investment(histories, day_value="Close"):
	"""The portfolio's total Investment value, day by day.

	The composition that replaced the old per-ticker Panel: every
	ticker's investment column joins on the union of the daily indexes,
	and a day a ticker has no candle for counts as nothing (a ticker
	not tracked yet owns no shares), then the columns sum.
	"""
	columns = [
		history[day_value + " Investment"].rename(ticker)
		for ticker, history in histories.items()
	]
	combined = pd.concat(columns, axis=1)
	return combined.fillna(0.0).sum(axis=1)


def principal_series(Book):
	"""Principal (see GLOSSARY): cumulative net money put in.

	One value per Book row, in sheet order — purchases add their
	Amount, sales subtract it. The first Book row adds its amount the
	way the predecessor did (the Book never opens with a Sale); rows
	outside the Purchase/Sale vocabulary carry the running total.
	"""
	running = 0.0
	values = []
	for position, (_, row) in enumerate(Book.iterrows()):
		amount = _dollar(row["Amount"])
		if position == 0 or "Purchase" in row["Transaction"]:
			running += amount
		elif "Sale" in row["Transaction"]:
			running -= amount
		values.append(running)
	return pd.Series(values, index=Book.index, name="Principal")


def month_principals(Book, principal, today=None):
	"""The Principal carried into each month bucket, bucket by bucket.

	One bucket per month the Book steps into, dated the month's 1st.
	A bucket takes the Principal from the last Book row before the
	month's first transaction (from the transaction itself when it
	dated the 1st), and months with no Book activity carry the same
	value on. The first Book month starts no bucket, the way the
	predecessor behaved. A run after the Book's last month carries the
	final Principal into the following month.
	"""
	if today is None:
		today = datetime.datetime.today()

	month_date = []
	month_principal = []
	prev_date = None
	for position, date in enumerate(Book.index):
		if prev_date is None:
			prev_date = date
			continue
		if (date.month > prev_date.month and date.year == prev_date.year) \
				or date.year != prev_date.year:
			row = position if date.day == 1 else position - 1
			if date.month > prev_date.month + 1:
				# months with no Book activity: carry the same Principal
				dummy = prev_date.month + 1
				while dummy < date.month:
					month_date.append(datetime.datetime(date.year, dummy, 1))
					month_principal.append(principal.iloc[row])
					dummy += 1
			month_date.append(datetime.datetime(date.year, date.month, 1))
			month_principal.append(principal.iloc[row])
		prev_date = date

	# a run later than the Book's last entry carries its Principal into
	# the next month
	if today.month > Book.index[-1].month:
		last = Book.index[-1]
		month_date.append(datetime.datetime(last.year, last.month + 1, 1))
		month_principal.append(principal.iloc[-1])

	return month_date, month_principal


def monthly_roi(total_invest, month_date, month_principal):
	"""The month-over-month ROI: (ROI, percent) per bucket month.

	The Investment value comes from each bucket month's first trading
	day in the daily total (a bucket without a trading day there is
	skipped rather than crashing a live run), the Principal from the
	carried bucket; ROI is value minus Principal and percent is the
	same over the Principal.
	"""
	total_invest_month = []
	j = 0
	for position, date in enumerate(total_invest.index):
		if j >= len(month_date):
			break
		if month_date[j].month == date.month and month_date[j].year == date.year:
			j += 1
			total_invest_month.append(total_invest.iloc[position])

	roi = []
	percent = []
	for invest, principal in zip(total_invest_month, month_principal):
		roi.append(invest - principal)
		percent.append((invest - principal) / principal * 100.0)

	return roi, percent


def main(data_source=None, sheets_client=None, config_path="email_passwd.init",
		today=None, plot=True):
	"""The portfolio tracker entry point.

	Reads the Book from its own spreadsheet tab through the SheetsClient
	(config-driven; injectable for offline runs — ADR-0006), reconstructs
	the share counts per Book ticker through the data-source boundary
	(ADR-0002), and (by default) draws the total Investment value against
	the Principal and the monthly ROI. Returns the computed series:
	totals and Principal, the month buckets, and the monthly ROI pieces.
	A None client attempts the config-driven default and skips the run
	with a clear message when the Book is not configured or empty.
	"""
	if today is None:
		today = datetime.datetime.today()

	client = sheets_client
	if client is None:
		try:
			spreadsheet_id, tab, credentials_path = book_config(config_path)
		except ValueError as error:
			print("Portfolio Book not configured (%s); skipping the run" % error)
			return None
		client = SheetsClient(spreadsheet_id, tab, credentials_path)

	try:
		Book = book_dataframe(client.get_values())
	except ValueError as error:
		print("Portfolio Book empty (%s); skipping the run" % error)
		return None

	# Filter all Tickers and remove repetitive (sheet order preserved)
	Investment_ticker = list(dict.fromkeys(Book["Ticker"].tolist()))

	print("Loading stock history")
	set_data = {}
	for ticker in Investment_ticker:
		print(ticker)
		temp_ETF = stock(
			ticker, from_date=Book.index[0], to_date=today,
			data_source=data_source,
		)
		Investment_data(temp_ETF, Book)
		set_data[ticker] = temp_ETF.trade_history

	# Sum all the money invested against the market value of the shares
	total_invest = total_investment(set_data)
	principal = principal_series(Book)
	month_date, month_principal = month_principals(Book, principal, today=today)
	roi, percent = monthly_roi(total_invest, month_date, month_principal)

	if plot:
		_plot_total(total_invest, Book.index, principal)
		_plot_monthly(month_date, roi, percent)
		plt.show()

	return {
		"total_investment": total_invest,
		"principal": principal,
		"month_date": month_date,
		"month_principal": month_principal,
		"roi": roi,
		"percent": percent,
	}


def _plot_total(total_invest, book_dates, principal):
	"""The total-investment-vs-principal figure (the headless suite
	leaves it unopened behind plot=False)."""
	weekFormatter = DateFormatter("%b %d '%y")
	fig, ax = plt.subplots()
	fig.subplots_adjust(bottom=0.2)
	ax.xaxis.set_major_formatter(weekFormatter)
	plt.plot(total_invest, 'g', book_dates, principal, '-k')
	ax.xaxis_date()
	ax.autoscale_view()
	plt.title("Total")
	plt.legend(labels=["Investment", "Principal"])
	plt.setp(plt.gca().get_xticklabels(), rotation=45, horizontalalignment='right')
	plt.grid()


def _plot_monthly(month_date, roi, percent):
	"""The monthly ROI figure: the dollar ROI plotted on one axis, the
	percent on a twin axis."""
	weekFormatter = DateFormatter("%b %d '%y")
	fig, ax = plt.subplots()
	fig.subplots_adjust(bottom=0.2)
	ax.xaxis.set_major_formatter(weekFormatter)
	plt.plot(month_date, roi)
	ax.xaxis_date()
	ax.autoscale_view()
	plt.title("Total")
	plt.legend(labels=["ROI (Investment - Principal)"])
	plt.setp(plt.gca().get_xticklabels(), rotation=45, horizontalalignment='right')
	plt.grid()

	ax2 = ax.twinx()
	ax2.set_ylabel("Percent")
	ax2.plot(month_date, percent, 'g*-')


if __name__ == '__main__':
	main()
