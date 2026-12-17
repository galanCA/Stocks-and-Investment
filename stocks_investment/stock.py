"""
Stock and market data for the Stocks and Investment toolkit.

The stock class combines Technical_Analysis (price history, indicators,
plots) and Fundamental_Analysis (statements, profile, dividends) behind
the data-source boundary (ADR-0002). All network fetching lives in the
data_source module; canonical shapes are documented in the ADRs and the
revival tickets live in the project issue tracker.
"""

# Libraries
import datetime

import numpy as np
import requests
from functools			import reduce
from math 				import sqrt
from matplotlib.dates 	import  DateFormatter, WeekdayLocator, DayLocator, \
      							MinuteLocator, MONDAY, date2num
from matplotlib.lines 	import Line2D
from matplotlib.patches 	import Rectangle

# Libraries with different names
import pandas 					as pd
import matplotlib.pyplot 		as plt

# The data-source boundary (ADR-0002): the only network-facing module
from .data_source import DataSource, YFinanceDataSource


class Fundamental_Analysis(object):
	'''
	Fundamental analysis through the data-source boundary (ADR-0002).

	Canonical representation (ADR-0004): financial statements and the
	derived metric containers are lists of per-period dicts, one dict per
	period, each row carrying a 'date' key. Unimplemented metrics raise
	NotImplementedError; missing data raises a ValueError naming the
	ticker and the missing piece — never a sentinel value.

	Sparse statement tail (ADR-0003): statements carry a handful of dense
	periods followed by a tail missing individual lines. Period-iterating
	metrics therefore compute only over the periods that carry their
	required lines and skip the rest; they raise a clear error only when
	NO period carries them, because the metric is then not computable at
	all. Global inputs (the profile) are still required outright.
	'''

	def __init__(self, ticker, data_source=None):
		self.ticker = ticker
		if data_source is not None:
			self.data_source = data_source
		elif not hasattr(self, "data_source"):
			self.data_source = YFinanceDataSource()

	'''
	################# Statements and profile ####################
	'''
	def profile(self):
		'''
		The ticker's profile: current profile fields, no timeline concept
		'''
		self.company_profile = self.data_source.profile(self.ticker)
		return self.company_profile

	def balance(self, timeline='annual'):
		self.__timelineCheck(timeline)
		if hasattr(self, "balance_stmts"):
			return self.balance_stmts
		rows = self.data_source.balance_statements(self.ticker, timeline=timeline)
		if len(rows) == 0:
			raise ValueError("%s: no balance sheet statements available" % self.ticker)
		self.balance_stmts = rows
		return self.balance_stmts

	def income(self, timeline='annual'):
		self.__timelineCheck(timeline)
		if hasattr(self, "income_stmts"):
			return self.income_stmts
		rows = self.data_source.income_statements(self.ticker, timeline=timeline)
		if len(rows) == 0:
			raise ValueError("%s: no income statements available" % self.ticker)
		self.income_stmts = rows
		return self.income_stmts

	def cash(self, timeline='annual'):
		self.__timelineCheck(timeline)
		if hasattr(self, "cash_stmts"):
			return self.cash_stmts
		rows = self.data_source.cash_statements(self.ticker, timeline=timeline)
		if len(rows) == 0:
			raise ValueError("%s: no cash flow statements available" % self.ticker)
		self.cash_stmts = rows
		return self.cash_stmts

	'''
	################# Information Derived from statements ####################
	'''
	def enterpriseValue(self, timeline='annual'):
		'''
		Enterprise Value: how much it would cost to buy the company outright

		Computed over the balance-sheet periods that carry Total debt and
		Cash and cash equivalents; sparse-tail periods without them are
		skipped (ADR-0003), and the metric raises only when no period
		carries the lines, because it is then not computable at all.

		https://www.investopedia.com/terms/e/enterprisevalue.asp
		'''
		self.__timelineCheck(timeline)
		self.__createBalanceMetrics(timeline)
		self.__createValuationMetrics(self.balance_stmts)
		self.__createProfile()

		market_cap = self.__require(self.company_profile, "marketCap", "profile")
		computed = 0
		for i in range(0, len(self.balance_stmts)):
			row = self.balance_stmts[i]
			debt = row.get("Total debt")
			cash = row.get("Cash and cash equivalents")
			if debt is None or cash is None:
				continue  # sparse-tail period without the lines (ADR-0003)
			self.valuations[i]["EV"] = market_cap + debt - cash
			computed += 1

		if computed == 0:
			raise ValueError(
				"%s: no balance sheet period carries Total debt and "
				"Cash and cash equivalents (no enterprise value)" % self.ticker
			)

		return self.valuations

	def EVperRevenue(self, timeline='annual'):
		'''
		Enterprise Value per revenue, aligned across statements by period
		date (statements can differ in which periods they carry). The
		enterprise value and revenue must be present for the same period;
		periods missing either input are skipped (ADR-0003), and the
		metric raises only when no period carries both.
		'''
		self.__timelineCheck(timeline)
		self.__createIncomeMetrics(timeline)
		self.__createBalanceMetrics(timeline)

		if not hasattr(self, "valuations") or not any("EV" in row for row in self.valuations):
			self.enterpriseValue(timeline)

		income_by_date = {row["date"]: row for row in self.income_stmts}
		computed = 0
		for row in self.valuations:
			if "EV" not in row:
				continue  # sparse-tail period skipped with enterpriseValue
			income_row = income_by_date.get(row["date"])
			if income_row is None:
				continue
			revenue = income_row.get("Revenue")
			if revenue is None:
				continue  # sparse-tail period without revenue (ADR-0003)
			row["ev_revenue"] = row["EV"]/revenue
			computed += 1

		if computed == 0:
			raise ValueError(
				"%s: no period carries both an enterprise value and "
				"Revenue (no EV per revenue)" % self.ticker
			)

		return self.valuations

	def forwardPE(self, timeline='annual'):
		raise NotImplementedError("forwardPE is not implemented (revival spec: unimplemented metrics stay explicit)")

	def bookValue(self, timeline='annual'):
		'''
		Book value: tangible assets minus liabilities. Tangible assets are
		total current assets minus goodwill and intangible assets.

		Sparse-tail periods without the three lines are skipped
		(ADR-0003); the metric raises only when no period carries them,
		because it is then not computable at all.

		https://www.investopedia.com/terms/b/bookvalue.asp
		'''
		self.__timelineCheck(timeline)
		self.__createBalanceMetrics(timeline)
		self.__createValuationMetrics(self.balance_stmts)

		computed = 0
		for i in range(0, len(self.balance_stmts)):
			row = self.balance_stmts[i]
			goodwill = row.get("Goodwill and Intangible Assets")
			current_assets = row.get("Total current assets")
			current_liabilities = row.get("Total current liabilities")
			if current_assets is None or goodwill is None or current_liabilities is None:
				continue  # sparse-tail period without the lines (ADR-0003)
			self.valuations[i]["Book value"] = current_assets - goodwill - current_liabilities
			computed += 1

		if computed == 0:
			raise ValueError(
				"%s: no balance sheet period carries Total current assets, "
				"Goodwill and Intangible Assets and Total current liabilities "
				"(no book value)" % self.ticker
			)

		return self.valuations

	def BookValuePerShare(self, timeline='annual'):
		'''
		Book value over the current outstanding shares, one value per
		period (share-count changes across periods are accepted as
		screening noise, ADR-0003). Periods without book value are
		skipped with bookValue; the metric raises only when no period
		carries one.
		'''
		self.__timelineCheck(timeline)
		self.__createBalanceMetrics(timeline)
		self.__createValuationMetrics(self.balance_stmts)
		self.__createProfile()

		if not any("Book value" in row for row in self.valuations):
			self.bookValue(timeline)

		shares = self.__require(self.company_profile, "sharesOutstanding", "profile")
		computed = 0
		for i in range(0, len(self.valuations)):
			if "Book value" not in self.valuations[i]:
				continue  # sparse-tail period skipped with bookValue
			self.valuations[i]["BVpS"] = self.valuations[i]["Book value"]/shares
			computed += 1

		if computed == 0:
			raise ValueError(
				"%s: no balance sheet period carries book value "
				"(no book value per share)" % self.ticker
			)

		return self.valuations

	def PEG(self, timeline='annual'):
		raise NotImplementedError("PEG is not implemented (revival spec: unimplemented metrics stay explicit)")

	def priceSalesRatio(self, timeline='annual'):
		'''
		Price-to-sales: the last close over the revenue per share of the
		latest statement period that carries one. Sparse-tail periods
		without revenue are skipped by RevenuePerShare (ADR-0003); the
		metric raises when no period carries revenue per share.
		'''
		rows = self.RevenuePerShare(timeline)
		for row in rows:
			if "Revenue per share" in row:
				last_close = float(self.trade_history["Close"].iloc[-1])
				return last_close/row["Revenue per share"]
		# Unreachable while RevenuePerShare guarantees a computed row;
		# kept so a refactor can never turn a missing metric into a
		# sentinel return value.
		raise ValueError(
			"%s: no statement period carries revenue per share "
			"(no price-to-sales)" % self.ticker
		)

	def enterpriseEBITDA(self, timeline='annual'):
		raise NotImplementedError("enterpriseEBITDA is not implemented (needs EBITDA first)")

	def ROTS(self, timeline='annual'):
		raise NotImplementedError("ROTS is not implemented (revival spec: unimplemented metrics stay explicit)")

	'''
	### Financials ####
	'''
	def debtPerCurrentRatio(self, timeline='annual'):
		'''
		Total liabilities over the period's computed current ratio,
		date-aligned between the balance sheet and the current-ratio
		container. Sparse-tail periods without the lines are skipped
		(ADR-0003); the metric raises only when no period carries both.
		'''
		self.__timelineCheck(timeline)
		self.__createBalanceMetrics(timeline)
		self.currentRatio(timeline)

		balance_by_date = {row["date"]: row for row in self.balance_stmts}
		computed = 0
		for row in self.financial:
			if "Current-ratio" not in row:
				continue  # sparse-tail period skipped with currentRatio
			balance_row = balance_by_date.get(row["date"])
			if balance_row is None:
				continue
			total_liab = balance_row.get("totalLiab")
			if total_liab is None:
				continue  # sparse-tail period without total liabilities
			row["Debt-current-ratio"] = total_liab/row["Current-ratio"]
			computed += 1

		if computed == 0:
			raise ValueError(
				"%s: no balance sheet period carries totalLiab alongside "
				"its current ratio (no debt-per-current ratio)" % self.ticker
			)

		return self.financial

	def currentRatio(self, timeline='annual'):
		'''
		Current ratio: total current assets over total current liabilities,
		computed from the balance sheet (the screener uses the profile's
		currentRatio directly; this is the statement-derived form).

		Date-aligned onto the financial container by period date; sparse-
		tail periods without the two lines are skipped (ADR-0003), and
		the metric raises only when no period carries them.
		'''
		self.__timelineCheck(timeline)
		self.__createBalanceMetrics(timeline)
		self.__createFinancialMetrics(self.balance_stmts)

		balance_by_date = {row["date"]: row for row in self.balance_stmts}
		computed = 0
		for row in self.financial:
			balance_row = balance_by_date.get(row["date"])
			if balance_row is None:
				continue
			current_assets = balance_row.get("Total current assets")
			current_liabilities = balance_row.get("Total current liabilities")
			if current_assets is None or current_liabilities is None:
				continue  # sparse-tail period without the lines (ADR-0003)
			row["Current-ratio"] = current_assets/current_liabilities
			computed += 1

		if computed == 0:
			raise ValueError(
				"%s: no balance sheet period carries Total current assets "
				"and Total current liabilities (no current ratio)" % self.ticker
			)

		return self.financial

	def RevenuePerShare(self, timeline='annual'):
		'''
		Revenue per share: revenue per period over the current
		outstanding shares (share-count changes across periods are
		accepted as screening noise, ADR-0003). Date-aligned onto the
		financial container by period date; sparse-tail periods without
		a revenue line are skipped, and the metric raises only when no
		period carries one.
		'''
		self.__timelineCheck(timeline)
		self.__createIncomeMetrics(timeline)
		self.__createProfile()
		self.__createFinancialMetrics(self.income_stmts)

		shares = self.__require(self.company_profile, "sharesOutstanding", "profile")
		income_by_date = {row["date"]: row for row in self.income_stmts}
		computed = 0
		for row in self.financial:
			income_row = income_by_date.get(row["date"])
			if income_row is None:
				continue
			revenue = income_row.get("Revenue")
			if revenue is None:
				continue  # sparse-tail period without revenue (ADR-0003)
			row["Revenue per share"] = revenue/shares
			computed += 1

		if computed == 0:
			raise ValueError(
				"%s: no income statement period carries Revenue "
				"(no revenue per share)" % self.ticker
			)

		return self.financial

	def EPS(self, timeline='annual'):
		'''
		Earnings per share: net income per period over the current
		outstanding shares — the derivation the boundary applies to
		yahoo statements, which carry no EPS rows (ADR-0003, accepted
		as screening noise). Date-aligned onto the financial container
		by period date; sparse-tail periods without a net income line
		are skipped, and the metric raises only when no period carries
		one.
		'''
		self.__timelineCheck(timeline)
		self.__createIncomeMetrics(timeline)
		self.__createProfile()
		self.__createFinancialMetrics(self.income_stmts)

		shares = self.__require(self.company_profile, "sharesOutstanding", "profile")
		income_by_date = {row["date"]: row for row in self.income_stmts}
		computed = 0
		for row in self.financial:
			income_row = income_by_date.get(row["date"])
			if income_row is None:
				continue
			net_income = income_row.get("netIncome")
			if net_income is None:
				continue  # sparse-tail period without net income (ADR-0003)
			row["EPS"] = net_income/shares
			computed += 1

		if computed == 0:
			raise ValueError(
				"%s: no income statement period carries netIncome (no EPS)" % self.ticker
			)

		return self.financial

	def EBITDA(self, timeline='annual'):
		raise NotImplementedError("EBITDA is not implemented (revival spec: unimplemented metrics stay explicit)")

	'''
	### Trading ####
	'''
	def outstandingShares(self):
		'''
		Outstanding shares: all the shares issued for that company
		'''
		self.__createProfile()
		return self.__require(self.company_profile, "sharesOutstanding", "profile")

	def marketCap(self):
		'''
		Market cap from the profile

		TODO (#38): calculate it from price x outstanding shares instead
		'''
		self.__createProfile()
		return self.__require(self.company_profile, "marketCap", "profile")

	def trailingEPS(self):
		'''
		Trailing twelve months earnings per share, from the profile
		'''
		self.__createProfile()
		return self.__require(self.company_profile, "trailingEps", "profile")

	def trailingPE(self):
		'''
		Trailing price-to-earnings: last close over trailing EPS
		'''
		eps = self.trailingEPS()
		if not eps:
			raise ValueError("%s: no trailing EPS, cannot compute trailing P/E" % self.ticker)
		return float(self.trade_history["Close"].iloc[-1])/eps

	def bookValuePerShare(self):
		'''
		Book value per share: latest quarterly stockholder equity over
		outstanding shares
		'''
		self.__createBalanceMetrics("quarterly")
		self.__createProfile()

		shares = self.__require(self.company_profile, "sharesOutstanding", "profile")
		equity = self.__require(self.balance_stmts[0], "totalStockholderEquity", "balance sheet")
		return equity/shares

	def pricePerBookValue(self):
		'''
		Price-to-book: last close over book value per share
		'''
		return float(self.trade_history["Close"].iloc[-1])/self.bookValuePerShare()

	def beta(self):
		raise NotImplementedError("beta is not implemented (revival spec: unimplemented metrics stay explicit)")

	def grahamNumber(self, PE_max=15.0, PB_max=1.5):
		'''
		Graham number from trailing EPS and book value per share
		'''
		bvps = self.bookValuePerShare()
		return sqrt(PE_max*PB_max*self.trailingEPS()*bvps)

	def priceGraham(self):
		'''
		Percent of the Graham number the current price represents
		'''
		return float(self.trade_history["Close"].iloc[-1])/self.grahamNumber()*100

	'''
	### Dividends ###
	'''
	def dividends(self):
		'''
		Dividend history: one dict per event with its date and amount,
		most recent first
		'''
		series = self.data_source.dividends(self.ticker)
		self.div = [
			{"date": date, "amount": float(amount)}
			for date, amount in series.items()
		]
		self.div.sort(key=lambda dividend: dividend["date"], reverse=True)
		return self.div

	def dividendHist(self, continue_years=10):
		'''
		True when the ticker paid a dividend in every one of the last
		`continue_years` years, counted from its most recent dividend —
		which must itself be recent: a payer that stopped paying more than
		a year ago fails, so a suspension cannot hide inside old history.
		'''
		self.__createDividends()
		if not self.div:
			return False

		years = {dividend["date"].year for dividend in self.div}
		most_recent = max(years)
		if most_recent < datetime.datetime.now().year - 1:
			return False
		for back in range(0, continue_years):
			if most_recent - back not in years:
				return False
		return True

	'''
	### Private helpers ###
	'''
	def __createProfile(self):
		if not hasattr(self, "company_profile"):
			self.profile()

	def __createIncomeMetrics(self, timeline):
		if not hasattr(self, "income_stmts"):
			self.income(timeline)

	def __createBalanceMetrics(self, timeline):
		if not hasattr(self, "balance_stmts"):
			self.balance(timeline)

	def __createValuationMetrics(self, statement=None):
		if not hasattr(self, "valuations"):
			self.valuations = self.__metric_rows(statement)

	def __createFinancialMetrics(self, statement=None):
		if not hasattr(self, "financial"):
			self.financial = self.__metric_rows(statement)

	def __createDividends(self):
		if not hasattr(self, "div"):
			self.dividends()

	def __metric_rows(self, statement):
		'''
		One metric row per statement period, keyed by its date (ADR-0004)
		'''
		if not statement:
			return []
		return [{"date": row["date"]} for row in statement]

	def __require(self, container, key, context):
		'''
		Fetch a value or raise a clear error naming what is missing
		'''
		if key in container and container[key] is not None:
			return container[key]
		raise ValueError("%s: %s is missing (no %s data)" % (self.ticker, key, context))

	def __timelineCheck(self, timeline):
		if timeline not in ("annual", "quarterly"):
			raise ValueError("%s: timeline '%s' is not 'annual' or 'quarterly'" % (self.ticker, timeline))

		if hasattr(self, "prev_timeline") and self.prev_timeline == timeline:
			return True

		for attribute in ("income_stmts", "balance_stmts", "cash_stmts", "valuations", "financial"):
			if hasattr(self, attribute):
				delattr(self, attribute)

		self.prev_timeline = timeline
		return False


