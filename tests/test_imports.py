"""Every module in the package must import cleanly in a fresh interpreter.

Each module is imported in its own subprocess from the repository root:
no network calls, no plots, no file writes at import time. This pins the
skeleton acceptance criteria as a runnable guard.
"""

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

MODULES = [
    "stocks_investment",
    "stocks_investment.stock",
    "stocks_investment.investing",
    "stocks_investment.email_msg",
    "stocks_investment.Investment_value",
    "stocks_investment.Algotrading",
    "stocks_investment.Tradebill_Library",
    "stocks_investment.value_investment_lookup",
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
