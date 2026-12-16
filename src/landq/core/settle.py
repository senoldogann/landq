"""What to do with a batch once its check is done: land it, retry it, or narrow a red one down to its culprit."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from landq.core.model import BlamePattern, Change, MainHealth, SettlePolicy, WindowPolicy


@dataclass(frozen=True)
class BatchResult:
    """A finished batch check and what its report names."""

    members: tuple[Change, ...]
    green: bool
    infra: bool  # the failure came from the queue's own machines or tools, not from the changes
    failed_tests: tuple[str, ...]  # in report order
    named_files: frozenset[str]  # repository files the failure report names (compile errors, failing test files)


@dataclass(frozen=True)
class QueueFacts:
    """What the queue knows besides the batch's own report."""

    main: MainHealth
    pre_red: frozenset[int]  # members whose own pre-check of their current head is red
    lone_failures: Mapping[str, frozenset[int]]  # failed test id -> changes whose pre-check failed it on this main
    infra_retries: int  # infrastructure reds in a row on this batch before this one


@dataclass(frozen=True)
class Land:
    members: tuple[Change, ...]


@dataclass(frozen=True)
class Retry:
    """The red came from the queue's own infrastructure: check the same batch again next cycle."""


@dataclass(frozen=True)
class HaltForInfra:
    """Infrastructure failed the same batch `max_infra_retries` times in a row: stop and ask a person."""


@dataclass(frozen=True)
class WaitForMain:
    """Main is red, so every batch on it is red; only priority changes are worth checking until main is fixed."""


@dataclass(frozen=True)
class DropPreRed:
    """Members whose own pre-check is already red leave the batch; the rest is checked again without them."""

    dropped: tuple[int, ...]
    kept: tuple[Change, ...]


@dataclass(frozen=True)
class SuspectMain:
    """A failing test also failed alone for two changes outside the batch: check main itself before blaming anyone."""

    test: str
    changes: frozenset[int]


@dataclass(frozen=True)
class CheckMain:
    """One change is left and main's own health is unknown: check main before rejecting the change."""


@dataclass(frozen=True)
class Pause:
    """Main itself is red: the last change, a priority one, waits until main or its head moves."""

    number: int


@dataclass(frozen=True)
class Reject:
    number: int


@dataclass(frozen=True)
class Split:
    """Check `ordered[:half]` and `ordered[half:]` on main side by side; suspects sit in the second half."""

    ordered: tuple[Change, ...]
    half: int


Action = Land | Retry | HaltForInfra | WaitForMain | DropPreRed | SuspectMain | CheckMain | Pause | Reject | Split


def named_files(report: str, patterns: Sequence[BlamePattern]) -> frozenset[str]:
    """Repository paths a failure report names, through each pattern's `path` group and prefix."""
    return frozenset(
        pattern.prefix + match.group("path") for pattern in patterns for match in pattern.regex.finditer(report)
    )


def blame_split(members: Sequence[Change], named: frozenset[str]) -> tuple[tuple[Change, ...], int]:
    """Order a red batch for bisection: changes that touch a file the failure names go last, and the first half is
    everyone else, so a one-change culprit takes two rounds instead of log2(n). With no named file, or one every
    member or no member touches, it is the plain halving."""
    suspects = [change for change in members if named & change.files]
    if not suspects or len(suspects) == len(members):
        return tuple(members), len(members) // 2
    others = [change for change in members if change not in suspects]
    return (*others, *suspects), len(others)


def main_suspect(result: BatchResult, facts: QueueFacts) -> SuspectMain | None:
    """The first failing test, in report order, that two changes outside the batch also failed alone on this main.
    One is not enough: a batch and one change can share a real conflict, such as both breaking one string catalog.
    Only while main is unjudged: once main is known, suspecting it again would check main and drop the batch on
    every cycle until main moved."""
    if facts.main is not MainHealth.UNKNOWN:
        return None
    members = {change.number for change in result.members}
    for test in result.failed_tests:
        outside = facts.lone_failures.get(test, frozenset()) - members
        if len(outside) >= 2:
            return SuspectMain(test, outside | members)
    return None


def red_action(result: BatchResult, facts: QueueFacts, policy: SettlePolicy) -> Action:
    if result.infra:
        return Retry() if facts.infra_retries < policy.max_infra_retries else HaltForInfra()
    if facts.main is MainHealth.RED and not any(change.first for change in result.members):
        return WaitForMain()
    dropped = tuple(change.number for change in result.members if change.number in facts.pre_red)
    if dropped and len(dropped) < len(result.members):
        kept = tuple(change for change in result.members if change.number not in facts.pre_red)
        return DropPreRed(dropped, kept)
    suspect = main_suspect(result, facts)
    if suspect is not None:
        return suspect
    if len(result.members) == 1:
        return single_red_action(result.members[0], facts.main)
    ordered, half = blame_split(result.members, result.named_files)
    return Split(ordered, half)


def single_red_action(change: Change, main: MainHealth) -> Action:
    if main is MainHealth.UNKNOWN:
        return CheckMain()
    if main is MainHealth.RED:
        return Pause(change.number)
    return Reject(change.number)


def decide(result: BatchResult, facts: QueueFacts, policy: SettlePolicy) -> Action:
    """The next step for a checked batch. The order matters: infrastructure errors never blame a change, a red main
    never burns bisection rounds, and changes already known red leave before any bisection."""
    if result.green:
        return Land(result.members)
    return red_action(result, facts, policy)


def window_after(window: int, before: int, action: Action, policy: WindowPolicy) -> int:
    """The next window, given the window when settling this batch began (`before`): it grows after a landing,
    halves while a red batch is narrowed down, and goes back to `before` once the culprit is rejected, since the rest
    of the queue was not the problem."""
    match action:
        case Land():
            return min(policy.maximum, window + policy.grow)
        case Split() | Pause():
            return max(policy.minimum, window // 2)
        case Reject():
            return before
        case _:
            return window