class Technical_Analysis(object):
	def __init__(self, ticker=None, currency='USD', amount='2000', days=1, period=60, exchange='NASD', from_date=None, end_date=None, data_source=None):
		self.ticker = ticker
		self.currency = currency
		self.amount = amount
		self.period = period
		self.days = days
		self.exchange=exchange

		# The boundary (ADR-0002): inject a fixture source in tests,
		# default to the live yfinance wrapper.
		self.data_source = data_source if data_source is not None else YFinanceDataSource()

		if not from_date:
			self.historic_data(ticker, period=period, days=days)
		else:
			self.historic_data(ticker, period=period, from_date=from_date, to_date=end_date)

		#self.date_correction()
		self.trade_history = self.reshape_data()
	
	'''
	### Initialization ###
	'''	
	def date_correction(self):
		try:
			if isinstance(self.trade_history["date"][0], datetime.datetime):
				return None
		except:
			pass
		print(self.trade_history)
		keys = list(self.trade_history[0].keys())

		t0  = datetime.datetime(1970,1,1)
		timezone = datetime.timedelta(hours=6)

		FLAG = False
		for key in keys:
			if key == 'time':
				FLAG = True
				break
		#print keys

		for new_date in self.trade_history:
			if FLAG:
				dt = datetime.timedelta(seconds=new_date.pop('time'))
			else:
				dt = datetime.timedelta(seconds=new_date['date'])
			new_date['date'] = t0+dt-timezone

	def reshape_data(self):

		try:
			keys = list(self.trade_history[0].keys())
		except:
			keys = list(self.trade_history.keys())
			if len(keys) > 0:
				return self.trade_history
			else:
				raise

		temp_data = {l:[] for l in keys}

		for line in self.trade_history:
			for key_name in keys:
				try:
					temp_data[key_name].append(line[key_name])
				except:
					if (line[u'type'] == u'DIVIDEND'):
						break

		for k in keys:
			temp_data[k] = np.array(temp_data.pop(k))


		return temp_data

	def time_interval(self, interval=datetime.timedelta(seconds=1) ):
		'''
		Resample the trade_history into fixed intervals. Note: this
		method is dict-shaped — it serves the cryptocurrency-era history
		form (keys date/open/high/low/close), and its fate rides with
		ticket #48.
		'''
		keys = list(self.trade_history.keys())
		trade_interval = {k:[] for k in keys}

		if interval.days:
			j = interval.days*86400
		else:
			if interval.seconds == 1:
				return self.trade_history
			j = interval.seconds

		L = len(self.trade_history["date"])
		for i in range(0, L, j):
			end = min(i+j, L)
			if end == i:
				continue
			trade_interval["date"].append(self.trade_history["date"][i])
			trade_interval["open"].append(self.trade_history["open"][i])
			trade_interval["high"].append(max(self.trade_history["high"][i:end]))
			trade_interval["low"].append(min(self.trade_history["low"][i:end]))
			trade_interval["close"].append(self.trade_history["close"][end-1])

		return trade_interval

	'''
	### Trend-Following ###
	Directional Systems
	1-On-Balance Volume
	Accumulation/Distribution
	2- Donchian channel
	'''
	def SMA(self, price="Close", period=20, plot_data = True):
		'''
		Simple moving average: one value per full window, aligned to the
		bar that closes each window — the newest value includes the most
		recent close
		'''
		sma = []
		for i in range(period,len(self.trade_history[price])+1):
			# average of the exact period-sized window ending at i-1
			temp = reduce(lambda x, y: x+y, self.trade_history[price][i-period:i])/float(period)

			sma.append(temp)

		if plot_data:
			self.__checkPlot()
			self.ax2.plot(self.trade_history.index[period-1:len(self.trade_history[price])],sma)
			self.__techincal_plot(self.trade_history.index[period-1:len(self.trade_history[price])], sma)

		return sma

	def EMA(self, price="Close", period=20, plot_data = True):
		sma = self.SMA(price=price, period=period, plot_data=False)
		K = (2/(float(period)+1))
		ema = []
		ema.append((self.trade_history[price].iloc[period]*K)+(sma[0]*(1-K)))

		for i in range(period+1, len(self.trade_history[price])):
			ema.append( (self.trade_history[price].iloc[i]*K) + ema[-1]*(1-K) )

		if plot_data:
			self.__checkPlot()
			self.ax2.plot(self.trade_history.index[period:len(self.trade_history[price])],ema)
			self.__techincal_plot(self.trade_history.index[period:len(self.trade_history[price])], ema)

		self.ema = ema
		return ema

	def MACD(self, price="Close",fast_ema=12,slow_ema=26, signal=9,plot_data=True):
		emaf = self.EMA(period=fast_ema, plot_data = False)
		emas = self.EMA(period=slow_ema, plot_data = False)
		# fast and slow EMAs aligned per bar: MACD line covers the bars
		# the slow EMA does, ending at the newest close
		MACD_line = np.array(emaf[slow_ema-fast_ema:]) - np.array(emas)

		MACD_signal = []
		K = (2/(float(signal)+1))

		sma = reduce(lambda x,y:x+y,MACD_line[0:signal])/float(signal)

		MACD_signal.append( (MACD_line[signal]*K) + (sma*(1-K)) )

		for i in range (signal+1, len(MACD_line)):
			MACD_signal.append(  (MACD_line[i]*K) + (MACD_signal[-1]*(1-K))  )

		# histogram aligned to the signal: the EMA through line[i] versus
		# the line itself at the same bar
		MACD_histogram = MACD_line[signal:] - MACD_signal

		if plot_data:
			figs, MACD_data = plt.subplots()
			line_x = self.trade_history.index[slow_ema:slow_ema+len(MACD_line)]
			MACD_data.plot(line_x, MACD_line)

			signal_x = self.trade_history.index[slow_ema+signal:slow_ema+signal+len(MACD_signal)]
			MACD_data.plot(signal_x, MACD_signal)

			mask1 = MACD_histogram < 0
			mask2 = MACD_histogram >= 0

			MACD_data.bar(signal_x[mask1], MACD_histogram[mask1], color='red')
			MACD_data.bar(signal_x[mask2], MACD_histogram[mask2], color='green')

		self.MACD_line = MACD_line
		self.MACD_signal = MACD_signal
		self.MACD_histogram = MACD_histogram
		return [MACD_line, MACD_signal, MACD_histogram]


	'''
	### Oscillators ###
	'''

	'''
	### Misc indicators ###
	'''

	'''
	### Other ###
	'''

	def support_breach(self, plot_data=True):
		breach_count = 0
		closing_price = 0
		current_support = 0
		new_high = 0
		breach_number = []

		for i in range(0,len(self.trade_history)-1):
			
			# New high?
			if self.trade_history[i]["close"] > new_high:
				current_support = self.trade_history[i]["close"] 
				breach_count = 0
				new_high = current_support

			# Current support
			if self.trade_history[i]["close"] < current_support:
				current_support = self.trade_history[i]["close"]
				if self.trade_history[i+1]["close"] > current_support:
					breach_count = breach_count + 1
					print ("Breach Count incremented: ", breach_count)


			breach_number.append(breach_count)

		return breach_number

	def RSI(self, price_use="Close",time_period=14, plot_data = True):
		'''
		Relative strength index over the given price column
		'''
		RSI_value = []
		for i in range(len(self.trade_history[price_use]),time_period,-1):
			[up_gain, down_gain] = self.price_difference(self.trade_history[price_use][(i-time_period):i])
			if not up_gain:
				RSI_value.append(0)
				continue
			if not down_gain:
				RSI_value.append(100)
				continue	

			average_gain = reduce(lambda x, y: x+y, up_gain)/len(up_gain)
			average_loss = reduce(lambda x, y: x+y, down_gain)/len(down_gain)
			RS = average_gain/(-average_loss)
			RSI_value.append(100 - 100/(1+RS))

		if plot_data:
			self.__techincal_plot(self.trade_history.index[time_period:len(self.trade_history[price_use])], RSI_value)

		return RSI_value

	def ATR(self,price):
		'''
		'''
		pass

	def price_difference(self, price):
		'''
		Split consecutive differences into gains and losses. Accepts any
		indexed series (pandas slices included) by taking positions.
		'''
		price = list(price)
		diff = []

		for i in range(0,len(price)-1):
			diff.append(price[i+1] - price[i])

		up_gain = []
		down_gain = []
		for data in diff:
			if data > 0:
				up_gain.append(data)
			elif data < 0:
				down_gain.append(data)

		return [up_gain, down_gain]
		
	def Bolli_Bands(self, period=20, std_multiplier=2, plot_data=True):
		'''
		Bollinger bands: the SMA with rolling standard-deviation
		envelopes — each band point uses the std of its own price window,
		so band width tracks local volatility
		'''
		price = self.trade_history["Close"]
		sma = np.asarray(self.SMA(period=period, plot_data= False))

		stds = []
		for i in range(period, len(price)+1):
			stds.append(np.std(np.asarray(price[i-period:i]))*std_multiplier)
		stds = np.asarray(stds)

		upper_band = sma + stds
		lower_band = sma - stds

		if plot_data:
			time = self.trade_history.index[period-1:len(price)]
			self.__techincal_plot(time, sma)
			self.__techincal_plot(time, upper_band)
			self.__techincal_plot(time, lower_band)

		return [sma, upper_band, lower_band]

	def PPO(self):
		pass
		pass

	def plot_line(self, day_value="Close"):
		weekFormatter = DateFormatter('%b %d %H:%M:%S')
		fig, ax = plt.subplots()
		fig.subplots_adjust(bottom=0.2)
		ax.xaxis.set_major_formatter(weekFormatter)
		plt.plot(self.trade_history.index,self.trade_history[day_value])
		#fig.subplots_adjust()
		ax.xaxis_date()
		ax.autoscale_view()
		plt.title(self.ticker)
		plt.setp( plt.gca().get_xticklabels(), rotation=45, horizontalalignment='right')

		plt.show()
		
	def plot(self):

		mondays = WeekdayLocator(MONDAY)        # major ticks on the mondays
		alldays    = DayLocator()              # minor ticks on the days
		minute = MinuteLocator()
		weekFormatter = DateFormatter('%b %d') #('%b %d %H:%M:%S')  # e.g., Jan 12
		dayFormatter = DateFormatter('%d')      # e.g., 12
		fig, self.candle_data = plt.subplots()
		self.ax2 = self.candle_data.twinx()
		
		fig.subplots_adjust(bottom=0.2)
		#ax.xaxis.set_major_locator(mondays)
		#ax.xaxis.set_minor_locator(alldays)
		self.candle_data.xaxis.set_major_formatter(weekFormatter)
		self._candlestick(self.candle_data,
					self.trade_history.index,
					self.trade_history["Open"],
					self.trade_history["Close"],
					self.trade_history["High"],
					self.trade_history["Low"],
					width=0.0006, colorup="g", colordown="r")

		self.candle_data.xaxis_date()
		self.candle_data.autoscale_view()
		plt.setp( plt.gca().get_xticklabels(), rotation=45, horizontalalignment='right')
		plt.grid(True)

		plt.draw()

	def Impulse_System(self, ema = 13, fast_ema = 12, slow_ema=26,signal=9, plot_data = True ):
		'''
		'''
		# get ema and MACD data
		# Do it as pandas
		ema_data = self.EMA(period=ema,plot_data=False)
		MACD_data = self.MACD(fast_ema=fast_ema,slow_ema=slow_ema, signal=signal, plot_data=plot_data) 


		mondays = WeekdayLocator(MONDAY)        # major ticks on the mondays
		alldays    = DayLocator()              # minor ticks on the days
		minute = MinuteLocator()
		weekFormatter = DateFormatter('%b %d') #('%b %d %H:%M:%S')  # e.g., Jan 12
		dayFormatter = DateFormatter('%d')      # e.g., 12
		fig, self.candle_data = plt.subplots()
		self.ax2 = self.candle_data.twinx()
		
		fig.subplots_adjust(bottom=0.2)
		#ax.xaxis.set_major_locator(mondays)
		#ax.xaxis.set_minor_locator(alldays)
		self.candle_data.xaxis.set_major_formatter(weekFormatter)
		self._impulse_candlestick(self.candle_data,
					self.trade_history.index,
					self.trade_history["Open"],
					self.trade_history["Close"],
					self.trade_history["High"],
					self.trade_history["Low"],
					ema_data, 
					MACD_data,
					width=0.9, longcolor="g", shortcolor="r")

		
		if plot_data:
			self.candle_data.xaxis_date()
			self.candle_data.autoscale_view()
			plt.setp( plt.gca().get_xticklabels(), rotation=45, horizontalalignment='right')
			plt.grid(True)
			plt.title(self.ticker)

			plt.draw()




	def _impulse_candlestick(self,ax, date,open,close,high,low, ema, fmacd, width=0.9, longcolor='g', shortcolor='r',
		neutralcolor='b'):
		"""
		Plot the time, open, high, low, close as a vertical line ranging
		from low to high.  Use a rectangular bar to represent the
		open-close span.  If close >= open, use colorup to color the bar,
		otherwise use colordown

		Parameters
		----------
		ax : `Axes`
			an Axes instance to plot to
		quotes : sequence of quote sequences
			data to plot.  time must be in float date format - see date2num
			(time, open, high, low, close, ...) vs
			(time, open, close, high, low, ...)
			set by `ochl`
		width : float
			fraction of a day for the rectangle width
		colorup : color
			the color of the rectangle where close >= open
		colordown : color
			the color of the rectangle where close <  open
		alpha : float
			the rectangle alpha level
		ochl: bool
			argument to select between ochl and ohlc ordering of quotes

		Returns
		-------
		ret : tuple
			returns (lines, patches) where lines is a list of lines
			added and patches is a list of the rectangle patches added

		"""

		macd = fmacd[2]

		date, open, close, high, low = self._candle_lists(date, open, close, high, low)

		OFFSET = width / 2.0

		lines = []
		patches = []
		data = []
		l = len(date)
		lema =  len(ema)
		lmacd = len(macd)
		ema_offset = l-lema
		macd_offset = l - lmacd

		ISstart = l -  min(lema,lmacd) 


		for i in range(0,l):
			dateNum = date2num(date[i])
			if i > ISstart:
				iema = i - ema_offset	
				imacd = i - macd_offset

				# get derivative of ema
				d_ema = ema[iema]-ema[iema - 1] >= 0

				# get derivative of macd
				d_macd = macd[imacd] - macd[imacd - 1] >= 0

				if d_ema and d_macd: # long
					#print (d_ema, d_macd, "Long")
					color = longcolor
					data.append(1)
				elif not d_ema and not d_macd: # short
					#print (d_ema, d_macd, "Short")
					color = shortcolor
					data.append(-1)
				elif not d_ema and d_macd or d_ema and not d_macd: # neutral
					#print (d_ema, d_macd, "Neutral")
					color = neutralcolor
					data.append(0)
			else:
				# neutral
				color = shortcolor#neutralcolor
				data.append(-1)


			'''
			if close[i] >= open[i]:
				color = longcolor
				lower = open[i]
				height = close[i] - open[i]
			else:
				color = shortcolor
				lower = close[i]
				height = open[i] - close[i]
			'''

			vline = Line2D(
				xdata=(dateNum, dateNum), ydata=(low[i], high[i]),
				color=color,
				linewidth=0.5,
				antialiased=True,
				)

			oline = Line2D(
				xdata=(dateNum - OFFSET, dateNum), ydata=(open[i], open[i]),
				color=color,
				linewidth=0.5,
				antialiased=True,
				)

			cline = Line2D(
				xdata=(dateNum , dateNum + OFFSET), ydata=(close[i], close[i]),
				color=color,
				linewidth=0.5,
				antialiased=True,
				)

			'''
			rect = Rectangle(
				xy=(dateNum - OFFSET, lower),
				width=width,
				height=height,
				facecolor='b',
				edgecolor=color,
			)
			'''

			#rect.set_alpha(alpha)
			lines.append(vline)
			#patches.append(rect)
			ax.add_line(vline)
			ax.add_line(oline)
			ax.add_line(cline)
			#ax.add_patch(rect)
		ax.autoscale_view()
		self.impulse_data = data
		return lines, patches, data

	@staticmethod
	def _candle_lists(date, open, close, high, low):
		'''
		The plotters index candles by position: plain lists in and out
		'''
		return list(date), list(open), list(close), list(high), list(low)

	def _candlestick(self,ax, date,open,close,high,low, width=0.2, colorup='k', colordown='r',
		alpha=1.0, ochl=True):
		"""
		Plot the time, open, high, low, close as a vertical line ranging
		from low to high.  Use a rectangular bar to represent the
		open-close span.  If close >= open, use colorup to color the bar,
		otherwise use colordown

		Parameters
		----------
		ax : `Axes`
			an Axes instance to plot to
		quotes : sequence of quote sequences
			data to plot.  time must be in float date format - see date2num
			(time, open, high, low, close, ...) vs
			(time, open, close, high, low, ...)
			set by `ochl`
		width : float
			fraction of a day for the rectangle width
		colorup : color
			the color of the rectangle where close >= open
		colordown : color
			the color of the rectangle where close <  open
		alpha : float
			the rectangle alpha level
		ochl: bool
			argument to select between ochl and ohlc ordering of quotes

		Returns
		-------
		ret : tuple
			returns (lines, patches) where lines is a list of lines
			added and patches is a list of the rectangle patches added

		"""

		OFFSET = width / 2.0

		date, open, close, high, low = self._candle_lists(date, open, close, high, low)

		lines = []
		patches = []
		l = len(date)
		for i in range(0,l):
			#if ochl:
			#	t, open, close, high, low = q[:5]
			#else:
			#	t, open, high, low, close = q[:5]
			dateNum = date2num(date[i])
			if close[i] >= open[i]:
				color = colorup
				lower = open[i]
				height = close[i] - open[i]
			else:
				color = colordown
				lower = close[i]
				height = open[i] - close[i]

			vline = Line2D(
				xdata=(dateNum, dateNum), ydata=(low[i], high[i]),
				color=color,
				linewidth=0.5,
				antialiased=True,
				)

			rect = Rectangle(
				xy=(dateNum - OFFSET, lower),
				width=width,
				height=height,
				facecolor=color,
				edgecolor=color,
			)

			rect.set_alpha(alpha)
			lines.append(vline)
			patches.append(rect)
			ax.add_line(vline)
			ax.add_patch(rect)
		ax.autoscale_view()

		return lines, patches

	def __techincal_plot(self, time, data):
		self.techplot = plt.figure()
		plt.plot(time, data)
		plt.grid(True)
		plt.draw()

	def __checkPlot(self):
		try:
			self.ax2
		except AttributeError:
			self.plot()

