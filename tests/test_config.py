"""Reading `.landq.toml` and turning it into the core's policies."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from landq.config import (
    batch_policy,
    blame_patterns,
    flake_policy,
    lanes,
    parse,
    settle_policy,
    title_rule,
    window_policy,
)
from landq.core.settle import named_files
from landq.core.titles import title_problem

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "landq.toml"
MINIMAL = """
[[lanes]]
name = "tests"
command = ["make", "test"]
paths = ["**"]
risk = 0.05
seconds = 300
"""


def test_the_example_reads_into_core_policies():
    config = parse(EXAMPLE.read_text())
    assert [lane.name for lane in lanes(config)] == ["service", "app"]
    assert batch_policy(config).target_pass == 0.68
    assert window_policy(config).maximum == 16
    assert settle_policy(config).max_infra_retries == 3
    service = config.lanes[0]
    assert flake_policy(service) is not None
    assert flake_policy(config.lanes[1]) is None
    report = "FAILED tests/test_api.py::test_get - boom\napp/Home.swift:3:1: error: x\n"
    assert named_files(report, blame_patterns(config)) == frozenset({"service/tests/test_api.py", "app/Home.swift"})


def test_a_single_lane_is_a_whole_configuration():
    config = parse(MINIMAL)
    assert config.queue.target == "main"
    assert config.labels.queue == "queue"
    assert title_rule(config) is None
    assert config.security.sensitive == [".github/workflows/**", ".landq.toml"]


def test_the_example_title_rule_wants_a_listed_scope_and_room_for_the_number():
    config = parse(EXAMPLE.read_text())
    rule = title_rule(config)
    assert rule is not None
    assert title_problem(12, "fix(service): retry the upload", rule) is None
    assert title_problem(12, "fix(engine): retry the upload", rule) is not None
    assert title_problem(12, "fix(service): " + "x" * 54, rule) is not None


@pytest.mark.parametrize(
    "broken",
    [
        "",  # no lane
        MINIMAL + "\n[[lanes]]\nname = 'tests'\ncommand = ['x']\npaths = ['a/**']\nrisk = 0.1\nseconds = 1\n",
        MINIMAL.replace("risk = 0.05", "risk = 1.5"),
        MINIMAL + "blame = [{ pattern = 'error in (\\\\S+)' }]\n",
        MINIMAL + "flake = { rerun_prefixes = ['tests/'] }\n",
        MINIMAL + "\n[window]\nminimum = 8\nmaximum = 4\n",
        MINIMAL + "\n[queue]\nmerge_method = 'fast-forward'\n",
        MINIMAL + "\n[queue]\nsurprise = true\n",
    ],
)
def test_a_bad_configuration_names_its_problem(broken: str):
    with pytest.raises(ValidationError):
        _ = parse(broken)
