'''Value investing lookup: the Screener and its entry point.

The screener runs one ticker through the defensive-investor criteria,
printing one [ Ok ]/[Fail]/[Error] verdict per criterion with the
actual value found, and returning True only when every enabled
criterion passes. Data arrives through the data-source boundary
(ADR-0002): production uses yfinance, tests inject fixtures.

Ticket #35 restores the ticker-universe modes; ticket #36 lands the
research-sheet writes (ADR-0009's append-only run blocks).
'''

from .stock import stock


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

	####################### Price #####################################
	price = float(TMK.trade_history["Close"].iloc[-1])
	if (highprice < price):
		print ("\t[Fail] Price: %0.2f" % price)
		return False
	print ("\t[ Ok ] Price")

	####################### Current ratio ##############################
	try:
		current_ratio = TMK.profile()["currentRatio"]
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
		price_book = TMK.pricePerBookValue()
	except ValueError as error:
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
	Early-period vs late-period EPS: the available years split in half,
	each side averaged. Adapted from the 10-year first-3/last-3 shape
	because Yahoo carries ~4 dense years (ADR-0003).
	'''
	if len(eps_years) < 2:
		print("\t[Fail] Earnings per share Growth: not enough EPS history")
		return False
	# statements arrive most-recent-first: walk them chronologically
	eps_chronological = list(reversed(eps_years))
	half = max(1, len(eps_chronological)//2)
	eps_avg_beginning = sum(eps_chronological[:half])/half
	eps_avg_end = sum(eps_chronological[-half:])/half
	if eps_avg_beginning <= 0:
		print("\t[Fail] Earnings per share Growth")
		return False
	eps_growth = 100*((eps_avg_end - eps_avg_beginning)/eps_avg_beginning)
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
	return True


def valueStocks(ticker, sheetClass, cellnumber):
	'''
	The per-candidate research summary and its research-sheet write —
	lands with ticket #36 (the in-repo Sheets wrapper; ADR-0009's
	append-only run blocks)
	'''
	raise NotImplementedError("valueStocks lands with ticket #36 (Sheets wrapper + run-block writes)")


def main():
	'''
	Watchlist mode: screen a hand-picked ticker list end to end and
	print the candidates. Ticket #35 restores the universe modes;
	ticket #36 appends candidates to the research sheet.
	'''
	ticker_list = ["AAPL", "TSLA"]

	passTestStock = []
	for ticker in ticker_list:
		print(ticker)
		worthy = defensive_investor_portafolio(ticker, dividends_on=True)

		print(ticker, ": ", worthy, "\n")
		if worthy:
			passTestStock.append(ticker)

	print("Stock to look into: ", passTestStock)


if __name__ == '__main__':
	main()
