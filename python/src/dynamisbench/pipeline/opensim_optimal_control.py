"""Native-to-canonical slice and adapter facade for OpenSim Moco optimal-control runs.

Engine-free. Reads the optimal-control worker's sealed native record and trajectory,
maps them to the benchmark's canonical quantities, independently re-runs the
multiple-shooting Pontryagin oracle, RK4 control re-integration, objective quadrature,
dynamics-defect recomputation, mesh gate and bounds check from the sealed data, evaluates
the benchmark metrics and shapes the worker gates as bounded producer annotations.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any, Final

from dynamisbench.adapters.opensim.optimal_control import (
    analytic,
    case,
    contract,
    fixture,
    native_descriptors,
    pins,
)
from dynamisbench.domain.spec.quantities import QuantityDefinition
from dynamisbench.evaluation.records import (
    MetricResult,
    VerificationCheck,
    evaluate_metrics_for_quantity,
)
from dynamisbench.execution.contracts import WorkerAdapterIdentity
from dynamisbench.normalization.canonical import (
    GRID_TOLERANCE_S,
    CanonicalColumn,
    CanonicalMapping,
    CanonicalSeries,
    NormalizationConstants,
    NormalizationError,
    canonical_parquet_bytes,
    check_time_grid,
    read_canonical_parquet,
    read_native_columns,
)

__all__ = [
    "ADAPTER_ID",
    "ADAPTER_VERSION",
    "CANONICAL_SLICE_CLAIM",
    "ENVIRONMENT_SEMANTIC_DIGESTS",
    "ENVIRONMENT_VERSION",
    "FACTOR_DISPLAY",
    "FACTOR_DOMAINS",
    "LIMITATIONS",
    "PUBLISHED_QUANTITY_IDS",
    "REALIZATION_ID",
    "REALIZATION_VERSION",
    "REPORTS_SOLVER_PROGRESS",
    "STUDY_PRESETS",
    "TIMEOUT_SECONDS",
    "WORKER_ARGUMENTS",
    "adapter_checks",
    "adapter_identity",
    "build_profile",
    "canonical_catalogue",
    "canonical_mappings",
    "canonical_quantities",
    "catalogue_factors",
    "configuration_from_values",
    "environment_id_for",
    "factor_case",
    "factor_case_values",
    "factor_choices",
    "metric_results",
    "native_descriptor",
    "native_policy",
    "normalize",
    "normalize_and_verify",
    "pinned_problem_statement",
    "platform_tag",
    "supports_realization",
    "verify_oracles",
    "verify_time_grid",
]

ADAPTER_ID: Final = pins.ADAPTER_ID
ADAPTER_VERSION: Final = pins.ADAPTER_VERSION
WORKER_ARGUMENTS: Final = (
    "-I",
    "-m",
    "dynamisbench.adapters.opensim.optimal_control.worker",
)
TIMEOUT_SECONDS: Final = 420.0
FACTOR_DOMAINS: Final = pins.FACTOR_DOMAINS
REALIZATION_ID: Final = pins.REALIZATION_ID
REALIZATION_VERSION: Final = pins.REALIZATION_VERSION
ENVIRONMENT_VERSION: Final = pins.ENVIRONMENT_VERSION
ENVIRONMENT_SEMANTIC_DIGESTS: Final = pins.ENVIRONMENT_SEMANTIC_DIGESTS
REPORTS_SOLVER_PROGRESS: Final = True
platform_tag = pins.platform_tag
environment_id_for = pins.environment_id_for
factor_case = case.factor_case
configuration_from_values = case.configuration_from_values

FACTOR_DISPLAY: Final[dict[str, str]] = {
    "f.opensim.oc-task": "unitless",
    "f.opensim.oc-control-bound": "unitless",
    "f.opensim.oc-mesh-intervals": "unitless",
    "f.opensim.oc-max-iterations": "unitless",
}
STUDY_PRESETS: Final[dict[str, dict[str, float]]] = {
    name: dict(values) for name, values in fixture.TASK_PRESETS.items()
}
PUBLISHED_QUANTITY_IDS: Final = case.PUBLISHED_QUANTITY_IDS

CANONICAL_SLICE_CLAIM: Final = (
    "Numerical native-to-canonical slice of one synthetic OpenSim 4.6 Moco optimal-control "
    "realization: optimized states, normalized controls, generalized torques, tracking "
    "reference, independent Pontryagin oracle states/controls, per-sample dynamics defect "
    "and independently recomputed objective, quadrature, mesh, RK4 feasibility and bound "
    "verification. Not human motion, not a controller, not measured data and not clinical "
    "or empirical validation."
)

LIMITATIONS: Final = tuple(str(item) for item in fixture.problem_object()["limitations"])

_APPLICABILITY: Final = (
    "one synthetic OpenSim Moco swing-leg optimal-control run; prediction or tracking "
    "problem statement"
)

_FIELD_BY_PARAMETER: Final = {
    "task": "task_value",
    "control-bound": "control_bound",
    "mesh-intervals": "mesh_intervals",
    "max-iterations": "max_iterations",
}


def supports_realization(identifier: str, version: str) -> bool:
    """Whether a reviewed executable adapter exists for this exact realization identity."""
    return identifier == pins.REALIZATION_ID and version == pins.REALIZATION_VERSION


def adapter_identity(
    implementation_digest: str | None, *, engine_version: str | None = None
) -> WorkerAdapterIdentity:
    """The optimal-control adapter identity a selected worker environment offers."""
    return WorkerAdapterIdentity(
        adapter_id=pins.ADAPTER_ID,
        adapter_version=pins.ADAPTER_VERSION,
        engine=contract.ENGINE,
        engine_version=engine_version or contract.ENGINE_VERSION,
        capabilities=pins.CAPABILITIES,
        implementation_digest=implementation_digest,
    )


def native_policy() -> Any:
    return native_descriptors.OPENSIM_OC_POLICY


def native_descriptor(configuration: Mapping[str, float] | None = None) -> Any:
    if configuration is None:
        mesh = fixture.MESH_INTERVALS_NOMINAL
    else:
        raw = configuration.get("f.opensim.oc-mesh-intervals", fixture.MESH_INTERVALS_NOMINAL)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise NormalizationError("the configured mesh factor is not numeric")
        value = float(raw)
        if value not in (20.0, 40.0):
            raise NormalizationError("the configured mesh factor is not 20 or 40")
        mesh = int(value)
    return native_descriptors.descriptor_for(mesh)


def build_profile(
    platform_tag: str,
    *,
    identity: Mapping[str, Any],
    values: Mapping[str, float] | None = None,
) -> Any:
    from dynamisbench.adapters.opensim.optimal_control.protected_profile import (
        build_protected_optimal_control_profile,
    )

    return build_protected_optimal_control_profile(
        platform_tag,
        adapter_implementation_digest=str(identity["implementation_digest"]),
        engine_version=str(identity["engine_version"]),
        python_version=str(identity["python_version"]),
        factors=values,
    )


def factor_choices(factor_id: str) -> tuple[float, ...]:
    if factor_id == "f.opensim.oc-task":
        return (0.0, 1.0)
    if factor_id == "f.opensim.oc-mesh-intervals":
        return (20.0, 40.0)
    return ()


def catalogue_factors() -> list[dict[str, Any]]:
    """The qualified factor domains as the study catalogue presents them."""
    return [
        {
            "factor_id": domain.factor_id,
            "label": domain.label,
            "quantity_id": domain.quantity_id,
            "unit": domain.unit,
            "lower": domain.lower,
            "upper": domain.upper,
            "nominal": domain.nominal,
            "display": FACTOR_DISPLAY.get(domain.factor_id, "unitless"),
            "choices": list(factor_choices(domain.factor_id)),
        }
        for domain in pins.FACTOR_DOMAINS
    ]


def pinned_problem_statement() -> dict[str, Any]:
    """Return the pinned optimal-control problem statement admitted by the adapter contract."""
    try:
        parsed = json.loads(contract.problem_bytes())
    except (ValueError, UnicodeDecodeError) as error:
        raise NormalizationError("the pinned optimal-control problem asset is not JSON") from error
    if not isinstance(parsed, dict):
        raise NormalizationError("the pinned optimal-control problem asset is not a JSON object")
    if parsed != fixture.problem_object():
        raise NormalizationError(
            "the pinned optimal-control problem asset is not the declared problem"
        )
    return parsed


def canonical_quantities() -> dict[str, QuantityDefinition]:
    benchmark = case.benchmark_release()
    return {
        str(quantity.quantity_id): quantity
        for quantity in benchmark.quantities
        if str(quantity.quantity_id) in PUBLISHED_QUANTITY_IDS
    }


def canonical_mappings() -> dict[str, CanonicalMapping]:
    """Derive the versioned canonical mappings from the accepted realization definition."""
    quantities = canonical_quantities()
    realization = case.realization_definition()
    mappings: dict[str, CanonicalMapping] = {}
    for item in realization.quantity_mappings:
        quantity_id = str(item.quantity)
        if quantity_id not in PUBLISHED_QUANTITY_IDS:
            continue
        quantity = quantities.get(quantity_id)
        if quantity is None:
            raise NormalizationError(
                f"{quantity_id!r} is not declared by the optimal-control release"
            )
        transform = item.transform
        if transform is None:
            raise NormalizationError(f"{quantity_id!r} declares no versioned transform")
        mappings[quantity_id] = CanonicalMapping(
            quantity_id=quantity_id,
            quantity_version=quantity.version,
            source=item.source,
            transform_name=transform.name,
            transform_version=transform.version,
            unit=quantity.unit.expression,
            frame_id=quantity.frame.frame_id,
            sign_convention=quantity.sign_convention.positive_direction,
            sampling_kind=quantity.sampling.kind.value,
            time_basis=quantity.time_basis.kind.value,
        )
    missing = sorted(set(PUBLISHED_QUANTITY_IDS) - set(mappings))
    if missing:
        raise NormalizationError(
            f"the optimal-control realization lacks canonical mappings {missing}"
        )
    return mappings


def factor_case_values(record: Mapping[str, Any]) -> dict[str, float]:
    """Return the declared factor-id configuration from the native record, validated."""
    configuration = record.get("configuration")
    if not isinstance(configuration, Mapping):
        raise NormalizationError("the native record has no configuration object")
    values: dict[str, float] = {}
    for domain in pins.FACTOR_DOMAINS:
        field = _FIELD_BY_PARAMETER.get(domain.parameter)
        if field is None or field not in configuration:
            raise NormalizationError(f"the native record lacks configuration field {field!r}")
        value = configuration[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise NormalizationError(f"the native configuration field {field!r} is not numeric")
        values[domain.factor_id] = float(value)
    try:
        configured = case.configuration_from_values(values)
    except pins.OpenSimAuthorityError as error:
        raise NormalizationError(str(error)) from error
    if record.get("task") != configured.task_name:
        raise NormalizationError("the native record task name does not match its configuration")
    return values


def _normalization_constants(
    record: Mapping[str, Any],
) -> tuple[NormalizationConstants, case.OpenSimOptimalControlConfiguration]:
    if record.get("schema") != native_descriptors.RECORD_SCHEMA:
        raise NormalizationError("the native record has another schema")
    if record.get("completed") is not True or record.get("failure") not in ("", None):
        raise NormalizationError("the native record is incomplete or reports a failure")
    values = factor_case_values(record)
    configured = case.configuration_from_values(values)
    if configured.task_name != record.get("task"):
        raise NormalizationError("the native record task is not the configured task")
    try:
        spacing = float(record["sample_spacing_s"])
        duration = float(record["duration_s"])
        rows = int(record["rows"])
    except (KeyError, TypeError, ValueError) as error:
        raise NormalizationError("the native record lacks its time-grid constants") from error
    expected_spacing = fixture.DURATION_S / (2 * configured.mesh_intervals)
    if abs(spacing - expected_spacing) > GRID_TOLERANCE_S:
        raise NormalizationError("the native record sample spacing is not the declared grid")
    if abs(duration - fixture.DURATION_S) > GRID_TOLERANCE_S:
        raise NormalizationError("the native record duration is not the declared 0.6 s horizon")
    if rows != configured.rows:
        raise NormalizationError("the native record row count is not 2N+1")
    if record.get("progress_mode") not in {"live-subinterpreter", "post-solve-fallback"}:
        raise NormalizationError("the native record progress mode is not admitted")
    return (
        NormalizationConstants(sample_period_s=spacing, duration_s=duration),
        configured,
    )


def _record_source(record: Mapping[str, Any], source: str) -> float:
    current: Any = record
    for part in source.split("."):
        if part == "record":
            continue
        if not isinstance(current, Mapping) or part not in current:
            raise NormalizationError(f"the native record has no source field {source!r}")
        current = current[part]
    if isinstance(current, bool) or not isinstance(current, (int, float)):
        raise NormalizationError(f"the native record source {source!r} is not numeric")
    number = float(current)
    if not math.isfinite(number):
        raise NormalizationError(f"the native record source {source!r} is not finite")
    return number


def _apply_transform(name: str, values: tuple[float, ...]) -> tuple[float, ...]:
    if name == "identity":
        return values
    raise NormalizationError(f"transform {name!r} is not supported by the optimal-control slice")


def normalize(record: Mapping[str, Any], samples_bytes: bytes) -> CanonicalSeries:
    """Map the sealed native samples and record scalars to canonical quantities."""
    constants, _configured = _normalization_constants(record)
    mappings = canonical_mappings()
    native_sources = tuple(
        mapping.source for mapping in mappings.values() if not mapping.source.startswith("record.")
    )
    if len(set(native_sources)) != len(native_sources):
        raise NormalizationError("two canonical quantities map the same native column")
    native = read_native_columns(samples_bytes, columns=("t", *native_sources))
    check_time_grid(native.t, constants.sample_period_s, constants.duration_s)
    if native.rows != int(record["rows"]):
        raise NormalizationError("the native table row count is not the record row count")
    columns: list[CanonicalColumn] = []
    for quantity_id in PUBLISHED_QUANTITY_IDS:
        mapping = mappings[quantity_id]
        if mapping.source.startswith("record."):
            value = _record_source(record, mapping.source)
            raw = tuple(value for _ in range(native.rows))
        else:
            if mapping.source not in native.columns:
                raise NormalizationError(
                    f"the native table has no source column {mapping.source!r}"
                )
            raw = native.columns[mapping.source]
            if len(raw) != native.rows or any(not math.isfinite(value) for value in raw):
                raise NormalizationError("a native source column is incomplete or non-finite")
        columns.append(
            CanonicalColumn(
                name=mapping.quantity_id,
                quantity_id=mapping.quantity_id,
                quantity_version=mapping.quantity_version,
                unit=mapping.unit,
                frame_id=mapping.frame_id,
                sign_convention=mapping.sign_convention,
                sampling_kind=mapping.sampling_kind,
                time_basis=mapping.time_basis,
                transform=f"{mapping.transform_name}@{mapping.transform_version}",
                source=mapping.source,
                values=_apply_transform(mapping.transform_name, raw),
            )
        )
    return CanonicalSeries(t=native.t, columns=tuple(columns))


def verify_time_grid(series: CanonicalSeries, record: Mapping[str, Any]) -> VerificationCheck:
    """Check that the canonical time base is exactly the declared finest output grid."""
    base: dict[str, Any] = {
        "check_id": "time-grid",
        "category": "integrity",
        "label": "Exact finest Hermite-Simpson output grid",
        "method": (
            "t_k = k x (0.6 s / (2 N)) from 0 through the last sample instant 0.6 s of the "
            "declared finest-mesh output grid"
        ),
        "tolerance": GRID_TOLERANCE_S,
        "unit": "s",
        "applicability": _APPLICABILITY,
        "capability": "trajectory_optimization",
    }
    try:
        constants, configured = _normalization_constants(record)
    except NormalizationError as error:
        return VerificationCheck(**base, value=None, status="fail", detail=str(error)[:240])
    deviations = [
        abs(value - index * constants.sample_period_s) for index, value in enumerate(series.t)
    ]
    deviation = max(deviations) if deviations else None
    passed = (
        deviation is not None
        and deviation <= GRID_TOLERANCE_S
        and len(series.t) == configured.rows
        and abs(series.t[-1] - fixture.DURATION_S) <= GRID_TOLERANCE_S
    )
    return VerificationCheck(
        **base,
        value=deviation,
        status="pass" if passed else "fail",
        detail="" if passed else "the canonical time base is off the declared finest output grid",
    )


def _make_check(
    check_id: str,
    category: str,
    label: str,
    method: str,
    tolerance: float,
    unit: str,
    value: float | None,
    passed: bool,
    detail: str,
) -> VerificationCheck:
    return VerificationCheck(
        check_id=check_id,
        category=category,
        label=label,
        method=method,
        value=value,
        tolerance=tolerance,
        unit=unit,
        status="pass" if passed else "fail",
        detail=detail[:240],
        applicability=_APPLICABILITY,
        capability="trajectory_optimization",
    )


def _canonical_sign_check(
    series: CanonicalSeries, record: Mapping[str, Any], samples_bytes: bytes
) -> VerificationCheck:
    base = (
        "canonical-sign-oracle",
        "normalization",
        "Canonical channels against native columns and record scalars",
        "largest absolute difference between every canonical channel and its sealed native "
        "source column or record scalar under the declared identity transform",
        1e-12,
        "1",
    )
    mappings = canonical_mappings()
    native_sources = tuple(
        mapping.source for mapping in mappings.values() if not mapping.source.startswith("record.")
    )
    try:
        native = read_native_columns(samples_bytes, columns=("t", *native_sources))
    except NormalizationError as error:
        return _make_check(*base, None, False, str(error))
    if any(
        abs(left - right) > GRID_TOLERANCE_S for left, right in zip(native.t, series.t, strict=True)
    ):
        return _make_check(*base, None, False, "the native time base does not align")
    worst = 0.0
    for quantity_id in PUBLISHED_QUANTITY_IDS:
        mapping = mappings[quantity_id]
        if mapping.source.startswith("record."):
            try:
                value = _record_source(record, mapping.source)
            except NormalizationError as error:
                return _make_check(*base, None, False, str(error))
            expected = tuple(value for _ in range(native.rows))
        else:
            expected = native.columns[mapping.source]
        canonical = series.values(quantity_id)
        if len(canonical) != len(expected):
            return _make_check(*base, None, False, "different row counts")
        worst = max(
            worst,
            max((abs(a - b) for a, b in zip(canonical, expected, strict=True)), default=0.0),
        )
    passed = math.isfinite(worst) and worst <= 1e-12
    return _make_check(
        *base,
        worst,
        passed,
        f"{len(series.t)} samples checked over {len(PUBLISHED_QUANTITY_IDS)} channels",
    )


_ORACLE_COLUMNS: Final = (
    "t",
    "state.hip_angle",
    "state.knee_angle",
    "state.hip_speed",
    "state.knee_speed",
    "control.tau_hip",
    "control.tau_knee",
    "oracle.hip_angle",
    "oracle.knee_angle",
    "oracle.hip_speed",
    "oracle.knee_speed",
    "oracle.control.tau_hip",
    "oracle.control.tau_knee",
    "dynamics_defect.value_max",
    "dynamics_defect.speed_max",
)


_UNIT_RAD: Final = "rad"
_UNIT_RAD_S: Final = "rad/s"
_UNIT_ONE: Final = "1"
_UNIT_MIXED_BOUNDS: Final = "mixed (rad, rad/s, 1)"
_UNIT_MIXED_ORACLE_COLUMNS: Final = "mixed (rad, rad/s, 1)"
_UNIT_MIXED_DEFECT: Final = "mixed (rad, rad/s)"

_METHOD_STATE_VALUE: Final = (
    "compare sealed hip/knee angle columns with the re-run oracle at the sealed times; "
    "absolute error in radians (rad)"
)
_METHOD_STATE_SPEED: Final = (
    "compare sealed hip/knee speed columns with the re-run oracle at the sealed times; "
    "absolute error in radians per second (rad/s)"
)
_METHOD_ORACLE_COLUMNS: Final = (
    "largest absolute difference between sealed oracle state/control columns and the "
    "re-run oracle at the sealed times; mixed units: hip/knee angles in rad, hip/knee "
    "speeds in rad/s, normalized controls in 1; the maximum is taken across the three "
    "unit classes"
)
_METHOD_BOUNDS: Final = (
    "recompute the largest initial/terminal endpoint, state-bound and normalized-control "
    "bound violation from the sealed trajectory; mixed units: endpoint and state angle "
    "violations in rad, endpoint and state speed violations in rad/s, normalized-control "
    "bound violations in 1; the maximum is taken across the three unit classes"
)
_METHOD_DYNAMICS_COMPARE: Final = (
    "recompute one-interval RK4 dynamics defect from sealed states and controls and compare "
    "with the sealed per-sample defect columns; mixed units: angle value defect in rad, "
    "speed defect in rad/s; the maximum absolute difference is taken across both unit classes"
)
_METHOD_DYNAMICS_MAGNITUDE: Final = (
    "compare the recomputed sealed-trajectory local dynamics defect against limits derived "
    "from the independent oracle trajectory's cubic Hermite-Simpson midpoint defect over "
    "mesh intervals H = 0.6 s / N (theoretical local defect O(H^4) for angle values in rad "
    "and speeds in rad/s; limit = 4 x oracle defect); the reported value is the "
    "dimensionless maximum of value/limit and speed/limit"
)


def _failed_oracle_checks(detail: str) -> tuple[VerificationCheck, ...]:
    definitions = (
        (
            "objective-oracle",
            "oracle",
            "Objective error against independent oracle",
            1e-3,
            _UNIT_ONE,
            "independent sealed-data verification",
        ),
        (
            "state-value-oracle",
            "oracle",
            "State angle error against independent oracle",
            2e-3,
            _UNIT_RAD,
            _METHOD_STATE_VALUE,
        ),
        (
            "state-speed-oracle",
            "oracle",
            "State speed error against independent oracle",
            2e-2,
            _UNIT_RAD_S,
            _METHOD_STATE_SPEED,
        ),
        (
            "control-oracle",
            "oracle",
            "Control error against independent oracle",
            1e-2,
            _UNIT_ONE,
            "independent sealed-data verification",
        ),
        (
            "oracle-columns",
            "oracle",
            "Sealed oracle columns against re-run oracle",
            1e-6,
            _UNIT_MIXED_ORACLE_COLUMNS,
            _METHOD_ORACLE_COLUMNS,
        ),
        (
            "bounds",
            "bounds",
            "Endpoint, state and control bound violation",
            1e-6,
            _UNIT_MIXED_BOUNDS,
            _METHOD_BOUNDS,
        ),
        (
            "rk4-reintegration",
            "feasibility",
            "Independent RK4 endpoint re-integration",
            1.0,
            _UNIT_ONE,
            "independent sealed-data verification",
        ),
        (
            "objective-quadrature",
            "objective",
            "Objective quadrature relative error",
            1e-4,
            _UNIT_ONE,
            "independent sealed-data verification",
        ),
        (
            "dynamics-defect",
            "dynamics",
            "Sealed dynamics defect against independent recomputation",
            1e-9,
            _UNIT_MIXED_DEFECT,
            _METHOD_DYNAMICS_COMPARE,
        ),
        (
            "dynamics-defect-magnitude",
            "dynamics",
            "Bounded dynamics-defect magnitude against the oracle-derived Hermite-Simpson limit",
            1.0,
            _UNIT_ONE,
            _METHOD_DYNAMICS_MAGNITUDE,
        ),
        (
            "mesh-convergence",
            "mesh",
            "Mesh objective convergence gate",
            1e-3,
            _UNIT_ONE,
            "independent sealed-data verification",
        ),
    )
    return tuple(
        _make_check(
            check_id,
            category,
            label,
            method,
            tolerance,
            unit,
            None,
            False,
            detail,
        )
        for check_id, category, label, tolerance, unit, method in definitions
    )


def verify_oracles(
    series: CanonicalSeries, record: Mapping[str, Any], samples_bytes: bytes
) -> tuple[VerificationCheck, ...]:
    """Run all independent checks from sealed data, never trusting worker summaries."""
    del series
    try:
        constants, configured = _normalization_constants(record)
        native = read_native_columns(samples_bytes, columns=_ORACLE_COLUMNS)
    except NormalizationError as error:
        return _failed_oracle_checks(str(error))
    try:
        check_time_grid(native.t, constants.sample_period_s, constants.duration_s)
    except NormalizationError as error:
        return _failed_oracle_checks(str(error))
    if native.rows != int(record["rows"]):
        return _failed_oracle_checks("the sealed native oracle columns are malformed")
    times = native.t
    states = tuple(
        (
            native.columns["state.hip_angle"][index],
            native.columns["state.knee_angle"][index],
            native.columns["state.hip_speed"][index],
            native.columns["state.knee_speed"][index],
        )
        for index in range(native.rows)
    )
    controls = tuple(
        (
            native.columns["control.tau_hip"][index],
            native.columns["control.tau_knee"][index],
        )
        for index in range(native.rows)
    )
    try:
        oracle = analytic.solve_oracle(configured.task, configured.control_bound)
        oracle_states, oracle_controls = oracle.evaluate(times)
        mesh_count = configured.mesh_intervals
        mesh_step = fixture.DURATION_S / mesh_count
        mesh_times = tuple(index * mesh_step for index in range(mesh_count + 1))
        midpoint_times = tuple((index + 0.5) * mesh_step for index in range(mesh_count))
        mesh_states, mesh_controls = oracle.evaluate(mesh_times)
        midpoint_states, _midpoint_controls = oracle.evaluate(midpoint_times)
        oracle_hermite_value, oracle_hermite_speed = analytic.hermite_simpson_midpoint_defect(
            mesh_times, mesh_states, mesh_controls, midpoint_states
        )
    except (analytic.OracleError, ValueError) as error:
        return _failed_oracle_checks(f"the independent oracle refused: {error}")
    safety = float(fixture.GATES["dynamics_defect_magnitude_safety_factor"])
    oracle_value_limit = safety * oracle_hermite_value
    oracle_speed_limit = safety * oracle_hermite_speed
    if (
        not math.isfinite(oracle_value_limit)
        or not math.isfinite(oracle_speed_limit)
        or oracle_value_limit <= 0.0
        or oracle_speed_limit <= 0.0
    ):
        return _failed_oracle_checks(
            "the oracle Hermite defect estimate is not positive and finite"
        )
    value_error = max(
        max(abs(state[0] - other[0]), abs(state[1] - other[1]))
        for state, other in zip(states, oracle_states, strict=True)
    )
    speed_error = max(
        max(abs(state[2] - other[2]), abs(state[3] - other[3]))
        for state, other in zip(states, oracle_states, strict=True)
    )
    control_gate = analytic.control_gate_result(controls, oracle_controls, configured.control_bound)
    oracle_column_error = 0.0
    for index in range(native.rows):
        oracle_column_error = max(
            oracle_column_error,
            abs(native.columns["oracle.hip_angle"][index] - oracle_states[index][0]),
            abs(native.columns["oracle.knee_angle"][index] - oracle_states[index][1]),
            abs(native.columns["oracle.hip_speed"][index] - oracle_states[index][2]),
            abs(native.columns["oracle.knee_speed"][index] - oracle_states[index][3]),
            abs(native.columns["oracle.control.tau_hip"][index] - oracle_controls[index][0]),
            abs(native.columns["oracle.control.tau_knee"][index] - oracle_controls[index][1]),
        )
    bound_violation = analytic.bound_violation(times, states, controls, configured.control_bound)
    final_state = analytic.reintegrate_controls(times, controls)
    rk4_value = max(
        abs(final_state[0] - fixture.TERMINAL_STATE[0]),
        abs(final_state[1] - fixture.TERMINAL_STATE[1]),
    )
    rk4_speed = max(
        abs(final_state[2] - fixture.TERMINAL_STATE[2]),
        abs(final_state[3] - fixture.TERMINAL_STATE[3]),
    )
    rk4_normalized = max(
        rk4_value / float(fixture.GATES["rk4_endpoint_value_max_rad"]),
        rk4_speed / float(fixture.GATES["rk4_endpoint_speed_max_rad_s"]),
    )
    levels = record.get("levels")
    objectives: list[float] = []
    if isinstance(levels, list) and len(levels) == 3:
        for level in levels:
            if isinstance(level, Mapping):
                value = level.get("objective")
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    objectives.append(float(value))
    if len(objectives) != 3 or any(not math.isfinite(value) for value in objectives):
        return _failed_oracle_checks("the sealed level objectives are missing or malformed")
    finest_objective = objectives[-1]
    relative_objective_error = abs(finest_objective - oracle.objective) / max(
        abs(oracle.objective), 1e-12
    )
    quadrature = analytic.quadrature_objective(times, states, controls, configured.task)
    quadrature_error = abs(quadrature.total - finest_objective) / max(abs(finest_objective), 1e-12)
    value_defects, speed_defects = analytic.local_dynamics_defect(times, states, controls)
    defect_error = max(
        max(
            abs(value_defects[index] - native.columns["dynamics_defect.value_max"][index])
            for index in range(native.rows)
        ),
        max(
            abs(speed_defects[index] - native.columns["dynamics_defect.speed_max"][index])
            for index in range(native.rows)
        ),
    )
    value_defect_max = max(value_defects) if value_defects else 0.0
    speed_defect_max = max(speed_defects) if speed_defects else 0.0
    defect_magnitude_ratio = max(
        value_defect_max / oracle_value_limit,
        speed_defect_max / oracle_speed_limit,
    )
    defect_magnitude_passed = (
        value_defect_max <= oracle_value_limit and speed_defect_max <= oracle_speed_limit
    )
    d_fine = abs(objectives[-1] - objectives[-2]) / max(abs(objectives[-1]), 1e-12)
    d_coarse = abs(objectives[-2] - objectives[-3]) / max(abs(objectives[-1]), 1e-12)
    mesh_passed = d_fine <= float(
        fixture.GATES["mesh_objective_change_relative_max"]
    ) and d_fine <= max(d_coarse, float(fixture.GATES["mesh_noise_floor_relative"]))
    value_limit = float(fixture.GATES["state_value_error_max_rad"])
    speed_limit = float(fixture.GATES["state_speed_error_max_rad_s"])
    control_limit = float(fixture.GATES["control_error_max"])
    bound_limit = float(fixture.GATES["bound_violation_max"])
    quadrature_limit = float(fixture.GATES["quadrature_objective_relative_max"])
    objective_limit = float(fixture.GATES["objective_error_relative_max"])
    mesh_limit = float(fixture.GATES["mesh_objective_change_relative_max"])
    return (
        _make_check(
            "objective-oracle",
            "oracle",
            "Finest objective error against the independently re-run oracle",
            "re-run the pure-Python multiple-shooting Pontryagin oracle from the sealed "
            "configuration and compare with the sealed finest-level objective",
            objective_limit,
            _UNIT_ONE,
            relative_objective_error,
            relative_objective_error <= objective_limit,
            f"oracle J={oracle.objective:.10g}, residual={oracle.shooting_residual_max:.2e}, "
            f"step-halving={oracle.step_halving_relative_change:.2e}",
        ),
        _make_check(
            "state-value-oracle",
            "oracle",
            "Maximum angle error against the independently re-run oracle",
            _METHOD_STATE_VALUE,
            value_limit,
            _UNIT_RAD,
            value_error,
            value_error <= value_limit,
            f"{native.rows} samples checked",
        ),
        _make_check(
            "state-speed-oracle",
            "oracle",
            "Maximum speed error against the independently re-run oracle",
            _METHOD_STATE_SPEED,
            speed_limit,
            _UNIT_RAD_S,
            speed_error,
            speed_error <= speed_limit,
            f"{native.rows} samples checked",
        ),
        _make_check(
            "control-oracle",
            "oracle",
            "Maximum control error against the independently re-run oracle away from switches",
            "compare sealed normalized controls with the re-run clipped oracle controls on "
            "samples away from saturated-bound switches",
            control_limit,
            _UNIT_ONE,
            float(control_gate["max_abs_error"]),
            bool(control_gate["passed"]),
            "; ".join(
                f"{item['actuator']}={item['compared']}/{item['total']} compared, "
                f"error={item['max_abs_error']:.3e}"
                for item in control_gate["actuators"]
            ),
        ),
        _make_check(
            "oracle-columns",
            "oracle",
            "Sealed oracle columns against the independently re-run oracle",
            _METHOD_ORACLE_COLUMNS,
            1e-6,
            _UNIT_MIXED_ORACLE_COLUMNS,
            oracle_column_error,
            oracle_column_error <= 1e-6,
            f"{native.rows} samples checked",
        ),
        _make_check(
            "bounds",
            "bounds",
            "Endpoint, state and control bounds from sealed states and controls",
            _METHOD_BOUNDS,
            bound_limit,
            _UNIT_MIXED_BOUNDS,
            bound_violation,
            bound_violation <= bound_limit,
            f"control bound {configured.control_bound:g}",
        ),
        _make_check(
            "rk4-reintegration",
            "feasibility",
            "Independent RK4 control re-integration reaches the terminal state",
            "re-integrate the sealed normalized controls from the declared initial state under "
            "the hand-derived dynamics and compare with the terminal state",
            1.0,
            _UNIT_ONE,
            rk4_normalized,
            rk4_value <= float(fixture.GATES["rk4_endpoint_value_max_rad"])
            and rk4_speed <= float(fixture.GATES["rk4_endpoint_speed_max_rad_s"]),
            f"value error {rk4_value:.3e} rad (bound 5e-3), speed error {rk4_speed:.3e} rad/s "
            "(bound 5e-2)",
        ),
        _make_check(
            "objective-quadrature",
            "objective",
            "Independent composite Simpson objective quadrature",
            "recompute the declared task objective by composite Simpson quadrature from sealed "
            "states, controls and reference and compare with the sealed finest objective",
            quadrature_limit,
            _UNIT_ONE,
            quadrature_error,
            quadrature_error <= quadrature_limit,
            f"quadrature total {quadrature.total:.10g}; effort {quadrature.effort:.10g}; "
            f"tracking {quadrature.tracking:.10g}",
        ),
        _make_check(
            "dynamics-defect",
            "dynamics",
            "Sealed per-sample dynamics defect against independent recomputation",
            _METHOD_DYNAMICS_COMPARE,
            1e-9,
            _UNIT_MIXED_DEFECT,
            defect_error,
            defect_error <= 1e-9,
            f"recomputed max value defect {value_defect_max:.3e} rad, speed defect "
            f"{speed_defect_max:.3e} rad/s",
        ),
        _make_check(
            "dynamics-defect-magnitude",
            "dynamics",
            "Bounded dynamics-defect magnitude against the oracle-derived Hermite-Simpson limit",
            _METHOD_DYNAMICS_MAGNITUDE,
            1.0,
            _UNIT_ONE,
            defect_magnitude_ratio,
            defect_magnitude_passed,
            f"value={value_defect_max:.6g} rad <= {oracle_value_limit:.6g} rad; "
            f"speed={speed_defect_max:.6g} rad/s <= {oracle_speed_limit:.6g} rad/s; "
            f"oracle Hermite {oracle_hermite_value:.6g} rad, {oracle_hermite_speed:.6g} rad/s; "
            f"safety={safety:g}",
        ),
        _make_check(
            "mesh-convergence",
            "mesh",
            "Mesh objective convergence gate from sealed level objectives",
            "recompute d_fine=|J(N)-J(N/2)|/J(N) and d_coarse=|J(N/2)-J(N/4)|/J(N) from the "
            "sealed level objectives and verify the declared convergence ordering",
            mesh_limit,
            _UNIT_ONE,
            d_fine,
            mesh_passed,
            f"d_coarse={d_coarse:.6g}, noise floor={fixture.GATES['mesh_noise_floor_relative']:g}",
        ),
    )


def _synchronization_oracle(
    series: CanonicalSeries, record: Mapping[str, Any]
) -> VerificationCheck:
    tolerance = GRID_TOLERANCE_S
    try:
        constants, _configured = _normalization_constants(record)
    except NormalizationError as error:
        return _make_check(
            "synchronization-oracle",
            "synchronization",
            "Finest output grid synchronization",
            "compare the sealed sample spacing with the declared finest-mesh grid",
            tolerance,
            "s",
            None,
            False,
            str(error),
        )
    deviations = [
        abs(value - index * constants.sample_period_s) for index, value in enumerate(series.t)
    ]
    worst = max(deviations) if deviations else 0.0
    return _make_check(
        "synchronization-oracle",
        "synchronization",
        "Finest output grid synchronization",
        "compare the sealed sample spacing with the declared finest-mesh grid",
        tolerance,
        "s",
        worst,
        worst <= tolerance,
        f"{len(series.t)} samples",
    )


def normalize_and_verify(
    record: Mapping[str, Any],
    samples_bytes: bytes,
    state_bytes: bytes | None,
) -> tuple[CanonicalSeries, bytes, tuple[VerificationCheck, ...]]:
    """Normalize the canonical quantities, produce canonical Parquet and run checks."""
    del state_bytes
    series = normalize(record, samples_bytes)
    canonical_bytes = canonical_parquet_bytes(series)
    try:
        roundtrip = read_canonical_parquet(canonical_bytes)
        equal = roundtrip == series
    except NormalizationError:
        equal = False
    roundtrip_check = VerificationCheck(
        check_id="canonical-roundtrip",
        category="integrity",
        label="Sealed canonical table reads back identically",
        method=(
            "the canonical Parquet written to the bundle, read back, equals the series in memory"
        ),
        value=0.0 if equal else 1.0,
        tolerance=0.0,
        unit="",
        status="pass" if equal else "fail",
        detail="",
        applicability=_APPLICABILITY,
        capability="trajectory_optimization",
    )
    checks = (
        verify_time_grid(series, record),
        roundtrip_check,
        _canonical_sign_check(series, record, samples_bytes),
        *verify_oracles(series, record, samples_bytes),
        _synchronization_oracle(series, record),
    )
    return series, canonical_bytes, checks


def adapter_checks(record: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    """Shape the worker's predeclared gates as bounded producer annotations."""
    raw = record.get("gates")
    if not isinstance(raw, list):
        raise NormalizationError("the native record gates are not a list")
    checks: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            raise NormalizationError("a native record gate is not an object")
        criterion_id = str(entry.get("criterion_id", ""))
        if not criterion_id:
            raise NormalizationError("a native record gate has no criterion id")
        value = entry.get("value")
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise NormalizationError("a native record gate value is not numeric")
            number = float(value)
            if not math.isfinite(number):
                raise NormalizationError("a native record gate value is non-finite")
        else:
            number = None
        raw_status = entry.get("status")
        status = (
            "pass" if raw_status == "pass" else "fail" if raw_status == "fail" else "not_evaluated"
        )
        threshold = entry.get("threshold")
        bound = (
            f"<= {float(threshold):g}"
            if isinstance(threshold, (int, float)) and not isinstance(threshold, bool)
            else ""
        )
        checks.append(
            {
                "criterion_id": criterion_id[:96],
                "group": str(entry.get("group", ""))[:96],
                "label": str(entry.get("label", ""))[:200],
                "unit": str(entry.get("unit", ""))[:64],
                "bound": bound[:96],
                "rationale": str(entry.get("detail", entry.get("label", "")))[:240],
                "value": number,
                "status": status,
            }
        )
    return tuple(checks)


