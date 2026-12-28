"""Native-to-canonical research slice and adapter facade for OpenSim inverse dynamics.

Engine-free. Reads the inverse-dynamics worker's sealed native tables, maps them to the
benchmark's canonical kinematic, net generalized moment, power, external-force, kinetic
and residual quantities under the realization's declared versioned transforms (identity and
sign negation), verifies the mapped series against independent relationships and the
pure-Python planar multibody oracle, evaluates the benchmark metrics and shapes the
predeclared fit criteria as bounded producer annotations.

The independent checks are numerical consistency and independent analytical multibody
agreement on the declared synthetic fixture, not validation against measured human motion
or an empirical claim.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Final

from dynamisbench.adapters.opensim.inverse_dynamics import (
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
    "dynamisbench.adapters.opensim.inverse_dynamics.worker",
)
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
    "f.opensim.id-cop-offset-x": "unitless",
}
STUDY_PRESETS: Final[dict[str, dict[str, float]]] = {
    "nominal": {},
    "anterior-cop-offset": {"f.opensim.id-cop-offset-x": 0.005},
    "posterior-cop-offset": {"f.opensim.id-cop-offset-x": -0.005},
}

PUBLISHED_QUANTITY_IDS: Final = case.PUBLISHED_QUANTITY_IDS

CANONICAL_SLICE_CLAIM: Final = (
    "Numerical native-to-canonical slice of one synthetic OpenSim 4.6 measured-motion "
    "inverse-dynamics realization: canonical joint kinematics, net generalized joint "
    "moments, generalized powers, ground-frame external force/torque, kinetic energy and "
    "moment-verification residual. Independent verification is internal numerical "
    "consistency and an independent pure-Python planar multibody oracle; it is not human "
    "motion, muscle force, joint contact load, empirical validation or subject-specific."
)

LIMITATIONS: Final = tuple(fixture.metadata_object()["limitations"])

_APPLICABILITY: Final = "one synthetic OpenSim inverse-dynamics run; net generalized joint moments"


def supports_realization(identifier: str, version: str) -> bool:
    """Whether a reviewed executable adapter exists for this exact realization identity."""
    return identifier == pins.REALIZATION_ID and version == pins.REALIZATION_VERSION


def adapter_identity(
    implementation_digest: str | None, *, engine_version: str | None = None
) -> WorkerAdapterIdentity:
    """The inverse-dynamics adapter identity a selected worker environment offers."""
    return WorkerAdapterIdentity(
        adapter_id=pins.ADAPTER_ID,
        adapter_version=pins.ADAPTER_VERSION,
        engine=contract.ENGINE,
        engine_version=engine_version or contract.ENGINE_VERSION,
        capabilities=pins.CAPABILITIES,
        implementation_digest=implementation_digest,
    )


def native_policy() -> Any:
    return native_descriptors.OPENSIM_ID_POLICY


def native_descriptor() -> Any:
    return native_descriptors.OPENSIM_ID_DESCRIPTOR


def build_profile(
    platform_tag: str,
    *,
    identity: Mapping[str, Any],
    values: Mapping[str, float] | None = None,
) -> Any:
    from dynamisbench.adapters.opensim.inverse_dynamics.protected_profile import (
        build_protected_inverse_dynamics_profile,
    )

    return build_protected_inverse_dynamics_profile(
        platform_tag,
        adapter_implementation_digest=str(identity["implementation_digest"]),
        engine_version=str(identity["engine_version"]),
        python_version=str(identity["python_version"]),
        factors=values,
    )


def factor_choices(factor_id: str) -> tuple[float, ...]:
    """The inverse-dynamics factor is a continuous CoP-offset sensitivity parameter."""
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
            raise NormalizationError(
                f"{quantity_id!r} is not declared by the inverse-dynamics release"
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
            f"the inverse-dynamics realization lacks canonical mappings {missing}"
        )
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
    fields = {"cop-offset-x": "cop_offset_x_m"}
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
    raise NormalizationError(f"transform {name!r} is not supported by the inverse-dynamics slice")


def normalize(record: Mapping[str, Any], samples_bytes: bytes) -> CanonicalSeries:
    """Map the sealed native samples to every published canonical inverse-dynamics quantity."""
    constants = _normalization_constants(record)
    mappings = canonical_mappings()
    sources = tuple(mapping.source for mapping in mappings.values())
    if len(set(sources)) != len(sources):
        raise NormalizationError(
            "two inverse-dynamics canonical quantities map the same native column"
        )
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
    base: dict[str, Any] = {
        "check_id": "time-grid",
        "category": "integrity",
        "label": "Exact 10 ms sample grid",
        "method": (
            "t_k = k x 10 ms from 0 through the last sample instant of the declared 2 s trial"
        ),
        "tolerance": GRID_TOLERANCE_S,
        "unit": "s",
        "applicability": _APPLICABILITY,
        "capability": "inverse_dynamics",
    }
    try:
        constants = _normalization_constants(record)
    except NormalizationError as error:
        return VerificationCheck(**base, value=None, status="fail", detail=str(error)[:240])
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
        **base,
        value=deviation,
        status="pass" if passed else "fail",
        detail="" if passed else "the canonical time base is off the declared grid or horizon",
    )


def _canonical_sign_oracle(series: CanonicalSeries, samples_bytes: bytes) -> VerificationCheck:
    base: dict[str, Any] = {
        "check_id": "canonical-sign-oracle",
        "category": "normalization",
        "label": "Canonical channels against native columns and declared sign transforms",
        "method": (
            "largest absolute difference between every canonical channel and its native "
            "source column transformed by the declared identity/negation transform"
        ),
        "tolerance": 1e-12,
        "unit": "1",
        "applicability": _APPLICABILITY,
        "capability": "inverse_dynamics",
    }
    mappings = canonical_mappings()
    sources = tuple(mapping.source for mapping in mappings.values())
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
    for quantity_id in PUBLISHED_QUANTITY_IDS:
        mapping = mappings[quantity_id]
        raw = native.columns[mapping.source]
        if mapping.transform_name == "identity":
            expected = raw
        elif mapping.transform_name == "negate":
            expected = tuple(-value for value in raw)
        else:
            return VerificationCheck(
                **base,
                value=None,
                status="unsupported",
                detail=f"unknown declared transform {mapping.transform_name!r}",
            )
        canonical = series.values(quantity_id)
        if len(canonical) != len(expected):
            return VerificationCheck(
                **base,
                value=None,
                status="inconclusive",
                detail="the native and canonical tables have different row counts",
            )
        worst = max(
            worst,
            max((abs(a - b) for a, b in zip(canonical, expected, strict=True)), default=0.0),
        )
    passed = math.isfinite(worst) and worst <= 1e-12
    return VerificationCheck(
        **base,
        value=worst,
        status="pass" if passed else "fail",
        detail=f"{len(series.t)} samples checked over {len(PUBLISHED_QUANTITY_IDS)} channels",
    )


def _differentiation_oracle(
    series: CanonicalSeries, samples_bytes: bytes
) -> tuple[VerificationCheck, VerificationCheck]:
    speed_base: dict[str, Any] = {
        "check_id": "differentiation-speed-oracle",
        "category": "differentiation",
        "label": "Native coordinate speeds against the declared fourth-order grid method",
        "method": (
            "recompute coordinate speeds from native angles with the declared uniform-grid "
            "fourth-order finite-difference method and compare with the native speed columns"
        ),
        "tolerance": 1e-12,
        "unit": "rad/s",
        "applicability": _APPLICABILITY,
        "capability": "inverse_dynamics",
    }
    acceleration_base: dict[str, Any] = {
        "check_id": "differentiation-acceleration-oracle",
        "category": "differentiation",
        "label": "Native coordinate accelerations against the declared fourth-order grid method",
        "method": (
            "recompute coordinate accelerations from native angles with the declared "
            "uniform-grid fourth-order finite-difference method and compare with the native "
            "acceleration columns"
        ),
        "tolerance": 1e-12,
        "unit": "rad/s^2",
        "applicability": _APPLICABILITY,
        "capability": "inverse_dynamics",
    }
    columns: list[str] = ["t"]
    for name in fixture.COORDINATE_NAMES:
        columns.extend(
            (
                f"coordinate.{name}.angle",
                f"coordinate.{name}.speed",
                f"coordinate.{name}.acceleration",
            )
        )
    try:
        native = read_native_columns(samples_bytes, columns=tuple(columns))
    except NormalizationError as error:
        detail = str(error)[:240]
        return (
            VerificationCheck(**speed_base, value=None, status="inconclusive", detail=detail),
            VerificationCheck(
                **acceleration_base, value=None, status="inconclusive", detail=detail
            ),
        )
    angles = {name: native.columns[f"coordinate.{name}.angle"] for name in fixture.COORDINATE_NAMES}
    try:
        speeds, accelerations = analytic.differentiate_coordinates(native.t, angles)
    except analytic.OracleError as error:
        detail = str(error)[:240]
        return (
            VerificationCheck(**speed_base, value=None, status="inconclusive", detail=detail),
            VerificationCheck(
                **acceleration_base, value=None, status="inconclusive", detail=detail
            ),
        )
    speed_error = 0.0
    acceleration_error = 0.0
    for name in fixture.COORDINATE_NAMES:
        expected_speed = speeds[name]
        observed_speed = native.columns[f"coordinate.{name}.speed"]
        expected_acceleration = accelerations[name]
        observed_acceleration = native.columns[f"coordinate.{name}.acceleration"]
        speed_error = max(
            speed_error,
            max(
                (abs(a - b) for a, b in zip(observed_speed, expected_speed, strict=True)),
                default=0.0,
            ),
        )
        acceleration_error = max(
            acceleration_error,
            max(
                (
                    abs(a - b)
                    for a, b in zip(observed_acceleration, expected_acceleration, strict=True)
                ),
                default=0.0,
            ),
        )
    speed_passed = math.isfinite(speed_error) and speed_error <= 1e-12
    acceleration_passed = math.isfinite(acceleration_error) and acceleration_error <= 1e-12
    return (
        VerificationCheck(
            **speed_base,
            value=speed_error,
            status="pass" if speed_passed else "fail",
            detail=(
                f"{native.rows} samples checked over {len(fixture.COORDINATE_NAMES)} coordinates"
            ),
        ),
        VerificationCheck(
            **acceleration_base,
            value=acceleration_error,
            status="pass" if acceleration_passed else "fail",
            detail=(
                f"{native.rows} samples checked over {len(fixture.COORDINATE_NAMES)} coordinates"
            ),
        ),
    )


def _synchronization_oracle(
    series: CanonicalSeries, record: Mapping[str, Any]
) -> VerificationCheck:
    criteria = fixture.metadata_object()["fit_criteria"]
    tolerance = float(criteria["synchronization_time_error_max_s"])
    base: dict[str, Any] = {
        "check_id": "synchronization-oracle",
        "category": "synchronization",
        "label": "Recorded kinematics/external-load synchronization within the declared bound",
        "method": (
            "compare the worker's largest absolute time difference between the synchronized "
            "recordings with the predeclared synchronization time-error bound"
        ),
        "tolerance": tolerance,
        "unit": "s",
        "applicability": _APPLICABILITY,
        "capability": "inverse_dynamics",
    }
    value = record.get("synchronization_time_error_max_s")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return VerificationCheck(
            **base, value=None, status="inconclusive", detail="no numeric synchronization error"
        )
    number = float(value)
    passed = math.isfinite(number) and number <= tolerance
    return VerificationCheck(
        **base,
        value=number,
        status="pass" if passed else "fail",
        detail=f"{len(series.t)} synchronized samples",
    )


def _multibody_moment_oracle(
    series: CanonicalSeries, record: Mapping[str, Any], samples_bytes: bytes
) -> tuple[VerificationCheck, VerificationCheck]:
    criteria = fixture.metadata_object()["fit_criteria"]
    tolerance = float(criteria["moment_residual_max_nm"])
    moment_base: dict[str, Any] = {
        "check_id": "multibody-moment-oracle",
        "category": "inverse_dynamics",
        "label": "OpenSim net moments against the independent planar multibody oracle",
        "method": (
            "recompute planar generalized moments independently from native kinematics, "
            "differentiated speeds/accelerations, mass/inertia parameters and external "
            "force/CoP/moment columns; compare with the native OpenSim moment columns"
        ),
        "tolerance": tolerance,
        "unit": "N*m",
        "applicability": _APPLICABILITY,
        "capability": "inverse_dynamics",
    }
    residual_base: dict[str, Any] = {
        "check_id": "residual-column-oracle",
        "category": "inverse_dynamics",
        "label": "Native per-joint residual columns against the independent moment difference",
        "method": (
            "compare each native moment_residual column and the frame residual maximum "
            "against abs(OpenSim moment - independent analytical moment)"
        ),
        "tolerance": 1e-12,
        "unit": "N*m",
        "applicability": _APPLICABILITY,
        "capability": "inverse_dynamics",
    }
    columns: list[str] = [
        "t",
        "external_force.x",
        "external_force.y",
        "external_force.z",
        "external_cop.x",
        "external_cop.y",
        "external_cop.z",
        "external_moment.x",
        "external_moment.y",
        "external_moment.z",
        "kinetic.total",
        "joint.moment_residual.max",
    ]
    for name in fixture.COORDINATE_NAMES:
        columns.extend(
            (
                f"coordinate.{name}.angle",
                f"coordinate.{name}.speed",
                f"coordinate.{name}.acceleration",
                f"joint.{name}.moment",
                f"joint.{name}.analytic_moment",
                f"joint.{name}.moment_residual",
            )
        )
    try:
        native = read_native_columns(samples_bytes, columns=tuple(columns))
    except NormalizationError as error:
        detail = str(error)[:240]
        return (
            VerificationCheck(**moment_base, value=None, status="inconclusive", detail=detail),
            VerificationCheck(**residual_base, value=None, status="inconclusive", detail=detail),
        )
    worst_moment = 0.0
    worst_residual_column = 0.0
    for index in range(native.rows):
        q = tuple(
            native.columns[f"coordinate.{name}.angle"][index] for name in fixture.COORDINATE_NAMES
        )
        qd = tuple(
            native.columns[f"coordinate.{name}.speed"][index] for name in fixture.COORDINATE_NAMES
        )
        qdd = tuple(
            native.columns[f"coordinate.{name}.acceleration"][index]
            for name in fixture.COORDINATE_NAMES
        )
        load = analytic.ExternalLoadFrame(
            force_x=native.columns["external_force.x"][index],
            force_y=native.columns["external_force.y"][index],
            force_z=native.columns["external_force.z"][index],
            cop_x=native.columns["external_cop.x"][index],
            cop_y=native.columns["external_cop.y"][index],
            cop_z=native.columns["external_cop.z"][index],
            torque_x=native.columns["external_moment.x"][index],
            torque_y=native.columns["external_moment.y"][index],
            torque_z=native.columns["external_moment.z"][index],
        )
        expected = analytic.planar_moments(q, qd, qdd, load)
        frame_max = 0.0
        for joint_index, name in enumerate(fixture.COORDINATE_NAMES):
            observed = native.columns[f"joint.{name}.moment"][index]
            difference = abs(observed - expected[joint_index])
            worst_moment = max(worst_moment, difference)
            frame_max = max(frame_max, difference)
            stored = native.columns[f"joint.{name}.moment_residual"][index]
            stored_analytic = native.columns[f"joint.{name}.analytic_moment"][index]
            worst_residual_column = max(
                worst_residual_column,
                abs(stored - difference),
                abs(stored_analytic - expected[joint_index]),
            )
        stored_max = native.columns["joint.moment_residual.max"][index]
        worst_residual_column = max(worst_residual_column, abs(stored_max - frame_max))
    moment_passed = math.isfinite(worst_moment) and worst_moment <= tolerance
    residual_passed = math.isfinite(worst_residual_column) and worst_residual_column <= 1e-12
    record_residual = record.get("moment_residual_max_nm")
    if isinstance(record_residual, bool) or not isinstance(record_residual, (int, float)):
        residual_passed = False
    else:
        canonical_residual = max(series.values("q.opensim.id-moment-verification-residual-max"))
        residual_passed = (
            residual_passed and abs(float(record_residual) - canonical_residual) <= 1e-12
        )
    return (
        VerificationCheck(
            **moment_base,
            value=worst_moment,
            status="pass" if moment_passed else "fail",
            detail=f"{native.rows} samples checked over {len(fixture.COORDINATE_NAMES)} joints",
        ),
        VerificationCheck(
            **residual_base,
            value=worst_residual_column,
            status="pass" if residual_passed else "fail",
            detail="native residual columns and record summary agree with the moment difference",
        ),
    )


def _kinetic_energy_oracle(
    series: CanonicalSeries, record: Mapping[str, Any], samples_bytes: bytes
) -> VerificationCheck:
    criteria = fixture.metadata_object()["fit_criteria"]
    tolerance = float(criteria["kinetic_energy_residual_max_j"])
    base: dict[str, Any] = {
        "check_id": "kinetic-energy-oracle",
        "category": "kinetic",
        "label": "Native kinetic energy against the independent planar kinetic calculation",
        "method": (
            "recompute total planar translational and rotational kinetic energy from native "
            "coordinates, speeds and declared segment mass/inertia; compare with the native "
            "and canonical kinetic energy and the record maximum"
        ),
        "tolerance": tolerance,
        "unit": "J",
        "applicability": _APPLICABILITY,
        "capability": "inverse_dynamics",
    }
    columns: list[str] = ["t", "kinetic.total"]
    for name in fixture.COORDINATE_NAMES:
        columns.extend((f"coordinate.{name}.angle", f"coordinate.{name}.speed"))
    try:
        native = read_native_columns(samples_bytes, columns=tuple(columns))
    except NormalizationError as error:
        return VerificationCheck(**base, value=None, status="inconclusive", detail=str(error)[:240])
    worst = 0.0
    recomputed: list[float] = []
    for index in range(native.rows):
        q = tuple(
            native.columns[f"coordinate.{name}.angle"][index] for name in fixture.COORDINATE_NAMES
        )
        qd = tuple(
            native.columns[f"coordinate.{name}.speed"][index] for name in fixture.COORDINATE_NAMES
        )
        energy = analytic.kinetic_energy(q, qd)
        recomputed.append(energy)
        worst = max(worst, abs(energy - native.columns["kinetic.total"][index]))
    canonical_energy = series.values("q.opensim.id-total-kinetic-energy")
    worst = max(
        worst,
        max(
            (abs(a - b) for a, b in zip(recomputed, canonical_energy, strict=True)),
            default=0.0,
        ),
    )
    record_energy = record.get("kinetic_energy_max_j")
    if isinstance(record_energy, bool) or not isinstance(record_energy, (int, float)):
        worst = max(worst, float("inf"))
    else:
        worst = max(worst, abs(float(record_energy) - max(recomputed)))
    passed = math.isfinite(worst) and worst <= tolerance
    return VerificationCheck(
        **base,
        value=worst,
        status="pass" if passed else "fail",
        detail=f"{native.rows} samples checked from declared mass and inertia",
    )


def verify_oracles(
    series: CanonicalSeries, record: Mapping[str, Any], samples_bytes: bytes
) -> tuple[VerificationCheck, ...]:
    """Run the independent native-relationship and analytical multibody checks."""
    speed_check, acceleration_check = _differentiation_oracle(series, samples_bytes)
    moment_check, residual_check = _multibody_moment_oracle(series, record, samples_bytes)
    return (
        _canonical_sign_oracle(series, samples_bytes),
        speed_check,
        acceleration_check,
        _synchronization_oracle(series, record),
        moment_check,
        residual_check,
        _kinetic_energy_oracle(series, record, samples_bytes),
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
        capability="inverse_dynamics",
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
