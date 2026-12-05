# yfinance is the only market-data source

Status: accepted — decision from spec #29; implementation lands with tickets #31 and #32

The revival standardizes on yfinance for everything: price history,
dividends, financial statements, and profile info. The deciding factor is
that it is free and needs no API key, while covering both price and
fundamental data with one dependency.

## Considered Options

- **Financial Modeling Prep** — rejected: the old v3 endpoints the code
  called are now key-gated and restructured; would require managing a
  credential for what a free library provides.
- **pandas-datareader** — rejected: its Yahoo reader has been dead since
  the 2019 Yahoo API change; retained only as a legacy import until #31
  removes it.
- **yahoofinancials** — rejected: frozen at an API generation the
  revival cannot rely on; retained as a legacy import until #32 removes
  it.

The cryptocurrency class is outside this decision until it gets its own
ticket; its cryptocompare source is untouched by the revival.
