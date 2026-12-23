"""Explicit grid planning must reuse the existing study compiler."""

import json

import pytest

from dynamisbench.cli_support import CliInputError
from dynamisbench.sweep import grid_cases
from tests.test_cli_primitives import FIXTURE_ROOT, run_cli


def test_grid_is_order_independent() -> None:
    first = grid_cases(["f.load=1,2", "f.mass=70,80"])
    assert first == grid_cases(["f.mass=80,70", "f.load=2,1"])
    assert len(first) == 4


@pytest.mark.parametrize(
    "axes",
    [
        [],
        ["f.load=1,1.0"],
        ["f.load=inf"],
        ["f.load=NaN"],
        ["f.load=1", "f.load=2"],
        ["f.load=1,"],
        [f"f.axis{i}=1,2" for i in range(13)],
    ],
)
def test_invalid_grid_is_refused(axes: list[str]) -> None:
    with pytest.raises(CliInputError):
        grid_cases(axes)


def test_cli_sweep_uses_study_replicates_and_support() -> None:
    args = ["plan", "compile"]
    for kind in ("study", "benchmark", "realization", "sut", "environment"):
        args.extend([f"--{kind}", str(FIXTURE_ROOT / f"{kind}.json")])
    result = run_cli(*args, "--sweep", "f.m1.stiffness=0.9,1,1.1")
    assert result.returncode == 0, result.stderr
    runs = json.loads(result.stdout)["runs"]
    assert len(runs) == 6
    assert len({run["fingerprint"]["hex"] for run in runs}) == 3
    assert run_cli(*args, "--sweep", "f.m1.stiffness=5").returncode == 2
