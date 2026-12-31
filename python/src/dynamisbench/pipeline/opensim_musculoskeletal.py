"""Native-to-canonical research slice and adapter facade for OpenSim musculoskeletal runs.

Engine-free. Reads the musculoskeletal worker's sealed native tables, maps them to the
benchmark's canonical estimated muscle force/activation, modeled joint reaction,
net-moment, reserve and residual quantities under the realization's declared versioned
transforms (identity and sign negation), verifies the mapped series against independent
pure-Python geometry, Thelen muscle-force, recruitment KKT, planar multibody and Newton-Euler
joint-reaction oracles, evaluates the benchmark metrics and shapes the predeclared fit
criteria as bounded producer annotations.

The independent checks are numerical consistency and independent analytical model agreement
on the declared synthetic fixture, not validation against measured human motion, measured
muscle forces/EMG, measured joint loads or an empirical claim. Estimated muscle forces are
never treated as measured forces or as net joint moments.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Final

from dynamisbench.adapters.opensim.musculoskeletal import (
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
    "dynamisbench.adapters.opensim.musculoskeletal.worker",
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
    "f.opensim.ms-activation-exponent": "unitless",
    "f.opensim.ms-reserve-optimal-force": "newton-metre",
}
STUDY_PRESETS: Final[dict[str, dict[str, float]]] = {
    "nominal": {},
    "low-activation-exponent": {"f.opensim.ms-activation-exponent": 1.75},
    "high-activation-exponent": {"f.opensim.ms-activation-exponent": 3.0},
    "limited-reserves": {"f.opensim.ms-reserve-optimal-force": 5.0},
    "amplified-reserves": {"f.opensim.ms-reserve-optimal-force": 35.0},
}

PUBLISHED_QUANTITY_IDS: Final = case.PUBLISHED_QUANTITY_IDS

CANONICAL_SLICE_CLAIM: Final = (
    "Numerical native-to-canonical slice of one synthetic OpenSim 4.6 musculoskeletal "
    "realization: canonical joint kinematics, OpenSim net generalized joint moments, "
    "estimated muscle forces and activations from StaticOptimization, modeled joint reaction "
    "forces and pin-axis moments from JointReaction, reserve actuator generalized forces and "
    "numerical verification residuals. Estimated muscle forces are not measured forces or net "
    "joint moments; modeled joint reactions are not measured contact forces; independent "
    "verification is numerical model agreement, not empirical validation or subject-specific."
)

LIMITATIONS: Final = tuple(fixture.metadata_object()["limitations"])

_APPLICABILITY: Final = (
    "one synthetic OpenSim musculoskeletal run; estimated muscle forces/activations and "
    "modeled joint reactions"
)


def supports_realization(identifier: str, version: str) -> bool:
    """Whether a reviewed executable adapter exists for this exact realization identity."""
    return identifier == pins.REALIZATION_ID and version == pins.REALIZATION_VERSION


def adapter_identity(
    implementation_digest: str | None, *, engine_version: str | None = None
) -> WorkerAdapterIdentity:
    """The musculoskeletal adapter identity a selected worker environment offers."""
    return WorkerAdapterIdentity(
        adapter_id=pins.ADAPTER_ID,
        adapter_version=pins.ADAPTER_VERSION,
        engine=contract.ENGINE,
        engine_version=engine_version or contract.ENGINE_VERSION,
        capabilities=pins.CAPABILITIES,
        implementation_digest=implementation_digest,
    )


def native_policy() -> Any:
    return native_descriptors.OPENSIM_MS_POLICY


def native_descriptor() -> Any:
    return native_descriptors.OPENSIM_MS_DESCRIPTOR


def build_profile(
    platform_tag: str,
    *,
    identity: Mapping[str, Any],
    values: Mapping[str, float] | None = None,
) -> Any:
    from dynamisbench.adapters.opensim.musculoskeletal.protected_profile import (
        build_protected_musculoskeletal_profile,
    )

    return build_protected_musculoskeletal_profile(
        platform_tag,
        adapter_implementation_digest=str(identity["implementation_digest"]),
        engine_version=str(identity["engine_version"]),
        python_version=str(identity["python_version"]),
        factors=values,
    )


def factor_choices(factor_id: str) -> tuple[float, ...]:
    """The musculoskeletal factors are continuous sensitivity parameters."""
    del factor_id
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
                f"{quantity_id!r} is not declared by the musculoskeletal release"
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
            f"the musculoskeletal realization lacks canonical mappings {missing}"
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


_FIELD_BY_PARAMETER: Final = {
    "activation-exponent": "activation_exponent",
    "reserve-optimal-force": "reserve_optimal_force_nm",
}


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
        case.configuration_from_values(values)
    except pins.OpenSimAuthorityError as error:
        raise NormalizationError(str(error)) from error
    return values


def _apply_transform(name: str, values: tuple[float, ...]) -> tuple[float, ...]:
    if name == "identity":
        return values
    if name == "negate":
        return tuple(-value for value in values)
    raise NormalizationError(f"transform {name!r} is not supported by the musculoskeletal slice")


def normalize(record: Mapping[str, Any], samples_bytes: bytes) -> CanonicalSeries:
    """Map the sealed native samples to every published canonical musculoskeletal quantity."""
    constants = _normalization_constants(record)
    mappings = canonical_mappings()
    sources = tuple(mapping.source for mapping in mappings.values())
    if len(set(sources)) != len(sources):
        raise NormalizationError(
            "two musculoskeletal canonical quantities map the same native column"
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
        "capability": "analysis",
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
        capability="analysis",
    )


_ORACLE_CHECK_DEFINITIONS: Final = (
    (
        "muscle-geometry-oracle",
        "muscle-geometry",
        "OpenSim muscle geometry against the independent planar geometry oracle",
        "recompute path lengths, moment arms and path-point positions from native "
        "coordinates and compare with native MuscleAnalysis columns",
        "muscle_geometry_residual_max_m",
        "m",
    ),
    (
        "muscle-force-oracle",
        "muscle-physiology",
        "OpenSim estimated muscle forces against the independent Thelen oracle",
        "recompute activation times independent Thelen inextensible-tendon active "
        "force scale and compare with native muscle force columns",
        "muscle_force_consistency_residual_max_n",
        "N",
    ),
    (
        "recruitment-kkt-oracle",
        "recruitment",
        "Estimated recruitment controls against the independent bounded least-norm "
        "KKT oracle and moment balance",
        "recompute the recruitment matrix from independent muscle moment arms, "
        "Thelen active force scales and reserve optimal force; check bounds, "
        "moment balance and KKT stationarity/complementarity",
        "kkt_optimality_residual_max",
        "1",
    ),
    (
        "multibody-net-moment-oracle",
        "inverse-dynamics",
        "OpenSim net moments against the independent planar multibody oracle",
        "recompute net generalized joint moments independently from native "
        "kinematics, differentiated speeds/accelerations, declared segment "
        "mass/inertia and external force/CoP/moment columns",
        "net_moment_oracle_residual_max_nm",
        "N*m",
    ),
    (
        "joint-reaction-oracle",
        "joint-reaction",
        "OpenSim modeled joint reactions against the independent Newton-Euler oracle",
        "recompute hip/knee/ankle child-in-ground reaction wrenches independently from "
        "native kinematics, segment inertias, gravity, external load and estimated "
        "muscle forces; compare with OpenSim JointReaction and native oracle columns",
        "joint_reaction_moment_residual_max_nm",
        "N*m",
    ),
    (
        "recruitment-identifiability",
        "recruitment",
        "Recruitment matrix rank and null-space identifiability diagnostic",
        "recompute the muscle moment-arm matrix rank and condition number from the "
        "independent geometry oracle across the trial",
        None,
        "1",
    ),
)


def _failed_oracle_checks(
    criteria: Mapping[str, float], detail: str
) -> tuple[VerificationCheck, ...]:
    return tuple(
        _make_check(
            check_id,
            category,
            label,
            method,
            (10.0 if tolerance_key is None else float(criteria[tolerance_key])),
            unit,
            None,
            False,
            detail,
        )
        for check_id, category, label, method, tolerance_key, unit in (_ORACLE_CHECK_DEFINITIONS)
    )


def _canonical_sign_oracle(series: CanonicalSeries, samples_bytes: bytes) -> VerificationCheck:
    base = (
        "canonical-sign-oracle",
        "normalization",
        "Canonical channels against native columns and declared sign transforms",
        "largest absolute difference between every canonical channel and its native source "
        "column transformed by the declared identity/negation transform",
        1e-12,
        "1",
    )
    mappings = canonical_mappings()
    sources = tuple(mapping.source for mapping in mappings.values())
    try:
        native = read_native_columns(samples_bytes, columns=("t", *sources))
    except NormalizationError as error:
        return _make_check(*base, None, False, str(error))
    if any(
        abs(left - right) > GRID_TOLERANCE_S for left, right in zip(native.t, series.t, strict=True)
    ):
        return _make_check(*base, None, False, "the native time base does not align")
    worst = 0.0
    for quantity_id in PUBLISHED_QUANTITY_IDS:
        mapping = mappings[quantity_id]
        raw = native.columns[mapping.source]
        if mapping.transform_name == "identity":
            expected = raw
        elif mapping.transform_name == "negate":
            expected = tuple(-value for value in raw)
        else:
            return _make_check(*base, None, False, f"unknown transform {mapping.transform_name!r}")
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


def _native_context(
    samples_bytes: bytes,
) -> tuple[Any, dict[str, float] | None]:
    """Read the native columns required by the independent oracles."""
    try:
        native = read_native_columns(
            samples_bytes,
            columns=(
                "t",
                *(
                    f"coordinate.{name}.{kind}"
                    for name in fixture.COORDINATE_NAMES
                    for kind in ("angle", "speed", "acceleration")
                ),
                "external_force.x",
                "external_force.y",
                "external_force.z",
                "external_cop.x",
                "external_cop.y",
                "external_cop.z",
                "external_moment.x",
                "external_moment.y",
                "external_moment.z",
                *(f"joint.{name}.net_moment" for name in fixture.COORDINATE_NAMES),
                *(f"joint.{name}.analytic_net_moment" for name in fixture.COORDINATE_NAMES),
                *(f"joint.{name}.moment_balance_residual" for name in fixture.COORDINATE_NAMES),
                *(
                    f"muscle.{name}.{column}"
                    for name in fixture.MUSCLE_NAMES
                    for column in (
                        "activation",
                        "force",
                        "force_oracle",
                        "force_model_residual",
                        "length",
                        "length_oracle",
                        "fiber_length",
                        "normalized_fiber_length",
                        "fiber_velocity",
                        "pennation_angle",
                        "fiber_force",
                        "active_fiber_force",
                        "passive_fiber_force",
                    )
                ),
                *(
                    f"muscle.{name}.moment_arm.{coordinate}"
                    for name in fixture.MUSCLE_NAMES
                    for coordinate in fixture.COORDINATE_NAMES
                ),
                *(
                    f"muscle.{name}.path.{point}.{axis}"
                    for name in fixture.MUSCLE_NAMES
                    for point in ("p1", "p2")
                    for axis in ("x", "y", "z")
                ),
                *(
                    f"reserve.{name}.{column}"
                    for name in fixture.RESERVE_NAMES
                    for column in ("control", "generalized_force", "fraction")
                ),
                *(
                    f"joint.{joint}.reaction.{suffix}"
                    for joint, _ in native_descriptors.JOINT_NAMES
                    for suffix in ("fx", "fy", "mz")
                ),
                *(
                    f"joint.{joint}.reaction_oracle.{suffix}"
                    for joint, _ in native_descriptors.JOINT_NAMES
                    for suffix in ("fx", "fy", "mz")
                ),
                *(
                    f"joint.{joint}.reaction_residual.{suffix}"
                    for joint, _ in native_descriptors.JOINT_NAMES
                    for suffix in ("fx", "fy", "mz")
                ),
                "diagnostics.moment_balance_residual",
                "diagnostics.kkt_residual",
                "diagnostics.muscle_force_consistency_residual",
                "diagnostics.muscle_geometry_residual",
                "diagnostics.joint_reaction_force_residual",
                "diagnostics.joint_reaction_moment_residual",
                "diagnostics.control_bound_violation",
                "diagnostics.moment_arm_rank",
                "diagnostics.moment_arm_condition_number",
                "diagnostics.reserve_fraction_max",
            ),
        )
    except NormalizationError:
        return None, None
    return native, None


def _loads_from_native(native: Any, index: int) -> analytic.ExternalLoadFrame:
    return analytic.ExternalLoadFrame(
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


def verify_oracles(
    series: CanonicalSeries, record: Mapping[str, Any], samples_bytes: bytes
) -> tuple[VerificationCheck, ...]:
    """Run the independent muscle geometry, physiology, recruitment and reaction oracles."""
    criteria = fixture.fit_criteria()
    try:
        configuration = factor_case_values(record)
        config = case.configuration_from_values(configuration)
    except (NormalizationError, pins.OpenSimAuthorityError) as error:
        return _failed_oracle_checks(criteria, str(error))
    native, _ = _native_context(samples_bytes)
    if native is None:
        return _failed_oracle_checks(
            criteria,
            "the native columns for independent verification are absent or malformed",
        )
    rows = native.rows
    if rows != len(series.t):
        return _failed_oracle_checks(criteria, "the native sample table has another row count")
    geometry_worst = 0.0
    force_worst = 0.0
    reserve_worst = 0.0
    moment_worst = 0.0
    kkt_worst = 0.0
    bound_worst = 0.0
    jr_force_worst = 0.0
    jr_moment_worst = 0.0
    net_moment_worst = 0.0
    rank_worst = 3
    condition_max = 0.0
    for index in range(rows):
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
        load = _loads_from_native(native, index)
        geometry = analytic.muscle_geometry(q, qd)
        for spec in fixture.MUSCLE_SPECS:
            geom = geometry[spec.name]
            observed_len = native.columns[f"muscle.{spec.name}.length"][index]
            geometry_worst = max(
                geometry_worst,
                abs(observed_len - geom.length_m),
                abs(native.columns[f"muscle.{spec.name}.length_oracle"][index] - geom.length_m),
            )
            for coordinate_index, coordinate in enumerate(fixture.COORDINATE_NAMES):
                observed_arm = native.columns[f"muscle.{spec.name}.moment_arm.{coordinate}"][index]
                geometry_worst = max(
                    geometry_worst,
                    abs(observed_arm - geom.moment_arms_m[coordinate_index]),
                )
            for point_name, oracle_point in (("p1", geom.origin_m), ("p2", geom.insertion_m)):
                for axis_index, axis in enumerate(("x", "y", "z")):
                    expected = (
                        oracle_point[0]
                        if axis_index == 0
                        else oracle_point[1]
                        if axis_index == 1
                        else 0.0
                    )
                    geometry_worst = max(
                        geometry_worst,
                        abs(
                            native.columns[f"muscle.{spec.name}.path.{point_name}.{axis}"][index]
                            - expected
                        ),
                    )
            fopt = analytic.inextensible_tendon_active_force(spec, q, qd, geometry=geom)
            activation = native.columns[f"muscle.{spec.name}.activation"][index]
            observed_force = native.columns[f"muscle.{spec.name}.force"][index]
            expected_force = activation * fopt
            force_worst = max(
                force_worst,
                abs(observed_force - expected_force),
                abs(native.columns[f"muscle.{spec.name}.force_oracle"][index] - expected_force),
                abs(
                    native.columns[f"muscle.{spec.name}.force_model_residual"][index]
                    - abs(observed_force - expected_force)
                ),
            )
        frame = analytic.analyze_frame(
            q,
            qd,
            qdd,
            load,
            reserve_optimal_force_nm=config.reserve_optimal_force_nm,
        )
        controls = tuple(
            [native.columns[f"muscle.{name}.activation"][index] for name in fixture.MUSCLE_NAMES]
            + [native.columns[f"reserve.{name}.control"][index] for name in fixture.RESERVE_NAMES]
        )
        lower = (
            *[spec.min_control for spec in fixture.MUSCLE_SPECS],
            *[reserve.min_control for reserve in fixture.RESERVE_SPECS],
        )
        upper = (
            *[spec.max_control for spec in fixture.MUSCLE_SPECS],
            *[reserve.max_control for reserve in fixture.RESERVE_SPECS],
        )
        for column, value in enumerate(controls):
            bound_worst = max(
                bound_worst,
                max(0.0, lower[column] - value),
                max(0.0, value - upper[column]),
            )
        opensim_moments = tuple(
            native.columns[f"joint.{name}.net_moment"][index] for name in fixture.COORDINATE_NAMES
        )
        oracle_moments = tuple(
            native.columns[f"joint.{name}.analytic_net_moment"][index]
            for name in fixture.COORDINATE_NAMES
        )
        net_moment_worst = max(
            net_moment_worst,
            max(abs(opensim_moments[k] - oracle_moments[k]) for k in range(3)),
            max(abs(opensim_moments[k] - frame.net_moments_nm[k]) for k in range(3)),
            max(abs(oracle_moments[k] - frame.net_moments_nm[k]) for k in range(3)),
        )
        moment_residual = analytic.moment_balance_residual(controls, frame.columns, opensim_moments)
        moment_worst = max(
            moment_worst,
            moment_residual,
            max(
                abs(native.columns[f"joint.{name}.moment_balance_residual"][index])
                for name in fixture.COORDINATE_NAMES
            ),
        )
        kkt = analytic.kkt_residual(
            controls,
            frame.columns,
            lower,
            upper,
            activation_exponent=config.activation_exponent,
        )
        kkt_worst = max(kkt_worst, kkt, abs(native.columns["diagnostics.kkt_residual"][index]))
        # Reserve forces and fractions against the configured optimal force.
        for reserve_index, reserve_name in enumerate(fixture.RESERVE_NAMES):
            control = controls[len(fixture.MUSCLE_NAMES) + reserve_index]
            expected_generalized = control * config.reserve_optimal_force_nm
            reserve_worst = max(
                reserve_worst,
                abs(
                    native.columns[f"reserve.{reserve_name}.generalized_force"][index]
                    - expected_generalized
                ),
            )
            bound_worst = max(
                bound_worst,
                abs(native.columns[f"reserve.{reserve_name}.fraction"][index] - abs(control)),
            )
        muscle_forces = {
            name: native.columns[f"muscle.{name}.force"][index] for name in fixture.MUSCLE_NAMES
        }
        reactions = analytic.joint_reactions(q, qd, qdd, muscle_forces, load)
        for joint_name, _ in native_descriptors.JOINT_NAMES:
            oracle = reactions[joint_name]
            observed_fx = native.columns[f"joint.{joint_name}.reaction.fx"][index]
            observed_fy = native.columns[f"joint.{joint_name}.reaction.fy"][index]
            observed_mz = native.columns[f"joint.{joint_name}.reaction.mz"][index]
            jr_force_worst = max(
                jr_force_worst,
                abs(observed_fx - oracle.force_n[0]),
                abs(observed_fy - oracle.force_n[1]),
                abs(
                    native.columns[f"joint.{joint_name}.reaction_oracle.fx"][index]
                    - oracle.force_n[0]
                ),
                abs(
                    native.columns[f"joint.{joint_name}.reaction_oracle.fy"][index]
                    - oracle.force_n[1]
                ),
            )
            jr_moment_worst = max(
                jr_moment_worst,
                abs(observed_mz - oracle.moment_z_nm),
                abs(
                    native.columns[f"joint.{joint_name}.reaction_oracle.mz"][index]
                    - oracle.moment_z_nm
                ),
            )
        # Identifiability diagnostic from the independent moment-arm matrix.
        matrix = [
            [geometry[spec.name].moment_arms_m[coordinate] for spec in fixture.MUSCLE_SPECS]
            for coordinate in range(3)
        ]
        rank, _condition = analytic.rank_and_condition(matrix)
        rank_worst = min(rank_worst, rank)
        condition_max = max(condition_max, _condition)
    kkt_tolerance = float(criteria["kkt_optimality_residual_max"])
    bound_tolerance = float(criteria["control_bound_violation_max"])
    jr_force_tolerance = float(criteria["joint_reaction_force_residual_max_n"])
    jr_moment_tolerance = float(criteria["joint_reaction_moment_residual_max_nm"])
    moment_tolerance = float(criteria["moment_balance_residual_max_nm"])
    recruitment_ratio = max(
        kkt_worst / kkt_tolerance,
        bound_worst / bound_tolerance,
        moment_worst / moment_tolerance,
        reserve_worst / moment_tolerance,
    )
    joint_reaction_ratio = max(
        jr_force_worst / jr_force_tolerance,
        jr_moment_worst / jr_moment_tolerance,
    )
    checks = [
        _make_check(
            "muscle-geometry-oracle",
            "muscle-geometry",
            "OpenSim muscle geometry against the independent planar geometry oracle",
            "recompute path lengths, moment arms and path-point positions from native "
            "coordinates and compare with native MuscleAnalysis columns",
            float(criteria["muscle_geometry_residual_max_m"]),
            "m",
            geometry_worst,
            geometry_worst <= float(criteria["muscle_geometry_residual_max_m"]),
            f"{rows} samples checked over {len(fixture.MUSCLE_SPECS)} muscles and 3 coordinates",
        ),
        _make_check(
            "muscle-force-oracle",
            "muscle-physiology",
            "OpenSim estimated muscle forces against the independent Thelen oracle",
            "recompute activation times independent Thelen inextensible-tendon active force "
            "scale and compare with native muscle force columns",
            float(criteria["muscle_force_consistency_residual_max_n"]),
            "N",
            force_worst,
            force_worst <= float(criteria["muscle_force_consistency_residual_max_n"]),
            f"{rows} samples checked over {len(fixture.MUSCLE_SPECS)} muscles",
        ),
        _make_check(
            "recruitment-kkt-oracle",
            "recruitment",
            "Estimated recruitment controls against the independent bounded least-norm KKT "
            "oracle and moment balance",
            "recompute the recruitment matrix from independent muscle moment arms, Thelen "
            "active force scales and reserve optimal force; check bounds, moment balance and "
            "KKT stationarity/complementarity",
            1.0,
            "1",
            recruitment_ratio,
            recruitment_ratio <= 1.0,
            f"max residual/tolerance ratio {recruitment_ratio:.3e}; kkt residual "
            f"{kkt_worst:.3e} (bound {kkt_tolerance:g}); bound violation {bound_worst:.3e} "
            f"(bound {bound_tolerance:g}); moment balance residual {moment_worst:.3e} N*m; "
            f"reserve force residual {reserve_worst:.3e} N*m (bound {moment_tolerance:g} N*m)",
        ),
        _make_check(
            "multibody-net-moment-oracle",
            "inverse-dynamics",
            "OpenSim net moments against the independent planar multibody oracle",
            "recompute net generalized joint moments independently from native kinematics, "
            "differentiated speeds/accelerations, declared segment mass/inertia and external "
            "force/CoP/moment columns",
            float(criteria["net_moment_oracle_residual_max_nm"]),
            "N*m",
            net_moment_worst,
            net_moment_worst <= float(criteria["net_moment_oracle_residual_max_nm"]),
            f"{rows} samples checked over 3 joints",
        ),
        _make_check(
            "joint-reaction-oracle",
            "joint-reaction",
            "OpenSim modeled joint reactions against the independent Newton-Euler oracle",
            "recompute hip/knee/ankle child-in-ground reaction wrenches independently from "
            "native kinematics, segment inertias, gravity, external load and estimated muscle "
            "forces; compare with OpenSim JointReaction and native oracle columns",
            1.0,
            "1",
            joint_reaction_ratio,
            joint_reaction_ratio <= 1.0,
            f"max residual/tolerance ratio {joint_reaction_ratio:.3e}; force residual "
            f"{jr_force_worst:.3e} N (bound {jr_force_tolerance:g} N); moment residual "
            f"{jr_moment_worst:.3e} N*m (bound {jr_moment_tolerance:g} N*m)",
        ),
        _make_check(
            "recruitment-identifiability",
            "recruitment",
            "Recruitment matrix rank and null-space identifiability diagnostic",
            "recompute the muscle moment-arm matrix rank and condition number from the "
            "independent geometry oracle across the trial",
            10.0,
            "1",
            condition_max,
            rank_worst == 3 and condition_max <= 10.0,
            f"moment-arm matrix rank {rank_worst}; condition number max {condition_max:.3f}; "
            f"{len(fixture.MUSCLE_SPECS)} muscles vs 3 joint-moment constraints leaves a "
            f"{len(fixture.MUSCLE_SPECS) - rank_worst}-dimensional muscle-force null space",
        ),
    ]
    return tuple(checks)


def _synchronization_oracle(
    series: CanonicalSeries, record: Mapping[str, Any]
) -> VerificationCheck:
    criteria = fixture.fit_criteria()
    tolerance = float(criteria["synchronization_time_error_max_s"])
    value = record.get("synchronization_time_error_max_s")
    summary = record.get("summary")
    if (not isinstance(value, (int, float)) or isinstance(value, bool)) and isinstance(
        summary, Mapping
    ):
        value = summary.get("synchronization_time_error_max_s")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _make_check(
            "synchronization-oracle",
            "synchronization",
            "Recorded kinematics/external-load synchronization within the declared bound",
            "compare the worker's largest absolute time difference between the synchronized "
            "recordings with the predeclared synchronization time-error bound",
            tolerance,
            "s",
            None,
            False,
            "no numeric synchronization error",
        )
    number = float(value)
    passed = math.isfinite(number) and number <= tolerance
    return _make_check(
        "synchronization-oracle",
        "synchronization",
        "Recorded kinematics/external-load synchronization within the declared bound",
        "compare the worker's largest absolute time difference between the synchronized "
        "recordings with the predeclared synchronization time-error bound",
        tolerance,
        "s",
        number,
        passed,
        f"{len(series.t)} synchronized samples",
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
        _canonical_sign_oracle(series, samples_bytes),
        *verify_oracles(series, record, samples_bytes),
        _synchronization_oracle(series, record),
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
    metadata = fixture.metadata_object()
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
        "applicability": (
            "one synthetic planar-leg muscle-actuated OpenSim fixture; estimated muscle "
            "forces/activations and modeled joint reactions only"
        ),
        "calibration_vs_validation": (
            "calibration: declared identity on calibrated SI inputs and an authored reference "
            "model; validation: numerical agreement with independent analytical oracles on the "
            "synthetic fixture only, not empirical validation against measured human data"
        ),
        "identifiability": metadata["musculoskeletal_model"]["recruitment_assumptions"][
            "identifiability"
        ],
        "methods": fixture.METHODS,
    }
