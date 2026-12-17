


# Libraries
from .stock import stock
import numpy as np


def wsbMomentum(ticker, n_days=400, fEMA_period=22, sEMA_period=11, ema_IS=13, fast_ema_IS=12, slow_ema_IS=26, signal_IS=9, data_source=None):
	'''
	The tradebill (GLOSSARY): the momentum checklist for one ticker, one
	point set per component, summed. Returns (score, breakdown) — the
	score stays a plain integer for existing callers; the breakdown is a
	list of (component, points) pairs a caller can print to show why the
	ticker scored what it did.

	Components (points):
		weekly impulse: the last weekly Impulse System coloring -1/0/1
			scores 0/1/2
		daily impulse: the same on the daily chart
		value zone: the daily close below both value-zone EMAs scores +2,
			inside the zone between them +1, above both +0
		weekly MACD-H divergence: the last three pivots of the weekly
			MACD histogram (sign changes of its consecutive differences):
			negative-positive-negative scores +1; when the first negative
			trough is deeper (lower) than the last one — improving lows —
			+1 more
		perfection: the latest daily close above the previous one +1, the
			latest weekly close above the previous one +1
	'''
	# Data
	stock_daily = stock(ticker, days=n_days, data_source=data_source)
	stock_weekly = stock(ticker, days=n_days, period="weekly", data_source=data_source)

	# Weekly Impulse: bar coloring -1/0/1 scores 0/1/2
	stock_weekly.Impulse_System(ema=ema_IS, fast_ema=fast_ema_IS, slow_ema=slow_ema_IS, signal=signal_IS, plot_data=False)
	weekly_impulse = stock_weekly.impulse_data[-1] + 1

	# Daily Impulse: same reading on the daily chart
	stock_daily.Impulse_System(ema=ema_IS, fast_ema=fast_ema_IS, slow_ema=slow_ema_IS, signal=signal_IS, plot_data=False)
	daily_impulse = stock_daily.impulse_data[-1] + 1

	# Daily price against the value zone: below both EMAs 2, inside 1, above both 0
	close = stock_daily.trade_history["Close"].iloc[-1]
	fast_ema = stock_daily.EMA(period=fEMA_period, plot_data=False)[-1]
	slow_ema = stock_daily.EMA(period=sEMA_period, plot_data=False)[-1]
	if close < min(fast_ema, slow_ema):
		value_zone = 2
	elif close > max(fast_ema, slow_ema):
		value_zone = 0
	else:
		value_zone = 1

	# Weekly MACD-H bullish divergence over the last three histogram pivots
	stock_weekly.MACD(fast_ema=fast_ema_IS, slow_ema=slow_ema_IS, signal=signal_IS, plot_data=False)
	histogram = np.asarray(stock_weekly.MACD_histogram)
	diff_signs = np.sign(np.diff(histogram))

	pivots = []
	previous_sign = 0
	for index, sign in enumerate(diff_signs):
		if sign != previous_sign:
			pivots.append(index)  # the histogram bar where its slope turns
			previous_sign = sign

	macd_divergence = 0
	if len(pivots) >= 3:
		last_three = histogram[pivots[-3:]]
		# negative trough, positive peak, negative trough: the divergence shape
		if last_three[0] < 0 and last_three[1] > 0 and last_three[2] < 0:
			macd_divergence += 1
			# the older trough deeper than the newest one: improving lows
			if last_three[0] < last_three[2]:
				macd_divergence += 1

	# Perfection: the newest close above the previous one, both timelines
	daily_closes = stock_daily.trade_history["Close"]
	weekly_closes = stock_weekly.trade_history["Close"]
	perfection_daily = int(daily_closes.iloc[-1] > daily_closes.iloc[-2])
	perfection_weekly = int(weekly_closes.iloc[-1] > weekly_closes.iloc[-2])

	breakdown = [
		("weekly impulse", weekly_impulse),
		("daily impulse", daily_impulse),
		("value zone", value_zone),
		("weekly MACD-H divergence", macd_divergence),
		("perfection (daily close)", perfection_daily),
		("perfection (weekly close)", perfection_weekly),
	]
	score = sum(points for _component, points in breakdown)
	return score, breakdown

def channelTrade(ticker):
	'''
	Possible systems
		ATR use to check the true value
		RSI use to confirm the undervalue price. +1 if <50, +2 <35.
		SI
		EMA
	'''
	print("a")

if __name__ == '__main__':
	score, breakdown = wsbMomentum("GME")
	for component, points in breakdown:
		print("  %-28s %d" % (component, points))
	print("Final score: %d" % score)