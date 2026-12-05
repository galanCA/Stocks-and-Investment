# The Sheets wrapper import is deferred to run time

Status: accepted — temporary; superseded when ticket #36 lands the wrapper in-repo

The Google Sheets wrapper class lives in a separate project
(Py2GoogleDrive) that this repository cannot import, and ticket #36 ports
it in as an OS-independent module. Until then, the two entry scripts that
need it import it lazily inside their `main` functions so that every
module still imports cleanly — a fresh import must not fail on a
dependency that does not exist in this repo.

Do not move the import back to module level before #36 lands: that breaks
the import guard tests by design.
