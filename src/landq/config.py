"""The repository configuration, `.landq.toml`, read from the target branch only.

A pull request can never change the rules that judge it: the queue reads this file from the target branch, never
from the pull request's head. Machines, keys and slots belong in the operator's host file, not here. Every field
is documented where it is declared; `examples/landq.toml` is a complete example.
"""

import re
import tomllib
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from landq.core.model import BatchPolicy, BlamePattern, FlakePolicy, Lane, SettlePolicy, WindowPolicy
from landq.core.titles import TitleRule

Probability = Annotated[float, Field(ge=0.0, le=1.0)]


class Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def compiled(pattern: str, groups: tuple[str, ...]) -> re.Pattern[str]:
    """The pattern compiled in multiline mode, with every required named group present."""
    regex = re.compile(pattern, re.MULTILINE)
    missing = [group for group in groups if group not in regex.groupindex]
    if missing:
        raise ValueError(f"pattern {pattern!r} needs the named group(s) {missing}")
    return regex


class QueueSection(Section):
    target: str = "main"  # the branch changes land on
    merge_method: Literal["squash", "merge", "rebase"] = "squash"
    pipeline_depth: Annotated[int, Field(ge=1, le=8)] = 3  # batches checked at once, each built on the one before


class LabelsSection(Section):
    queue: str = "queue"  # asks to land
    first: str = "queue-first"  # priority: heads every batch, still batched while main is red
    failed: str = "queue-failed"  # set by the queue when a change was rejected
    hold: str = "queue-hold"  # set by a person: never land, never touch
    owned: str = "no-fixer"  # set by a person who is fixing the change: no batches, no agents


class BatchingSection(Section):
    """Defaults are the numbers a production queue settled on: about 2.5 % of low-risk changes break a batch."""

    base_risk: Probability = 0.025
    red_penalty: Probability = 0.05
    target_pass: Probability = 0.68
    max_size: Annotated[int, Field(ge=1)] = 12
    stale_commits: Annotated[int, Field(ge=0)] = 20


class WindowSection(Section):
    """How many queued changes one cycle considers; it grows after landings and halves while bisecting."""

    minimum: Annotated[int, Field(ge=1)] = 2
    maximum: Annotated[int, Field(ge=1)] = 16
    grow: Annotated[int, Field(ge=0)] = 2

    @model_validator(mode="after")
    def ordered(self) -> "WindowSection":
        if self.minimum > self.maximum:
            raise ValueError(f"window minimum {self.minimum} is above maximum {self.maximum}")
        return self


class SettleSection(Section):
    max_infra_retries: Annotated[int, Field(ge=0)] = 3


class BlameSection(Section):
    pattern: str  # names a file in a failure report through a `path` group
    prefix: str = ""  # turns the reported path into a repository path

    @field_validator("pattern")
    @classmethod
    def has_path_group(cls, pattern: str) -> str:
        _ = compiled(pattern, ("path",))
        return pattern


class FlakeSection(Section):
    max_failed: Annotated[int, Field(ge=1)] = 2
    rerun_prefixes: Annotated[list[str], Field(min_length=1)]


class LaneSection(Section):
    name: str
    command: Annotated[list[str], Field(min_length=1)]  # run from the repository root; exit 0 is green
    paths: Annotated[list[str], Field(min_length=1)]  # glob patterns that feed this lane
    risk: Probability
    seconds: Annotated[int, Field(ge=0)]  # typical duration
    # All lanes run for every batch unless this opts the lane out of batches that touch none of its paths.
    skip_when_untouched: bool = False
    failed_test: str | None = None  # names one failing test through a `test` group
    errors: list[str] = []  # count errors that are not test failures; any match rules out a flake rerun
    blame: list[BlameSection] = []
    flake: FlakeSection | None = None  # None: a red is final

    @field_validator("failed_test")
    @classmethod
    def has_test_group(cls, pattern: str | None) -> str | None:
        if pattern is not None:
            _ = compiled(pattern, ("test",))
        return pattern

    @field_validator("errors")
    @classmethod
    def errors_compile(cls, patterns: list[str]) -> list[str]:
        for pattern in patterns:
            _ = compiled(pattern, ())
        return patterns

    @model_validator(mode="after")
    def flake_needs_tests(self) -> "LaneSection":
        if self.flake is not None and self.failed_test is None:
            raise ValueError(f"lane {self.name}: flake reruns need `failed_test` to name the failing tests")
        return self


class TitlesSection(Section):
    pattern: str = r"(feat|fix|refactor|perf|test|docs|chore|ci|build|style|revert)(\([a-z0-9-]+\))?!?: .+"
    scopes: list[str] = []  # empty: any scope, or none
    max_subject: Annotated[int, Field(ge=20)] = 72


class SecuritySection(Section):
    # Changes touching these globs need the security review before they land, when the review is on.
    sensitive: list[str] = [".github/workflows/**", ".landq.toml"]


class RepoConfig(Section):
    queue: QueueSection = QueueSection()
    labels: LabelsSection = LabelsSection()
    batching: BatchingSection = BatchingSection()
    window: WindowSection = WindowSection()
    settle: SettleSection = SettleSection()
    lanes: Annotated[list[LaneSection], Field(min_length=1)]
    titles: TitlesSection | None = None  # None: any title lands as written
    security: SecuritySection = SecuritySection()

    @model_validator(mode="after")
    def unique_lanes(self) -> "RepoConfig":
        names = [lane.name for lane in self.lanes]
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            raise ValueError(f"lane names must be unique; repeated: {repeated}")
        return self


def parse(text: str) -> RepoConfig:
    """The configuration in `text`, or a pydantic ValidationError that names every bad field."""
    return RepoConfig.model_validate(tomllib.loads(text))


def lanes(config: RepoConfig) -> tuple[Lane, ...]:
    return tuple(Lane(lane.name, tuple(lane.paths), lane.risk, lane.seconds) for lane in config.lanes)


def batch_policy(config: RepoConfig) -> BatchPolicy:
    section = config.batching
    return BatchPolicy(
        section.base_risk, section.red_penalty, section.target_pass, section.max_size, section.stale_commits
    )


def window_policy(config: RepoConfig) -> WindowPolicy:
    return WindowPolicy(config.window.minimum, config.window.maximum, config.window.grow)


def settle_policy(config: RepoConfig) -> SettlePolicy:
    return SettlePolicy(config.settle.max_infra_retries)


def blame_patterns(config: RepoConfig) -> tuple[BlamePattern, ...]:
    return tuple(
        BlamePattern(compiled(blame.pattern, ("path",)), blame.prefix) for lane in config.lanes for blame in lane.blame
    )


def flake_policy(lane: LaneSection) -> FlakePolicy | None:
    if lane.flake is None:
        return None
    return FlakePolicy(lane.flake.max_failed, tuple(lane.flake.rerun_prefixes))


def title_rule(config: RepoConfig) -> TitleRule | None:
    if config.titles is None:
        return None
    titles = config.titles
    return TitleRule(compiled(titles.pattern, ()), frozenset(titles.scopes), titles.max_subject)
