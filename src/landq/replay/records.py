"""The decision record format: one JSON line per settle decision, with the facts the queue saw and what it did.

A running queue writes these; `landq.replay` feeds the facts to the core and compares its decisions.
"""

from pydantic import BaseModel, ConfigDict

from landq.core.model import Change, MainHealth
from landq.core.settle import BatchResult, QueueFacts


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class MemberRecord(Record):
    number: int
    head: str
    branch: str
    base: str
    first: bool
    files: list[str]


class ActionRecord(Record):
    kind: str  # Land, Retry, WaitForMain, DropPreRed, SuspectMain, Pause, Reject, Split
    numbers: list[int]  # dropped, suspected, paused, rejected or split (in split order) changes
    half: int  # Split only, else 0
    test: str  # SuspectMain only, else ""


class SettleRecord(Record):
    at: str
    main: str
    members: list[MemberRecord]
    green: bool
    infra: bool
    failed_tests: list[str]
    named_files: list[str]
    main_health: MainHealth
    pre_red: list[int]
    lone_failures: dict[str, list[int]]
    window: int  # when the decision was made
    window_before: int  # when settling this batch began
    window_next: int  # after the decision
    action: ActionRecord


def change_of(member: MemberRecord) -> Change:
    return Change(
        number=member.number,
        head=member.head,
        branch=member.branch,
        base=member.base,
        fork=False,
        first=member.first,
        files=frozenset(member.files),
    )


def batch_result(record: SettleRecord) -> BatchResult:
    return BatchResult(
        members=tuple(change_of(member) for member in record.members),
        green=record.green,
        infra=record.infra,
        failed_tests=tuple(record.failed_tests),
        named_files=frozenset(record.named_files),
    )


def queue_facts(record: SettleRecord) -> QueueFacts:
    """The facts as the queue knew them. The recording queue has no retry cap, so its retry count is always 0."""
    return QueueFacts(
        main=record.main_health,
        pre_red=frozenset(record.pre_red),
        lone_failures={test: frozenset(numbers) for test, numbers in record.lone_failures.items()},
        infra_retries=0,
    )


def parse_line(line: str) -> SettleRecord:
    return SettleRecord.model_validate_json(line)
