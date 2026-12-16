"""Whether a red check deserves one more run before it counts."""

import re
from collections.abc import Sequence

from landq.core.model import FlakePolicy


def failed_tests(report: str, pattern: re.Pattern[str]) -> tuple[str, ...]:
    """Failing test ids from a check report, through the pattern's `test` group."""
    return tuple(match.group("test") for match in pattern.finditer(report))


def error_count(report: str, patterns: Sequence[re.Pattern[str]]) -> int:
    """Errors that are not test failures (compile, type and collection errors), counted by the lane's patterns."""
    return sum(len(pattern.findall(report)) for pattern in patterns)


def rerun_worthy(exit_code: int, failed: Sequence[str], other_errors: int, policy: FlakePolicy) -> bool:
    """Red on a few tests that depend on timing (browsers, sockets, subprocesses) and nothing else. The rerun's
    result is the verdict; a rerun is never a pass by default. Unit tests are deterministic, so rerunning them only
    costs a lane its time; a compile, type or collection error (`other_errors`) is never a flake."""
    return (
        exit_code != 0
        and other_errors == 0
        and 0 < len(failed) <= policy.max_failed
        and all(test.startswith(policy.rerun_prefixes) for test in failed)
    )
