# The Sheets wrapper import is deferred to run time

Status: superseded — ticket #36 landed the wrapper in-repo as
``stocks_investment/sheets.py`` (ADR-0009)

The Google Sheets wrapper class lives in a separate project
(Py2GoogleDrive) that this repository cannot import, and ticket #36 ports
it in as an OS-independent module. Until then, the two entry scripts that
need it import it lazily inside their `main` functions so that every
module still imports cleanly — a fresh import must not fail on a
dependency that does not exist in this repo.

Do not move the import back to module level before #36 lands: that breaks
the import guard tests by design.

With #36 landed, the wrapper imports cleanly again; the surviving rule is
its spirit: nothing must fail at import time on optional dependencies. The
new wrapper imports the google libraries lazily inside its default
transport's constructor (:class:`GoogleSheetsTransport`), so
``stocks_investment.sheets`` imports cleanly even on the slim dependency
tier (ADR-0005), where the google libraries are absent.