def metric_results(series: CanonicalSeries) -> tuple[MetricResult, ...]:
    """Evaluate every benchmark metric declared for the canonical quantities."""
    benchmark = case.benchmark_release()
    by_id: dict[str, MetricResult] = {}
    for quantity in benchmark.quantities:
        quantity_id = str(quantity.quantity_id)
        if quantity_id not in {column.quantity_id for column in series.columns}:
            continue
        for result in evaluate_metrics_for_quantity(benchmark, series, quantity_id):
            by_id[result.metric_id] = result
    ordered = tuple(
        by_id[str(metric.metric_id)]
        for metric in benchmark.metrics
        if str(metric.metric_id) in by_id
    )
    if len(ordered) != len(benchmark.metrics):
        missing = [
            str(metric.metric_id)
            for metric in benchmark.metrics
            if str(metric.metric_id) not in by_id
        ]
        raise NormalizationError(f"the canonical series lacks metric quantities for {missing}")
    return ordered


def canonical_catalogue(
    series: CanonicalSeries,
    record: Mapping[str, Any],
    *,
    samples_sha256: str,
) -> dict[str, Any]:
    """Describe the canonical multi-column slice with explicit provenance metadata."""
    quantities = canonical_quantities()
    mappings = canonical_mappings()
    constants, configured = _normalization_constants(record)
    return {
        "schema": "dynamisbench.canonical-catalogue/1",
        "quantities": [
            quantities[quantity_id].model_dump(mode="json")
            for quantity_id in PUBLISHED_QUANTITY_IDS
        ],
        "mappings": [
            {
                "quantity_id": mapping.quantity_id,
                "quantity_version": mapping.quantity_version,
                "source": mapping.source,
                "transform": f"{mapping.transform_name}@{mapping.transform_version}",
                "unit": mapping.unit,
                "frame_id": mapping.frame_id,
                "sign_convention": mapping.sign_convention,
                "sampling_kind": mapping.sampling_kind,
                "time_basis": mapping.time_basis,
            }
            for mapping in (mappings[quantity_id] for quantity_id in PUBLISHED_QUANTITY_IDS)
        ],
        "columns": [
            {
                "name": column.name,
                "quantity_id": column.quantity_id,
                "quantity_version": column.quantity_version,
                "unit": column.unit,
                "frame_id": column.frame_id,
                "sign_convention": column.sign_convention,
                "sampling_kind": column.sampling_kind,
                "time_basis": column.time_basis,
                "transform": column.transform,
                "source": column.source,
            }
            for column in series.columns
        ],
        "rows": len(series.t),
        "sample_period_s": constants.sample_period_s,
        "duration_s": constants.duration_s,
        "task": configured.task_name,
        "task_statement": configured.task_statement,
        "finest_mesh_intervals": configured.mesh_intervals,
        "control_bound": configured.control_bound,
        "max_iterations": configured.max_iterations,
        "native_samples_sha256": samples_sha256,
        "claim": CANONICAL_SLICE_CLAIM,
        "limitations": list(LIMITATIONS),
        "applicability": _APPLICABILITY,
        "calibration_vs_validation": (
            "calibration: declared identity on the authored synthetic fixture and declared "
            "problem statement; validation: numerical agreement with independent pure-Python "
            "dynamics, multiple-shooting oracle, RK4 and quadrature on this synthetic fixture "
            "only, not empirical validation against measured human data"
        ),
        "methods": dict(record.get("methods", {}))
        if isinstance(record.get("methods"), Mapping)
        else {},
        "solver": dict(record.get("solver", {}))
        if isinstance(record.get("solver"), Mapping)
        else {},
        "progress_mode": str(record.get("progress_mode", "")),
    }