class stock(Technical_Analysis,Fundamental_Analysis):
	def __init__(self, ticker, period="daily", days=900, exchange='NASD', from_date=None, to_date=None, data_source=None):
		'''
		Days: how many days of data to collect
		Period: Either daily or weekly. How the candle stick should be

		Data_source: inject a DataSource to bypass the network (tests,
		checkpoints); defaults to the live yfinance boundary.
		'''

		Technical_Analysis.__init__(self, ticker, period=period, days=days, exchange=exchange, from_date=from_date, end_date=to_date, data_source=data_source)
		Fundamental_Analysis.__init__(self, ticker, data_source=data_source)

	def historic_data(self, ticker, period="daily", days=60, from_date=None, to_date=None):
		'''
		Fetch the trade_history through the data-source boundary (ADR-0002).

		The fetch is bounded by the requested range: either an explicit
		from_date..to_date window or a days-back window ending today.
		'''
		if not to_date:
			to_date = datetime.datetime.today()

		if not from_date:
			from_date = to_date - datetime.timedelta(days)

		trade_history = self.data_source.daily_history(ticker, start=from_date, end=to_date)

		if "weekly" in period:
			trade_history = self._weekly_history(trade_history)

		self.trade_history = trade_history.round(2)

	def _weekly_history(self, trade_history):
		'''
		Aggregate daily candles into weekly candles.

		Weeks are ISO weeks (Mon-Sun), so a week split by a year boundary
		stays one candle. Each candle is labeled with its week's opening
		trading day, and leading/trailing partial weeks are their own
		candles.
		'''
		if trade_history.empty:
			return trade_history

		iso = trade_history.index.isocalendar()
		weekly_rows = []
		weekly_index = []
		for (_year, _week), week in trade_history.groupby([iso["year"], iso["week"]]):
			weekly_rows.append({
				"High": week["High"].max(),
				"Low": week["Low"].min(),
				"Open": week["Open"].iloc[0],
				"Close": week["Close"].iloc[-1],
				"Volume": week["Volume"].sum(),
				"Adj Close": week["Adj Close"].iloc[-1],
			})
			weekly_index.append(week.index[0])

		return pd.DataFrame(weekly_rows, index=pd.DatetimeIndex(weekly_index))

	def _statementsTrade(self, Q_dates):
		'''
		Assumptions if the day is close get the previous day
		'''
		# 
		Qtrade = pd.DataFrame()

		if len(Q_dates) == 0:
			return None

		################ Method 1: Load everthing and then look #####################
		# Faster but not bulletproof

		#t_start = time.time()
		start_date_load = datetime.datetime.strptime(Q_dates[-1],"%Y-%m-%d")- datetime.timedelta(15)
		hist = self.data_source.daily_history(self.ticker, start=start_date_load, end=Q_dates[0])
		hist = hist.round(2)
		for qD in Q_dates:
			try:
				Qtrade = Qtrade.append(hist.loc[qD])
			except KeyError:
				# it fail because that day the stock market was close
				prev_d = datetime.datetime.strptime(qD,"%Y-%m-%d") - datetime.timedelta(1)

				# check to see that is not a weekend
				while prev_d.weekday() == 6 or prev_d.weekday() == 5:
					prev_d = prev_d - datetime.timedelta(1)

				try:
					Qtrade = Qtrade.append(hist.loc[prev_d.strftime("%Y-%m-%d")])

				except KeyError:
					# Find how to tell if there is no data
					head_top = hist.loc[hist.head(1).index[0]]
					head_top.iloc[:] = np.nan
					head_top.name = prev_d
					Qtrade = Qtrade.append(head_top, sort=False)


					#raise
		#t_end = time.time()
		#print ("Method 1", t_end-t_start)
		##############################################################################


		return Qtrade

	def dividend_yahoo(self,period=60, from_date=None, to_date=None):
		raise Exception("Depricated")

		if not from_date:
			to_date = datetime.datetime.today()
			from_date = (to_date-datetime.timedelta(period))
			from_date = from_date.strftime("%Y-%m-%d")
			to_date  = to_date.strftime("%Y-%m-%d")
			
		raw = self.fundamentals.get_historical_price_data(from_date,to_date,'daily')
		date_list = []
		amount_list = []
		# Check it contains dividends
		try:
			raw[self.ticker]['eventsData']['dividends']
		except KeyError:
			self.div = None
			return self.div


		for div in raw[self.ticker]['eventsData']['dividends']:
			#print (div,raw[self.ticker]['eventsData']['dividends'][div]["amount"])
			date_list.append(div)
			amount_list.append(raw[self.ticker]['eventsData']['dividends'][div]["amount"])

		div = pd.DataFrame(index=date_list,data=amount_list,columns=['Amount'])
		
		self.div = div.sort_index()
		return self.div

