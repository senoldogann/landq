"""Settling a checked batch, from situations the queue met in production."""

import re

from landq.core.bisect import JudgeFirstHalf, LandHalf, halves_outcome, keep_other_verdict
from landq.core.model import BlamePattern, Change, MainHealth
from landq.core.settle import (
    BatchResult,
    CheckMain,
    DropPreRed,
    HaltForInfra,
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
from tests.scenarios import SETTLE, WINDOW, app_change, change, service_change


def red(members: tuple[Change, ...], failed: tuple[str, ...], named: frozenset[str]) -> BatchResult:
    return BatchResult(members, green=False, infra=False, failed_tests=failed, named_files=named)


def facts(main: MainHealth) -> QueueFacts:
    return QueueFacts(main, frozenset(), {}, 0)


BATCH = tuple(service_change(n) for n in range(1, 5))


def test_a_green_batch_lands_and_widens_the_window():
    action = decide(BatchResult(BATCH, True, False, (), frozenset()), facts(MainHealth.GREEN), SETTLE)
    assert action == Land(BATCH)
    assert window_after(15, 15, action, WINDOW) == 16


def test_an_infrastructure_red_blames_no_change_and_halts_after_the_cap():
    result = BatchResult(BATCH, green=False, infra=True, failed_tests=(), named_files=frozenset())
    assert decide(result, facts(MainHealth.GREEN), SETTLE) == Retry()
    worn = QueueFacts(MainHealth.GREEN, frozenset(), {}, SETTLE.max_infra_retries)
    assert decide(result, worn, SETTLE) == HaltForInfra()


def test_a_red_main_burns_no_bisection_unless_a_priority_change_is_in():
    result = red(BATCH, ("tests/test_a.py::test_x",), frozenset())
    assert decide(result, facts(MainHealth.RED), SETTLE) == WaitForMain()
    fix = change(9, ("service/fix.py",), "main", True)
    with_fix = red((fix, *BATCH), (), frozenset())
    assert isinstance(decide(with_fix, facts(MainHealth.RED), SETTLE), Split)


def test_members_with_a_red_pre_check_leave_before_bisection():
    result = red(BATCH, (), frozenset())
    known = QueueFacts(MainHealth.GREEN, frozenset({2, 4}), {}, 0)
    assert decide(result, known, SETTLE) == DropPreRed((2, 4), (BATCH[0], BATCH[2]))


def test_a_pre_red_priority_change_leaves_like_any_other():
    fix = change(9, ("service/fix.py",), "main", True)
    result = red((fix, *BATCH), (), frozenset())
    known = QueueFacts(MainHealth.RED, frozenset({9}), {}, 0)
    assert decide(result, known, SETTLE) == DropPreRed((9,), BATCH)


def test_when_every_member_is_pre_red_the_batch_is_bisected_instead():
    result = red(BATCH, (), frozenset())
    known = QueueFacts(MainHealth.GREEN, frozenset({1, 2, 3, 4}), {}, 0)
    assert isinstance(decide(result, known, SETTLE), Split)


def test_one_outside_failure_is_not_enough_to_suspect_main():
    """A batch and one change can share a real conflict, such as both breaking one string catalog."""
    test = "tests/test_catalog.py::test_keys"
    result = red(BATCH, (test,), frozenset())
    one = QueueFacts(MainHealth.UNKNOWN, frozenset(), {test: frozenset({1, 70})}, 0)
    assert isinstance(decide(result, one, SETTLE), Split)
    two = QueueFacts(MainHealth.UNKNOWN, frozenset(), {test: frozenset({70, 71})}, 0)
    assert decide(result, two, SETTLE) == SuspectMain(test, frozenset({1, 2, 3, 4, 70, 71}))


def test_a_judged_main_is_never_suspected_again():
    """Suspecting a main already checked green would check it and drop the batch on every cycle until main moved."""
    test = "tests/test_catalog.py::test_keys"
    result = red(BATCH, (test,), frozenset())
    lone = {test: frozenset({70, 71})}
    assert isinstance(decide(result, QueueFacts(MainHealth.GREEN, frozenset(), lone, 0), SETTLE), Split)
    with_fix = red((change(9, ("service/fix.py",), "main", True), *BATCH), (test,), frozenset())
    assert isinstance(decide(with_fix, QueueFacts(MainHealth.RED, frozenset(), lone, 0), SETTLE), Split)


def test_the_first_suspect_test_in_report_order_is_named():
    lone = {"tests/test_b.py::test_b": frozenset({70, 71}), "tests/test_a.py::test_a": frozenset({80, 81})}
    result = red(BATCH, ("tests/test_b.py::test_b", "tests/test_a.py::test_a"), frozenset())
    action = decide(result, QueueFacts(MainHealth.UNKNOWN, frozenset(), lone, 0), SETTLE)
    assert action == SuspectMain("tests/test_b.py::test_b", frozenset({1, 2, 3, 4, 70, 71}))


def test_the_last_change_is_judged_against_main_health():
    alone = red((service_change(7),), (), frozenset())
    assert decide(alone, facts(MainHealth.UNKNOWN), SETTLE) == CheckMain()
    assert decide(alone, facts(MainHealth.RED), SETTLE) == WaitForMain()
    priority = red((change(7, ("service/fix.py",), "main", True),), (), frozenset())
    assert decide(priority, facts(MainHealth.RED), SETTLE) == Pause(7)
    assert decide(alone, facts(MainHealth.GREEN), SETTLE) == Reject(7)


def test_the_window_comes_back_once_the_culprit_is_out():
    """Each bisection round halves the window; rejecting the culprit restores the window settling started with."""
    window = 8
    for _ in range(3):
        window = window_after(window, 8, Split(BATCH, 2), WINDOW)
    assert window == WINDOW.minimum
    assert window_after(window, 8, Reject(7), WINDOW) == 8
    assert window_after(8, 8, Pause(7), WINDOW) == 4


def test_blame_puts_the_change_that_touches_the_named_file_last():
    """A ten-change batch with one compile error took five bisection rounds before blame; now it takes two."""
    members = (*(service_change(n) for n in range(1, 10)), app_change(10))
    result = red(members, (), frozenset({"app/Screen10.swift"}))
    action = decide(result, facts(MainHealth.GREEN), SETTLE)
    assert action == Split((*members[:9], members[9]), 9)


def test_blame_keeps_every_suspect_together_in_the_second_half():
    shared = frozenset({"service/shared.py"})
    members = (
        service_change(1),
        change(2, ("service/shared.py",), "main", False),
        service_change(3),
        change(4, ("service/shared.py", "app/A.swift"), "main", False),
    )
    assert blame_split(members, shared) == ((members[0], members[2], members[1], members[3]), 2)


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


def test_a_round_lands_a_green_half_and_judges_the_first_of_two_reds():
    assert halves_outcome(True, False) == LandHalf(first=True)
    assert halves_outcome(False, True) == LandHalf(first=False)
    assert halves_outcome(True, True) == LandHalf(first=True)
    assert halves_outcome(False, False) == JudgeFirstHalf()


def test_the_other_half_keeps_a_red_verdict_only_when_it_chained_whole():
    """A change dropped for a conflict while chaining again must not come back; a green other half means the
    halves interact, so it is checked again."""
    assert keep_other_verdict(False, 4, 4)
    assert not keep_other_verdict(False, 4, 3)
    assert not keep_other_verdict(True, 4, 4)
