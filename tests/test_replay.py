"""Replaying recorded settle decisions through the core."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from landq.core.model import MainHealth, SettlePolicy
from landq.replay.__main__ import main
from landq.replay.compare import replay
from landq.replay.records import ActionRecord, MemberRecord, SettleRecord, parse_line
from tests.scenarios import WINDOW

NO_CAP = SettlePolicy(max_infra_retries=1_000_000)


def member(number: int, files: list[str]) -> MemberRecord:
    return MemberRecord(number=number, head=f"{number:08d}", branch=f"b{number}", base="main", first=False, files=files)


def action(kind: str, numbers: list[int], half: int) -> ActionRecord:
    return ActionRecord(kind=kind, numbers=numbers, half=half, test="")


def record(
    members: list[MemberRecord], health: MainHealth, taken: ActionRecord, windows: tuple[int, int, int]
) -> SettleRecord:
    window, before, after = windows
    named = [path for entry in members for path in entry.files if path.startswith("app/")]
    return SettleRecord(
        at="2026-12-16T07:50:00+02:00",
        main="deadbeefcafe",
        members=members,
        green=False,
        infra=False,
        failed_tests=[],
        named_files=named,
        main_health=health,
        pre_red=[],
        lone_failures={},
        window=window,
        window_before=before,
        window_next=after,
        action=taken,
    )


def split_record() -> SettleRecord:
    members = [member(1, ["service/a.py"]), member(2, ["app/B.swift"]), member(3, ["service/c.py"])]
    return record(members, MainHealth.GREEN, action("Split", [1, 3, 2], 2), (8, 8, 4))


def test_a_blame_split_the_queue_made_replays_the_same():
    assert replay([split_record()], WINDOW, NO_CAP).mismatches == ()


def test_a_different_split_order_or_window_is_reported():
    recorded = split_record()
    plain_halving = recorded.model_copy(update={"action": action("Split", [1, 2, 3], 2)})
    wrong_window = recorded.model_copy(update={"window_next": 8})
    result = replay([plain_halving, wrong_window], WINDOW, NO_CAP)
    assert [mismatch.core.numbers for mismatch in result.mismatches] == [[1, 3, 2], [1, 3, 2]]
    assert result.mismatches[1].core_window == 4


def test_a_paused_lone_change_on_a_red_main_matches_waiting_for_main():
    """A queue that checks main inline pauses the last change; the core, told main is red, waits for main."""
    paused = record([member(7, ["service/a.py"])], MainHealth.RED, action("Pause", [7], 0), (4, 8, 4))
    assert replay([paused], WINDOW, NO_CAP).mismatches == ()


def test_records_with_unknown_fields_are_refused():
    text = split_record().model_dump_json()
    with pytest.raises(ValidationError):
        parse_line('{"surprise": 1, ' + text[1:])


def test_a_written_record_reads_back_equal():
    recorded = split_record()
    assert parse_line(recorded.model_dump_json()) == recorded


def test_the_command_exits_one_when_a_decision_differs(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    recorded = split_record()
    differing = recorded.model_copy(update={"action": action("Split", [1, 3, 2], 1)})
    path = tmp_path / "decisions.jsonl"
    _ = path.write_text(recorded.model_dump_json() + "\n" + differing.model_dump_json() + "\n")
    assert main([str(path), "2", "16", "2"]) == 1
    assert "2 decisions replayed, 1 differ" in capsys.readouterr().out


def test_a_pause_of_another_change_is_not_equivalent():
    """Found by an outside review: a recorded Pause of #999 for a batch of #7 matched before."""
    paused = record([member(7, ["service/a.py"])], MainHealth.RED, action("Pause", [999], 0), (4, 8, 4))
    assert len(replay([paused], WINDOW, NO_CAP).mismatches) == 1
