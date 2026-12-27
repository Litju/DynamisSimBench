"""The first thin native-to-canonical research slice for ONE squat quantity.

RES-569 selects exactly one engine-native quantity from the accepted squat authority:
the left knee hinge angle ``joint.knee_flexion_l.angle`` mapped by the realization's
versioned identity transform to the canonical scalar quantity ``q.squat.knee-flexion-left``.
The module is engine-free: it reads the worker's sealed native tables and compares the mapped
canonical series with an independent route through the raw ``state.parquet`` ``qpos`` vector.

The independent check is numerical consistency inside one synthetic run, not validation
against measured human motion or an empirical claim. Structural native sealing and the
scientific metric remain separate facts.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Final

from dynamisbench.adapters.mujoco.squat import case, contract, native, pins
from dynamisbench.domain.spec.quantities import QuantityDefinition
from dynamisbench.evaluation.records import (
    MetricResult,
    VerificationCheck,
    evaluate_metrics_for_quantity,
)
from dynamisbench.execution.contracts import WorkerAdapterIdentity
from dynamisbench.normalization.canonical import (
    GRID_TOLERANCE_S,
    CanonicalMapping,
    CanonicalSeries,
    NormalizationConstants,
    NormalizationError,
    canonical_parquet_bytes,
    normalize_identity,
    read_canonical_parquet,
    read_native_columns,
)

__all__ = [
    "ADAPTER_ID",
    "CANONICAL_SLICE_CLAIM",
    "FACTOR_DISPLAY",
    "LIMITATIONS",
    "ORACLE_QPOS_ADDRESS",
    "ORACLE_QPOS_COLUMN",
    "ORACLE_TOLERANCE_RAD",
    "QUANTITY_ID",
    "SOURCE_COLUMN",
    "STUDY_PRESETS",
    "TIMEOUT_SECONDS",
    "WORKER_ARGUMENTS",
    "adapter_checks",
    "adapter_identity",
    "canonical_catalogue",
    "canonical_mapping",
    "canonical_quantity",
    "catalogue_factors",
    "factor_case_values",
    "factor_choices",
    "metric_results",
    "normalize",
    "normalize_and_verify",
    "supports_realization",
    "verify_oracle",
    "verify_time_grid",
]

ADAPTER_ID: Final = pins.ADAPTER_ID
WORKER_ARGUMENTS: Final = ("-I", "-m", "dynamisbench.adapters.mujoco.squat.worker")
TIMEOUT_SECONDS: Final = 300.0
FACTOR_DISPLAY: Final[dict[str, str]] = {
    "f.squat.bottom-knee-flexion": "degree",
    "f.squat.descent-duration": "second",
    "f.squat.ascent-duration": "second",
    "f.squat.integration-timestep": "millisecond",
    "f.squat.internal-model-gain": "unitless",
    "f.squat.sole-friction-time-constant": "millisecond",
}
STUDY_PRESETS: Final[dict[str, dict[str, float]]] = {
    "nominal": {},
    "half-timestep": {"f.squat.integration-timestep": 0.0005},
    "static-internal-model": {"f.squat.internal-model-gain": 0.0},
    "soft-sole-friction": {"f.squat.sole-friction-time-constant": 0.015},
    "quarter-squat-90": {"f.squat.bottom-knee-flexion": 1.5707963267948966},
    "slow-tempo": {"f.squat.descent-duration": 2.0, "f.squat.ascent-duration": 1.6},
}


def supports_realization(identifier: str, version: str) -> bool:
    """Whether a reviewed executable adapter exists for this exact realization identity."""
    return identifier == pins.REALIZATION_ID and version == pins.REALIZATION_VERSION


def adapter_identity(
    implementation_digest: str | None, *, engine_version: str | None = None
) -> WorkerAdapterIdentity:
    """The squat adapter identity a selected worker environment offers."""
    return WorkerAdapterIdentity(
        adapter_id=pins.ADAPTER_ID,
        adapter_version=pins.ADAPTER_VERSION,
        engine=contract.ENGINE,
        engine_version=engine_version or contract.ENGINE_VERSION,
        capabilities=pins.CAPABILITIES,
        implementation_digest=implementation_digest,
    )


def factor_choices(factor_id: str) -> tuple[float, ...]:
    """The admissible values of a discrete factor, exactly as they are sent."""
    if factor_id != "f.squat.integration-timestep":
        return ()
    domain = next(domain for domain in pins.FACTOR_DOMAINS if domain.factor_id == factor_id)
    values: list[float] = []
    for steps in range(1, 1000):
        value = case.SAMPLE_PERIOD_S / steps
        if domain.lower <= value <= domain.upper and case.timestep_divides_sample_period(value):
            values.append(value)
    return tuple(sorted(values, reverse=True))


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


QUANTITY_ID: Final = "q.squat.knee-flexion-left"
SOURCE_COLUMN: Final = "joint.knee_flexion_l.angle"
ORACLE_QPOS_ADDRESS: Final = 27
"""Raw MuJoCo qpos address of ``knee_flexion_l``: free pelvis pose (7 entries) + joint index 20."""
ORACLE_QPOS_COLUMN: Final = f"qpos.{ORACLE_QPOS_ADDRESS}"
ORACLE_TOLERANCE_RAD: Final = 1e-12

CANONICAL_SLICE_CLAIM: Final = (
    "First RES-569 native-to-canonical research slice for one synthetic squat quantity. "
    "Independent verification is internal numerical consistency; the benchmark metric is "
    "reported, not a scientific pass verdict. Not validation against measured human motion, "
    "not subject-specific, not an empirical or full-benchmark claim."
)

LIMITATIONS: Final = (
    "Only q.squat.knee-flexion-left is normalized in this RES-569 slice; other native channels "
    "remain preserved native bytes without canonical mappings in this slice.",
    "The source is a synthetic, population-scaled athlete-barbell model, not a human measurement "
    "or DB-LCMJ20 realization.",
    "The independent oracle compares the mapped sample channel with raw state.parquet "
    f"{ORACLE_QPOS_COLUMN} from the same run; it does not validate the model against an external "
    "measurement.",
    "The benchmark metric is evaluated as a reported statistic over the single canonical series; "
    "a missing raw state table is UNSUPPORTED and a misaligned table is not silently repaired.",
)

_FACTOR_FIELDS: Final[dict[str, str]] = {
    "bottom-knee-flexion": "bottom_knee_flexion_rad",
    "descent-duration": "descent_s",
    "ascent-duration": "ascent_s",
    "timestep": "timestep_s",
    "internal-model-gain": "internal_model_gain",
    "sole-friction-time-constant": "sole_friction_time_constant_s",
}


def canonical_quantity() -> QuantityDefinition:
    """Return the accepted benchmark quantity definition selected for this slice."""
    benchmark = case.benchmark_release()
    for quantity in benchmark.quantities:
        if str(quantity.quantity_id) == QUANTITY_ID:
            return quantity
    raise NormalizationError(f"{QUANTITY_ID!r} is not declared by the squat benchmark release")


def canonical_mapping() -> CanonicalMapping:
    """Derive the versioned canonical mapping from the accepted realization definition."""
    quantity = canonical_quantity()
    realization = case.realization_definition()
    mapping = next(
        (item for item in realization.quantity_mappings if str(item.quantity) == QUANTITY_ID),
        None,
    )
    if mapping is None:
        raise NormalizationError(f"the squat realization declares no mapping for {QUANTITY_ID!r}")
    if mapping.source != SOURCE_COLUMN:
        raise NormalizationError("the squat realization's selected source column changed")
    transform = mapping.transform
    if transform is None:
        raise NormalizationError("the selected mapping declares no versioned transform")
    return CanonicalMapping(
        quantity_id=QUANTITY_ID,
        quantity_version=quantity.version,
        source=mapping.source,
        transform_name=transform.name,
        transform_version=transform.version,
        unit=quantity.unit.expression,
        frame_id=quantity.frame.frame_id,
        sign_convention=quantity.sign_convention.positive_direction,
        sampling_kind=quantity.sampling.kind.value,
        time_basis=quantity.time_basis.kind.value,
    )


def _normalization_constants(record: Mapping[str, Any]) -> NormalizationConstants:
    if record.get("schema") != native.RECORD_SCHEMA:
        raise NormalizationError("the native record has another schema")
    if record.get("completed") is not True or record.get("failure") not in ("", None):
        raise NormalizationError("the native record is incomplete or reports a failure")
    try:
        sample_period = float(record["sample_period_s"])
        duration = float(record["duration_s"])
    except (KeyError, TypeError, ValueError) as error:
        raise NormalizationError("the native record lacks its time-grid constants") from error
    if sample_period != case.SAMPLE_PERIOD_S:
        raise NormalizationError("the native record sample period is not the canonical 10 ms grid")
    return NormalizationConstants(sample_period_s=sample_period, duration_s=duration)


def factor_case_values(record: Mapping[str, Any]) -> dict[str, float]:
    """Return the declared factor-id configuration from the native record, validated."""
    configuration = record.get("configuration")
    if not isinstance(configuration, Mapping):
        raise NormalizationError("the native record has no configuration object")
    values: dict[str, float] = {}
    for domain in pins.FACTOR_DOMAINS:
        field = _FACTOR_FIELDS.get(domain.parameter)
        if field is None or field not in configuration:
            raise NormalizationError(f"the native record lacks configuration field {field!r}")
        value = configuration[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise NormalizationError(f"the native configuration field {field!r} is not numeric")
        values[domain.factor_id] = float(value)
    try:
        case.configuration_from_values(values)
    except pins.SquatAuthorityError as error:
        raise NormalizationError(str(error)) from error
    return values


def normalize(record: Mapping[str, Any], samples_bytes: bytes) -> CanonicalSeries:
    """Map the sealed native samples to the canonical knee-flexion series."""
    constants = _normalization_constants(record)
    mapping = canonical_mapping()
    native_table = read_native_columns(samples_bytes, columns=("t", mapping.source))
    return normalize_identity(native_table, mapping=mapping, constants=constants)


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
                "t_k = k x 10 ms from 0 through the last sample instant of the recorded duration"
            ),
            value=None,
            tolerance=GRID_TOLERANCE_S,
            unit="s",
            status="fail",
            detail=str(error)[:240],
        )
    deviations = [
        abs(value - index * constants.sample_period_s) for index, value in enumerate(series.t)
    ]
    deviation = max(deviations) if deviations else None
    last_ok = bool(series.t) and (
        series.t[-1] <= constants.duration_s + GRID_TOLERANCE_S
        and constants.duration_s - series.t[-1] < constants.sample_period_s - GRID_TOLERANCE_S
    )
    passed = deviation is not None and deviation <= GRID_TOLERANCE_S and last_ok
    return VerificationCheck(
        check_id="time-grid",
        category="integrity",
        label="Exact 10 ms sample grid",
        method=("t_k = k x 10 ms from 0 through the last sample instant of the recorded duration"),
        value=deviation,
        tolerance=GRID_TOLERANCE_S,
        unit="s",
        status="pass" if passed else "fail",
        detail="" if passed else "the canonical time base is off the declared grid or horizon",
    )


def _oracle_check(series: CanonicalSeries, state_bytes: bytes | None) -> VerificationCheck:
    base: dict[str, Any] = {
        "check_id": "knee-flexion-oracle",
        "category": "kinematics",
        "label": "Left knee flexion against raw MuJoCo qpos",
        "method": (
            "largest absolute difference between canonical q.squat.knee-flexion-left and "
            f"raw state.parquet {ORACLE_QPOS_COLUMN} at the same sample instants"
        ),
        "tolerance": ORACLE_TOLERANCE_RAD,
        "unit": "rad",
    }
    if state_bytes is None:
        return VerificationCheck(
            **base,
            value=None,
            status="unsupported",
            detail="the execution bundle provides no raw state table",
        )
    try:
        table = read_native_columns(state_bytes, columns=("t", ORACLE_QPOS_COLUMN))
    except NormalizationError as error:
        text = str(error)
        status = "unsupported" if "has no column" in text else "inconclusive"
        return VerificationCheck(**base, value=None, status=status, detail=text[:240])
    canonical = series.values(QUANTITY_ID)
    if len(table.t) != len(series.t) or len(canonical) != len(series.t):
        return VerificationCheck(
            **base,
            value=None,
            status="inconclusive",
            detail="the raw state table and canonical series have different row counts",
        )
    if any(
        abs(left - right) > GRID_TOLERANCE_S for left, right in zip(table.t, series.t, strict=True)
    ):
        return VerificationCheck(
            **base,
            value=None,
            status="inconclusive",
            detail="the raw state table time base does not align with the canonical series",
        )
    observed = table.columns[ORACLE_QPOS_COLUMN]
    difference = max(abs(a - b) for a, b in zip(canonical, observed, strict=True))
    return VerificationCheck(
        **base,
        value=difference,
        status="pass"
        if math.isfinite(difference) and difference <= ORACLE_TOLERANCE_RAD
        else "fail",
        detail=f"{ORACLE_QPOS_COLUMN} compared over {len(canonical)} samples",
    )


def verify_oracle(series: CanonicalSeries, state_bytes: bytes | None) -> VerificationCheck:
    """Run the independent raw-qpos oracle check without repairing missing or bad state."""
    return _oracle_check(series, state_bytes)


def normalize_and_verify(
    record: Mapping[str, Any],
    samples_bytes: bytes,
    state_bytes: bytes | None,
) -> tuple[CanonicalSeries, bytes, tuple[VerificationCheck, ...]]:
    """Normalize the selected quantity, produce canonical Parquet and run the slice checks."""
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
    )
    checks = (
        verify_time_grid(series, record),
        roundtrip_check,
        verify_oracle(series, state_bytes),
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
    """Evaluate every benchmark metric declared for the selected canonical quantity."""
    return evaluate_metrics_for_quantity(case.benchmark_release(), series, QUANTITY_ID)


def canonical_catalogue(
    series: CanonicalSeries,
    record: Mapping[str, Any],
    *,
    samples_sha256: str,
) -> dict[str, Any]:
    """Describe the canonical slice with explicit unit/frame/sign/time/transform metadata."""
    quantity = canonical_quantity()
    mapping = canonical_mapping()
    constants = _normalization_constants(record)
    return {
        "schema": "dynamisbench.canonical-catalogue/1",
        "quantity": quantity.model_dump(mode="json"),
        "mapping": {
            "quantity_id": mapping.quantity_id,
            "quantity_version": mapping.quantity_version,
            "source": mapping.source,
            "transform": f"{mapping.transform_name}@{mapping.transform_version}",
            "unit": mapping.unit,
            "frame_id": mapping.frame_id,
            "sign_convention": mapping.sign_convention,
            "sampling_kind": mapping.sampling_kind,
            "time_basis": mapping.time_basis,
        },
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
