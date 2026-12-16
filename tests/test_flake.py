"""When a red check is run once more, from flakes the queue met in production."""

import re

from landq.core.flake import failed_tests, rerun_worthy
from landq.core.model import FlakePolicy

POLICY = FlakePolicy(max_failed=2, rerun_prefixes=("tests/integration/",))
PYTEST_FAILED = re.compile(r"^FAILED (?P<test>\S+)", re.MULTILINE)


def test_failed_test_ids_come_from_the_report():
    report = "FAILED tests/integration/test_browser.py::test_cursor - Timeout\nFAILED tests/unit/test_a.py::test_b\n"
    assert failed_tests(report, PYTEST_FAILED) == (
        "tests/integration/test_browser.py::test_cursor",
        "tests/unit/test_a.py::test_b",
    )


def test_a_timing_test_on_an_overloaded_runner_is_rerun():
    """Browser timing tests failed on five unrelated changes while a runner was overloaded."""
    assert rerun_worthy(1, ["tests/integration/test_browser.py::test_cursor"], 0, POLICY)


def test_unit_failures_compile_errors_and_wide_reds_are_never_rerun():
    assert not rerun_worthy(1, ["tests/unit/test_limits.py::test_line_limit"], 0, POLICY)
    assert not rerun_worthy(1, ["tests/integration/test_a.py::test_b"], 3, POLICY)
    many = [f"tests/integration/test_{n}.py::test_x" for n in range(3)]
    assert not rerun_worthy(1, many, 0, POLICY)
    assert not rerun_worthy(1, [], 0, POLICY)
    assert not rerun_worthy(0, ["tests/integration/test_a.py::test_b"], 0, POLICY)
