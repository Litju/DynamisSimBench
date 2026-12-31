"""The OpenSim planar-leg musculoskeletal realization as validated domain definitions.

Engine-free. This is the reviewed source of the benchmark release, scenario, realization,
system under test, execution environments and study. Their semantic digests are pinned in
:mod:`.pins`; the worker compares a request with those pins, never with a value the request
supplies about itself.

Estimated muscle forces/activations, modeled joint reactions and net generalized joint
moments are declared as separate quantities with explicit descriptions and claim boundaries;
no canonical quantity conflates estimated muscle force with a measured force or with a net
joint moment.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.opensim.musculoskeletal import contract, fixture, pins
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
    "CANONICAL_SAMPLE_RATE_HZ",
    "PUBLISHED_QUANTITY_IDS",
    "OpenSimMusculoskeletalConfiguration",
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

CANONICAL_SAMPLE_RATE_HZ: Final = 100.0
SAMPLE_PERIOD_S: Final = fixture.SAMPLE_PERIOD_S
DURATION_S: Final = fixture.DURATION_S
ROWS: Final = fixture.ROWS
COORDINATE_NAMES: Final = fixture.COORDINATE_NAMES

_JOINTS: Final = (
    ("hip", "thigh_joint", "Hip", "M1"),
    ("knee", "shank_joint", "Knee", "M2"),
    ("ankle", "foot_joint", "Ankle", "M3"),
)

PUBLISHED_QUANTITY_IDS: Final = (
    "q.opensim.ms-hip-flexion",
    "q.opensim.ms-knee-flexion",
    "q.opensim.ms-ankle-dorsiflexion",
    "q.opensim.ms-hip-net-moment",
    "q.opensim.ms-knee-net-moment",
    "q.opensim.ms-ankle-net-moment",
    *[f"q.opensim.ms-muscle-{muscle.replace('_', '-')}-force" for muscle in fixture.MUSCLE_NAMES],
    *[
        f"q.opensim.ms-muscle-{muscle.replace('_', '-')}-activation"
        for muscle in fixture.MUSCLE_NAMES
    ],
    *[
        f"q.opensim.ms-{joint}-joint-reaction-{component}"
        for joint, _, _, _ in _JOINTS
        for component in ("fx", "fy", "moment-z")
    ],
    *[f"q.opensim.ms-{joint}-reserve-generalized-force" for joint, _, _, _ in _JOINTS],
    "q.opensim.ms-moment-balance-residual-max",
    "q.opensim.ms-kkt-optimality-residual-max",
    "q.opensim.ms-muscle-force-consistency-residual-max",
    "q.opensim.ms-muscle-geometry-residual-max",
    "q.opensim.ms-joint-reaction-force-residual-max",
    "q.opensim.ms-joint-reaction-moment-residual-max",
    "q.opensim.ms-reserve-fraction-max",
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
        "External forces, moments, muscle path geometry and joint reactions are expressed in "
        "this frame."
    ),
)
_HINGE: Final = ReferenceFrame(
    frame_id="joint-hinge",
    parent="world",
    axis_labels=("hinge",),
    description="Each joint's own PinJoint hinge axis about z, fixed in its child segment.",
)
_MUSCLE_PATH: Final = ReferenceFrame(
    frame_id="muscle-path",
    parent="opensim-ground",
    axis_labels=("tension",),
    description=(
        "Signed muscle-tendon tension along the declared two-point path from insertion toward "
        "origin in the OpenSim ground frame; positive tension is muscle force estimate, not "
        "a measured force."
    ),
)
_ACTIVATION_FRAME: Final = ReferenceFrame(
    frame_id="scalar",
    parent="world",
    axis_labels=("value",),
    description="A dimensionless normalized steady-state muscle activation control.",
)
_SCALAR: Final = ReferenceFrame(
    frame_id="scalar",
    parent="world",
    axis_labels=("value",),
    description="A frame-independent scalar.",
)
_FLEXION_SIGN: Final = SignConvention(
    positive_direction=(
        "anatomical flexion/dorsiflexion: a larger value is more of the named anatomical "
        "motion on the declared joint and side"
    )
)
_NET_MOMENT_SIGN: Final = SignConvention(
    positive_direction=(
        "positive net generalized joint moment acts toward increasing canonical flexion or "
        "dorsiflexion on the declared joint; this is the net inverse-dynamics generalized "
        "moment, not a muscle force, estimated muscle force, joint reaction or joint contact "
        "load"
    )
)
_ESTIMATED_FORCE_SIGN: Final = SignConvention(
    positive_direction=(
        "estimated muscle-tendon tension magnitude in newtons from OpenSim static "
        "optimization along the declared path; an estimated model force, not a measured force "
        "and not a net joint moment"
    )
)
_ACTIVATION_SIGN: Final = SignConvention(
    positive_direction=(
        "dimensionless steady-state muscle activation control in [0.01, 1] from OpenSim "
        "static optimization; an estimated activation, not measured EMG"
    )
)
_REACTION_FORCE_SIGN: Final = SignConvention(
    positive_direction=(
        "modeled joint reaction force component acting on the child body along the positive "
        "OpenSim ground-frame axis at the joint centre (OpenSim JointReaction); a modeled "
        "reaction, not a directly measured joint contact force"
    )
)
_REACTION_MOMENT_SIGN: Final = SignConvention(
    positive_direction=(
        "modeled joint reaction moment about the positive OpenSim ground-frame +z axis "
        "(pin axis) from OpenSim JointReaction; includes ideal reserve actuator generalized "
        "force and is not physiologic joint torque or measured load"
    )
)
_RESERVE_SIGN: Final = SignConvention(
    positive_direction=(
        "ideal joint-space reserve actuator generalized force along the positive coordinate "
        "in N*m; an error/unmodeled-structure reserve, not a muscle force and not measured"
    )
)
_MAGNITUDE_SIGN: Final = SignConvention(
    positive_direction="a non-negative Euclidean or absolute magnitude"
)
_SCALAR_SIGN: Final = SignConvention(
    positive_direction="a larger value is more of the declared quantity"
)
_UNIFORM: Final = SamplingSemantics(kind=SamplingKind.UNIFORM, rate_hz=CANONICAL_SAMPLE_RATE_HZ)
_SINGLE: Final = SamplingSemantics(kind=SamplingKind.SINGLE_SAMPLE)
_START: Final = TimeBasis(kind=TimeBasisKind.RELATIVE_TO_START)
_NUMERICAL: Final = UncertaintyMetadata(
    characterization=(
        "numerical solver, optimizer, skeletal oracle and linearized muscle-physiology "
        "residuals only; synthetic noise-free fixture, no measurement uncertainty, no "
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
    sign: SignConvention = _SCALAR_SIGN,
    sampling: SamplingSemantics = _UNIFORM,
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
            "q.opensim.ms-hip-flexion",
            "Hip flexion angle",
            "Sagittal hip flexion angle of the declared planar leg model.",
            "1",
            frame=_HINGE,
            sign=_FLEXION_SIGN,
        ),
        _quantity(
            "q.opensim.ms-knee-flexion",
            "Knee flexion angle",
            "Sagittal knee flexion angle of the declared planar leg model "
            "(canonical flexion positive).",
            "1",
            frame=_HINGE,
            sign=_FLEXION_SIGN,
        ),
        _quantity(
            "q.opensim.ms-ankle-dorsiflexion",
            "Ankle dorsiflexion angle",
            "Sagittal ankle dorsiflexion angle of the declared planar leg model.",
            "1",
            frame=_HINGE,
            sign=_FLEXION_SIGN,
        ),
    ]
    for key, joint_label in (
        ("hip", "Hip"),
        ("knee", "Knee"),
        ("ankle", "Ankle"),
    ):
        quantities.append(
            _quantity(
                f"q.opensim.ms-{key}-net-moment",
                f"{joint_label} net generalized moment",
                f"Net inverse-dynamics generalized moment at the planar {key} PinJoint "
                "conjugate to canonical flexion/dorsiflexion; a net moment, not a muscle "
                "force, estimated muscle force or joint reaction.",
                "N*m",
                frame=_HINGE,
                sign=_NET_MOMENT_SIGN,
            )
        )
    for spec in fixture.MUSCLE_SPECS:
        quantities.append(
            _quantity(
                f"q.opensim.ms-muscle-{spec.name.replace('_', '-')}-force",
                f"Estimated {spec.name.replace('_', ' ')} muscle force",
                f"Estimated muscle-tendon tension of {spec.name} from OpenSim static "
                "optimization under the declared recruitment objective, bounds and reserve "
                "treatment; an estimated model force, not measured force and not a net joint "
                "moment.",
                "N",
                frame=_MUSCLE_PATH,
                sign=_ESTIMATED_FORCE_SIGN,
            )
        )
    for spec in fixture.MUSCLE_SPECS:
        quantities.append(
            _quantity(
                f"q.opensim.ms-muscle-{spec.name.replace('_', '-')}-activation",
                f"Estimated {spec.name.replace('_', ' ')} muscle activation",
                f"Estimated steady-state activation control of {spec.name} from OpenSim static "
                "optimization; an estimated activation in [0.01, 1], not measured EMG.",
                "1",
                frame=_ACTIVATION_FRAME,
                sign=_ACTIVATION_SIGN,
            )
        )
    for key, _joint_name, joint_label, _ in _JOINTS:
        quantities.extend(
            (
                _quantity(
                    f"q.opensim.ms-{key}-joint-reaction-fx",
                    f"{joint_label} joint reaction force x",
                    f"Modeled OpenSim JointReaction force component on the child segment along "
                    f"+x of the ground frame at the {key} joint; a modeled reaction, not a "
                    "measured joint contact force.",
                    "N",
                    frame=_GROUND,
                    sign=_REACTION_FORCE_SIGN,
                ),
                _quantity(
                    f"q.opensim.ms-{key}-joint-reaction-fy",
                    f"{joint_label} joint reaction force y",
                    f"Modeled OpenSim JointReaction force component on the child segment along "
                    f"+y of the ground frame at the {key} joint; a modeled reaction, not a "
                    "measured joint contact force.",
                    "N",
                    frame=_GROUND,
                    sign=_REACTION_FORCE_SIGN,
                ),
                _quantity(
                    f"q.opensim.ms-{key}-joint-reaction-moment-z",
                    f"{joint_label} joint reaction moment z",
                    f"Modeled OpenSim JointReaction moment about the ground-frame +z pin axis "
                    f"at the {key} joint on the child segment; includes ideal reserve actuator "
                    "generalized torque and is not measured joint load.",
                    "N*m",
                    frame=_GROUND,
                    sign=_REACTION_MOMENT_SIGN,
                ),
            )
        )
    for key, _joint_name, joint_label, _ in _JOINTS:
        quantities.append(
            _quantity(
                f"q.opensim.ms-{key}-reserve-generalized-force",
                f"{joint_label} reserve actuator generalized force",
                f"Ideal joint-space reserve CoordinateActuator generalized force at the {key} "
                "coordinate standing for unmodeled structures or residual error; not a muscle "
                "force and not measured.",
                "N*m",
                frame=_HINGE,
                sign=_RESERVE_SIGN,
            )
        )
    quantities.extend(
        (
            _quantity(
                "q.opensim.ms-moment-balance-residual-max",
                "Moment balance residual maximum",
                "Largest absolute generalized moment difference between estimated muscle plus "
                "reserve contributions and OpenSim net generalized joint moments over the "
                "three joints per frame.",
                "N*m",
                sign=_MAGNITUDE_SIGN,
            ),
            _quantity(
                "q.opensim.ms-kkt-optimality-residual-max",
                "Recruitment KKT optimality residual maximum",
                "Largest bounded least-norm KKT stationarity/complementarity residual of the "
                "per-frame recruitment controls against the independent recruitment matrix.",
                "1",
                sign=_MAGNITUDE_SIGN,
            ),
            _quantity(
                "q.opensim.ms-muscle-force-consistency-residual-max",
                "Muscle force model consistency residual maximum",
                "Largest absolute difference between the OpenSim static-optimization force "
                "output and control times independent Thelen inextensible-tendon active force "
                "oracle.",
                "N",
                sign=_MAGNITUDE_SIGN,
            ),
            _quantity(
                "q.opensim.ms-muscle-geometry-residual-max",
                "Muscle geometry residual maximum",
                "Largest absolute difference between OpenSim MuscleAnalysis lengths, moment "
                "arms and path-point positions and the independent planar geometry oracle.",
                "m",
                sign=_MAGNITUDE_SIGN,
            ),
            _quantity(
                "q.opensim.ms-joint-reaction-force-residual-max",
                "Joint reaction force residual maximum",
                "Largest absolute difference between OpenSim JointReaction modeled joint "
                "reaction forces and the independent Newton-Euler subtree oracle.",
                "N",
                sign=_MAGNITUDE_SIGN,
            ),
            _quantity(
                "q.opensim.ms-joint-reaction-moment-residual-max",
                "Joint reaction moment residual maximum",
                "Largest absolute difference between OpenSim JointReaction modeled pin-axis "
                "reaction moments and the independent Newton-Euler subtree oracle.",
                "N*m",
                sign=_MAGNITUDE_SIGN,
            ),
            _quantity(
                "q.opensim.ms-reserve-fraction-max",
                "Reserve fraction maximum",
                "Largest absolute normalized reserve actuator control (fraction of declared "
                "reserve optimal force) over the three reserves and the trial.",
                "1",
                sign=_MAGNITUDE_SIGN,
            ),
            _quantity(
                "q.opensim.ms-activation-exponent",
                "Recruitment activation exponent",
                "Configured exponent of the static-optimization minimum-effort objective.",
                "1",
                sampling=_SINGLE,
            ),
            _quantity(
                "q.opensim.ms-reserve-optimal-force",
                "Reserve actuator optimal force",
                "Configured common optimal generalized force of the three reserve actuators.",
                "N*m",
                sampling=_SINGLE,
            ),
        )
    )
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


_CRITERIA: Final = fixture.fit_criteria()
_METRICS: Final = (
    (
        "m.opensim.ms-moment-balance-residual.maximum",
        "Peak estimated-force moment balance residual",
        "Predeclared verification criterion: maximum absolute estimated muscle/reserve "
        "generalized moment minus OpenSim net moment residual <= 0.005 N*m.",
        "q.opensim.ms-moment-balance-residual-max",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, _CRITERIA["moment_balance_residual_max_nm"]),
    ),
    (
        "m.opensim.ms-kkt-optimality-residual.maximum",
        "Peak recruitment KKT optimality residual",
        "Predeclared verification criterion: maximum bounded least-norm recruitment KKT "
        "residual <= 0.005.",
        "q.opensim.ms-kkt-optimality-residual-max",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, _CRITERIA["kkt_optimality_residual_max"]),
    ),
    (
        "m.opensim.ms-muscle-geometry-residual.maximum",
        "Peak muscle geometry residual",
        "Predeclared verification criterion: maximum OpenSim muscle length/moment-arm/path "
        "geometry residual <= 1e-6 m.",
        "q.opensim.ms-muscle-geometry-residual-max",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, _CRITERIA["muscle_geometry_residual_max_m"]),
    ),
    (
        "m.opensim.ms-joint-reaction-force-residual.maximum",
        "Peak modeled joint reaction force residual",
        "Predeclared verification criterion: maximum OpenSim JointReaction versus independent "
        "Newton-Euler force residual <= 0.005 N.",
        "q.opensim.ms-joint-reaction-force-residual-max",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, _CRITERIA["joint_reaction_force_residual_max_n"]),
    ),
    (
        "m.opensim.ms-joint-reaction-moment-residual.maximum",
        "Peak modeled joint reaction moment residual",
        "Predeclared verification criterion: maximum OpenSim JointReaction versus independent "
        "Newton-Euler pin-axis moment residual <= 0.005 N*m.",
        "q.opensim.ms-joint-reaction-moment-residual-max",
        AggregationMethod.MAXIMUM,
        (
            ComparisonOperator.LESS_OR_EQUAL,
            _CRITERIA["joint_reaction_moment_residual_max_nm"],
        ),
    ),
    (
        "m.opensim.ms-hip-joint-reaction-fy.maximum",
        "Peak modeled hip joint reaction force y",
        "Maximum modeled hip joint reaction force y component over the trial (reported, no "
        "criterion; modeled, not measured).",
        "q.opensim.ms-hip-joint-reaction-fy",
        AggregationMethod.MAXIMUM,
        None,
    ),
    (
        "m.opensim.ms-knee-joint-reaction-fy.maximum",
        "Peak modeled knee joint reaction force y",
        "Maximum modeled knee joint reaction force y component over the trial (reported, no "
        "criterion; modeled, not measured).",
        "q.opensim.ms-knee-joint-reaction-fy",
        AggregationMethod.MAXIMUM,
        None,
    ),
    (
        "m.opensim.ms-ankle-joint-reaction-fy.maximum",
        "Peak modeled ankle joint reaction force y",
        "Maximum modeled ankle joint reaction force y component over the trial (reported, no "
        "criterion; modeled, not measured).",
        "q.opensim.ms-ankle-joint-reaction-fy",
        AggregationMethod.MAXIMUM,
        None,
    ),
    (
        "m.opensim.ms-muscle-knee-extensor-force.maximum",
        "Peak estimated knee extensor force",
        "Maximum estimated knee extensor muscle force over the trial (reported, no criterion; "
        "estimated model force, not measured).",
        "q.opensim.ms-muscle-knee-extensor-force",
        AggregationMethod.MAXIMUM,
        None,
    ),
    (
        "m.opensim.ms-muscle-ankle-plantarflexor-force.maximum",
        "Peak estimated ankle plantarflexor force",
        "Maximum estimated ankle plantarflexor muscle force over the trial (reported, no "
        "criterion; estimated model force, not measured).",
        "q.opensim.ms-muscle-ankle-plantarflexor-force",
        AggregationMethod.MAXIMUM,
        None,
    ),
)
METRIC_IDS: Final = tuple(entry[0] for entry in _METRICS)


def _quantity_key(name: str) -> str:
    return name.replace("_", "-")


QUANTITY_MAPPINGS: Final = (
    ("q.opensim.ms-hip-flexion", "coordinate.hip_flexion.angle", "identity"),
    ("q.opensim.ms-knee-flexion", "coordinate.knee_flexion.angle", "negate"),
    ("q.opensim.ms-ankle-dorsiflexion", "coordinate.ankle_dorsiflexion.angle", "identity"),
    ("q.opensim.ms-hip-net-moment", "joint.hip_flexion.net_moment", "identity"),
    ("q.opensim.ms-knee-net-moment", "joint.knee_flexion.net_moment", "negate"),
    ("q.opensim.ms-ankle-net-moment", "joint.ankle_dorsiflexion.net_moment", "identity"),
    *(
        (
            f"q.opensim.ms-muscle-{_quantity_key(name)}-force",
            f"muscle.{name}.force",
            "identity",
        )
        for name in fixture.MUSCLE_NAMES
    ),
    *(
        (
            f"q.opensim.ms-muscle-{_quantity_key(name)}-activation",
            f"muscle.{name}.activation",
            "identity",
        )
        for name in fixture.MUSCLE_NAMES
    ),
    *(
        (
            f"q.opensim.ms-{key}-joint-reaction-{component}",
            f"joint.{joint_name}.reaction.{component if component != 'moment-z' else 'mz'}",
            "identity",
        )
        for key, joint_name, _, _ in _JOINTS
        for component in ("fx", "fy", "moment-z")
    ),
    (
        "q.opensim.ms-hip-reserve-generalized-force",
        "reserve.reserve_hip_flexion.generalized_force",
        "identity",
    ),
    (
        "q.opensim.ms-knee-reserve-generalized-force",
        "reserve.reserve_knee_flexion.generalized_force",
        "identity",
    ),
    (
        "q.opensim.ms-ankle-reserve-generalized-force",
        "reserve.reserve_ankle_dorsiflexion.generalized_force",
        "identity",
    ),
    (
        "q.opensim.ms-moment-balance-residual-max",
        "diagnostics.moment_balance_residual",
        "identity",
    ),
    ("q.opensim.ms-kkt-optimality-residual-max", "diagnostics.kkt_residual", "identity"),
    (
        "q.opensim.ms-muscle-force-consistency-residual-max",
        "diagnostics.muscle_force_consistency_residual",
        "identity",
    ),
    (
        "q.opensim.ms-muscle-geometry-residual-max",
        "diagnostics.muscle_geometry_residual",
        "identity",
    ),
    (
        "q.opensim.ms-joint-reaction-force-residual-max",
        "diagnostics.joint_reaction_force_residual",
        "identity",
    ),
    (
        "q.opensim.ms-joint-reaction-moment-residual-max",
        "diagnostics.joint_reaction_moment_residual",
        "identity",
    ),
    ("q.opensim.ms-reserve-fraction-max", "diagnostics.reserve_fraction_max", "identity"),
    ("q.opensim.ms-activation-exponent", "factor.activation-exponent", "identity"),
    ("q.opensim.ms-reserve-optimal-force", "factor.reserve-optimal-force", "identity"),
)


def scenario_definition() -> ScenarioDefinition:
    return ScenarioDefinition(
        scenario_id=ScenarioId(pins.SCENARIO_ID),
        version=pins.SCENARIO_VERSION,
        label="Synchronized planar muscle-actuated musculoskeletal trial",
        description=(
            "Apply synchronized 2 s, 100 Hz planar coordinate kinematics and ground-frame "
            "ground-reaction force, moment and centre-of-pressure loads to the declared "
            "eight-muscle planar-leg model and solve OpenSim static optimization, muscle "
            "analysis and joint reaction analysis."
        ),
        duration_s=DURATION_S,
        initial_conditions=(
            QuantityAssignment(
                quantity=QuantityId("q.opensim.ms-activation-exponent"),
                value=2.0,
                unit=CanonicalUnit(expression="1"),
            ),
        ),
        events=(
            EventDefinition(
                event_id="trial-start",
                label="First admitted sample",
                expected_time_s=0.0,
                tolerance_s=0.01,
            ),
            EventDefinition(
                event_id="trial-end",
                label="Last admitted sample",
                expected_time_s=DURATION_S,
                tolerance_s=0.01,
            ),
        ),
        required_capabilities=(
            CapabilityRequirement(
                capability=Capability.ANALYSIS,
                essential=True,
                rationale=(
                    "The realization executes OpenSim static optimization, muscle analysis "
                    "and joint reaction analysis."
                ),
            ),
        ),
    )


def benchmark_release() -> BenchmarkRelease:
    return BenchmarkRelease(
        benchmark_id=BenchmarkId(pins.BENCHMARK_ID),
        version=pins.BENCHMARK_VERSION,
        label="Planar leg muscle-force, activation and joint-reaction diagnostics",
        description=(
            "Synthetic three-segment planar leg with eight authored two-point Thelen2003 "
            "muscles, three ideal reserve actuators, synchronized 100 Hz kinematics and one "
            "ground-frame external load: OpenSim static optimization, muscle analysis and "
            "joint reaction analysis with independent analytical oracles."
        ),
        intended_use=(
            "Numerical and process qualification of OpenSim 4.6 muscle-force estimation, "
            "muscle activation analysis and modeled joint reaction analysis on a declared "
            "synthetic fixture, including recruitment, reserve, convergence and identifiability "
            "diagnostics."
        ),
        intended_non_use=(
            "Not a human-movement benchmark, not measured muscle force or EMG, not a net "
            "joint-moment-only analysis, not measured joint contact load, not subject-specific, "
            "not clinical and not empirical validation of any model."
        ),
        conceptual_model=(
            "Three rigid planar segments joined by three planar PinJoints about z, model "
            "gravity, one ground-frame external force applied to the foot at a centre of "
            "pressure with a free moment, eight declared two-point Thelen2003 muscles crossing "
            "the hip/knee/ankle, three CoordinateActuator reserves, and OpenSim "
            "StaticOptimization, MuscleAnalysis and JointReaction driven by declared "
            "fourth-order uniform-grid kinematics."
        ),
        claim_ceiling=(
            "Numerical qualification of estimated muscle forces/activations, modeled joint "
            "reactions and numerical diagnostics on one synthetic planar fixture within "
            "predeclared residual bounds. No empirical, clinical, subject-specific, measured "
            "muscle/joint-load or physiological validity claim."
        ),
        quantities=_quantities(),
        scenarios=(scenario_definition(),),
        metrics=tuple(_metric(*entry) for entry in _METRICS),
        credibility_hierarchy=(CredibilityLevel.BENCHMARK_REFERENCE_CASE,),
        assumptions=(
            "Rigid planar segments, ideal PinJoints about z, fixed ground, noise-free "
            "synthetic kinematics and loads, identity calibration, no filtering, no contacts, "
            "evaluated equilibrium of the declared Hill-type muscle model, double precision.",
        ),
        applicability_domain=(
            "One synthetic planar leg fixture; 201 samples at 100 Hz over 2.0 s; one "
            "muscle-actuated model with eight two-point Thelen2003 muscles and three reserve "
            "actuators; activation exponent factor in [1.75, 3] nominal 2; reserve optimal force "
            "factor in [5, 35] N*m nominal 20 N*m.",
        ),
        known_discrepancies=(
            "Synthetic fixture only; no measured human motion, force-plate, EMG or joint-load "
            "comparator is included.",
            "Estimated muscle forces and activations are a recruitment-dependent static-"
            "optimization solution, not unique physiological forces; modeled joint reactions "
            "are not measured joint contact forces; net joint moments are retained separately "
            "and never converted automatically into muscle forces.",
        ),
        uncertainty_expectations=(
            "No stochastic process; only OpenSim solver/optimizer residuals, linearized "
            "inextensible-tendon muscle force approximation, declared fourth-order finite-"
            "difference truncation and independent analytical oracle residuals apply.",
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
    kinematics_sha256: str = contract.KINEMATICS_SHA256,
    external_loads_sha256: str = contract.EXTERNAL_LOADS_SHA256,
    external_loads_xml_sha256: str = contract.EXTERNAL_LOADS_XML_SHA256,
    metadata_sha256: str = contract.METADATA_SHA256,
) -> RealizationDefinition:
    return RealizationDefinition(
        realization_id=RealizationId(pins.REALIZATION_ID),
        version=pins.REALIZATION_VERSION,
        label="OpenSim 4.6 muscle-force, activation and joint-reaction diagnostics",
        description=(
            "The declared eight-muscle, three-reserve planar-leg OpenSim model, its "
            "synchronized kinematic recording and ground-frame ExternalLoads table, executed "
            "through the isolated OpenSim worker's real StaticOptimization, MuscleAnalysis and "
            "JointReaction analyses with independent pure-Python geometry, muscle-force, KKT "
            "recruitment and Newton-Euler verification."
        ),
        benchmark=BenchmarkRef(
            identifier=BenchmarkId(pins.BENCHMARK_ID), version=pins.BENCHMARK_VERSION
        ),
        engine=EngineBinding(engine=contract.ENGINE, specifier=_exact(contract.ENGINE_VERSION)),
        capabilities=(
            CapabilityDeclaration(
                capability=Capability.ANALYSIS,
                summary=(
                    "OpenSim 4.6 planar-leg muscle-force estimation (StaticOptimization), "
                    "muscle activation analysis (MuscleAnalysis) and modeled joint reaction "
                    "analysis (JointReaction) with one synchronized ground-frame load recording"
                ),
                limitations=(
                    "One admitted synthetic muscle-actuated planar model and load recording; "
                    "no arbitrary model loading, contacts or Moco; estimated muscle forces are "
                    "not measured forces or net joint moments.",
                ),
            ),
        ),
        quantity_mappings=tuple(_mapping(*entry) for entry in QUANTITY_MAPPINGS),
        engine_configuration=(
            ConfigurationEntry(name="engine", value=contract.ENGINE),
            ConfigurationEntry(name="engine-version", value=contract.ENGINE_VERSION),
            ConfigurationEntry(name="model", value=fixture.MODEL_NAME),
            ConfigurationEntry(name="muscle-model", value=fixture.MUSCLE_MODEL_TYPE),
            ConfigurationEntry(name="kinematics-format", value="opensim-mot"),
            ConfigurationEntry(
                name="kinematics-angle-unit",
                value="radians-stored-degrees-converted-and-recorded",
            ),
            ConfigurationEntry(
                name="external-load-format", value="opensim-externalloads-xml-and-mot-storage"
            ),
            ConfigurationEntry(
                name="external-load-assignment", value="foot-ground-cop-force-moment"
            ),
            ConfigurationEntry(
                name="differentiation-method",
                value=f"{fixture.DIFFERENTIATION_METHOD}@{fixture.DIFFERENTIATION_METHOD_VERSION}",
            ),
            ConfigurationEntry(name="filter-policy", value=fixture.FILTER_POLICY),
            ConfigurationEntry(name="calibration-method", value=fixture.CALIBRATION_METHOD),
            ConfigurationEntry(name="muscle-force-method", value="OpenSim-StaticOptimization"),
            ConfigurationEntry(name="muscle-activation-method", value="OpenSim-MuscleAnalysis"),
            ConfigurationEntry(name="joint-reaction-method", value="OpenSim-JointReaction"),
            ConfigurationEntry(name="sample-rate-hz", value="100"),
            ConfigurationEntry(name="precision", value="float64"),
            ConfigurationEntry(name="activation-exponent-range", value="1.75-to-3-nominal-2"),
            ConfigurationEntry(
                name="reserve-optimal-force-range-nm",
                value="5-to-35-nominal-20",
            ),
            ConfigurationEntry(name="seed-policy", value="no-stochastic-process"),
        ),
        assets=(
            AssetReference(
                asset_id="opensim-ms-model",
                path=pins.MODEL_SOURCE_PATH,
                description=(
                    "Declared muscle-actuated planar-leg OpenSim model (three PinJoint "
                    "segments, eight Thelen2003 muscles, three reserve actuators, eight markers)."
                ),
                sha256=model_sha256,
            ),
            AssetReference(
                asset_id="opensim-ms-kinematics",
                path=pins.KINEMATICS_SOURCE_PATH,
                description=(
                    "Synchronized 100 Hz OpenSim .mot kinematic recording; radians unless the "
                    "header declares inDegrees=yes."
                ),
                sha256=kinematics_sha256,
            ),
            AssetReference(
                asset_id="opensim-ms-external-loads",
                path=pins.EXTERNAL_LOADS_SOURCE_PATH,
                description=(
                    "Synchronized ground-frame force, centre-of-pressure and free-moment table "
                    "in SI units (N, m, N*m)."
                ),
                sha256=external_loads_sha256,
            ),
            AssetReference(
                asset_id="opensim-ms-external-loads-xml",
                path=pins.EXTERNAL_LOADS_XML_SOURCE_PATH,
                description=(
                    "OpenSim ExternalLoads XML assigning the one force/moment/CoP load to the foot."
                ),
                sha256=external_loads_xml_sha256,
            ),
            AssetReference(
                asset_id="opensim-ms-subject-metadata",
                path=pins.METADATA_SOURCE_PATH,
                description=(
                    "Declared modality, rights, units, frames, calibration, synchronization, "
                    "muscle geometry and physiology assumptions, recruitment/reserve treatment, "
                    "identifiability limitations, method versions and criteria."
                ),
                sha256=metadata_sha256,
            ),
        ),
        known_discrepancies=(
            "Synthetic planar fixture; not human motion, not measured force-plate, EMG, muscle "
            "force or joint-load data, no public measured comparator and no empirical validation.",
            "Estimated muscle forces/activations and modeled joint reactions are distinct from "
            "net generalized joint moments and from directly measured forces.",
        ),
    )


def system_under_test() -> SUTDefinition:
    return SUTDefinition(
        sut_id=SUTId(pins.SUT_ID),
        version=pins.SUT_VERSION,
        label="Planar-leg OpenSim muscle-actuated model",
        description=(
            "The packaged eight-muscle, three-reserve planar-leg OpenSim model exercised by "
            "static optimization, muscle analysis and joint reaction analysis. Model bytes are "
            "bound by the build digest and by the adapter implementation identity."
        ),
        kind=SUTKind.MODEL,
        interface=SUTInterface(kind=SUTInterfaceKind.IN_PROCESS),
        provenance=SUTProvenance(build_digest=contract.MODEL_SHA256),
        required_capabilities=(
            CapabilityRequirement(
                capability=Capability.ANALYSIS,
                essential=True,
                rationale=(
                    "The model is exercised by OpenSim static optimization, muscle analysis "
                    "and joint reaction analysis only."
                ),
            ),
        ),
    )


def environment_definition(*, platform_tag: str) -> EnvironmentDefinition:
    lower, upper = pins.PYTHON_SERIES
    return EnvironmentDefinition(
        environment_id=EnvironmentId(pins.environment_id_for(platform_tag)),
        version=pins.ENVIRONMENT_VERSION,
        label=f"OpenSim {contract.ENGINE_VERSION} musculoskeletal environment on {platform_tag}",
        description=(
            "The locked worker-opensim environment: OpenSim 4.6, NumPy, PyArrow and the "
            f"scientific core pinned by its uv.lock, CPython 3.12 on {platform_tag}. The "
            "dependency closure and exact CPython patch are bound into the adapter "
            "implementation digest."
        ),
        requirements=(
            EnvironmentRequirement(
                component="opensim",
                kind=ComponentKind.ENGINE,
                specifier=_exact(contract.ENGINE_VERSION),
                purpose="The native engine release the worker verifies before musculoskeletal "
                "execution.",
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
                f"{domain.label}: {domain.parameter} qualified over "
                f"[{domain.lower:g}, {domain.upper:g}] {domain.unit}; the input artifact bytes "
                "remain pinned and the applied configuration is recorded."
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
        label="OpenSim muscle-force, activation and joint-reaction diagnostics study",
        description=(
            "Runs OpenSim static optimization, muscle analysis and joint reaction analysis on "
            "the declared muscle-actuated planar model, kinematic and external-load artifacts "
            "while varying the declared recruitment activation exponent and reserve optimal "
            "force factors."
        ),
        research_question=(
            "What estimated muscle forces and activations, muscle activation states, modeled "
            "joint reactions and numerical diagnostics follow from the declared synthetic "
            "muscle-actuated trial under the declared recruitment objective and reserve "
            "capacity, and do the predeclared geometry, muscle-force, KKT, moment-balance and "
            "Newton-Euler joint-reaction verification criteria hold without conflating "
            "estimated/modeled outputs with measured forces or net joint moments?"
        ),
        analysis_plan=(
            "Each run validates the pinned muscle model, kinematics and ExternalLoads assets, "
            "differentiates the coordinates with the declared fourth-order uniform-grid "
            "method, solves real OpenSim StaticOptimization, runs MuscleAnalysis at the "
            "estimated activations with equilibrated compliant-tendon fibers, runs JointReaction "
            "from the full-precision actuator force storage, normalizes to the release canonical "
            "estimated muscle force/activation, modeled joint reaction and residual quantities, "
            "runs independent geometry, Thelen muscle-force, KKT recruitment, multibody net-"
            "moment and Newton-Euler joint-reaction verification and assesses the benchmark "
            "metrics; verified runs are compared on the common 100 Hz grid."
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
                capability=Capability.ANALYSIS,
                essential=True,
                rationale=(
                    "Every run executes OpenSim muscle-force, muscle activation and joint "
                    "reaction analyses."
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
class OpenSimMusculoskeletalConfiguration:
    """One admissible configuration of the OpenSim musculoskeletal realization."""

    activation_exponent: float
    reserve_optimal_force_nm: float

    def as_json_object(self) -> dict[str, float]:
        return {
            "activation_exponent": self.activation_exponent,
            "reserve_optimal_force_nm": self.reserve_optimal_force_nm,
        }


_PARAMETER_FIELDS: Final = {
    "activation-exponent": "activation_exponent",
    "reserve-optimal-force": "reserve_optimal_force_nm",
}


def configuration_from_values(
    values: dict[str, float],
) -> OpenSimMusculoskeletalConfiguration:
    domains = {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}
    missing = sorted(set(domains) - set(values))
    extra = sorted(set(values) - set(domains))
    if missing or extra:
        raise pins.OpenSimAuthorityError(
            f"the configuration must assign exactly the musculoskeletal factors (missing "
            f"{missing}, unknown {extra})"
        )
    fields: dict[str, float] = {}
    for factor_id, domain in domains.items():
        raw = values[factor_id]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise pins.OpenSimAuthorityError(f"{domain.label} is not a finite number")
        value = float(raw)
        if not (math.isfinite(value) and domain.lower <= value <= domain.upper):
            raise pins.OpenSimAuthorityError(
                f"{domain.label} {value!r} lies outside the qualified range "
                f"[{domain.lower:g}, {domain.upper:g}]"
            )
        fields[_PARAMETER_FIELDS[domain.parameter]] = value
    return OpenSimMusculoskeletalConfiguration(**fields)


def configuration_from_assignments(
    assignments: Sequence[FactorAssignment],
) -> OpenSimMusculoskeletalConfiguration:
    domains = {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}
    values: dict[str, float] = {}
    for assignment in assignments:
        factor_id = str(assignment.factor_id)
        domain = domains.get(factor_id)
        if domain is None:
            raise pins.OpenSimAuthorityError(
                f"factor {factor_id!r} is not an OpenSim musculoskeletal factor"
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
            f"unknown OpenSim musculoskeletal configuration factors: {unknown}"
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
