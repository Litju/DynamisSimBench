"""Native-to-canonical research slice and adapter facade for the OpenSim realization.

Engine-free. Reads the OpenSim worker's sealed native tables, maps them to the benchmark's
canonical kinematic and residual quantities under the realization's declared versioned
transforms (identity and sign negation), verifies the mapped series against independent
relationships within the same native evidence, evaluates the benchmark metrics and shapes
the predeclared fit criteria as bounded producer annotations.

The independent checks are numerical consistency and declared-fixture agreement, not
validation against measured human motion or an empirical claim.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Final

from dynamisbench.adapters.opensim import (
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
    "factor_choices",
    "factor_case_values",
    "metric_results",
    "native_descriptor",
    "native_policy",
    "normalize",
    "normalize_and_verify",
    "platform_tag",
    "supports_realization",
    "verify_oracles",
    "verify_time_grid",
]

ADAPTER_ID: Final = pins.ADAPTER_ID
ADAPTER_VERSION: Final = pins.ADAPTER_VERSION
WORKER_ARGUMENTS: Final = ("-I", "-m", "dynamisbench.adapters.opensim.worker")
TIMEOUT_SECONDS: Final = 420.0
FACTOR_DOMAINS: Final = pins.FACTOR_DOMAINS
REALIZATION_ID: Final = pins.REALIZATION_ID
REALIZATION_VERSION: Final = pins.REALIZATION_VERSION
ENVIRONMENT_VERSION: Final = pins.ENVIRONMENT_VERSION
ENVIRONMENT_SEMANTIC_DIGESTS: Final = pins.ENVIRONMENT_SEMANTIC_DIGESTS
platform_tag = pins.platform_tag
environment_id_for = pins.environment_id_for
factor_case = case.factor_case
configuration_from_values = case.configuration_from_values

FACTOR_DISPLAY: Final[dict[str, str]] = {
    "f.opensim.ik-accuracy": "unitless",
    "f.opensim.hip-marker-weight": "unitless",
}
STUDY_PRESETS: Final[dict[str, dict[str, float]]] = {
    "nominal": {},
    "high-ik-accuracy": {"f.opensim.ik-accuracy": 0.001},
    "low-hip-weight": {"f.opensim.hip-marker-weight": 0.25},
    "high-hip-weight": {"f.opensim.hip-marker-weight": 4.0},
}

PUBLISHED_QUANTITY_IDS: Final = (
    "q.opensim.hip-flexion",
    "q.opensim.knee-flexion",
    "q.opensim.ankle-dorsiflexion",
    "q.opensim.ik-marker-error-rms",
    "q.opensim.ik-marker-error-max",
)

CANONICAL_SLICE_CLAIM: Final = (
    "Numerical native-to-canonical slice of one synthetic OpenSim 4.6 scaling and "
    "inverse-kinematics realization: canonical joint kinematics and marker fit residuals. "
    "Independent verification is internal numerical consistency and declared-fixture "
    "agreement; not human motion, not empirical validation, not subject-specific."
)

LIMITATIONS: Final = (
    "One synthetic planar three-segment OpenSim fixture with eight markers; no contacts, "
    "muscles, actuators, external loads or dynamics.",
    "Canonical quantities cover hip flexion, knee flexion, ankle dorsiflexion and marker "
    "fit residuals; native geometry and residuals remain preserved native bytes.",
    "Independent checks compare mapped channels with native definitions and declared "
    "fixture parameters inside the same run; they do not validate against human data.",
    "Fit criteria are numerical residual bounds for the synthetic noise-free fixture, not "
    "clinical or subject-specific thresholds.",
)

_APPLICABILITY: Final = "one synthetic OpenSim scaling/IK run; canonical kinematics and residuals"


def supports_realization(identifier: str, version: str) -> bool:
    """Whether a reviewed executable adapter exists for this exact realization identity."""
    return identifier == pins.REALIZATION_ID and version == pins.REALIZATION_VERSION


def adapter_identity(
    implementation_digest: str | None, *, engine_version: str | None = None
) -> WorkerAdapterIdentity:
    """The OpenSim adapter identity a selected worker environment offers."""
    return WorkerAdapterIdentity(
        adapter_id=pins.ADAPTER_ID,
        adapter_version=pins.ADAPTER_VERSION,
        engine=contract.ENGINE,
        engine_version=engine_version or contract.ENGINE_VERSION,
        capabilities=pins.CAPABILITIES,
        implementation_digest=implementation_digest,
    )


def native_policy() -> Any:
    return native_descriptors.OPENSIM_POLICY


def native_descriptor() -> Any:
    return native_descriptors.OPENSIM_DESCRIPTOR


def build_profile(
    platform_tag: str,
    *,
    identity: Mapping[str, Any],
    values: Mapping[str, float] | None = None,
) -> Any:
    from dynamisbench.adapters.opensim.protected_profile import (
        build_protected_opensim_profile,
    )

    return build_protected_opensim_profile(
        platform_tag,
        adapter_implementation_digest=str(identity["implementation_digest"]),
        engine_version=str(identity["engine_version"]),
        python_version=str(identity["python_version"]),
        factors=values,
    )


def factor_choices(factor_id: str) -> tuple[float, ...]:
    """The OpenSim factors are continuous configuration parameters."""
    del factor_id
    return ()


def catalogue_factors() -> list[dict[str, Any]]:
    """The qualified factor domain as the study catalogue presents it."""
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
            raise NormalizationError(f"{quantity_id!r} is not declared by the OpenSim release")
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
        raise NormalizationError(f"the OpenSim realization lacks canonical mappings {missing}")
    return mappings


def _normalization_constants(record: Mapping[str, Any]) -> NormalizationConstants:
    if record.get("schema") != native_descriptors.RECORD_SCHEMA:
        raise NormalizationError("the native record has another schema")
    if record.get("completed") is not True or record.get("failure") not in ("", None):
        raise NormalizationError("the native record is incomplete or reports a failure")
    try:
        sample_period = float(record["sample_period_s"])
        duration = float(record["duration_s"])
    except (KeyError, TypeError, ValueError) as error:
        raise NormalizationError("the native record lacks its time-grid constants") from error
    if sample_period != fixture.SAMPLE_PERIOD_S:
        raise NormalizationError("the native record sample period is not the canonical 10 ms grid")
    if abs(duration - fixture.DURATION_S) > GRID_TOLERANCE_S:
        raise NormalizationError("the native record duration is not the declared 2 s fixture")
    return NormalizationConstants(sample_period_s=sample_period, duration_s=duration)


def factor_case_values(record: Mapping[str, Any]) -> dict[str, float]:
    """Return the declared factor-id configuration from the native record, validated."""
    configuration = record.get("configuration")
    if not isinstance(configuration, Mapping):
        raise NormalizationError("the native record has no configuration object")
    fields = {"ik-accuracy": "ik_accuracy", "hip-marker-weight": "hip_marker_weight"}
    values: dict[str, float] = {}
    for domain in pins.FACTOR_DOMAINS:
        field = fields.get(domain.parameter)
        if field is None or field not in configuration:
            raise NormalizationError(f"the native record lacks configuration field {field!r}")
        value = configuration[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise NormalizationError(f"the native configuration field {field!r} is not numeric")
        values[domain.factor_id] = float(value)
    try:
        case.configuration_from_values(values)
    except pins.OpenSimAuthorityError as error:
        raise NormalizationError(str(error)) from error
    return values


def _apply_transform(name: str, values: tuple[float, ...]) -> tuple[float, ...]:
    if name == "identity":
        return values
    if name == "negate":
        return tuple(-value for value in values)
    raise NormalizationError(f"transform {name!r} is not supported by the OpenSim slice")


def normalize(record: Mapping[str, Any], samples_bytes: bytes) -> CanonicalSeries:
    """Map the sealed native samples to every published canonical OpenSim quantity."""
    constants = _normalization_constants(record)
    mappings = canonical_mappings()
    sources = tuple(mapping.source for mapping in mappings.values())
    if len(set(sources)) != len(sources):
        raise NormalizationError("two OpenSim canonical quantities map the same native column")
    native = read_native_columns(samples_bytes, columns=("t", *sources))
    check_time_grid(native.t, constants.sample_period_s, constants.duration_s)
    columns: list[CanonicalColumn] = []
    for quantity_id in PUBLISHED_QUANTITY_IDS:
        mapping = mappings[quantity_id]
        if mapping.source == "t" or mapping.source not in native.columns:
            raise NormalizationError(f"the native table has no source column {mapping.source!r}")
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
    """Check that the canonical time base is exactly the declared 10 ms grid."""
    try:
        constants = _normalization_constants(record)
    except NormalizationError as error:
        return VerificationCheck(
            check_id="time-grid",
            category="integrity",
            label="Exact 10 ms sample grid",
            method=(
                "t_k = k x 10 ms from 0 through the last sample instant of the declared 2 s trial"
            ),
            value=None,
            tolerance=GRID_TOLERANCE_S,
            unit="s",
            status="fail",
            detail=str(error)[:240],
            applicability=_APPLICABILITY,
            capability="analysis",
        )
    deviations = [
        abs(value - index * constants.sample_period_s) for index, value in enumerate(series.t)
    ]
    deviation = max(deviations) if deviations else None
    passed = (
        deviation is not None
        and deviation <= GRID_TOLERANCE_S
        and len(series.t) == fixture.ROWS
        and abs(series.t[-1] - fixture.TIMES_S[-1]) <= GRID_TOLERANCE_S
    )
    return VerificationCheck(
        check_id="time-grid",
        category="integrity",
        label="Exact 10 ms sample grid",
        method="t_k = k x 10 ms from 0 through the last sample instant of the declared 2 s trial",
        value=deviation,
        tolerance=GRID_TOLERANCE_S,
        unit="s",
        status="pass" if passed else "fail",
        detail="" if passed else "the canonical time base is off the declared grid or horizon",
        applicability=_APPLICABILITY,
        capability="analysis",
    )


def _angle_oracle(series: CanonicalSeries, samples_bytes: bytes) -> VerificationCheck:
    base: dict[str, Any] = {
        "check_id": "angle-sign-oracle",
        "category": "kinematics",
        "label": "Canonical joint angles against native coordinates and declared signs",
        "method": (
            "largest absolute difference between canonical joint-angle columns and the native "
            "coordinate columns transformed by the declared metadata sign mapping"
        ),
        "tolerance": 1e-12,
        "unit": "1",
        "applicability": _APPLICABILITY,
        "capability": "analysis",
    }
    mapping = {
        entry["coordinate"]: entry for entry in fixture.metadata_object()["coordinate_mapping"]
    }
    sources = tuple(f"coordinate.{name}.angle" for name in fixture.COORDINATE_NAMES)
    try:
        native = read_native_columns(samples_bytes, columns=("t", *sources))
    except NormalizationError as error:
        return VerificationCheck(**base, value=None, status="inconclusive", detail=str(error)[:240])
    if any(
        abs(left - right) > GRID_TOLERANCE_S for left, right in zip(native.t, series.t, strict=True)
    ):
        return VerificationCheck(
            **base,
            value=None,
            status="inconclusive",
            detail="the native time base does not align with the canonical series",
        )
    worst = 0.0
    for name in fixture.COORDINATE_NAMES:
        entry = mapping[name]
        native_values = native.columns[f"coordinate.{name}.angle"]
        if entry["sign_transform"] == "identity":
            expected = native_values
        elif entry["sign_transform"] == "negate":
            expected = tuple(-value for value in native_values)
        else:
            return VerificationCheck(
                **base,
                value=None,
                status="unsupported",
                detail=f"unknown declared sign transform {entry['sign_transform']!r}",
            )
        canonical = series.values(str(entry["canonical_quantity"]))
        if len(canonical) != len(expected):
            return VerificationCheck(
                **base,
                value=None,
                status="inconclusive",
                detail="the native and canonical joint-angle tables have different row counts",
            )
        worst = max(
            worst,
            max(
                (abs(a - b) for a, b in zip(canonical, expected, strict=True)),
                default=0.0,
            ),
        )
    passed = math.isfinite(worst) and worst <= 1e-12
    return VerificationCheck(
        **base,
        value=worst,
        status="pass" if passed else "fail",
        detail=f"{len(series.t)} samples checked over {len(fixture.COORDINATE_NAMES)} joints",
    )


def _residual_oracle(series: CanonicalSeries, samples_bytes: bytes) -> VerificationCheck:
    base: dict[str, Any] = {
        "check_id": "marker-residual-oracle",
        "category": "kinematics",
        "label": "Marker residual RMS and maximum recomputed from per-marker residuals",
        "method": (
            "sqrt(mean(e_i^2)) and max(e_i) over the eight native per-marker Euclidean residuals "
            "compared with the canonical residual columns"
        ),
        "tolerance": 1e-12,
        "unit": "m",
        "applicability": _APPLICABILITY,
        "capability": "analysis",
    }
    marker_columns = tuple(f"marker.{name}.error" for name in fixture.MARKER_NAMES)
    try:
        native = read_native_columns(
            samples_bytes, columns=("t", "marker.error.rms", "marker.error.max", *marker_columns)
        )
    except NormalizationError as error:
        return VerificationCheck(**base, value=None, status="inconclusive", detail=str(error)[:240])
    if any(
        abs(left - right) > GRID_TOLERANCE_S for left, right in zip(native.t, series.t, strict=True)
    ):
        return VerificationCheck(
            **base,
            value=None,
            status="inconclusive",
            detail="the native time base does not align with the canonical series",
        )
    canonical_rms = series.values("q.opensim.ik-marker-error-rms")
    canonical_max = series.values("q.opensim.ik-marker-error-max")
    worst = 0.0
    for index in range(native.rows):
        errors = [native.columns[name][index] for name in marker_columns]
        rms = math.sqrt(sum(value * value for value in errors) / len(errors))
        maximum = max(errors)
        worst = max(
            worst,
            abs(rms - canonical_rms[index]),
            abs(maximum - canonical_max[index]),
        )
    passed = math.isfinite(worst) and worst <= 1e-12
    return VerificationCheck(
        **base,
        value=worst,
        status="pass" if passed else "fail",
        detail=f"{native.rows} samples recomputed over {len(fixture.MARKER_NAMES)} markers",
    )


def _scaling_oracle(record: Mapping[str, Any]) -> VerificationCheck:
    base: dict[str, Any] = {
        "check_id": "scaling-oracle",
        "category": "model_scaling",
        "label": "Reported scale factors against declared subject scale factors",
        "method": (
            "largest absolute difference between the OpenSim ScaleTool scale factors and the "
            "declared subject anthropometry scale factors"
        ),
        "tolerance": 1e-5,
        "unit": "1",
        "applicability": _APPLICABILITY,
        "capability": "analysis",
    }
    reported = record.get("scale_factors")
    if not isinstance(reported, Mapping):
        return VerificationCheck(
            **base, value=None, status="inconclusive", detail="no scale factors"
        )
    expected = fixture.metadata_object()["anthropometry"]["subject_scale_factors"]
    worst = 0.0
    try:
        for body in fixture.BODY_NAMES:
            observed = reported[body]
            if not isinstance(observed, list) or len(observed) != 3:
                raise ValueError
            worst = max(
                worst,
                max(
                    abs(float(a) - float(b)) for a, b in zip(observed, expected[body], strict=True)
                ),
            )
    except (KeyError, TypeError, ValueError):
        return VerificationCheck(
            **base, value=None, status="inconclusive", detail="malformed scale-factor mapping"
        )
    passed = math.isfinite(worst) and worst <= 1e-5
    return VerificationCheck(
        **base,
        value=worst,
        status="pass" if passed else "fail",
        detail=f"{len(fixture.BODY_NAMES)} bodies checked",
    )


def _fit_summary_oracle(series: CanonicalSeries, record: Mapping[str, Any]) -> VerificationCheck:
    base: dict[str, Any] = {
        "check_id": "fit-summary-oracle",
        "category": "fit_diagnostics",
        "label": "Recorded IK residual summary against canonical residual columns",
        "method": (
            "maxima of the canonical marker RMS and maximum residual columns compared with the "
            "worker record's ik summary fields"
        ),
        "tolerance": 1e-12,
        "unit": "m",
        "applicability": _APPLICABILITY,
        "capability": "analysis",
    }
    ik = record.get("ik")
    if not isinstance(ik, Mapping):
        return VerificationCheck(**base, value=None, status="inconclusive", detail="no ik summary")
    try:
        recorded_rms = float(ik["max_rms_marker_error_m"])
        recorded_max = float(ik["max_max_marker_error_m"])
    except (KeyError, TypeError, ValueError):
        return VerificationCheck(
            **base, value=None, status="inconclusive", detail="malformed ik summary"
        )
    canonical_rms = max(series.values("q.opensim.ik-marker-error-rms"))
    canonical_max = max(series.values("q.opensim.ik-marker-error-max"))
    worst = max(abs(recorded_rms - canonical_rms), abs(recorded_max - canonical_max))
    passed = math.isfinite(worst) and worst <= 1e-12
    return VerificationCheck(
        **base,
        value=worst,
        status="pass" if passed else "fail",
        detail="worker summary agrees with the canonical residual maxima",
    )


def verify_oracles(
    series: CanonicalSeries, record: Mapping[str, Any], samples_bytes: bytes
) -> tuple[VerificationCheck, ...]:
    """Run the independent native-relationship and declared-fixture checks."""
    return (
        _angle_oracle(series, samples_bytes),
        _residual_oracle(series, samples_bytes),
        _scaling_oracle(record),
        _fit_summary_oracle(series, record),
    )


def normalize_and_verify(
    record: Mapping[str, Any],
    samples_bytes: bytes,
    state_bytes: bytes | None,
) -> tuple[CanonicalSeries, bytes, tuple[VerificationCheck, ...]]:
    """Normalize the canonical quantities, produce canonical Parquet and run the checks."""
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
        capability="analysis",
    )
    checks = (
        verify_time_grid(series, record),
        roundtrip_check,
        *verify_oracles(series, record, samples_bytes),
    )
    return series, canonical_bytes, checks


def adapter_checks(record: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    """Shape the worker's predeclared checks as bounded producer annotations."""
    raw = record.get("checks")
    if not isinstance(raw, list):
        raise NormalizationError("the native record checks are not a list")
    checks: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, Mapping):
            raise NormalizationError("a native record check is not an object")
        criterion_id = str(entry.get("criterion_id", ""))
        if not criterion_id:
            raise NormalizationError("a native record check has no criterion id")
        value = entry.get("value")
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise NormalizationError("a native record check value is not numeric")
            number = float(value)
            if not math.isfinite(number):
                raise NormalizationError("a native record check value is non-finite")
        else:
            number = None
        raw_status = entry.get("status")
        status = (
            "pass" if raw_status == "pass" else "fail" if raw_status == "fail" else "not_evaluated"
        )
        checks.append(
            {
                "criterion_id": criterion_id[:96],
                "group": str(entry.get("group", ""))[:96],
                "label": str(entry.get("label", ""))[:200],
                "unit": str(entry.get("unit", ""))[:64],
                "bound": str(entry.get("bound", ""))[:96],
                "rationale": str(entry.get("rationale", ""))[:240],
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
    constants = _normalization_constants(record)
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
        "native_samples_sha256": samples_sha256,
        "claim": CANONICAL_SLICE_CLAIM,
        "limitations": list(LIMITATIONS),
    }
