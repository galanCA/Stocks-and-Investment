# Statements and metric containers are lists of per-period dicts

Status: accepted — decision from spec #29; implementation lands with ticket #32

Master was left mid-refactor between list-of-dicts, DataFrames, and
dict-of-lists, so metric methods crashed with TypeError and KeyError
where the shapes collided. The canonical representation for financial
statements and for the derived metric containers (valuations, financial,
trading) is a list of per-period dicts, each row carrying a date key.

## Considered Options

- **pandas DataFrames** — rejected: yfinance returns DataFrames, but
  every metric method and every screener access pattern already reads
  list-of-dicts rows; adopting DataFrames would rewrite every consumer
  to save a conversion that can live inside the data-source boundary.
