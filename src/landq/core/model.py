"""Typed values the pure core decides on. Adapters build them from the forge, git and check output.

Policies validate themselves on construction, so a bad configuration fails at startup, not mid-landing.
"""

import re
from dataclasses import dataclass
from enum import Enum


class PolicyError(ValueError):
    """A policy or lane value outside the range the core can decide with."""


def require_probability(name: str, value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise PolicyError(f"{name} must be within 0..1, got {value}")


@dataclass(frozen=True)
class Change:
    """One pull request at one head commit. `files` is the complete list of paths it changes: an adapter that
    cannot list every file must fail instead of truncating, or a huge change would look low-risk."""

    number: int
    head: str
    branch: str
    base: str  # the branch it merges into: another pull request's branch when it is stacked
    fork: bool  # its branch lives in another repository, so its branch name says nothing about stacking
    first: bool  # carries the priority label: heads every batch and is still batched while main is red
    files: frozenset[str]


@dataclass(frozen=True)
class Lane:
    """One kind of check (a test suite, a build) with the paths that feed it and what it risks and costs."""

    name: str
    paths: tuple[str, ...]  # glob patterns, `**` spans folders; a change matching one touches the lane
    risk: float  # prior chance that a change touching this lane breaks a batch
    seconds: int  # typical check time: changes touching slower lanes are batched after the rest

    def __post_init__(self) -> None:
        require_probability(f"lane {self.name} risk", self.risk)
        if self.seconds < 0:
            raise PolicyError(f"lane {self.name} seconds must not be negative, got {self.seconds}")


@dataclass(frozen=True)
class PreCheck:
    """A change's own check, run with only that change applied on main as main stood then."""

    head: str  # the head it judged: a verdict for any other head says nothing about the change
    green: bool
    behind: int  # commits main has moved on since the check ran


@dataclass(frozen=True)
class Queued:
    """A change that asked to land, with what the queue knows about it."""

    change: Change
    pre: PreCheck | None  # None until a pre-check for some head finishes; see `current_pre`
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

    def __post_init__(self) -> None:
        require_probability("base_risk", self.base_risk)
        require_probability("red_penalty", self.red_penalty)
        require_probability("target_pass", self.target_pass)
        if self.max_size < 1:
            raise PolicyError(f"max_size must be at least 1, got {self.max_size}")
        if self.stale_commits < 0:
            raise PolicyError(f"stale_commits must not be negative, got {self.stale_commits}")


@dataclass(frozen=True)
class WindowPolicy:
    """Bounds for how many changes one cycle looks at; it grows after a landing and halves while a red batch is
    narrowed down."""

    minimum: int
    maximum: int
    grow: int

    def __post_init__(self) -> None:
        if not 1 <= self.minimum <= self.maximum:
            raise PolicyError(f"window needs 1 <= minimum <= maximum, got {self.minimum}..{self.maximum}")
        if self.grow < 0:
            raise PolicyError(f"window grow must not be negative, got {self.grow}")


@dataclass(frozen=True)
class SettlePolicy:
    max_infra_retries: int  # infrastructure reds in a row on one batch before the queue halts for a person

    def __post_init__(self) -> None:
        if self.max_infra_retries < 0:
            raise PolicyError(f"max_infra_retries must not be negative, got {self.max_infra_retries}")


class MainHealth(Enum):
    GREEN = "green"
    RED = "red"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class BlamePattern:
    """A regular expression with a `path` group that names a file in a failure report, and the prefix that turns
    that path into a repository path (a test runner started in a subfolder reports paths relative to it)."""

    regex: re.Pattern[str]
    prefix: str

    def __post_init__(self) -> None:
        if "path" not in self.regex.groupindex:
            raise PolicyError(f"blame pattern {self.regex.pattern!r} has no `path` group")


@dataclass(frozen=True)
class FlakePolicy:
    """When a red check is run once more before it counts: few failures, all in tests known to depend on timing."""

    max_failed: int
    rerun_prefixes: tuple[str, ...]  # failing test ids that start with one of these may be rerun

    def __post_init__(self) -> None:
        if self.max_failed < 1:
            raise PolicyError(f"max_failed must be at least 1, got {self.max_failed}")
        if not self.rerun_prefixes:
            raise PolicyError("rerun_prefixes must name at least one prefix; leave flake reruns off instead")
