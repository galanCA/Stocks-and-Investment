'''Value investing lookup: the Screener and its entry point.

The screener runs one ticker through the defensive-investor criteria,
printing one [ Ok ]/[Fail]/[Error] verdict per criterion with the
actual value found, and returning True only when every enabled
criterion passes. Data arrives through the data-source boundary
(ADR-0002): production uses yfinance, tests inject fixtures.

The research flow: passing tickers become Candidates, each summarized
by valueStocks and appended to the research sheet as one dated run
block (ADR-0009). Ticket #35 restores the ticker-universe modes.
'''

from .sheets import SheetsClient, write_run_block
from .stock import stock


def _eps_growth_percent(eps_years):
	'''
	The early-vs-late EPS growth over the available years (most-recent
	first in, chronological inside): the years split in half, each side
	averaged — the ADR-0003 adaptation of the 10-year first-3/last-3
	shape. Returns None when the growth is not computable (fewer than
	two years, or a non-positive early average).
	'''
	if len(eps_years) < 2:
		return None
	eps_chronological = list(reversed(eps_years))
	half = max(1, len(eps_chronological)//2)
	eps_avg_beginning = sum(eps_chronological[:half])/half
	if eps_avg_beginning <= 0:
		return None
	eps_avg_end = sum(eps_chronological[-half:])/half
	return 100*((eps_avg_end - eps_avg_beginning)/eps_avg_beginning)


def defensive_investor_portafolio(ticker, highprice=10000,
	max_current_ratio=2,
	min_price_earnings=26.5,
	max_price_book_value=1,
	min_total_revenue = 500000,
	min_earnings_stability=0,
	years_earnings_stability = 10,
	min_earnings_growth=26,
	dividends_on = True,
	data_source=None):
	'''
	The Screener (see GLOSSARY): one ticker through the defensive-
	investor criteria, one verdict per criterion, True only when every
	enabled criterion passes.
	'''
	try:
		TMK = stock(ticker, data_source=data_source)
	except Exception:
		print("Error with ticker")
		return False

	return _screen_stock(TMK, highprice, max_current_ratio, min_price_earnings,
		max_price_book_value, min_total_revenue, min_earnings_stability,
		years_earnings_stability, min_earnings_growth, dividends_on)


def _screen_stock(TMK, highprice=10000, max_current_ratio=2,
	min_price_earnings=26.5, max_price_book_value=1, min_total_revenue=500000,
	min_earnings_stability=0, years_earnings_stability=10, min_earnings_growth=26,
	dividends_on=True, summarize=False):
	if TMK.trade_history.empty:
		print("\t[Error] Price: no history")
		return False

	####################### Price #####################################
	price = float(TMK.trade_history["Close"].iloc[-1])
	if (highprice < price):
		print ("\t[Fail] Price: %0.2f" % price)
		return False
	print ("\t[ Ok ] Price")

	####################### Current ratio ##############################
	if summarize:
		# A failed request is different from a profile without the field.
		profile = TMK.profile()
	try:
		if not summarize:
			profile = TMK.profile()
		current_ratio = profile["currentRatio"]
	except (ValueError, KeyError):
		print("\t[Error] Current Ratio")
		return False
	if current_ratio and current_ratio > max_current_ratio:
		print("\t[ Ok ] Current ratio")
	else:
		print("\t[Fail] Current ratio: %s" % current_ratio)
		return False

	########################### Trailing P/E ############################
	'''
	Price to earnings over the trailing EPS
	'''
	try:
		price_earnings = TMK.trailingPE()
	except ValueError as error:
		print("\t[Error] Trailing PE: %s" % error)
		return False
	if price_earnings < min_price_earnings:
		print("\t[ Ok ] Price earnings")
	else:
		print("\t[Fail] Price earnings: %0.2f" % price_earnings)
		return False

	########################## Price to book ###########################
	try:
		book_value = TMK.bookValuePerShare()
		price_book = price / book_value
	except (ValueError, ZeroDivisionError) as error:
		print("\t[Error] Price book value: %s" % error)
		return False
	if price_book < max_price_book_value and price_book >= 0:
		print("\t[ Ok ] Price book value")
	else:
		print("\t[Fail] Price book value: %0.2f" % price_book)
		return False

	####################### Enterprise size ############################
	'''
	The enterprise must sell at least `min_total_revenue` a year
	'''
	try:
		revenue = TMK.income()[0]["Revenue"]
	except (ValueError, KeyError) as error:
		print("\t[Error] Sales/Enterprise Size: %s" % error)
		return False
	if revenue is None:
		print("\t[Error] Sales/Enterprise Size: no revenue")
		return False
	if revenue > min_total_revenue:
		print("\t[ Ok ] Sales/Enterprise Size")
	else:
		print("\t[Fail] Sales/Enterprise Size: %s" % revenue)
		return False

	################ Earnings stability (available history) ############
	'''
	No unprofitable year among the most recent `years_earnings_stability`
	years the statements carry. Yahoo provides ~4 dense years (ADR-0003);
	the check is honest about the history it has.
	'''
	eps_years = [row["EPS"] for row in TMK.income() if row.get("EPS") is not None]
	if not eps_years:
		print("\t[Error] Earnings per share Stability: no EPS history")
		return False
	stability_window = eps_years[:min(years_earnings_stability, len(eps_years))]
	if any(eps < min_earnings_stability for eps in stability_window):
		print("\t[Fail] Earnings per share Stability")
		return False
	print("\t[ Ok ] Earnings per share Stability")

	################ Earnings growth (available history) ################
	'''
	Early-period vs late-period EPS over the years Yahoo carries
	(ADR-0003), via _eps_growth_percent
	'''
	eps_growth = _eps_growth_percent(eps_years)
	if eps_growth is None:
		print("\t[Fail] Earnings per share Growth: not computable from the available history")
		return False
	if eps_growth > min_earnings_growth:
		print("\t[ Ok ] Earnings per share Growth")
	else:
		print("\t[Fail] Earnings per share Growth: %0.1f%%" % eps_growth)
		return False

	###################### Dividends more than 20 years ##################
	'''
	An unbroken dividend history over the last two decades when enabled
	'''
	if dividends_on:
		if TMK.dividendHist(20):
			print("\t[ Ok ] Dividends")
		else:
			print("\t[Fail] Dividends")
			return False

	############################# End ####################################
	if summarize:
		return _candidate_values(TMK.ticker, price, book_value,
			price_earnings, current_ratio, revenue, eps_growth)
	return True


def valueStocks(ticker, data_source=None):
	'''
	The per-Candidate research summary (the ADR-0009 row schema):
	current close, book value per share, the percent to book value, and
	the criterion values — built from the stock, ready for a run block.
	Fields that cannot be computed come back as None and render as
	empty cells.
	'''
	return _candidate_summary(stock(ticker, data_source=data_source))


def screen_candidate(ticker, data_source, **criteria):
	"""Screen once and summarize a passing ticker from the same data."""
	security = stock(ticker, data_source=data_source)
	return _screen_stock(security, summarize=True, **criteria) or None


def _candidate_summary(TMK):
	def _safe(compute):
		try:
			return compute()
		except (ValueError, KeyError):
			return None

	close = _safe(lambda: float(TMK.trade_history["Close"].iloc[-1]))
	bvps = _safe(TMK.bookValuePerShare)
	eps_years = [
		row["EPS"] for row in TMK.income() if row.get("EPS") is not None
	]
	profile = _safe(lambda: TMK.company_profile if hasattr(TMK, "company_profile") else TMK.profile())
	return _candidate_values(TMK.ticker, close, bvps, _safe(TMK.trailingPE),
		(profile or {}).get("currentRatio"), _safe(lambda: TMK.income()[0]["Revenue"]),
		_eps_growth_percent(eps_years))


def _candidate_values(ticker, close, bvps, pe, current_ratio, revenue, eps_growth):
	return {
		"ticker": ticker,
		"close": close,
		"book_value_per_share": bvps,
		"percent_to_book": None if (close is None or not close or bvps is None)
			else 100*(bvps - close)/close,
		"trailing_pe": pe,
		"current_ratio": current_ratio,
		"revenue": revenue,
		"eps_growth_percent": eps_growth,
	}


def main(ticker_list=None, data_source=None, sheets_client=None, config_path="email_passwd.init"):
	'''
	Watchlist mode: screen a hand-picked ticker list end to end, print
	the candidates, and append the run block to the research sheet when
	the sheet is configured (ADR-0009). The sheets client is injectable
	for tests; None attempts the config-driven default and skips the
	write with a clear message when unconfigured. Ticket #35 restores
	the universe modes.
	'''
	if ticker_list is None:
		ticker_list = ["AAPL", "TSLA"]

	passTestStock = []
	for ticker in ticker_list:
		print(ticker)
		worthy = defensive_investor_portafolio(ticker, dividends_on=True, data_source=data_source)

		print(ticker, ": ", worthy, "\n")
		if worthy:
			passTestStock.append(ticker)

	print("Stock to look into: ", passTestStock)

	if not passTestStock:
		return passTestStock

	candidates = [valueStocks(ticker, data_source=data_source) for ticker in passTestStock]

	client = sheets_client
	if client is None:
		try:
			client = SheetsClient.from_config(config_path)
		except ValueError as error:
			print("Research sheet not configured (%s); skipping the write" % error)
			return passTestStock

	write_run_block(client, candidates)
	print("Run block appended to the research sheet")

	return passTestStock


if __name__ == '__main__':
	main()
