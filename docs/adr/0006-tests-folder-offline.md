# All tests live in tests/ and run offline

Status: accepted (implemented in PR #42, ticket #30)

All tests go in the `tests/` folder at the repository root — never next
to the code they test — with fixtures in `tests/fixtures/`. The suite
must pass with no network access: live-API tests would be flaky, slow,
and unusable offline, so tests feed fixture data through the data-source
boundary (ADR-0002) instead. Until that boundary lands (tickets #31 and
#32), the suite covers import behavior and pure math. This rule is
recorded in AGENTS.md and is binding for agents.

## Consequences

- Anything that genuinely needs the network — a live screener smoke run,
  the FTP ticker-list downloads — is exercised manually, not in pytest.
- The import guard test discovers modules via the package itself, so a
  new module failing to import fails the suite automatically.
