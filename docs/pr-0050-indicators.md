# PR #50 — Technical indicators correct and tested

Ticket #33 · Branch `revival/33-indicators`

The indicator math fixed and pinned by hand-computed tests:

- SMA averages the exact window, and its newest value includes the
  most recent close (it was one bar behind RSI/EMA)
- The MACD line is bar-aligned (`emaf[slow-fast:]` — it was one bar
  early and truncated the final candle), with the histogram as
  line-minus-signal at the same bar; the signal seed averages an
  exact signal-sized window
- Bollinger bands use per-window rolling std (was a single global
  std), so band width tracks local volatility
- RSI works with its default column (the old case-check rejected it)
- The interval resampler treats a day as 86400 positions with bounded
  tail groups (was 3600 with empty-slice crashes)
- EMA accesses the datetime-indexed Series positionally (iloc); the
  candlestick plotters convert candles to lists via one shared helper

Review round (flash two-axis): the spec reviewer verified the MACD
misalignment numerically (max deviation 0.92 on a 100-bar synthetic)
and flagged SMA's lag and Bollinger's global std — all three fixed
here. The standards reviewer's duplication findings (resampler
branches, plotters, the third test fake) collapsed into shared
helpers (`tests/fakes.py`). This record also catches up the missing
records for PRs #47 and #49.
