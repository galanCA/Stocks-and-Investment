# Ticker universes and the checkpointed scanner (#35)

## Summary

```text
Watchlist, NASDAQ, other-listed, S&P 500, or full
  → Resolve and save the ticker list once
  → Batch prices for pending tickers and pace fundamentals per ticker
  → Checkpoint each verdict and passing Candidate summary
  → Append one dated Run block to the configured research tab
```

The scanner retries provider failures with backoff and leaves a ticker
pending if the failures persist. The checkpoint is updated atomically
and locked while in use. The Sheets append reserves the Run ID in the
same atomic update as the dated block, allowing safe retries.
See ADR-0009 and ADR-0010.

## Evidence

- Offline fixtures cover the combined listings, interruption and resume,
  throttling and recovery, and resuming after a Sheets append whose
  response was lost.
- A 7,430-ticker offline full Run saved two Candidates in one block.
  Restart fetched no tickers and did not append a second block.
- Live checks fetched the three universe feeds and screened KO, AAPL,
  and MSFT. The three-ticker Run recovered its saved results on restart.
- The live full-mode trial loaded 6,154 eligible tickers after listing
  filters and began checkpointing per-ticker verdicts.
- A completed live full-market scan and a real Google Sheets write are
  still unverified.

## Merge Danger

**Door:** two-way. **Blast Radius:** scanner and research export.
