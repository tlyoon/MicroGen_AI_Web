"""Keep the required full Windows regression job bounded but executable."""
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/microgen-reliability-tests.yml"


def test_full_windows_suite_has_reviewed_runtime_budget():
    content = WORKFLOW.read_text(encoding="utf-8")
    match = re.search(
        r"(?ms)^  full-regressions:\n(?P<body>.*?)(?=^  [A-Za-z0-9_-]+:|\Z)",
        content,
    )
    assert match is not None
    body = match.group("body")
    timeout = re.search(r"(?m)^    timeout-minutes: ([0-9]+)$", body)
    assert timeout is not None
    # The 20-minute cap interrupted 2,578 passed tests with no test failure;
    # keep a finite allowance for the high-cost Windows Git/NTFS fixtures.
    assert 35 <= int(timeout.group(1)) <= 60
    assert "Full historical and Stage 3 fault-injection regression suite" in body
    assert "python -m pytest -q tests selenium_pipeline/tests" in body