class cryptocurrency(Technical_Analysis):
	def __init__(self, ticker, currency='USD', amount='2000'):
		Technical_Analysis.__init__(self, ticker, currency=currency, amount=amount)

	def historic_data(self):
		url = "https://min-api.cryptocompare.com/data/histominute" +\
		"?fsym=%s"%(self.ticker) +\
		"&tsym=%s"%(self.currency) +\
		"&limit=%s"%(self.amount) +\
		"&aggregate=1" 
		#"&toTs"

		response = requests.get(url)

		self.trade_history = response.json()['Data']

		
		for i in range(1,int(self.amount)/2000):
			url = "https://min-api.cryptocompare.com/data/histominute" +\
			"?fsym=%s"%(self.ticker) +\
			"&tsym=%s"%(self.currency) +\
			"&limit=%s"%(self.amount) +\
			"&aggregate=1" +\
			"&toTs=%s"%(self.trade_history[0]["time"])

			response = requests.get(url)

			temp = response.json()['Data']

			for data in self.trade_history:
				temp.append(data)

			
			self.trade_history = temp

		if (float(self.amount)/2000.0 - int(self.amount)/2000):
			rest = int((float(self.amount)/2000.0 - int(self.amount)/2000)*2000)
			url = "https://min-api.cryptocompare.com/data/histominute" +\
			"?fsym=%s"%(self.ticker) +\
			"&tsym=%s"%(self.currency) +\
			"&limit=%s"%(rest) +\
			"&aggregate=1" +\
			"&toTs=%s"%(self.trade_history[0]["time"])

			response = requests.get(url)

			temp = response.json()['Data']

			for data in self.trade_history:
				temp.append(data)

			self.trade_history = temp

