"""`python -m landq.replay RECORDS.jsonl MIN MAX GROW`: replay recorded settle decisions through the core.

MIN, MAX and GROW are the recording queue's window policy. Exits 1 when any decision differs.
"""

import sys
from pathlib import Path

from landq.core.model import SettlePolicy, WindowPolicy
from landq.replay.compare import Mismatch, replay
from landq.replay.records import parse_line

NO_RETRY_CAP = SettlePolicy(max_infra_retries=sys.maxsize)  # the recording queue retries infrastructure reds forever


def describe(mismatch: Mismatch) -> str:
    record = mismatch.record
    members = [member.number for member in record.members]
    return (
        f"{record.at} main {record.main[:8]} batch {members} main_health={record.main_health.value}: "
        f"recorded {record.action.kind} {record.action.numbers} half={record.action.half} "
        f"window {record.window}->{record.window_next}; core {mismatch.core.kind} {mismatch.core.numbers} "
        f"half={mismatch.core.half} window {record.window}->{mismatch.core_window}"
    )


def main(arguments: list[str]) -> int:
    if len(arguments) != 4:
        raise SystemExit(__doc__)
    path, minimum, maximum, grow = arguments
    lines = [line for line in Path(path).read_text().splitlines() if line.strip()]
    result = replay(
        [parse_line(line) for line in lines], WindowPolicy(int(minimum), int(maximum), int(grow)), NO_RETRY_CAP
    )
    for mismatch in result.mismatches:
        print(describe(mismatch))
    print(f"{result.total} decisions replayed, {len(result.mismatches)} differ")
    return 1 if result.mismatches else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
