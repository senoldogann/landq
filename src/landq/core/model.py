"""Typed values the pure core decides on. Adapters build them from the forge, git and check output."""

import re
from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class Change:
    """One pull request at one head commit."""

    number: int
    head: str
    branch: str
    base: str  # the branch it merges into: another pull request's branch when it is stacked
    first: bool  # carries the priority label: heads every batch and is still batched while main is red
    files: frozenset[str]


@dataclass(frozen=True)
class Lane:
    """One kind of check (a test suite, a build) with the paths that feed it and what it risks and costs."""

    name: str
    paths: tuple[str, ...]  # glob patterns, `**` spans folders; a change matching one touches the lane
    risk: float  # prior chance that a change touching this lane breaks a batch
    seconds: int  # typical check time: changes touching slower lanes are batched after the rest


@dataclass(frozen=True)
class PreCheck:
    """A change's own check, run with only that change applied on main as main stood then."""

    green: bool
    behind: int  # commits main has moved on since the check ran


@dataclass(frozen=True)
class Queued:
    """A change that asked to land, with what the queue knows about it."""

    change: Change
    pre: PreCheck | None  # None until its pre-check for this head finishes
    red_before: bool  # some earlier head of it failed a check
    owned: bool  # someone outside the queue is fixing it, so it joins no batch


@dataclass(frozen=True)
class BatchPolicy:
    """How batches are sized and ordered."""

    base_risk: float  # risk of a change that touches no lane
    red_penalty: float  # added to the risk of a change that was red before
    target_pass: float  # a batch grows while its estimated chance to pass stays at or above this
    max_size: int
    stale_commits: int  # an unchecked change sorts as if its green pre-check were this far behind


@dataclass(frozen=True)
class WindowPolicy:
    """Bounds for how many changes one cycle looks at; it grows after a landing and halves after a red batch."""

    minimum: int
    maximum: int
    grow: int


class MainHealth(Enum):
    GREEN = "green"
    RED = "red"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class BlamePattern:
    """A regular expression with a `path` group that names a file in a failure report, and the prefix that turns
    that path into a repository path (a test runner started in `engine/` reports `tests/x.py`)."""

    regex: re.Pattern[str]
    prefix: str


@dataclass(frozen=True)
class FlakePolicy:
    """When a red check is run once more before it counts: few failures, all in tests known to depend on timing."""

    max_failed: int
    rerun_prefixes: tuple[str, ...]  # failing test ids that start with one of these may be rerun