def getNASDAQTickerList(data_source=None):
	'''
	The NASDAQ-listed ticker table as a DataFrame, through the
	data-source boundary (ADR-0002): symbols, names, the 'ETF' and
	'Test Issue' flags, and the rest of the exchange's columns. Pass a
	data source to bypass the network (tests, checkpoints); defaults to
	the live boundary.
	'''
	source = data_source if data_source is not None else YFinanceDataSource()
	return pd.DataFrame(source.nasdaq_tickers())

def getOtherTickerList(data_source=None):
	'''
	The other-exchanges ticker table as a DataFrame, through the
	data-source boundary (ADR-0002): 'ACT Symbol', the 'ETF' and
	'Test Issue' flags, 'NASDAQ Symbol', and the exchange's other
	columns. Pass a data source to bypass the network; defaults to the
	live boundary.
	'''
	source = data_source if data_source is not None else YFinanceDataSource()
	return pd.DataFrame(source.other_tickers())

def getSP500TickerList(data_source=None):
	'''
	The S&P 500 constituent table as a DataFrame, through the
	data-source boundary (ADR-0002). Pass a data source to bypass the
	network; defaults to the live boundary.
	'''
	source = data_source if data_source is not None else YFinanceDataSource()
	return pd.DataFrame(source.sp500_tickers())
