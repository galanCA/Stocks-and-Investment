# One data-source boundary for all network fetching

Status: accepted — price history implemented in ticket #31 (PR #47); fundamentals, profile and dividends extend it in ticket #32

Every network call passes through a single data-source boundary module.
Business logic — the stock class, the screener, the portfolio tracker,
the tradebill scoring — consumes data through that boundary and never
talks to the network directly. The boundary is the only new seam the
revival introduces: the public class APIs remain the primary test
surface, and tests inject fixture data through the boundary instead of
mocking three different HTTP clients.

## Consequences

- Swapping the dead 2019-era sources (Yahoo via pandas-datareader, the
  old Financial Modeling Prep endpoints, Google Finance, Yahoo HTML
  scraping) for a live one touches one module.
- The offline test mandate (ADR-0006) depends on this seam existing.
