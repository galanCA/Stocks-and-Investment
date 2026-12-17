# PR #56 — The tradebill scores end to end

Ticket #40 · Branch `revival/40-wsbmomentum`

`wsbMomentum` verified component by component against the ticket list and
rebuilt to return `(score, breakdown)` — the total stays a plain int, the
breakdown prints why. Fixed on the way:

- The divergence check now reads the LAST three weekly MACD-histogram
  pivots (the old `[-4:-1]` slice scored one full swing earlier, so the
  freshest divergence was never scored), and the improving-lows bonus
  points the ticket's way: the older trough deeper (lower) than the
  newest one earns it — the old comparison was inverted
- Fewer than three pivots contributes 0 instead of an IndexError crash
- Every Impulse-System parameter (`ema_IS`, `fast_ema_IS`, `slow_ema_IS`,
  `signal_IS`) is wired into the scoring calls with the old defaults
- The weekly `MACD()` call no longer opens a stray matplotlib figure
- New `data_source` parameter: synthetic trade_histories arrive through
  the ADR-0002 boundary, so all 14 new offline tests pin each component's
  points (rise 6/10, fall 2/10, neutral impulse 1, in-zone 1, divergence
  1 and 2) with no network

Fixture convention worth keeping: synthetic series lengths are multiples
of 7 (602 days = 86 full ISO weeks) — a partial final week shrinks the
last weekly close advance and dips the weekly histogram spuriously.

Ticket deviation recorded: a falling series scores 2, not 0 — the ticket
aside ("a falling series makes none contribute") conflicts with the
component list it must preserve (close below both value-zone EMAs is +2
by design); the component list wins.
