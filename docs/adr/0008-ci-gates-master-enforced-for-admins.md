# CI gates master, enforced for administrators

Status: accepted (implemented with ticket #43)

Every pull request to master must carry a passing CI check — the test
suite — before it can merge, the branch must be up to date with master,
and the protection is enforced for administrators, including the
repository owner. Direct pushes to master are blocked for everyone; all
changes land through pull requests.

The owner-enforcement is deliberate: the revival work is executed by AI
agents acting with the owner's credentials, so a gate the owner could
bypass would not gate the agents either. Emergency direct pushes remain
possible by temporarily disabling protection.

## Considered Options

- **enforce_admins off** (keep an owner escape hatch) — rejected: the
  actors actually merging are agents using the owner's token; the
  escape hatch would be theirs.
- **Required human reviews** — rejected: solo maintainer; the check is
  the gate, not a reviewer.
