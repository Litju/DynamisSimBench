"""The OpenSim planar swing-leg optimal-control realization as domain definitions.

Engine-free. This is the reviewed source of the benchmark release, scenario, realization,
system under test, execution environments and study. Their semantic digests are pinned in
:mod:`.pins`; the worker compares a request with those pins, never with a value the
request supplies about itself.

The prediction and tracking problem statements are distinct named tasks everywhere they
appear. The declared objective, dynamics, bounds, mesh ladder, solver settings, gates and
claim ceiling are shared with :mod:`.fixture` and the materialized problem asset.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.opensim.optimal_control import contract, fixture, pins
from dynamisbench.domain.spec.benchmark import BenchmarkRelease, CredibilityLevel
from dynamisbench.domain.spec.capability import (
    Capability,
    CapabilityDeclaration,
    CapabilityRequirement,
    EngineBinding,
)
from dynamisbench.domain.spec.environment import (
    ComponentKind,
    EnvironmentDefinition,
    EnvironmentRequirement,
)
from dynamisbench.domain.spec.identifiers import (
    BenchmarkId,
    BenchmarkRef,
    Comparator,
    EnvironmentId,
    EnvironmentRef,
    FactorId,
    MetricId,
    QuantityId,
    RealizationId,
    RealizationRef,
    ScenarioId,
    StudyId,
    SUTId,
    SUTRef,
    VersionClause,
    VersionSpecifier,
)
from dynamisbench.domain.spec.metrics import (
    AggregationMethod,
    ComparisonOperator,
    MetricAggregation,
    MetricCriterion,
    MetricDefinition,
)
from dynamisbench.domain.spec.quantities import (
    BASE_DIMENSION_NAMES,
    CanonicalUnit,
    Handedness,
    PhysicalDimension,
    QuantityDefinition,
    ReferenceFrame,
    SamplingKind,
    SamplingSemantics,
    SignConvention,
    TimeBasis,
    TimeBasisKind,
    UncertaintyMetadata,
    canonical_unit_dimension,
)
from dynamisbench.domain.spec.realizations import (
    AssetReference,
    ConfigurationEntry,
    NormalizationTransform,
    RealizationDefinition,
    RealizationQuantityMapping,
)
from dynamisbench.domain.spec.scenarios import (
    EventDefinition,
    QuantityAssignment,
    ScenarioDefinition,
)
from dynamisbench.domain.spec.studies import (
    FactorRole,
    FactorTarget,
    FactorTargetKind,
    StudyDefinition,
    UncertaintyFactorDefinition,
    UniformRange,
)
from dynamisbench.domain.spec.sut import (
    SUTDefinition,
    SUTInterface,
    SUTInterfaceKind,
    SUTKind,
    SUTProvenance,
)
from dynamisbench.identity import semantic_sha256
from dynamisbench.planning.factors import FactorAssignment, FactorCase, FactorValue

__all__ = [
    "PUBLISHED_QUANTITY_IDS",
    "OpenSimOptimalControlConfiguration",
    "authority_digests",
    "benchmark_release",
    "configuration_from_assignments",
    "configuration_from_values",
    "environment_definition",
    "factor_case",
    "nominal_factor_case",
    "realization_definition",
    "scenario_definition",
    "study_definition",
    "system_under_test",
]

DURATION_S: Final = fixture.DURATION_S
STATE_NAMES: Final = ("hip_angle", "knee_angle", "hip_speed", "knee_speed")
CONTROL_NAMES: Final = fixture.ACTUATOR_NAMES

PUBLISHED_QUANTITY_IDS: Final = (
    "q.opensim.oc-hip-angle",
    "q.opensim.oc-knee-angle",
    "q.opensim.oc-hip-speed",
    "q.opensim.oc-knee-speed",
    "q.opensim.oc-hip-control",
    "q.opensim.oc-knee-control",
    "q.opensim.oc-hip-torque",
    "q.opensim.oc-knee-torque",
    "q.opensim.oc-reference-hip-angle",
    "q.opensim.oc-reference-knee-angle",
    "q.opensim.oc-oracle-hip-angle",
    "q.opensim.oc-oracle-knee-angle",
    "q.opensim.oc-oracle-hip-speed",
    "q.opensim.oc-oracle-knee-speed",
    "q.opensim.oc-oracle-hip-control",
    "q.opensim.oc-oracle-knee-control",
    "q.opensim.oc-dynamics-defect-value-max",
    "q.opensim.oc-dynamics-defect-speed-max",
    "q.opensim.oc-objective",
    "q.opensim.oc-objective-effort",
    "q.opensim.oc-objective-tracking",
    "q.opensim.oc-objective-relative-error",
    "q.opensim.oc-state-value-error-max",
    "q.opensim.oc-state-speed-error-max",
    "q.opensim.oc-control-error-max",
    "q.opensim.oc-bound-violation-max",
    "q.opensim.oc-rk4-endpoint-value-error",
    "q.opensim.oc-rk4-endpoint-speed-error",
    "q.opensim.oc-mesh-relative-change-fine",
    "q.opensim.oc-quadrature-relative-error",
    "q.opensim.oc-oracle-shooting-residual-max",
    "q.opensim.oc-oracle-step-halving-relative-change",
)

_WORLD: Final = ReferenceFrame(
    frame_id="world",
    parent="global",
    axis_labels=("x", "y", "z"),
    handedness=Handedness.RIGHT,
    description="Right-handed canonical world frame: x anterior, y left, z up; gravity -z.",
)
_GROUND: Final = ReferenceFrame(
    frame_id="opensim-ground",
    parent="global",
    axis_labels=("x", "y", "z"),
    handedness=Handedness.RIGHT,
    description=(
        "Right-handed OpenSim ground frame: x forward, y up, z right; gravity -y. "
        "The planar swing leg moves in the x-y plane and all angles are about z."
    ),
)
_HINGE: Final = ReferenceFrame(
    frame_id="joint-hinge",
    parent="world",
    axis_labels=("hinge",),
    description="Each joint's own PinJoint hinge axis about z, fixed in its parent frame.",
)
_SCALAR: Final = ReferenceFrame(
    frame_id="scalar",
    parent="world",
    axis_labels=("value",),
    description="A frame-independent scalar.",
)
_ANGLE_SIGN: Final = SignConvention(
    positive_direction=(
        "positive generalized coordinate is a positive right-handed rotation about the "
        "OpenSim ground +z axis at the hip or knee PinJoint (radians); this is the "
        "declared synthetic planar angle, not an anatomical angle"
    )
)
_SPEED_SIGN: Final = SignConvention(
    positive_direction=(
        "positive generalized speed is the time derivative of the declared hinge angle "
        "in radians per second"
    )
)
_CONTROL_SIGN: Final = SignConvention(
    positive_direction=(
        "dimensionless normalized actuator control in [-bound, +bound]; positive control "
        "commands positive generalized torque about +z"
    )
)
_TORQUE_SIGN: Final = SignConvention(
    positive_direction=(
        "generalized torque about the OpenSim ground +z axis in N*m, equal to the "
        "actuator optimal force times the normalized control"
    )
)
_OBJECTIVE_SIGN: Final = SignConvention(
    positive_direction=(
        "a non-negative objective time integral in seconds (s): dimensionless squared "
        "controls plus squared angle errors weighted by 1/rad^2 integrated over time"
    )
)
_MAGNITUDE_SIGN: Final = SignConvention(
    positive_direction="a non-negative Euclidean or absolute magnitude"
)
# The output grid depends on the configured finest mesh N: period_s = 0.6 / (2N), giving
# 0.015 s (66.67 Hz) at N=20 and 0.0075 s (133.33 Hz) at N=40. A single canonical rate would
# be false across the two meshes, so the quantity declaration carries no fixed rate and the
# per-run canonical catalogue records the true period from the sealed record.
_MESH_SAMPLED: Final = SamplingSemantics(
    kind=SamplingKind.IRREGULAR,
    notes=(
        "mesh-dependent uniform output grid: 0.015 s (66.67 Hz) at N=20 and 0.0075 s "
        "(133.33 Hz) at N=40; the per-run catalogue carries the true sample_period_s",
    ),
)
_SINGLE: Final = SamplingSemantics(kind=SamplingKind.SINGLE_SAMPLE)
_START: Final = TimeBasis(kind=TimeBasisKind.RELATIVE_TO_START)
_NUMERICAL: Final = UncertaintyMetadata(
    characterization=(
        "numerical solver, optimizer and independent pure-Python dynamics/oracle "
        "residuals only; synthetic noise-free fixture, no measurement uncertainty and no "
        "empirical validity claim"
    )
)


def _exact(version: str) -> VersionSpecifier:
    return VersionSpecifier(clauses=(VersionClause(comparator=Comparator.EXACT, version=version),))


def _quantity(
    quantity_id: str,
    label: str,
    description: str,
    unit: str,
    *,
    frame: ReferenceFrame = _SCALAR,
    sign: SignConvention = _MAGNITUDE_SIGN,
    sampling: SamplingSemantics = _MESH_SAMPLED,
) -> QuantityDefinition:
    canonical = CanonicalUnit(expression=unit)
    exponents = canonical_unit_dimension(canonical.expression)
    dimension = PhysicalDimension(
        **{
            name: value
            for name, value in zip(BASE_DIMENSION_NAMES, exponents, strict=True)
            if value
        }
    )
    return QuantityDefinition(
        quantity_id=QuantityId(quantity_id),
        version="1.0.0",
        label=label,
        description=description,
        dimension=dimension,
        unit=canonical,
        frame=frame,
        sign_convention=sign,
        time_basis=_START,
        sampling=sampling,
        uncertainty=_NUMERICAL,
    )


def _quantities() -> tuple[QuantityDefinition, ...]:
    quantities: list[QuantityDefinition] = [
        _quantity(
            "q.opensim.oc-task",
            "Optimal-control task code",
            "Configured task code: 0 prediction, 1 tracking; the two named problem "
            "statements are distinct.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-control-bound",
            "Normalized control bound",
            "Configured symmetric normalized control bound in the admitted range [0.05, 1.0]; "
            "a low admitted bound may legitimately end unsuccessfully (for example 0.2 at "
            "N=20 fails mesh convergence).",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-mesh-intervals",
            "Finest mesh interval count",
            "Configured finest Hermite-Simpson mesh interval count in {20, 40}; the run "
            "solves the ladder N/4, N/2, N.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-max-iterations",
            "Maximum IPOPT iterations per solve",
            "Configured integer IPOPT iteration budget in [3, 1000] per mesh level.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-hip-angle",
            "Hip angle",
            "Optimized generalized hip coordinate in the declared planar swing-leg model.",
            "1",
            frame=_HINGE,
            sign=_ANGLE_SIGN,
        ),
        _quantity(
            "q.opensim.oc-knee-angle",
            "Knee angle",
            "Optimized generalized knee coordinate in the declared planar swing-leg model.",
            "1",
            frame=_HINGE,
            sign=_ANGLE_SIGN,
        ),
        _quantity(
            "q.opensim.oc-hip-speed",
            "Hip angular speed",
            "Optimized time derivative of the hip coordinate.",
            "1",
            frame=_HINGE,
            sign=_SPEED_SIGN,
        ),
        _quantity(
            "q.opensim.oc-knee-speed",
            "Knee angular speed",
            "Optimized time derivative of the knee coordinate.",
            "1",
            frame=_HINGE,
            sign=_SPEED_SIGN,
        ),
        _quantity(
            "q.opensim.oc-hip-control",
            "Hip normalized control",
            "Optimized normalized hip torque actuator control within [-bound, +bound].",
            "1",
            frame=_HINGE,
            sign=_CONTROL_SIGN,
        ),
        _quantity(
            "q.opensim.oc-knee-control",
            "Knee normalized control",
            "Optimized normalized knee torque actuator control within [-bound, +bound].",
            "1",
            frame=_HINGE,
            sign=_CONTROL_SIGN,
        ),
        _quantity(
            "q.opensim.oc-hip-torque",
            "Hip generalized torque",
            "Optimized generalized hip torque (40 N*m times normalized control).",
            "N*m",
            frame=_HINGE,
            sign=_TORQUE_SIGN,
        ),
        _quantity(
            "q.opensim.oc-knee-torque",
            "Knee generalized torque",
            "Optimized generalized knee torque (20 N*m times normalized control).",
            "N*m",
            frame=_HINGE,
            sign=_TORQUE_SIGN,
        ),
        _quantity(
            "q.opensim.oc-reference-hip-angle",
            "Tracking reference hip angle",
            "Declared synthetic smooth tracking reference hip angle at the sample time.",
            "1",
            frame=_HINGE,
            sign=_ANGLE_SIGN,
        ),
        _quantity(
            "q.opensim.oc-reference-knee-angle",
            "Tracking reference knee angle",
            "Declared synthetic smooth tracking reference knee angle at the sample time.",
            "1",
            frame=_HINGE,
            sign=_ANGLE_SIGN,
        ),
        _quantity(
            "q.opensim.oc-oracle-hip-angle",
            "Independent oracle hip angle",
            "Hip angle from the independent multiple-shooting Pontryagin oracle.",
            "1",
            frame=_HINGE,
            sign=_ANGLE_SIGN,
        ),
        _quantity(
            "q.opensim.oc-oracle-knee-angle",
            "Independent oracle knee angle",
            "Knee angle from the independent multiple-shooting Pontryagin oracle.",
            "1",
            frame=_HINGE,
            sign=_ANGLE_SIGN,
        ),
        _quantity(
            "q.opensim.oc-oracle-hip-speed",
            "Independent oracle hip speed",
            "Hip angular speed from the independent multiple-shooting Pontryagin oracle.",
            "1",
            frame=_HINGE,
            sign=_SPEED_SIGN,
        ),
        _quantity(
            "q.opensim.oc-oracle-knee-speed",
            "Independent oracle knee speed",
            "Knee angular speed from the independent multiple-shooting Pontryagin oracle.",
            "1",
            frame=_HINGE,
            sign=_SPEED_SIGN,
        ),
        _quantity(
            "q.opensim.oc-oracle-hip-control",
            "Independent oracle hip control",
            "Normalized hip control from the independent Pontryagin oracle with clipping.",
            "1",
            frame=_HINGE,
            sign=_CONTROL_SIGN,
        ),
        _quantity(
            "q.opensim.oc-oracle-knee-control",
            "Independent oracle knee control",
            "Normalized knee control from the independent Pontryagin oracle with clipping.",
            "1",
            frame=_HINGE,
            sign=_CONTROL_SIGN,
        ),
        _quantity(
            "q.opensim.oc-dynamics-defect-value-max",
            "Per-sample dynamics defect (angles)",
            "Largest angle-component defect between one interval of independent RK4 "
            "propagation and the returned Moco state at the next sample.",
            "1",
            sign=_MAGNITUDE_SIGN,
        ),
        _quantity(
            "q.opensim.oc-dynamics-defect-speed-max",
            "Per-sample dynamics defect (speeds)",
            "Largest speed-component defect between one interval of independent RK4 "
            "propagation and the returned Moco state at the next sample.",
            "1",
            sign=_MAGNITUDE_SIGN,
        ),
        _quantity(
            "q.opensim.oc-objective",
            "Optimal-control objective",
            "Moco objective value of the finest mesh solution under the declared task "
            "objective; effort only for prediction and effort plus weight-20 (1/rad^2) "
            "angle tracking for tracking; the time integral has unit s.",
            "s",
            sign=_OBJECTIVE_SIGN,
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-objective-effort",
            "Optimal-control effort term",
            "Effort component of the finest-mesh Moco objective, the time integral of "
            "dimensionless u_hip^2 + u_knee^2, with unit s.",
            "s",
            sign=_OBJECTIVE_SIGN,
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-objective-tracking",
            "Optimal-control tracking term",
            "Tracking component of the finest-mesh Moco objective; zero for prediction, "
            "time integral of 20 (1/rad^2) times squared hip and knee angle errors for "
            "tracking, with unit s.",
            "s",
            sign=_OBJECTIVE_SIGN,
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-objective-relative-error",
            "Relative objective error against the oracle",
            "Absolute final-mesh objective difference from the independent oracle divided "
            "by the oracle objective magnitude.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-state-value-error-max",
            "Maximum state angle error against the oracle",
            "Largest absolute hip or knee angle difference from the independent oracle at "
            "the finest mesh.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-state-speed-error-max",
            "Maximum state speed error against the oracle",
            "Largest absolute hip or knee speed difference from the independent oracle at "
            "the finest mesh.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-control-error-max",
            "Maximum control error against the oracle away from switches",
            "Largest absolute normalized control difference from the independent oracle "
            "on samples away from bound switches as predeclared.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-bound-violation-max",
            "Maximum bound violation",
            "Largest endpoint, state-bound or normalized-control-bound violation over the "
            "finest mesh.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-rk4-endpoint-value-error",
            "RK4 re-integration endpoint angle error",
            "Largest absolute final hip or knee angle error after independent RK4 "
            "re-integration of the returned controls.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-rk4-endpoint-speed-error",
            "RK4 re-integration endpoint speed error",
            "Largest absolute final hip or knee speed error after independent RK4 "
            "re-integration of the returned controls.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-mesh-relative-change-fine",
            "Finest mesh objective relative change",
            "|J(N) - J(N/2)| / J(N) at the finest mesh; mesh convergence uses "
            "worker-reported coarse-level objectives because coarse trajectories are not "
            "sealed, and only the finest trajectory/objective is independently verified.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-quadrature-relative-error",
            "Quadrature objective relative error",
            "Relative difference between independent composite Simpson objective "
            "quadrature and Moco's finest-mesh objective.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-oracle-shooting-residual-max",
            "Oracle shooting residual maximum",
            "Largest absolute multiple-shooting continuity or endpoint residual of the "
            "independent oracle.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.oc-oracle-step-halving-relative-change",
            "Oracle step-halving relative objective change",
            "Relative objective change of the independent oracle under RK4 step-halving.",
            "1",
            sampling=_SINGLE,
        ),
    ]
    return tuple(quantities)


def _metric(
    metric_id: str,
    label: str,
    description: str,
    quantity: str,
    method: AggregationMethod,
    criterion: tuple[ComparisonOperator, float] | None = None,
) -> MetricDefinition:
    return MetricDefinition(
        metric_id=MetricId(metric_id),
        version="1.0.0",
        label=label,
        description=description,
        quantity=QuantityId(quantity),
        aggregation=MetricAggregation(method=method),
        criterion=None
        if criterion is None
        else MetricCriterion(operator=criterion[0], threshold=criterion[1]),
    )


_METRICS: Final = (
    (
        "m.opensim.oc-objective-relative-error.maximum",
        "Relative objective error against the independent oracle",
        "Predeclared verification criterion: relative objective error <= 1e-3 at the finest mesh.",
        "q.opensim.oc-objective-relative-error",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, fixture.GATES["objective_error_relative_max"]),
    ),
    (
        "m.opensim.oc-state-value-error.maximum",
        "Maximum state angle error against the independent oracle",
        "Predeclared verification criterion: maximum angle error <= 2e-3 rad.",
        "q.opensim.oc-state-value-error-max",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, fixture.GATES["state_value_error_max_rad"]),
    ),
    (
        "m.opensim.oc-state-speed-error.maximum",
        "Maximum state speed error against the independent oracle",
        "Predeclared verification criterion: maximum speed error <= 2e-2 rad/s.",
        "q.opensim.oc-state-speed-error-max",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, fixture.GATES["state_speed_error_max_rad_s"]),
    ),
    (
        "m.opensim.oc-control-error.maximum",
        "Maximum control error against the independent oracle away from switches",
        "Predeclared verification criterion: maximum normalized control error <= 1e-2 "
        "away from bound switches.",
        "q.opensim.oc-control-error-max",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, fixture.GATES["control_error_max"]),
    ),
    (
        "m.opensim.oc-bound-violation.maximum",
        "Maximum bound violation",
        "Predeclared verification criterion: endpoint, state and control bound violation <= 1e-6.",
        "q.opensim.oc-bound-violation-max",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, fixture.GATES["bound_violation_max"]),
    ),
    (
        "m.opensim.oc-quadrature-relative-error.maximum",
        "Quadrature objective relative error",
        "Predeclared verification criterion: independent quadrature objective relative "
        "error <= 1e-4.",
        "q.opensim.oc-quadrature-relative-error",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, fixture.GATES["quadrature_objective_relative_max"]),
    ),
    (
        "m.opensim.oc-hip-torque.maximum",
        "Peak absolute hip generalized torque",
        "Maximum absolute optimized hip generalized torque over the finest mesh "
        "(reported, no criterion).",
        "q.opensim.oc-hip-torque",
        AggregationMethod.MAXIMUM,
        None,
    ),
)
METRIC_IDS: Final = tuple(entry[0] for entry in _METRICS)

QUANTITY_MAPPINGS: Final = (
    ("q.opensim.oc-hip-angle", "state.hip_angle", "identity"),
    ("q.opensim.oc-knee-angle", "state.knee_angle", "identity"),
    ("q.opensim.oc-hip-speed", "state.hip_speed", "identity"),
    ("q.opensim.oc-knee-speed", "state.knee_speed", "identity"),
    ("q.opensim.oc-hip-control", "control.tau_hip", "identity"),
    ("q.opensim.oc-knee-control", "control.tau_knee", "identity"),
    ("q.opensim.oc-hip-torque", "torque.tau_hip_nm", "identity"),
    ("q.opensim.oc-knee-torque", "torque.tau_knee_nm", "identity"),
    ("q.opensim.oc-reference-hip-angle", "reference.hip_angle", "identity"),
    ("q.opensim.oc-reference-knee-angle", "reference.knee_angle", "identity"),
    ("q.opensim.oc-oracle-hip-angle", "oracle.hip_angle", "identity"),
    ("q.opensim.oc-oracle-knee-angle", "oracle.knee_angle", "identity"),
    ("q.opensim.oc-oracle-hip-speed", "oracle.hip_speed", "identity"),
    ("q.opensim.oc-oracle-knee-speed", "oracle.knee_speed", "identity"),
    ("q.opensim.oc-oracle-hip-control", "oracle.control.tau_hip", "identity"),
    ("q.opensim.oc-oracle-knee-control", "oracle.control.tau_knee", "identity"),
    ("q.opensim.oc-dynamics-defect-value-max", "dynamics_defect.value_max", "identity"),
    ("q.opensim.oc-dynamics-defect-speed-max", "dynamics_defect.speed_max", "identity"),
    ("q.opensim.oc-objective", "record.summary.objective", "identity"),
    ("q.opensim.oc-objective-effort", "record.summary.objective_effort", "identity"),
    ("q.opensim.oc-objective-tracking", "record.summary.objective_tracking", "identity"),
    (
        "q.opensim.oc-objective-relative-error",
        "record.summary.relative_objective_error",
        "identity",
    ),
    (
        "q.opensim.oc-state-value-error-max",
        "record.summary.state_value_error_max_rad",
        "identity",
    ),
    (
        "q.opensim.oc-state-speed-error-max",
        "record.summary.state_speed_error_max_rad_s",
        "identity",
    ),
    ("q.opensim.oc-control-error-max", "record.summary.control_error_max", "identity"),
    ("q.opensim.oc-bound-violation-max", "record.summary.bound_violation_max", "identity"),
    (
        "q.opensim.oc-rk4-endpoint-value-error",
        "record.summary.rk4_endpoint_value_error_rad",
        "identity",
    ),
    (
        "q.opensim.oc-rk4-endpoint-speed-error",
        "record.summary.rk4_endpoint_speed_error_rad_s",
        "identity",
    ),
    (
        "q.opensim.oc-mesh-relative-change-fine",
        "record.summary.mesh_relative_change_fine",
        "identity",
    ),
    (
        "q.opensim.oc-quadrature-relative-error",
        "record.summary.quadrature_relative_error",
        "identity",
    ),
    (
        "q.opensim.oc-oracle-shooting-residual-max",
        "record.summary.oracle_shooting_residual_max",
        "identity",
    ),
    (
        "q.opensim.oc-oracle-step-halving-relative-change",
        "record.summary.oracle_step_halving_relative_change",
        "identity",
    ),
)


def scenario_definition() -> ScenarioDefinition:
    return ScenarioDefinition(
        scenario_id=ScenarioId(pins.SCENARIO_ID),
        version=pins.SCENARIO_VERSION,
        label="Synchronized planar swing-leg optimal-control problem",
        description=(
            "Solve a constrained rest-to-rest planar two-link swing-leg optimal-control "
            "problem over 0.6 s with OpenSim Moco Hermite-Simpson collocation and IPOPT; "
            "either the prediction task minimizing normalized torque effort only or the "
            "distinct tracking task minimizing effort plus fixed weight-20 hip and knee "
            "angle tracking error."
        ),
        duration_s=DURATION_S,
        initial_conditions=(
            QuantityAssignment(
                quantity=QuantityId("q.opensim.oc-hip-angle"),
                value=fixture.INITIAL_STATE[0],
                unit=CanonicalUnit(expression="1"),
            ),
            QuantityAssignment(
                quantity=QuantityId("q.opensim.oc-knee-angle"),
                value=fixture.INITIAL_STATE[1],
                unit=CanonicalUnit(expression="1"),
            ),
            QuantityAssignment(
                quantity=QuantityId("q.opensim.oc-hip-speed"),
                value=fixture.INITIAL_STATE[2],
                unit=CanonicalUnit(expression="1"),
            ),
            QuantityAssignment(
                quantity=QuantityId("q.opensim.oc-knee-speed"),
                value=fixture.INITIAL_STATE[3],
                unit=CanonicalUnit(expression="1"),
            ),
        ),
        events=(
            EventDefinition(
                event_id="motion-start",
                label="Initial rest state at t = 0",
                expected_time_s=0.0,
                tolerance_s=1e-9,
            ),
            EventDefinition(
                event_id="motion-end",
                label="Terminal rest state at t = 0.6 s",
                expected_time_s=DURATION_S,
                tolerance_s=1e-9,
            ),
        ),
        required_capabilities=(
            CapabilityRequirement(
                capability=Capability.TRAJECTORY_OPTIMIZATION,
                essential=True,
                rationale=(
                    "The realization solves a real OpenSim Moco constrained trajectory "
                    "optimization problem."
                ),
            ),
        ),
    )


def benchmark_release() -> BenchmarkRelease:
    return BenchmarkRelease(
        benchmark_id=BenchmarkId(pins.BENCHMARK_ID),
        version=pins.BENCHMARK_VERSION,
        label="Planar swing-leg constrained optimal control with independent oracle",
        description=(
            "Authored synthetic planar two-link swing-leg model with two ideal torque "
            "actuators, rest-to-rest endpoint constraints, real OpenSim Moco "
            "MocoCasADiSolver/IPOPT Hermite-Simpson mesh ladder, named prediction and "
            "tracking problems, independent multiple-shooting Pontryagin oracle, "
            "independent RK4 re-integration and predeclared scientific gates."
        ),
        intended_use=(
            "Numerical and process qualification of real OpenSim 4.6 Moco constrained "
            "optimal control on a declared synthetic fixture, including active bound, "
            "mesh convergence, independent oracle agreement, feasibility, unsuccessful "
            "solver outcomes and honest failed runs."
        ),
        intended_non_use=(
            "Not human motion, not a controller, not a validated human or subject model, "
            "not measured data, not clinical and not empirical validation."
        ),
        conceptual_model=(
            "Two rigid planar bodies (thigh 8 kg, shank 5 kg) joined by a fixed-hip and "
            "knee PinJoint about z, gravity -y, two ideal CoordinateActuator torques with "
            "optimal forces 40 and 20 N*m and normalized bounds [-bound, +bound], rest-to-"
            "rest hip -0.35 to 0.5 rad and knee -0.3 to -0.3 rad over 0.6 s, minimizing "
            "integral of u_hip^2 + u_knee^2 (prediction) or plus fixed weight-20 squared "
            "hip and knee angle tracking error (tracking)."
        ),
        claim_ceiling=(
            "Numerical qualification of OpenSim Moco constrained optimal control in the "
            "declared synthetic fixture within predeclared gates. No human motion, "
            "controller, clinical, subject-specific or empirical validity claim."
        ),
        quantities=_quantities(),
        scenarios=(scenario_definition(),),
        metrics=tuple(_metric(*entry) for entry in _METRICS),
        credibility_hierarchy=(CredibilityLevel.BENCHMARK_REFERENCE_CASE,),
        assumptions=(
            "Rigid planar bodies, frictionless PinJoints about z, fixed ground, gravity "
            "-y, ideal torque actuators linear in normalized control, deterministic "
            "noise-free problem, double precision, Moco Hermite-Simpson collocation with "
            "CasADi solver and IPOPT, fresh cold start at each mesh level, no contacts, "
            "muscles, loads or external forces.",
        ),
        applicability_domain=(
            "One authored synthetic planar two-link swing leg; 0.6 s rest-to-rest "
            "problem; task choice factor in {0, 1} with task 0 prediction and task 1 "
            "tracking; admitted normalized control bound factor in [0.05, 1.0] nominal "
            "1.0 (admitted range, not a solver-success guarantee; low bounds may "
            "legitimately end unsuccessfully, e.g., 0.2 at N=20 fails mesh convergence); "
            "finest mesh interval choice in {20, 40} nominal 40 with ladder N/4, N/2, N; "
            "integer max-iterations factor in [3, 1000] nominal 1000; fixed tracking "
            "weight 20 (1/rad^2).",
        ),
        known_discrepancies=(
            "Synthetic fixture only; no human motion, measured data or empirical "
            "comparator is included.",
            "Prediction and tracking are distinct named problem statements; their "
            "objectives and solutions are not equivalent.",
            "MuJoCo forward simulation is not optimization; only equivalent joint angle, "
            "speed and generalized acceleration at the same state and torque are "
            "comparable, never optimal controls, objective values or solver residuals.",
        ),
        uncertainty_expectations=(
            "No stochastic process or random seed exists; only Moco/IPOPT numerical "
            "solver residuals, mesh discretization, independent oracle integration and "
            "quadrature approximations apply.",
        ),
    )


def _mapping(quantity: str, source: str, transform: str) -> RealizationQuantityMapping:
    return RealizationQuantityMapping(
        quantity=QuantityId(quantity),
        source=source,
        transform=NormalizationTransform(name=transform, version="1.0.0"),
    )


def realization_definition(
    *,
    model_sha256: str = contract.MODEL_SHA256,
    reference_sha256: str = contract.REFERENCE_SHA256,
    problem_sha256: str = contract.PROBLEM_SHA256,
) -> RealizationDefinition:
    return RealizationDefinition(
        realization_id=RealizationId(pins.REALIZATION_ID),
        version=pins.REALIZATION_VERSION,
        label="OpenSim 4.6 Moco swing-leg constrained optimal control",
        description=(
            "The declared synthetic planar swing-leg OpenSim model, tracking reference "
            "table and complete problem statement, executed through the isolated OpenSim "
            "worker's real MocoStudy with MocoCasADiSolver/IPOPT across an N/4, N/2, N "
            "Hermite-Simpson mesh ladder, with independent multiple-shooting Pontryagin, "
            "RK4 and quadrature verification."
        ),
        benchmark=BenchmarkRef(
            identifier=BenchmarkId(pins.BENCHMARK_ID), version=pins.BENCHMARK_VERSION
        ),
        engine=EngineBinding(engine=contract.ENGINE, specifier=_exact(contract.ENGINE_VERSION)),
        capabilities=(
            CapabilityDeclaration(
                capability=Capability.TRAJECTORY_OPTIMIZATION,
                summary=(
                    "OpenSim 4.6 Moco constrained trajectory optimization "
                    "(MocoCasADiSolver with IPOPT) for declared prediction and tracking "
                    "swing-leg problem statements over a fixed mesh ladder"
                ),
                limitations=(
                    "One admitted synthetic two-link swing-leg model and problem "
                    "statement; symmetric factor control bounds in [0.05, 1.0]; mesh "
                    "choice {20, 40}; integer iteration cap [3, 1000]; no arbitrary model, "
                    "no contacts, no muscles and no human motion.",
                ),
            ),
        ),
        quantity_mappings=tuple(_mapping(*entry) for entry in QUANTITY_MAPPINGS),
        engine_configuration=(
            ConfigurationEntry(name="engine", value=contract.ENGINE),
            ConfigurationEntry(name="engine-version", value=contract.ENGINE_VERSION),
            ConfigurationEntry(name="model", value=fixture.MODEL_NAME),
            ConfigurationEntry(name="reference-file", value=fixture.REFERENCE_FILE),
            ConfigurationEntry(name="problem-file", value=fixture.PROBLEM_FILE),
            ConfigurationEntry(name="solver", value="OpenSim-MocoCasADiSolver-IPOPT"),
            ConfigurationEntry(name="transcription-scheme", value=fixture.TRANSCRIPTION_SCHEME),
            ConfigurationEntry(name="mesh-ladder", value="N/4,N/2,N"),
            ConfigurationEntry(name="optim-convergence-tolerance", value="1e-7"),
            ConfigurationEntry(name="optim-constraint-tolerance", value="1e-7"),
            ConfigurationEntry(name="optim-hessian-approximation", value="limited-memory"),
            ConfigurationEntry(name="multibody-dynamics-mode", value="explicit"),
            ConfigurationEntry(name="parallel", value="0"),
            ConfigurationEntry(name="precision", value="float64"),
            ConfigurationEntry(name="task-choices", value="0-prediction-or-1-tracking"),
            ConfigurationEntry(name="control-bound-range", value="0.05-to-1-nominal-1"),
            ConfigurationEntry(name="mesh-interval-choices", value="20-or-40-nominal-40"),
            ConfigurationEntry(name="max-iterations-range", value="3-to-1000-nominal-1000"),
            ConfigurationEntry(name="tracking-weight-fixed", value="20"),
            ConfigurationEntry(name="seed-policy", value="no-random-process-deterministic"),
        ),
        assets=(
            AssetReference(
                asset_id="opensim-oc-model",
                path=pins.MODEL_SOURCE_PATH,
                description=(
                    "Declared synthetic planar two-link swing-leg OpenSim model (two "
                    "PinJoint bodies and two ideal CoordinateActuator torque actuators)."
                ),
                sha256=model_sha256,
            ),
            AssetReference(
                asset_id="opensim-oc-reference",
                path=pins.REFERENCE_SOURCE_PATH,
                description=(
                    "Smooth synthetic tracking reference table at 1 ms over 0.6 s for the "
                    "hip minimum-jerk and knee sine-squared angle trajectories."
                ),
                sha256=reference_sha256,
            ),
            AssetReference(
                asset_id="opensim-oc-problem",
                path=pins.PROBLEM_SOURCE_PATH,
                description=(
                    "Complete canonical problem statement for both named tasks: objective "
                    "terms, dynamics, bounds, endpoint constraints, mesh ladder, solver "
                    "settings, guess, budgets, predeclared gates, assumptions, "
                    "limitations and claim ceiling."
                ),
                sha256=problem_sha256,
            ),
        ),
        known_discrepancies=(
            "Synthetic planar two-link fixture; not human motion, not a human model, not "
            "measured data and no empirical validation.",
            "Prediction and tracking are distinct problem statements with different "
            "objectives; their outputs are never compared as equivalent.",
            "MuJoCo does not optimize here; only equivalent joint kinematics and "
            "generalized acceleration at a common state and torque are comparable.",
        ),
    )


def system_under_test() -> SUTDefinition:
    return SUTDefinition(
        sut_id=SUTId(pins.SUT_ID),
        version=pins.SUT_VERSION,
        label="Planar swing-leg OpenSim Moco optimal-control model",
        description=(
            "The packaged synthetic planar two-link swing-leg OpenSim model exercised by "
            "real Moco Hermite-Simpson constrained optimal control. Model bytes are bound "
            "by the build digest and the adapter implementation identity."
        ),
        kind=SUTKind.MODEL,
        interface=SUTInterface(kind=SUTInterfaceKind.IN_PROCESS),
        provenance=SUTProvenance(build_digest=contract.MODEL_SHA256),
        required_capabilities=(
            CapabilityRequirement(
                capability=Capability.TRAJECTORY_OPTIMIZATION,
                essential=True,
                rationale=(
                    "The model is exercised by OpenSim Moco constrained trajectory "
                    "optimization only."
                ),
            ),
        ),
    )


def environment_definition(*, platform_tag: str) -> EnvironmentDefinition:
    lower, upper = pins.PYTHON_SERIES
    return EnvironmentDefinition(
        environment_id=EnvironmentId(pins.environment_id_for(platform_tag)),
        version=pins.ENVIRONMENT_VERSION,
        label=f"OpenSim {contract.ENGINE_VERSION} optimal-control environment on {platform_tag}",
        description=(
            "The locked worker-opensim environment: OpenSim 4.6 with Moco/CasADi/IPOPT, "
            f"NumPy, PyArrow and the scientific core pinned by its uv.lock, CPython 3.12 "
            f"on {platform_tag}. The dependency closure and exact CPython patch are bound "
            "into the adapter implementation digest."
        ),
        requirements=(
            EnvironmentRequirement(
                component="opensim",
                kind=ComponentKind.ENGINE,
                specifier=_exact(contract.ENGINE_VERSION),
                purpose="The native engine release and Moco/CasADi/IPOPT solver the worker "
                "verifies before optimal-control execution.",
            ),
            EnvironmentRequirement(
                component="python",
                kind=ComponentKind.RUNTIME,
                specifier=VersionSpecifier(
                    clauses=(
                        VersionClause(comparator=Comparator.GREATER_THAN_OR_EQUAL, version=lower),
                        VersionClause(comparator=Comparator.LESS_THAN, version=upper),
                    )
                ),
                purpose="CPython 3.12; the exact patch is recorded in the implementation digest.",
            ),
        ),
    )


def study_definition() -> StudyDefinition:
    factors = tuple(
        UncertaintyFactorDefinition(
            factor_id=FactorId(domain.factor_id),
            label=domain.label,
            description=(
                f"{domain.label}: {domain.parameter} admitted over "
                f"[{domain.lower:g}, {domain.upper:g}] {domain.unit}; the input artifact "
                "bytes remain pinned and the applied configuration is recorded. The "
                "control-bound range is admitted, not a guarantee of solver success: low "
                "bounds may legitimately end unsuccessfully (e.g., 0.2 at N=20 fails mesh "
                "convergence)."
            ),
            role=FactorRole.FACTOR,
            quantity=QuantityId(domain.quantity_id),
            target=FactorTarget(
                kind=FactorTargetKind.REALIZATION,
                identifier=pins.REALIZATION_ID,
                parameter=domain.parameter,
            ),
            distribution=UniformRange(lower=domain.lower, upper=domain.upper),
        )
        for domain in pins.FACTOR_DOMAINS
    )
    return StudyDefinition(
        study_id=StudyId(pins.STUDY_ID),
        version=pins.STUDY_VERSION,
        label="OpenSim swing-leg constrained optimal-control study",
        description=(
            "Solves real OpenSim Moco Hermite-Simpson optimal control for the declared "
            "planar swing-leg prediction and tracking problem statements while varying the "
            "task choice, normalized control bound, finest mesh interval choice and "
            "per-solve iteration cap."
        ),
        research_question=(
            "Do real OpenSim 4.6 Moco constrained optimal-control solutions for the "
            "declared synthetic planar swing-leg prediction and tracking problems satisfy "
            "predeclared solver-status, independent-oracle objective/state/control, "
            "bound, independent RK4 feasibility, mesh-convergence and independent "
            "quadrature gates, and do honest infeasible and iteration-capped cases fail "
            "closed without exposing a trajectory as a result?"
        ),
        analysis_plan=(
            "Each run validates the pinned swing-leg model XML, tracking reference table "
            "and problem statement, solves the N/4, N/2, N Hermite-Simpson mesh ladder "
            "with fresh cold-start MocoCasADiSolver/IPOPT per level, parses live IPOPT "
            "progress, computes the independent pure-Python multiple-shooting Pontryagin "
            "oracle with shooting-residual and step-halving self-convergence, evaluates "
            "all predeclared gates at the finest mesh, writes the synchronized native "
            "trajectory and record only after every gate passes, and maps unsuccessful "
            "solver outcomes to the closed vocabulary with one bounded structured stderr "
            "outcome line."
        ),
        replicates=1,
        benchmarks=(
            BenchmarkRef(identifier=BenchmarkId(pins.BENCHMARK_ID), version=pins.BENCHMARK_VERSION),
        ),
        realizations=(
            RealizationRef(
                identifier=RealizationId(pins.REALIZATION_ID), version=pins.REALIZATION_VERSION
            ),
        ),
        systems_under_test=(SUTRef(identifier=SUTId(pins.SUT_ID), version=pins.SUT_VERSION),),
        environments=tuple(
            EnvironmentRef(
                identifier=EnvironmentId(pins.environment_id_for(tag)),
                version=pins.ENVIRONMENT_VERSION,
            )
            for tag in sorted(pins.ENVIRONMENT_SEMANTIC_DIGESTS)
        ),
        required_capabilities=(
            CapabilityRequirement(
                capability=Capability.TRAJECTORY_OPTIMIZATION,
                essential=True,
                rationale=(
                    "Every run executes real OpenSim Moco constrained trajectory optimization."
                ),
            ),
        ),
        factors=factors,
        outcomes=(pins.OUTCOME,),
        seeds=(pins.SEED,),
    )


def authority_digests() -> dict[str, str]:
    return {
        "benchmark": semantic_sha256(benchmark_release()).hex,
        "scenario": semantic_sha256(scenario_definition()).hex,
        "realization": semantic_sha256(realization_definition()).hex,
        "system_under_test": semantic_sha256(system_under_test()).hex,
        **{
            f"environment_{tag.replace('-', '_')}": semantic_sha256(
                environment_definition(platform_tag=tag)
            ).hex
            for tag in sorted(pins.ENVIRONMENT_SEMANTIC_DIGESTS)
        },
    }


@dataclass(frozen=True, slots=True)
class OpenSimOptimalControlConfiguration:
    """One admissible configuration of the OpenSim optimal-control realization."""

    task: int
    control_bound: float
    mesh_intervals: int
    max_iterations: int

    @property
    def task_name(self) -> str:
        return fixture.TASK_NAMES[self.task]

    @property
    def task_statement(self) -> str:
        return fixture.TASK_STATEMENTS[self.task]

    @property
    def rows(self) -> int:
        return 2 * self.mesh_intervals + 1

    def as_json_object(self) -> dict[str, int | float | str]:
        return {
            "task": self.task_name,
            "task_value": self.task,
            "control_bound": self.control_bound,
            "mesh_intervals": self.mesh_intervals,
            "max_iterations": self.max_iterations,
        }


_PARAMETER_FIELDS: Final = {
    "task": "task",
    "control-bound": "control_bound",
    "mesh-intervals": "mesh_intervals",
    "max-iterations": "max_iterations",
}


def _integer_choice(value: float, label: str, choices: tuple[int, ...]) -> int:
    if not value.is_integer() or int(value) not in choices:
        allowed = ", ".join(str(item) for item in choices)
        raise pins.OpenSimAuthorityError(f"{label} must be one of the choices {{{allowed}}}")
    return int(value)


def configuration_from_values(
    values: dict[str, float],
) -> OpenSimOptimalControlConfiguration:
    domains = {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}
    missing = sorted(set(domains) - set(values))
    extra = sorted(set(values) - set(domains))
    if missing or extra:
        raise pins.OpenSimAuthorityError(
            f"the configuration must assign exactly the optimal-control factors "
            f"(missing {missing}, unknown {extra})"
        )
    fields: dict[str, float | int] = {}
    for factor_id, domain in domains.items():
        raw = values[factor_id]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise pins.OpenSimAuthorityError(f"{domain.label} is not a finite number")
        value = float(raw)
        if not (math.isfinite(value) and domain.lower <= value <= domain.upper):
            raise pins.OpenSimAuthorityError(
                f"{domain.label} {value!r} lies outside the admitted range "
                f"[{domain.lower:g}, {domain.upper:g}]"
            )
        fields[_PARAMETER_FIELDS[domain.parameter]] = value
    task = _integer_choice(float(fields["task"]), "the task factor", (0, 1))
    mesh = _integer_choice(float(fields["mesh_intervals"]), "the mesh factor", (20, 40))
    max_iterations_value = float(fields["max_iterations"])
    if not max_iterations_value.is_integer():
        raise pins.OpenSimAuthorityError("the max-iterations factor must be an integer")
    max_iterations = int(max_iterations_value)
    return OpenSimOptimalControlConfiguration(
        task=task,
        control_bound=float(fields["control_bound"]),
        mesh_intervals=mesh,
        max_iterations=max_iterations,
    )


def configuration_from_assignments(
    assignments: Sequence[FactorAssignment],
) -> OpenSimOptimalControlConfiguration:
    domains = {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}
    values: dict[str, float] = {}
    for assignment in assignments:
        factor_id = str(assignment.factor_id)
        domain = domains.get(factor_id)
        if domain is None:
            raise pins.OpenSimAuthorityError(
                f"factor {factor_id!r} is not an OpenSim optimal-control factor"
            )
        if factor_id in values:
            raise pins.OpenSimAuthorityError(f"factor {factor_id!r} is assigned twice")
        target = assignment.target
        if (
            str(assignment.quantity) != domain.quantity_id
            or assignment.unit.expression != CanonicalUnit(expression=domain.unit).expression
            or target.kind is not FactorTargetKind.REALIZATION
            or str(target.identifier) != pins.REALIZATION_ID
            or target.parameter != domain.parameter
        ):
            raise pins.OpenSimAuthorityError(
                f"factor {factor_id!r} does not carry the declared quantity, unit and "
                "realization parameter"
            )
        values[factor_id] = assignment.value
    return configuration_from_values(values)


def factor_case(case_id: str, values: dict[str, float]) -> FactorCase:
    nominal = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}
    unknown = sorted(set(values) - set(nominal))
    if unknown:
        raise pins.OpenSimAuthorityError(
            f"unknown OpenSim optimal-control configuration factors: {unknown}"
        )
    merged = {**nominal, **values}
    return FactorCase(
        case_id=case_id,
        values=tuple(
            FactorValue(factor_id=FactorId(factor_id), value=value)
            for factor_id, value in sorted(merged.items())
        ),
    )


def nominal_factor_case() -> FactorCase:
    return factor_case("nominal", {})
