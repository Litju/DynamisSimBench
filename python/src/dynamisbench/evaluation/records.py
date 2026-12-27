"""Verification and assessment records for the first canonical evidence slice.

Verification checks recompute a fact from canonical and native data by an independent route;
assessment evaluates a predeclared benchmark metric over the canonical series. They are kept
apart: structural seal verification never depends on a scientific metric, and a numerical or
criterion result never implies the native execution succeeded or that the model is valid.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict

from dynamisbench.domain.spec.benchmark import BenchmarkRelease
from dynamisbench.domain.spec.metrics import AggregationMethod, ComparisonOperator, MetricDefinition
from dynamisbench.normalization.canonical import CanonicalSeries

__all__ = [
    "ASSESSMENT_SCHEMA",
    "VERIFICATION_SCHEMA",
    "CheckStatus",
    "MetricResult",
    "VerificationCheck",
    "aggregate",
    "compare",
    "evaluate_metrics",
    "evaluate_metrics_for_quantity",
    "trapezoid",
]

ASSESSMENT_SCHEMA: Final = "dynamisbench.assessment/1"
VERIFICATION_SCHEMA: Final = "dynamisbench.verification/1"

CheckStatus = Literal["pass", "fail", "inconclusive", "unsupported", "reported", "not_evaluated"]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class VerificationCheck(_Record):
    """One independent check: what was recomputed, how, against what, and with which status."""

    check_id: str
    category: str
    label: str
    method: str
    value: float | None = None
    tolerance: float | None = None
    unit: str
    status: CheckStatus
    detail: str = ""
    version: str = "1.0.0"
    applicability: str = "one synthetic squat run; canonical knee-flexion slice"
    capability: str = "forward_dynamics"


class MetricResult(_Record):
    """One benchmark metric evaluated on the canonical series, in declaration order."""

    metric_id: str
    label: str
    quantity_id: str
    aggregation: str
    value: float | None
    unit: str
    operator: str | None
    threshold: float | None
    status: CheckStatus
    description: str


def trapezoid(t: Sequence[float], values: Sequence[float]) -> float:
    """The trapezoid-rule integral of sampled values."""
    total = 0.0
    for index in range(1, len(t)):
        total += 0.5 * (values[index] + values[index - 1]) * (t[index] - t[index - 1])
    return total


def aggregate(method: AggregationMethod, values: Sequence[float]) -> float:
    """The statistic a metric declares, over the samples of its window."""
    if not values:
        raise ValueError("a metric window holds no samples")
    if method is AggregationMethod.MEAN:
        return math.fsum(values) / len(values)
    if method is AggregationMethod.MEDIAN:
        return float(statistics.median(values))
    if method is AggregationMethod.MINIMUM:
        return min(values)
    if method is AggregationMethod.MAXIMUM:
        return max(values)
    if method is AggregationMethod.STANDARD_DEVIATION:
        return float(statistics.pstdev(values))
    raise ValueError(f"unknown aggregation {method!r}")


def compare(operator: ComparisonOperator, value: float, threshold: float) -> bool:
    """Whether ``value`` meets a metric criterion."""
    return {
        ComparisonOperator.LESS: value < threshold,
        ComparisonOperator.LESS_OR_EQUAL: value <= threshold,
        ComparisonOperator.EQUAL: value == threshold,
        ComparisonOperator.NOT_EQUAL: value != threshold,
        ComparisonOperator.GREATER_OR_EQUAL: value >= threshold,
        ComparisonOperator.GREATER: value > threshold,
    }[operator]


def _metric(metric: MetricDefinition, series: CanonicalSeries, unit: str) -> MetricResult:
    quantity_id = str(metric.quantity)
    values = series.values(quantity_id)
    aggregation = metric.aggregation
    operator = metric.criterion.operator.value if metric.criterion else None
    threshold = metric.criterion.threshold if metric.criterion else None
    base: dict[str, Any] = {
        "metric_id": str(metric.metric_id),
        "label": metric.label,
        "quantity_id": quantity_id,
        "aggregation": aggregation.method.value if aggregation else "none",
        "unit": unit,
        "operator": operator,
        "threshold": threshold,
        "description": metric.description,
    }
    if aggregation is None:
        return MetricResult(**base, value=None, status="unsupported")
    selected = values
    if aggregation.window_start_s is not None and aggregation.window_end_s is not None:
        selected = tuple(
            value
            for time, value in zip(series.t, values, strict=True)
            if aggregation.window_start_s <= time <= aggregation.window_end_s
        )
    value = aggregate(aggregation.method, selected)
    if metric.criterion is None:
        return MetricResult(**base, value=value, status="reported")
    passed = compare(metric.criterion.operator, value, metric.criterion.threshold)
    return MetricResult(**base, value=value, status="pass" if passed else "fail")


def evaluate_metrics_for_quantity(
    benchmark: BenchmarkRelease, series: CanonicalSeries, quantity_id: str
) -> tuple[MetricResult, ...]:
    """Evaluate every metric the benchmark declares for one published quantity."""
    units = {
        str(quantity.quantity_id): quantity.unit.expression for quantity in benchmark.quantities
    }
    if quantity_id not in {column.quantity_id for column in series.columns}:
        return ()
    return tuple(
        _metric(metric, series, units.get(str(metric.quantity), ""))
        for metric in benchmark.metrics
        if str(metric.quantity) == quantity_id
    )


def evaluate_metrics(
    benchmark: BenchmarkRelease, series: CanonicalSeries
) -> tuple[MetricResult, ...]:
    """Evaluate every benchmark metric applicable to the neutral canonical series."""
    quantities = {column.quantity_id for column in series.columns}
    return tuple(
        metric
        for quantity_id in sorted(quantities)
        for metric in evaluate_metrics_for_quantity(benchmark, series, quantity_id)
    )
