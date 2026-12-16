"""Batch sizing, candidate order and stacked changes, from situations the queue met in production."""

from landq.core.batching import (
    batch_bounds,
    batch_end,
    failure_risk,
    lanes_touched,
    select_candidates,
    touches,
    with_stacked_children,
)
from landq.core.model import PreCheck, Queued
from tests.scenarios import (
    APP,
    LANES,
    POLICY,
    SERVICE,
    app_change,
    change,
    green,
    service_change,
    unchecked,
)


def risks_of(entries: list[Queued]) -> list[float]:
    return [failure_risk(lanes_touched(entry.change.files, LANES), entry.red_before, POLICY) for entry in entries]


def test_glob_patterns_span_folders_only_with_double_star():
    assert touches("service/a/b.py", ("service/**",))
    assert touches("README.md", ("*.md",))
    assert not touches("docs/guide.md", ("*.md",))
    assert touches("docs/guide.md", ("**/*.md",))


def test_a_change_touching_both_lanes_takes_the_riskier_lane():
    both = change(1, ("service/api.py", "app/View.swift"), "main", False)
    assert failure_risk(lanes_touched(both.files, LANES), False, POLICY) == APP.risk


def test_a_change_touching_no_lane_takes_the_base_risk():
    docs = change(1, ("docs/guide.md",), "main", False)
    assert failure_risk(lanes_touched(docs.files, LANES), False, POLICY) == POLICY.base_risk


def test_low_risk_changes_fill_a_batch_up_to_the_cap():
    """0.975^12 is still above 0.68, so twelve service changes go in one batch."""
    risks = [SERVICE.risk] * 20
    assert batch_end(risks, 0, POLICY) == 12


def test_app_changes_go_two_at_a_time():
    """0.85^2 = 0.72 passes the target and 0.85^3 = 0.61 does not."""
    assert batch_end([APP.risk] * 6, 0, POLICY) == 2


def test_a_risky_change_still_gets_a_batch_of_its_own():
    assert batch_end([0.9, 0.9], 0, POLICY) == 1


def test_red_before_changes_go_four_at_a_time():
    """A penalty of 0.15 for an earlier red made batches of one or two while most of the queue had been red once;
    0.05 keeps a fixed change in a batch of four."""
    entries = [Queued(service_change(n), PreCheck(True, 0), True, False) for n in range(10)]
    assert batch_end(risks_of(entries), 0, POLICY) == 4


def test_pipeline_bounds_follow_each_other():
    """The second batch is 0.975 * 0.85 * 0.85 = 0.70 and a fourth change would drop it to 0.60."""
    risks = [SERVICE.risk] * 13 + [APP.risk] * 3
    assert batch_bounds(risks, 3, POLICY) == [(0, 12), (12, 15), (15, 16)]


def test_priority_then_fast_lanes_then_freshest_green():
    first = Queued(change(9, ("app/Fix.swift",), "main", True), None, False, False)
    queue = [green(app_change(1), 0), green(service_change(2), 15), green(service_change(3), 1), first]
    chosen = select_candidates(queue, 8, LANES, POLICY)
    assert [entry.change.number for entry in chosen] == [9, 3, 2, 1]


def test_an_unchecked_priority_change_never_waits_behind_greens_but_a_red_one_does():
    """The fix main waits for went unbatched while greens waited, because unchecked changes only filled empty
    windows."""
    first = Queued(change(9, ("service/fix.py",), "main", True), None, True, False)
    red_first = Queued(change(8, ("service/fix.py",), "main", True), PreCheck(False, 0), False, False)
    queue = [green(service_change(1), 0), first, red_first]
    assert [entry.change.number for entry in select_candidates(queue, 8, LANES, POLICY)] == [9, 1]


def test_priority_changes_take_window_room_from_unchecked_fillers():
    first = Queued(change(9, ("service/fix.py",), "main", True), None, False, False)
    queue = [first, *(unchecked(service_change(n)) for n in range(1, 6))]
    assert [entry.change.number for entry in select_candidates(queue, 3, LANES, POLICY)] == [9, 1, 2]


def test_unchecked_changes_fill_only_while_no_green_waits():
    queue = [green(service_change(1), 0), unchecked(service_change(2))]
    assert [entry.change.number for entry in select_candidates(queue, 8, LANES, POLICY)] == [1]


def test_red_before_and_owned_changes_wait_for_their_own_green():
    queue = [
        Queued(service_change(1), None, red_before=True, owned=False),
        Queued(service_change(2), PreCheck(True, 0), red_before=False, owned=True),
        unchecked(service_change(3)),
    ]
    assert [entry.change.number for entry in select_candidates(queue, 8, LANES, POLICY)] == [3]


def test_unchecked_fillers_respect_the_window():
    queue = [unchecked(service_change(n)) for n in range(10)]
    assert len(select_candidates(queue, 4, LANES, POLICY)) == 4


def test_a_stacked_child_without_its_own_green_does_not_ride():
    """A child with no pre-check rode with its parent into 12 of 14 red batches and escaped every bisection."""
    parent = service_change(684)
    child = change(691, ("service/child.py",), parent.branch, False)
    assert with_stacked_children([parent], [unchecked(child)]) == [parent]
    red = Queued(child, PreCheck(False, 0), False, False)
    assert with_stacked_children([parent], [red]) == [parent]


def test_a_green_stack_rides_depth_first_behind_its_parent():
    parent, sibling = service_change(1), service_change(5)
    child = change(2, ("service/child.py",), parent.branch, False)
    grandchild = change(3, ("service/grandchild.py",), child.branch, False)
    stack = [green(grandchild, 0), green(child, 0)]
    assert [entry.number for entry in with_stacked_children([parent, sibling], stack)] == [1, 2, 3, 5]
