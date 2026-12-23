"""Translate explicit CLI grids into ordinary compiler factor cases."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import product
from math import prod

from pydantic import ValidationError

from dynamisbench.cli_support import CliInputError
from dynamisbench.planning.factors import FactorCase, FactorValue

MAX_CASES = 4096


def grid_cases(axes: Sequence[str]) -> tuple[FactorCase, ...]:
    """Canonical ordering makes axis and level order irrelevant to case identity."""
    levels: dict[str, tuple[FactorValue, ...]] = {}
    for axis in axes:
        name, separator, raw = axis.partition("=")
        if not separator or not name or name in levels:
            raise CliInputError("provide each sweep factor once as FACTOR=V1,V2,...")
        if raw.count(",") >= MAX_CASES:
            raise CliInputError("sweep exceeds 4096 cases")
        try:
            values = tuple(sorted(float(token) for token in raw.split(",")))
            assignments = tuple(
                FactorValue.model_validate({"factor_id": name, "value": value}) for value in values
            )
        except (ValueError, ValidationError) as exc:
            raise CliInputError("invalid sweep factor or non-finite numeric level") from exc
        if len(set(values)) != len(values):
            raise CliInputError("a sweep factor has duplicate levels")
        levels[name] = assignments
        if prod(map(len, levels.values())) > MAX_CASES:
            raise CliInputError("sweep exceeds 4096 cases")
    if not levels:
        raise CliInputError("a sweep requires at least one factor")
    combinations = product(*(levels[key] for key in sorted(levels)))
    return tuple(
        FactorCase.model_validate({"case_id": f"grid-{index:04d}", "values": combination})
        for index, combination in enumerate(combinations, start=1)
    )
