"""Settling a checked batch, from situations the queue met in production."""

import re

from landq.core.model import BlamePattern, Change, MainHealth
from landq.core.settle import (
    BatchResult,
    CheckMain,
    DropPreRed,
    Land,
    Pause,
    QueueFacts,
    Reject,
    Retry,
    Split,
    SuspectMain,
    WaitForMain,
    blame_split,
    decide,
    named_files,
    window_after,
)
from tests.scenarios import WINDOW, app_change, change, service_change


def red(members: tuple[Change, ...], failed: frozenset[str], named: frozenset[str]) -> BatchResult:
    return BatchResult(members, green=False, infra=False, failed_tests=failed, named_files=named)


def facts(main: MainHealth) -> QueueFacts:
    return QueueFacts(main, frozenset(), {})


BATCH = tuple(service_change(n) for n in range(1, 5))


def test_a_green_batch_lands_and_widens_the_window():
    action = decide(BatchResult(BATCH, True, False, frozenset(), frozenset()), facts(MainHealth.GREEN))
    assert action == Land(BATCH)
    assert window_after(15, action, WINDOW) == 16


def test_an_infrastructure_red_blames_no_change():
    result = BatchResult(BATCH, green=False, infra=True, failed_tests=frozenset(), named_files=frozenset())
    assert decide(result, facts(MainHealth.GREEN)) == Retry()


def test_a_red_main_burns_no_bisection_unless_a_priority_change_is_in():
    result = red(BATCH, frozenset({"tests/test_a.py::test_x"}), frozenset())
    assert decide(result, facts(MainHealth.RED)) == WaitForMain()
    fix = change(9, ("service/fix.py",), "main", True)
    with_fix = red((fix, *BATCH), frozenset(), frozenset())
    assert isinstance(decide(with_fix, facts(MainHealth.RED)), Split)


def test_members_with_a_red_pre_check_leave_before_bisection():
    result = red(BATCH, frozenset(), frozenset())
    known = QueueFacts(MainHealth.GREEN, frozenset({2, 4}), {})
    assert decide(result, known) == DropPreRed((2, 4), (BATCH[0], BATCH[2]))


def test_when_every_member_is_pre_red_the_batch_is_bisected_instead():
    result = red(BATCH, frozenset(), frozenset())
    known = QueueFacts(MainHealth.GREEN, frozenset({1, 2, 3, 4}), {})
    assert isinstance(decide(result, known), Split)


def test_one_outside_failure_is_not_enough_to_suspect_main():
    """A batch and one change can share a real conflict, such as both breaking one string catalog."""
    test = "tests/test_catalog.py::test_keys"
    result = red(BATCH, frozenset({test}), frozenset())
    one = QueueFacts(MainHealth.GREEN, frozenset(), {test: frozenset({1, 70})})
    assert isinstance(decide(result, one), Split)
    two = QueueFacts(MainHealth.GREEN, frozenset(), {test: frozenset({70, 71})})
    assert decide(result, two) == SuspectMain(test, frozenset({1, 2, 3, 4, 70, 71}))


def test_the_last_change_is_judged_against_main_health():
    alone = red((service_change(7),), frozenset(), frozenset())
    assert decide(alone, facts(MainHealth.UNKNOWN)) == CheckMain()
    assert decide(alone, facts(MainHealth.RED)) == WaitForMain()
    priority = red((change(7, ("service/fix.py",), "main", True),), frozenset(), frozenset())
    assert decide(priority, facts(MainHealth.RED)) == Pause(7)
    rejected = decide(alone, facts(MainHealth.GREEN))
    assert rejected == Reject(7)
    assert window_after(8, rejected, WINDOW) == 8
    assert window_after(8, Pause(7), WINDOW) == 4


def test_blame_puts_the_change_that_touches_the_named_file_last():
    """A ten-change batch with one compile error took five bisection rounds before blame; now it takes two."""
    members = (*(service_change(n) for n in range(1, 10)), app_change(10))
    result = red(members, frozenset(), frozenset({"app/Screen10.swift"}))
    action = decide(result, facts(MainHealth.GREEN))
    assert action == Split((*members[:9], members[9]), 9)


def test_blame_falls_back_to_halving_when_everyone_or_no_one_is_named():
    assert blame_split(BATCH, frozenset()) == (BATCH, 2)
    every = frozenset(path for member in BATCH for path in member.files)
    assert blame_split(BATCH, every) == (BATCH, 2)


def test_named_files_add_the_runner_prefix():
    patterns = (
        BlamePattern(re.compile(r"(?P<path>app/\S+?\.swift):\d+(?::\d+)?: error"), ""),
        BlamePattern(re.compile(r"^FAILED (?P<path>tests/[^\s:]+\.py)", re.MULTILINE), "service/"),
    )
    report = "app/Home.swift:12:5: error: missing\nFAILED tests/test_api.py::test_get - assert 1 == 2\n"
    assert named_files(report, patterns) == frozenset({"app/Home.swift", "service/tests/test_api.py"})
