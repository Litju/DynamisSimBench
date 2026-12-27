"""Test-only sealed squat execution fixtures for the RES-569 canonical slice.

The builder lives in :mod:`tools.sealed_squat_fixture` so the browser gate can create the same
fixture workspace without importing the test package.
"""

from __future__ import annotations

from tools.sealed_squat_fixture import (
    DURATION_S,
    ROWS,
    RUN_ID,
    SAMPLE_PERIOD_S,
    TIMESTEP_S,
    _parquet_bytes,
    _series_values,
    build_execution,
)

__all__ = [
    "DURATION_S",
    "ROWS",
    "RUN_ID",
    "SAMPLE_PERIOD_S",
    "TIMESTEP_S",
    "_parquet_bytes",
    "_series_values",
    "build_execution",
]
