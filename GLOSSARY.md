# Stocks and Investment

A personal finance toolkit: market data for tickers, technical
indicators, fundamental analysis, Graham-style value screening, and
portfolio tracking.

## Language

### Market data

**Ticker**:
A tradable symbol as the market quotes it.
_Avoid_: symbol, stock code

**trade_history**:
The ordered record of a ticker's candles over a period, daily or weekly.
_Avoid_: price series, historic data

**Candle**:
One bar of a trade_history: open, high, low, close, and volume for one
day or one week.

### Portfolio tracking

**Book**:
The chronological record of purchases and sales for the tracked
portfolio.
_Avoid_: ledger, transaction log

**Purchase / Sale**:
An entry in the Book. A Sale converts back to shares at the execution
day's close.

**Principal**:
The cumulative net money put into the portfolio — purchases add, sales
subtract.
_Avoid_: deposit, contribution

**Investment value**:
The market value of currently held shares at a point in time.

### Screening

**Run**:
One execution of the screener over a ticker universe, identified by its
date.
_Avoid_: execution, batch

**Candidate**:
A ticker that satisfied every enabled defensive-investor criterion in a
run.
_Avoid_: passing stock, pick, hit

**Research sheet**:
The Google Sheet that accumulates run blocks as the durable record for
later research.

**Run block**:
The dated table a run appends to the research sheet: run header, column
headers, then a row per candidate with its criterion values.

**Checkpoint**:
The local, resumable record of a run's per-ticker progress; restarting
continues after the last checkpointed ticker.

**Defensive-investor criteria**:
The Graham-inspired filter a ticker must satisfy: price ceiling, current
ratio, trailing P/E, price-to-book, enterprise size, earnings stability,
earnings growth, and — when enabled — dividend continuity.
_Avoid_: the rules, the checklist

**Screener**:
The evaluation of one ticker against the defensive-investor criteria,
verdict per criterion.
_Avoid_: filter, grader

**Ticker universe**:
The set of tickers a screening run covers: a watchlist, the NASDAQ
listing, the other-exchanges listing, the S&P 500, or the full market.

**Statements**:
A company's financial reports — income, balance sheet, cash flow — in an
annual or quarterly timeline.

### Trading

**Impulse System**:
Bar-by-bar long/short/neutral coloring driven by the slope of the EMA
and the slope of the MACD histogram.

**Value zone**:
The band between the fast and slow EMAs on the daily chart.

**Tradebill**:
The momentum scoring checklist for a ticker: weekly and daily impulse,
value-zone position, weekly MACD-histogram bullish divergence, and
perfection checks.
_Avoid_: momentum score, wsb score
