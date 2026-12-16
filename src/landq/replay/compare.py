"""Replay recorded decisions through the core and report every one it would have made differently."""

from collections.abc import Sequence
from dataclasses import dataclass

from landq.core.model import SettlePolicy, WindowPolicy
from landq.core.settle import (
    Action,
    CheckMain,
    DropPreRed,
    HaltForInfra,
    Land,
    Pause,
    Reject,
    Retry,
    Split,
    SuspectMain,
    WaitForMain,
    decide,
    window_after,
)
from landq.replay.records import ActionRecord, SettleRecord, batch_result, queue_facts


@dataclass(frozen=True)
class Mismatch:
    record: SettleRecord
    core: ActionRecord
    core_window: int


@dataclass(frozen=True)
class Replay:
    total: int
    mismatches: tuple[Mismatch, ...]


def as_record(action: Action) -> ActionRecord:
    """The core's action in the record's terms."""
    match action:
        case DropPreRed(dropped=dropped):
            return ActionRecord(kind="DropPreRed", numbers=list(dropped), half=0, test="")
        case SuspectMain(test=test, changes=changes):
            return ActionRecord(kind="SuspectMain", numbers=sorted(changes), half=0, test=test)
        case Pause(number=number):
            return ActionRecord(kind="Pause", numbers=[number], half=0, test="")
        case Reject(number=number):
            return ActionRecord(kind="Reject", numbers=[number], half=0, test="")
        case Split(ordered=ordered, half=half):
            return ActionRecord(kind="Split", numbers=[change.number for change in ordered], half=half, test="")
        case Land() | Retry() | HaltForInfra() | WaitForMain() | CheckMain():
            return ActionRecord(kind=type(action).__name__, numbers=[], half=0, test="")


def same_decision(recorded: ActionRecord, core: ActionRecord, record: SettleRecord) -> bool:
    """Equal, or the one known equivalence: a queue that checks main inline pauses a lone non-priority change on a
    red main, where the core, told main is red, waits for main. Both leave the change queued until main moves."""
    if recorded == core:
        return True
    if len(record.members) != 1 or record.members[0].first:
        return False
    lone = record.members[0].number
    return recorded.kind == "Pause" and recorded.numbers == [lone] and core.kind == "WaitForMain"


def replay(records: Sequence[SettleRecord], window: WindowPolicy, settle: SettlePolicy) -> Replay:
    mismatches: list[Mismatch] = []
    for record in records:
        action = decide(batch_result(record), queue_facts(record), settle)
        core = as_record(action)
        core_window = window_after(record.window, record.window_before, action, window)
        if not same_decision(record.action, core, record) or core_window != record.window_next:
            mismatches.append(Mismatch(record, core, core_window))
    return Replay(len(records), tuple(mismatches))
