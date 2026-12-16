"""Which changes go into the next batches, in what order, and how many per batch."""

from collections.abc import Sequence
from pathlib import PurePosixPath

from landq.core.model import BatchPolicy, Change, Lane, PreCheck, Queued


def touches(path: str, patterns: tuple[str, ...]) -> bool:
    """Whether a repository path matches one of the glob patterns (`**` spans folders, `*` stays in one)."""
    return any(PurePosixPath(path).full_match(pattern) for pattern in patterns)


def lanes_touched(files: frozenset[str], lanes: Sequence[Lane]) -> tuple[Lane, ...]:
    return tuple(lane for lane in lanes if any(touches(path, lane.paths) for path in files))


def current_pre(entry: Queued) -> PreCheck | None:
    """The entry's pre-check if it judged the change's current head; a verdict for an older head counts as none."""
    return entry.pre if entry.pre is not None and entry.pre.head == entry.change.head else None


def pre_green(entry: Queued) -> bool:
    pre = current_pre(entry)
    return pre is not None and pre.green


def pre_red(entry: Queued) -> bool:
    pre = current_pre(entry)
    return pre is not None and not pre.green


def failure_risk(touched: Sequence[Lane], red_before: bool, policy: BatchPolicy) -> float:
    """Estimated chance that a change breaks the batch it joins: the riskiest lane it touches, plus a penalty when an
    earlier head of it was red. A larger penalty made nearly every batch one or two changes long, because most queued
    changes had been red once and had since passed a fresh pre-check after their fix."""
    lane_risk = max([policy.base_risk, *(lane.risk for lane in touched)])
    penalty = policy.red_penalty if red_before else 0.0
    return min(1.0, lane_risk + penalty)


def batch_end(risks: Sequence[float], start: int, policy: BatchPolicy) -> int:
    """The end of the batch that starts at `start`: changes join while the batch's estimated chance to pass stays at
    `target_pass` or above, so low-risk batches run long and risky ones short. At least one change, at most
    `max_size`."""
    end, passing = start, 1.0
    while end < len(risks) and end - start < policy.max_size:
        passing *= 1.0 - risks[end]
        if passing < policy.target_pass and end > start:
            break
        end += 1
    return end


def batch_bounds(risks: Sequence[float], depth: int, policy: BatchPolicy) -> list[tuple[int, int]]:
    """Start and end of up to `depth` consecutive batches, each built on the one before. `risks` follows the final
    batching order, stacked children included (`with_stacked_children`)."""
    bounds: list[tuple[int, int]] = []
    cursor = 0
    while len(bounds) < depth and cursor < len(risks):
        end = batch_end(risks, cursor, policy)
        bounds.append((cursor, end))
        cursor = end
    return bounds


def slowest_seconds(touched: Sequence[Lane]) -> int:
    return max([0, *(lane.seconds for lane in touched)])


def candidate_key(entry: Queued, lanes: Sequence[Lane], policy: BatchPolicy) -> tuple[bool, int, int]:
    """Priority changes first; then changes whose slowest lane is fastest, so quick batches land while slow ones
    build; then the freshest green pre-check, since greens checked far behind main broke most batches they joined."""
    pre = current_pre(entry)
    behind = pre.behind if pre is not None and pre.green else policy.stale_commits
    return (not entry.change.first, slowest_seconds(lanes_touched(entry.change.files, lanes)), behind)


def select_candidates(
    queued: Sequence[Queued], window: int, lanes: Sequence[Lane], policy: BatchPolicy
) -> list[Queued]:
    """Candidates while main is green or unjudged. Priority changes go unless their pre-check is red, even unchecked
    and red before: one is usually the fix main waits for, and it sat out whenever a green change waited. Then
    changes with a green pre-check. Unchecked changes fill the window only while no green one waits: unchecked
    fillers broke batches of pre-checked greens, while a queue with no green change would otherwise sit idle behind
    the pre-check backlog. Other changes that were red before wait for their own green pre-check; owned changes never
    join."""
    open_entries = [entry for entry in queued if not entry.owned]
    priority = [entry for entry in open_entries if entry.change.first and not pre_red(entry)]
    rest = [entry for entry in open_entries if not entry.change.first]
    green = [entry for entry in rest if pre_green(entry)]
    unchecked = [entry for entry in rest if current_pre(entry) is None and not entry.red_before]
    chosen = priority + (green or unchecked[: max(0, window - len(priority))])
    return sorted(chosen, key=lambda entry: candidate_key(entry, lanes, policy))


def select_on_red_main(queued: Sequence[Queued]) -> list[Queued]:
    """Candidates while main is red: every batch on a red main is red, so only priority changes, which may be the fix,
    are checked. One whose own pre-check is red cannot be the fix."""
    return [entry for entry in queued if entry.change.first and not entry.owned and not pre_red(entry)]


def with_stacked_children(eligible: Sequence[Change], stack: Sequence[Queued], target: str) -> list[Change]:
    """Each candidate followed by its queued stacked descendants, depth first, so a deep stack lands in one batch
    instead of one generation per cycle. A child rides only with a green pre-check of its own: a child that never had
    one broke most of the red batches it rode in and escaped every bisection, since bisection drops a child whose
    parent went to the other half. A fork's branch name says nothing about stacking (a fork's `main` is not ours), so
    forks are neither parents nor children, and nothing based on `target` is anyone's child."""
    children: dict[str, list[Change]] = {}
    for entry in stack:
        child = entry.change
        if pre_green(entry) and not entry.owned and not child.fork and child.base != target:
            children.setdefault(child.base, []).append(child)
    ordered: list[Change] = []
    seen: set[int] = set()
    pending = list(reversed(eligible))
    while pending:
        change = pending.pop()
        if change.number in seen:
            continue
        seen.add(change.number)
        ordered.append(change)
        if not change.fork:
            pending.extend(reversed(children.get(change.branch, [])))
    return ordered
