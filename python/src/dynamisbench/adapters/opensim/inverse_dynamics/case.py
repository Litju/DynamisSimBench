"""The OpenSim planar-leg inverse-dynamics realization as validated domain definitions.

Engine-free. This is the reviewed source of the benchmark release, scenario, realization,
system under test, execution environments and study. Their semantic digests are pinned in
:mod:`.pins`; the worker compares a request with those pins, never with a value the request
supplies about itself.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.opensim.inverse_dynamics import contract, fixture, pins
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
    "OpenSimInverseDynamicsConfiguration",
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
BODY_NAMES: Final = fixture.BODY_NAMES
MARKER_NAMES: Final = fixture.MARKER_NAMES

PUBLISHED_QUANTITY_IDS: Final = (
    "q.opensim.hip-flexion",
    "q.opensim.knee-flexion",
    "q.opensim.ankle-dorsiflexion",
    "q.opensim.id-hip-flexion-moment",
    "q.opensim.id-knee-flexion-moment",
    "q.opensim.id-ankle-dorsiflexion-moment",
    "q.opensim.id-hip-flexion-power",
    "q.opensim.id-knee-flexion-power",
    "q.opensim.id-ankle-dorsiflexion-power",
    "q.opensim.id-ground-reaction-force-x",
    "q.opensim.id-ground-reaction-force-y",
    "q.opensim.id-ground-reaction-force-z",
    "q.opensim.id-ground-reaction-torque-z",
    "q.opensim.id-total-kinetic-energy",
    "q.opensim.id-moment-verification-residual-max",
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
        "External forces, moments and the centre of pressure are expressed in this frame."
    ),
)
_HINGE: Final = ReferenceFrame(
    frame_id="joint-hinge",
    parent="world",
    axis_labels=("hinge",),
    description="Each joint's own PinJoint hinge axis about z, fixed in its child segment.",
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
_FLEXION_MOMENT_SIGN: Final = SignConvention(
    positive_direction=(
        "positive generalized joint moment acts toward increasing canonical flexion or "
        "dorsiflexion on the declared joint; a net generalized moment, not a muscle force "
        "or joint contact load"
    )
)
_POWER_SIGN: Final = SignConvention(
    positive_direction=(
        "positive generalized joint power is net moment acting with angular velocity in the "
        "canonical flexion/dorsiflexion direction (energy transfer into the motion)"
    )
)
_FORCE_SIGN: Final = SignConvention(
    positive_direction=(
        "positive component is the ground-reaction force applied to the foot along the "
        "positive ground-frame axis"
    )
)
_GROUND_MOMENT_SIGN: Final = SignConvention(
    positive_direction=(
        "positive free moment is right-handed about the positive ground-frame +z axis"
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
        "numerical solver residual and declared finite-difference truncation only; synthetic "
        "noise-free fixture, no measurement uncertainty and no empirical validity claim"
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
    sign: SignConvention | str = _SCALAR_SIGN,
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
        sign_convention=sign
        if isinstance(sign, SignConvention)
        else SignConvention(positive_direction=sign),
        time_basis=_START,
        sampling=sampling,
        uncertainty=_NUMERICAL,
    )


def _quantities() -> tuple[QuantityDefinition, ...]:
    return (
        _quantity(
            "q.opensim.hip-flexion",
            "Hip flexion",
            "Sagittal hip flexion angle of the planar leg model.",
            "1",
            frame=_HINGE,
            sign=_FLEXION_SIGN,
        ),
        _quantity(
            "q.opensim.knee-flexion",
            "Knee flexion",
            "Sagittal knee flexion angle of the planar leg model (canonical flexion positive).",
            "1",
            frame=_HINGE,
            sign=_FLEXION_SIGN,
        ),
        _quantity(
            "q.opensim.ankle-dorsiflexion",
            "Ankle dorsiflexion",
            "Sagittal ankle dorsiflexion angle of the planar leg model.",
            "1",
            frame=_HINGE,
            sign=_FLEXION_SIGN,
        ),
        _quantity(
            "q.opensim.id-hip-flexion-moment",
            "Hip flexion net generalized moment",
            "Net generalized moment at the planar hip PinJoint conjugate to canonical hip "
            "flexion; excludes any muscle-force or joint-contact decomposition.",
            "N*m",
            frame=_HINGE,
            sign=_FLEXION_MOMENT_SIGN,
        ),
        _quantity(
            "q.opensim.id-knee-flexion-moment",
            "Knee flexion net generalized moment",
            "Net generalized moment at the planar knee PinJoint conjugate to canonical knee "
            "flexion; excludes any muscle-force or joint-contact decomposition.",
            "N*m",
            frame=_HINGE,
            sign=_FLEXION_MOMENT_SIGN,
        ),
        _quantity(
            "q.opensim.id-ankle-dorsiflexion-moment",
            "Ankle dorsiflexion net generalized moment",
            "Net generalized moment at the planar ankle PinJoint conjugate to canonical ankle "
            "dorsiflexion; excludes any muscle-force or joint-contact decomposition.",
            "N*m",
            frame=_HINGE,
            sign=_FLEXION_MOMENT_SIGN,
        ),
        _quantity(
            "q.opensim.id-hip-flexion-power",
            "Hip flexion net generalized power",
            "Net generalized power at the hip PinJoint: canonical hip moment times hip "
            "angular velocity.",
            "W",
            frame=_HINGE,
            sign=_POWER_SIGN,
        ),
        _quantity(
            "q.opensim.id-knee-flexion-power",
            "Knee flexion net generalized power",
            "Net generalized power at the knee PinJoint: canonical knee moment times knee "
            "angular velocity.",
            "W",
            frame=_HINGE,
            sign=_POWER_SIGN,
        ),
        _quantity(
            "q.opensim.id-ankle-dorsiflexion-power",
            "Ankle dorsiflexion net generalized power",
            "Net generalized power at the ankle PinJoint: canonical ankle moment times ankle "
            "angular velocity.",
            "W",
            frame=_HINGE,
            sign=_POWER_SIGN,
        ),
        _quantity(
            "q.opensim.id-ground-reaction-force-x",
            "Ground reaction force x",
            "Ground-frame external force component applied to the foot along +x (forward).",
            "N",
            frame=_GROUND,
            sign=_FORCE_SIGN,
        ),
        _quantity(
            "q.opensim.id-ground-reaction-force-y",
            "Ground reaction force y",
            "Ground-frame external force component applied to the foot along +y (upward).",
            "N",
            frame=_GROUND,
            sign=_FORCE_SIGN,
        ),
        _quantity(
            "q.opensim.id-ground-reaction-force-z",
            "Ground reaction force z",
            "Ground-frame external force component applied to the foot along +z (right).",
            "N",
            frame=_GROUND,
            sign=_FORCE_SIGN,
        ),
        _quantity(
            "q.opensim.id-ground-reaction-torque-z",
            "Ground reaction free torque z",
            "Ground-frame free moment about +z applied with the ground-reaction force.",
            "N*m",
            frame=_GROUND,
            sign=_GROUND_MOMENT_SIGN,
        ),
        _quantity(
            "q.opensim.id-total-kinetic-energy",
            "Total kinetic energy",
            "Total translational and rotational kinetic energy of the three planar segments.",
            "J",
            frame=_SCALAR,
            sign=_MAGNITUDE_SIGN,
        ),
        _quantity(
            "q.opensim.id-moment-verification-residual-max",
            "Moment verification residual maximum",
            "Largest absolute difference between OpenSim net generalized moments and the "
            "independent pure-Python planar multibody oracle over the three joints per frame.",
            "N*m",
            frame=_SCALAR,
            sign=_MAGNITUDE_SIGN,
        ),
        _quantity(
            "q.opensim.id-cop-offset-x",
            "CoP x-offset",
            "Configured explicit x-offset added to the ground-frame centre of pressure before "
            "external-load application.",
            "m",
            frame=_GROUND,
            sampling=_SINGLE,
        ),
    )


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
        "m.opensim.id-moment-residual.maximum",
        "Peak OpenSim-versus-analytical moment residual",
        "Predeclared verification criterion: maximum absolute joint-moment residual <= 0.001 N*m.",
        "q.opensim.id-moment-verification-residual-max",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, 0.001),
    ),
    (
        "m.opensim.id-hip-flexion-moment.maximum",
        "Peak canonical hip flexion moment",
        "Maximum canonical hip flexion net generalized moment over the trial (reported, "
        "no criterion).",
        "q.opensim.id-hip-flexion-moment",
        AggregationMethod.MAXIMUM,
        None,
    ),
    (
        "m.opensim.id-knee-flexion-moment.maximum",
        "Peak canonical knee flexion moment",
        "Maximum canonical knee flexion net generalized moment over the trial (reported, "
        "no criterion).",
        "q.opensim.id-knee-flexion-moment",
        AggregationMethod.MAXIMUM,
        None,
    ),
    (
        "m.opensim.id-ankle-dorsiflexion-moment.maximum",
        "Peak canonical ankle dorsiflexion moment",
        "Maximum canonical ankle dorsiflexion net generalized moment over the trial "
        "(reported, no criterion).",
        "q.opensim.id-ankle-dorsiflexion-moment",
        AggregationMethod.MAXIMUM,
        None,
    ),
    (
        "m.opensim.id-total-kinetic-energy.maximum",
        "Peak total kinetic energy",
        "Maximum total planar kinetic energy over the trial (reported, no criterion).",
        "q.opensim.id-total-kinetic-energy",
        AggregationMethod.MAXIMUM,
        None,
    ),
    (
        "m.opensim.id-ground-reaction-force-y.maximum",
        "Peak upward ground reaction force",
        "Maximum ground-frame external force y component over the trial (reported, no criterion).",
        "q.opensim.id-ground-reaction-force-y",
        AggregationMethod.MAXIMUM,
        None,
    ),
)
METRIC_IDS: Final = tuple(entry[0] for entry in _METRICS)

QUANTITY_MAPPINGS: Final = (
    ("q.opensim.hip-flexion", "coordinate.hip_flexion.angle", "identity"),
    ("q.opensim.knee-flexion", "coordinate.knee_flexion.angle", "negate"),
    ("q.opensim.ankle-dorsiflexion", "coordinate.ankle_dorsiflexion.angle", "identity"),
    ("q.opensim.id-hip-flexion-moment", "joint.hip_flexion.moment", "identity"),
    ("q.opensim.id-knee-flexion-moment", "joint.knee_flexion.moment", "negate"),
    ("q.opensim.id-ankle-dorsiflexion-moment", "joint.ankle_dorsiflexion.moment", "identity"),
    ("q.opensim.id-hip-flexion-power", "joint.hip_flexion.power", "identity"),
    ("q.opensim.id-knee-flexion-power", "joint.knee_flexion.power", "identity"),
    ("q.opensim.id-ankle-dorsiflexion-power", "joint.ankle_dorsiflexion.power", "identity"),
    ("q.opensim.id-ground-reaction-force-x", "external_force.x", "identity"),
    ("q.opensim.id-ground-reaction-force-y", "external_force.y", "identity"),
    ("q.opensim.id-ground-reaction-force-z", "external_force.z", "identity"),
    ("q.opensim.id-ground-reaction-torque-z", "external_moment.z", "identity"),
    ("q.opensim.id-total-kinetic-energy", "kinetic.total", "identity"),
    ("q.opensim.id-moment-verification-residual-max", "joint.moment_residual.max", "identity"),
    ("q.opensim.id-cop-offset-x", "factor.cop-offset-x", "identity"),
)


def scenario_definition() -> ScenarioDefinition:
    return ScenarioDefinition(
        scenario_id=ScenarioId(pins.SCENARIO_ID),
        version=pins.SCENARIO_VERSION,
        label="Synchronized planar inverse-dynamics trial",
        description=(
            "Apply synchronized 2 s, 100 Hz planar coordinate kinematics and ground-frame "
            "ground-reaction force, moment and centre-of-pressure loads to the declared "
            "planar-leg model and solve OpenSim inverse dynamics for net generalized joint "
            "moments."
        ),
        duration_s=DURATION_S,
        initial_conditions=(
            QuantityAssignment(
                quantity=QuantityId("q.opensim.id-cop-offset-x"),
                value=0.0,
                unit=CanonicalUnit(expression="m"),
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
                capability=Capability.INVERSE_DYNAMICS,
                essential=True,
                rationale="The realization solves OpenSim planar inverse dynamics.",
            ),
        ),
    )


def benchmark_release() -> BenchmarkRelease:
    return BenchmarkRelease(
        benchmark_id=BenchmarkId(pins.BENCHMARK_ID),
        version=pins.BENCHMARK_VERSION,
        label="Planar leg measured-motion inverse dynamics",
        description=(
            "Synthetic three-segment planar leg with synchronized 100 Hz kinematics and one "
            "ground-frame external force/moment/CoP recording: OpenSim inverse dynamics for "
            "net generalized joint moments and independent analytical verification."
        ),
        intended_use=(
            "Numerical and process qualification of OpenSim inverse dynamics on a declared "
            "synthetic fixture; canonical net joint moments, kinetic quantities and residuals."
        ),
        intended_non_use=(
            "Not a human-movement benchmark, not muscle-force or joint-contact estimation, "
            "not subject-specific, not clinical and not empirical validation of any model."
        ),
        conceptual_model=(
            "Three rigid planar segments (thigh, shank, foot) joined by three planar "
            "PinJoints about z, model gravity, one ground-frame external force applied to "
            "the foot at a centre of pressure with a free moment, and OpenSim "
            "InverseDynamicsSolver driven by declared fourth-order uniform-grid kinematics."
        ),
        claim_ceiling=(
            "Numerical qualification of net generalized joint moments on one synthetic planar "
            "fixture within predeclared residual bounds. No empirical, clinical, muscle-force, "
            "joint-contact or subject-specific validity claim."
        ),
        quantities=_quantities(),
        scenarios=(scenario_definition(),),
        metrics=tuple(_metric(*entry) for entry in _METRICS),
        credibility_hierarchy=(CredibilityLevel.BENCHMARK_REFERENCE_CASE,),
        assumptions=(
            "Rigid planar segments, ideal PinJoints about z, fixed ground, noise-free "
            "synthetic kinematics and loads, identity calibration, no filtering, no contacts, "
            "no muscles, no actuators, double precision.",
        ),
        applicability_domain=(
            "One synthetic planar leg fixture; 201 samples at 100 Hz over 2.0 s; one "
            "ground-frame external force/moment/CoP recording assigned to the foot; CoP "
            "x-offset sensitivity factor in [-0.01, 0.01] m with nominal 0 m.",
        ),
        known_discrepancies=(
            "Synthetic fixture only; no measured human motion, force-plate data or empirical "
            "comparator is included.",
            "Net generalized joint moments only; no muscles, joint contact loads, contacts or "
            "individual biological estimates are admitted.",
        ),
        uncertainty_expectations=(
            "No stochastic process; only OpenSim solver residual, declared fourth-order "
            "finite-difference truncation and analytical-oracle residuals apply.",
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
        label="OpenSim 4.6 measured-motion inverse dynamics",
        description=(
            "The declared planar-leg OpenSim model, its synchronized kinematic recording and "
            "ground-frame ExternalLoads force/moment/CoP table, executed through the isolated "
            "OpenSim worker's real InverseDynamicsSolver with declared filtering, "
            "differentiation and independent analytical verification."
        ),
        benchmark=BenchmarkRef(
            identifier=BenchmarkId(pins.BENCHMARK_ID), version=pins.BENCHMARK_VERSION
        ),
        engine=EngineBinding(engine=contract.ENGINE, specifier=_exact(contract.ENGINE_VERSION)),
        capabilities=(
            CapabilityDeclaration(
                capability=Capability.INVERSE_DYNAMICS,
                summary=(
                    "OpenSim 4.6 planar-leg inverse dynamics with one synchronized ground-frame "
                    "external force/moment/CoP recording"
                ),
                limitations=(
                    "One admitted synthetic planar model, kinematic recording and external-load "
                    "recording; no arbitrary model loading, contacts, muscles, actuators, joint "
                    "reaction analysis or Moco trajectory optimization.",
                ),
            ),
        ),
        quantity_mappings=tuple(_mapping(*entry) for entry in QUANTITY_MAPPINGS),
        engine_configuration=(
            ConfigurationEntry(name="engine", value=contract.ENGINE),
            ConfigurationEntry(name="engine-version", value=contract.ENGINE_VERSION),
            ConfigurationEntry(name="model", value=fixture.MODEL_NAME),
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
            ConfigurationEntry(name="solver", value="OpenSim-InverseDynamicsSolver"),
            ConfigurationEntry(name="sample-rate-hz", value="100"),
            ConfigurationEntry(name="precision", value="float64"),
            ConfigurationEntry(name="cop-offset-x-range-m", value="minus-0.01-to-0.01-nominal-0"),
            ConfigurationEntry(name="seed-policy", value="no-stochastic-process"),
        ),
        assets=(
            AssetReference(
                asset_id="opensim-id-model",
                path=pins.MODEL_SOURCE_PATH,
                description=(
                    "Declared planar-leg OpenSim model (three PinJoint segments, eight markers)."
                ),
                sha256=model_sha256,
            ),
            AssetReference(
                asset_id="opensim-id-kinematics",
                path=pins.KINEMATICS_SOURCE_PATH,
                description=(
                    "Synchronized 100 Hz OpenSim .mot kinematic recording; radians unless the "
                    "header declares inDegrees=yes."
                ),
                sha256=kinematics_sha256,
            ),
            AssetReference(
                asset_id="opensim-id-external-loads",
                path=pins.EXTERNAL_LOADS_SOURCE_PATH,
                description=(
                    "Synchronized ground-frame force, centre-of-pressure and free-moment table "
                    "in SI units (N, m, N*m)."
                ),
                sha256=external_loads_sha256,
            ),
            AssetReference(
                asset_id="opensim-id-external-loads-xml",
                path=pins.EXTERNAL_LOADS_XML_SOURCE_PATH,
                description=(
                    "OpenSim ExternalLoads XML assigning the one force/moment/CoP load to the foot."
                ),
                sha256=external_loads_xml_sha256,
            ),
            AssetReference(
                asset_id="opensim-id-subject-metadata",
                path=pins.METADATA_SOURCE_PATH,
                description=(
                    "Declared modality, rights, units, frames, calibration, synchronization, "
                    "load assignment, differentiation method, anthropometry and criteria."
                ),
                sha256=metadata_sha256,
            ),
        ),
        known_discrepancies=(
            "Synthetic planar fixture; not human motion, not measured force-plate data, no "
            "public measured comparator and no empirical validation.",
        ),
    )


def system_under_test() -> SUTDefinition:
    return SUTDefinition(
        sut_id=SUTId(pins.SUT_ID),
        version=pins.SUT_VERSION,
        label="Planar-leg OpenSim inverse-dynamics model",
        description=(
            "The packaged planar-leg OpenSim model exercised by synchronized inverse dynamics. "
            "Model bytes are bound by the build digest and by the adapter implementation identity."
        ),
        kind=SUTKind.MODEL,
        interface=SUTInterface(kind=SUTInterfaceKind.IN_PROCESS),
        provenance=SUTProvenance(build_digest=contract.MODEL_SHA256),
        required_capabilities=(
            CapabilityRequirement(
                capability=Capability.INVERSE_DYNAMICS,
                essential=True,
                rationale="The model is exercised by planar inverse dynamics only.",
            ),
        ),
    )


def environment_definition(*, platform_tag: str) -> EnvironmentDefinition:
    lower, upper = pins.PYTHON_SERIES
    return EnvironmentDefinition(
        environment_id=EnvironmentId(pins.environment_id_for(platform_tag)),
        version=pins.ENVIRONMENT_VERSION,
        label=f"OpenSim {contract.ENGINE_VERSION} inverse-dynamics environment on {platform_tag}",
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
                purpose="The native engine release the worker verifies before inverse dynamics.",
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
                f"{domain.label}: an explicit sensitivity offset on the applied ground-frame "
                f"CoP x-coordinate, qualified over [{domain.lower:g}, {domain.upper:g}] m; "
                "the input artifact bytes remain pinned and the applied offset is recorded."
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
        label="OpenSim measured-motion inverse-dynamics study",
        description=(
            "Runs synchronized planar-leg inverse dynamics on the declared model, kinematic "
            "and external-load artifacts while varying the declared CoP x-offset sensitivity "
            "parameter."
        ),
        research_question=(
            "What net generalized hip, knee and ankle moments and kinetic quantities follow "
            "from the declared kinematic and ground-reaction force/moment/CoP trial under the "
            "declared CoP x-offset, and do the predeclared synchronization, OpenSim-versus-"
            "analytical moment residual and kinetic-energy verification criteria hold?"
        ),
        analysis_plan=(
            "Each run validates the pinned model, kinematics and ExternalLoads assets, "
            "differentiates the coordinates with the declared fourth-order uniform-grid "
            "method, solves real OpenSim inverse dynamics with one attached ExternalForce, "
            "normalizes to the release canonical moment, power, force, kinetic and residual "
            "quantities, runs independent analytical verification and assesses the benchmark "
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
                capability=Capability.INVERSE_DYNAMICS,
                essential=True,
                rationale="Every run performs OpenSim planar inverse dynamics.",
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
class OpenSimInverseDynamicsConfiguration:
    """One admissible configuration of the OpenSim inverse-dynamics realization."""

    cop_offset_x_m: float

    def as_json_object(self) -> dict[str, float]:
        return {"cop_offset_x_m": self.cop_offset_x_m}


_PARAMETER_FIELDS: Final = {
    "cop-offset-x": "cop_offset_x_m",
}


def configuration_from_values(
    values: dict[str, float],
) -> OpenSimInverseDynamicsConfiguration:
    domains = {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}
    missing = sorted(set(domains) - set(values))
    extra = sorted(set(values) - set(domains))
    if missing or extra:
        raise pins.OpenSimAuthorityError(
            f"the configuration must assign exactly the inverse-dynamics factors (missing "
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
    return OpenSimInverseDynamicsConfiguration(**fields)


def configuration_from_assignments(
    assignments: Sequence[FactorAssignment],
) -> OpenSimInverseDynamicsConfiguration:
    domains = {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}
    values: dict[str, float] = {}
    for assignment in assignments:
        factor_id = str(assignment.factor_id)
        domain = domains.get(factor_id)
        if domain is None:
            raise pins.OpenSimAuthorityError(
                f"factor {factor_id!r} is not an OpenSim inverse-dynamics factor"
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
            f"unknown OpenSim inverse-dynamics configuration factors: {unknown}"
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
