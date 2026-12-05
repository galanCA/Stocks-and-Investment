"""Every module in the package must import cleanly in a fresh interpreter.

Modules are discovered from the package itself, so new modules are
covered automatically. Each one is imported in its own subprocess from
the repository root. This guards against import-time failures: syntax
errors, missing dependencies, and module-level code that crashes.
Running offline, it also catches import-time network calls; the absence
of import-time plots and file writes is enforced by inspection, not by
this test.
"""

import pkgutil
import subprocess
import sys
from pathlib import Path

import pytest

import stocks_investment

REPO_ROOT = Path(__file__).resolve().parent.parent

MODULES = [
    "stocks_investment",
    *(
        f"stocks_investment.{module.name}"
        for module in pkgutil.iter_modules(stocks_investment.__path__)
    ),
]


@pytest.mark.parametrize("module", MODULES)
def test_module_imports_cleanly(module):
    result = subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, (
        f"{module} failed to import:\n{result.stderr}\n{result.stdout}"
    )
