"""One bisection round: both halves of a red batch are checked on main side by side."""

from dataclasses import dataclass


@dataclass(frozen=True)
class JudgeFirstHalf:
    """Both halves are red, so each holds a culprit: settle the first now; the second goes back to the queue."""


@dataclass(frozen=True)
class LandHalf:
    """One half is green: land it, then settle the other half on the new main."""

    first: bool  # True when the green half is the first one


HalvesOutcome = JudgeFirstHalf | LandHalf


def halves_outcome(first_green: bool, second_green: bool) -> HalvesOutcome:
    """What a bisection round does with its two verdicts. With both green the first lands; the second is then
    checked again (`keep_other_verdict`), since the halves passed apart but not together."""
    if first_green:
        return LandHalf(first=True)
    if second_green:
        return LandHalf(first=False)
    return JudgeFirstHalf()


def keep_other_verdict(other_green: bool, asked: int, chained: int) -> bool:
    """Whether the other half's verdict still holds on main after the green half landed. A red half stays red when
    every change of it chained again (none was dropped for a conflict). A green one means each half passed alone but
    the batch did not: they interact, so it is checked again on the new main."""
    return not other_green and chained == asked
