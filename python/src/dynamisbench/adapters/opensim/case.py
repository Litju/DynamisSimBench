"""The OpenSim planar-leg scaling/IK realization as validated domain definitions.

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

from dynamisbench.adapters.opensim import contract, fixture, pins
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
    "OpenSimConfiguration",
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
MARKER_NAMES: Final = fixture.MARKER_NAMES
BODY_NAMES: Final = fixture.BODY_NAMES

_DEG: Final = math.pi / 180.0
_WORLD: Final = ReferenceFrame(
    frame_id="world",
    parent="global",
    axis_labels=("x", "y", "z"),
    handedness=Handedness.RIGHT,
    description="Right-handed canonical world frame: x anterior, y left, z up; gravity -z.",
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
_MAGNITUDE_SIGN: Final = SignConvention(positive_direction="a non-negative Euclidean distance")
_SCALAR_SIGN: Final = SignConvention(
    positive_direction="a larger value is more of the declared quantity"
)
_UNIFORM: Final = SamplingSemantics(kind=SamplingKind.UNIFORM, rate_hz=CANONICAL_SAMPLE_RATE_HZ)
_SINGLE: Final = SamplingSemantics(kind=SamplingKind.SINGLE_SAMPLE)
_START: Final = TimeBasis(kind=TimeBasisKind.RELATIVE_TO_START)
_NUMERICAL: Final = UncertaintyMetadata(
    characterization="numerical solver tolerance and marker residual only; synthetic noise-free "
    "fixture, no measurement uncertainty"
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
            "q.opensim.ik-marker-error-rms",
            "IK marker residual RMS",
            "Per-frame root-mean-square Euclidean residual over the eight declared markers.",
            "m",
            frame=_WORLD,
            sign=_MAGNITUDE_SIGN,
        ),
        _quantity(
            "q.opensim.ik-marker-error-max",
            "IK marker residual maximum",
            "Per-frame maximum Euclidean residual over the eight declared markers.",
            "m",
            frame=_WORLD,
            sign=_MAGNITUDE_SIGN,
        ),
        _quantity(
            "q.opensim.ik-accuracy",
            "IK solver accuracy",
            "OpenSim InverseKinematicsTool accuracy configuration in canonical units.",
            "1",
            sampling=_SINGLE,
        ),
        _quantity(
            "q.opensim.hip-marker-weight",
            "Hip marker weight",
            "Weight applied to the hip marker in the weighted least-squares IK objective.",
            "1",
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
        "m.opensim.ik-marker-rms.maximum",
        "Peak IK marker residual RMS",
        "Predeclared fit criterion for the synthetic fixture: RMS marker residual <= 0.01 m.",
        "q.opensim.ik-marker-error-rms",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, 0.01),
    ),
    (
        "m.opensim.ik-marker-max.maximum",
        "Peak IK marker residual maximum",
        "Predeclared fit criterion for the synthetic fixture: maximum marker residual <= 0.02 m.",
        "q.opensim.ik-marker-error-max",
        AggregationMethod.MAXIMUM,
        (ComparisonOperator.LESS_OR_EQUAL, 0.02),
    ),
    (
        "m.opensim.knee-flexion.maximum",
        "Deepest knee flexion",
        "Maximum canonical knee flexion over the IK trajectory (reported, no criterion).",
        "q.opensim.knee-flexion",
        AggregationMethod.MAXIMUM,
        None,
    ),
    (
        "m.opensim.hip-flexion.maximum",
        "Peak hip flexion",
        "Maximum canonical hip flexion over the IK trajectory (reported, no criterion).",
        "q.opensim.hip-flexion",
        AggregationMethod.MAXIMUM,
        None,
    ),
)
METRIC_IDS: Final = tuple(entry[0] for entry in _METRICS)

QUANTITY_MAPPINGS: Final = (
    ("q.opensim.hip-flexion", "coordinate.hip_flexion.angle", "identity"),
    ("q.opensim.knee-flexion", "coordinate.knee_flexion.angle", "negate"),
    ("q.opensim.ankle-dorsiflexion", "coordinate.ankle_dorsiflexion.angle", "identity"),
    ("q.opensim.ik-marker-error-rms", "marker.error.rms", "identity"),
    ("q.opensim.ik-marker-error-max", "marker.error.max", "identity"),
    ("q.opensim.ik-accuracy", "factor.ik-accuracy", "identity"),
    ("q.opensim.hip-marker-weight", "factor.hip-marker-weight", "identity"),
)


def scenario_definition() -> ScenarioDefinition:
    return ScenarioDefinition(
        scenario_id=ScenarioId(pins.SCENARIO_ID),
        version=pins.SCENARIO_VERSION,
        label="Synthetic planar marker-tracking trial",
        description=(
            "Scale the declared planar leg from a static marker recording and solve weighted "
            "least-squares inverse kinematics for a synchronized 2 s, 100 Hz synthetic "
            "marker trajectory using declared marker weights and solver accuracy."
        ),
        duration_s=DURATION_S,
        initial_conditions=(
            QuantityAssignment(
                quantity=QuantityId("q.opensim.ik-accuracy"),
                value=1e-5,
                unit=CanonicalUnit(expression="1"),
            ),
            QuantityAssignment(
                quantity=QuantityId("q.opensim.hip-marker-weight"),
                value=1.0,
                unit=CanonicalUnit(expression="1"),
            ),
        ),
        events=(
            EventDefinition(
                event_id="recording-start",
                label="First admitted sample",
                expected_time_s=0.0,
                tolerance_s=0.01,
            ),
            EventDefinition(
                event_id="recording-end",
                label="Last admitted sample",
                expected_time_s=DURATION_S,
                tolerance_s=0.01,
            ),
        ),
        required_capabilities=(
            CapabilityRequirement(
                capability=Capability.ANALYSIS,
                essential=True,
                rationale="The realization performs OpenSim scaling and inverse kinematics.",
            ),
        ),
    )


def benchmark_release() -> BenchmarkRelease:
    return BenchmarkRelease(
        benchmark_id=BenchmarkId(pins.BENCHMARK_ID),
        version=pins.BENCHMARK_VERSION,
        label="Planar leg scaling and marker inverse kinematics",
        description=(
            "Synthetic three-segment planar leg with eight markers: measurement-based "
            "scaling from a static trial and weighted least-squares inverse kinematics for "
            "a synchronized 2 s synthetic marker recording."
        ),
        intended_use=(
            "Numerical and process qualification of OpenSim model scaling and inverse "
            "kinematics on a declared fixture; canonical joint kinematics and fit residuals."
        ),
        intended_non_use=(
            "Not a human-movement benchmark, not subject-specific, not clinical and not "
            "empirical validation of any model."
        ),
        conceptual_model=(
            "Three rigid segments (thigh, shank, foot) joined by three planar PinJoints about "
            "z, eight optical markers, measurement-based ScaleTool scaling, and weighted "
            "least-squares InverseKinematicsTool marker tracking."
        ),
        claim_ceiling=(
            "Numerical qualification of scaling and inverse kinematics on one synthetic "
            "planar fixture within predeclared residual bounds. No empirical, clinical or "
            "subject-specific validity claim."
        ),
        quantities=_quantities(),
        scenarios=(scenario_definition(),),
        metrics=tuple(_metric(*entry) for entry in _METRICS),
        credibility_hierarchy=(CredibilityLevel.BENCHMARK_REFERENCE_CASE,),
        assumptions=(
            "Rigid planar segments, ideal PinJoints about z, noise-free synthetic markers, "
            "no contacts, no muscles, no actuators, no external loads, double precision.",
        ),
        applicability_domain=(
            "One synthetic planar leg fixture; 201 samples at 100 Hz over 2.0 s; static "
            "scaling pose with three identical frames over [0,1] s; marker weights 0.25-4 "
            "for the hip marker and 1 for the other seven; IK accuracy 1e-6-1e-3.",
        ),
        known_discrepancies=(
            "Synthetic fixture only; no measured human motion and no dynamics.",
            "No external loads, contacts, muscles or actuator model are admitted.",
        ),
        uncertainty_expectations=(
            "No stochastic process; only numerical solver tolerance and marker fit residual.",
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
    static_trc_sha256: str = contract.STATIC_TRC_SHA256,
    ik_trc_sha256: str = contract.IK_TRC_SHA256,
    metadata_sha256: str = contract.METADATA_SHA256,
) -> RealizationDefinition:
    return RealizationDefinition(
        realization_id=RealizationId(pins.REALIZATION_ID),
        version=pins.REALIZATION_VERSION,
        label="OpenSim 4.6 measurement scaling and inverse kinematics",
        description=(
            "The declared planar-leg OpenSim model, its measurement-based scaling definition "
            "and weighted marker inverse-kinematics task, executed in the isolated OpenSim "
            "worker with the materialized model and marker recordings."
        ),
        benchmark=BenchmarkRef(
            identifier=BenchmarkId(pins.BENCHMARK_ID), version=pins.BENCHMARK_VERSION
        ),
        engine=EngineBinding(engine=contract.ENGINE, specifier=_exact(contract.ENGINE_VERSION)),
        capabilities=(
            CapabilityDeclaration(
                capability=Capability.ANALYSIS,
                summary="OpenSim 4.6 measurement-based model scaling and inverse kinematics",
                limitations=(
                    "One admitted synthetic planar model and marker fixture; no arbitrary "
                    "model loading, forward dynamics, contacts, muscles, actuators, external "
                    "loads or Moco trajectory optimization.",
                ),
            ),
        ),
        quantity_mappings=tuple(_mapping(*entry) for entry in QUANTITY_MAPPINGS),
        engine_configuration=(
            ConfigurationEntry(name="engine", value=contract.ENGINE),
            ConfigurationEntry(name="engine-version", value=contract.ENGINE_VERSION),
            ConfigurationEntry(name="model", value=fixture.MODEL_NAME),
            ConfigurationEntry(name="scaling-method", value="measurement-pairs"),
            ConfigurationEntry(name="ik-solver", value="weighted-least-squares"),
            ConfigurationEntry(name="marker-weight-set", value="declared-eight-markers"),
            ConfigurationEntry(name="solver-accuracy-nominal", value="1e-5"),
            ConfigurationEntry(name="sample-rate-hz", value="100"),
            ConfigurationEntry(name="precision", value="float64"),
            ConfigurationEntry(name="external-loads", value="none"),
            ConfigurationEntry(name="seed-policy", value="no-stochastic-process"),
        ),
        assets=(
            AssetReference(
                asset_id="opensim-model",
                path=pins.MODEL_SOURCE_PATH,
                description=(
                    "Declared planar-leg OpenSim model (three PinJoint segments, eight markers)."
                ),
                sha256=model_sha256,
            ),
            AssetReference(
                asset_id="opensim-static-markers",
                path=pins.STATIC_TRC_SOURCE_PATH,
                description="Static marker recording for measurement-based scaling (metres).",
                sha256=static_trc_sha256,
            ),
            AssetReference(
                asset_id="opensim-ik-markers",
                path=pins.IK_TRC_SOURCE_PATH,
                description="Synchronized 100 Hz synthetic marker recording for IK (metres).",
                sha256=ik_trc_sha256,
            ),
            AssetReference(
                asset_id="opensim-subject-metadata",
                path=pins.METADATA_SOURCE_PATH,
                description=(
                    "Declared modality, units, frames, synchronization, anthropometry, "
                    "weights and criteria."
                ),
                sha256=metadata_sha256,
            ),
        ),
        known_discrepancies=(
            "Synthetic planar fixture; not human motion and not empirical validation.",
        ),
    )


def system_under_test() -> SUTDefinition:
    return SUTDefinition(
        sut_id=SUTId(pins.SUT_ID),
        version=pins.SUT_VERSION,
        label="Planar-leg OpenSim model with declared marker set",
        description=(
            "The packaged OpenSim model and its declared scaling/IK fixture. Model bytes are "
            "bound by the build digest and by the adapter implementation identity."
        ),
        kind=SUTKind.MODEL,
        interface=SUTInterface(kind=SUTInterfaceKind.IN_PROCESS),
        provenance=SUTProvenance(build_digest=contract.MODEL_SHA256),
        required_capabilities=(
            CapabilityRequirement(
                capability=Capability.ANALYSIS,
                essential=True,
                rationale="The model is exercised by scaling and inverse kinematics only.",
            ),
        ),
    )


def environment_definition(*, platform_tag: str) -> EnvironmentDefinition:
    lower, upper = pins.PYTHON_SERIES
    return EnvironmentDefinition(
        environment_id=EnvironmentId(pins.environment_id_for(platform_tag)),
        version=pins.ENVIRONMENT_VERSION,
        label=f"OpenSim {contract.ENGINE_VERSION} scaling/IK environment on {platform_tag}",
        description=(
            "The locked worker-opensim environment: OpenSim, NumPy, PyArrow and the scientific "
            f"core pinned by its uv.lock, CPython 3.12 on {platform_tag}. The dependency "
            "closure and exact CPython patch are bound into the adapter implementation digest."
        ),
        requirements=(
            EnvironmentRequirement(
                component="opensim",
                kind=ComponentKind.ENGINE,
                specifier=_exact(contract.ENGINE_VERSION),
                purpose="The native engine release the worker verifies before scaling or IK.",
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
                f"{domain.label}: a configuration parameter of the OpenSim scaling/IK "
                f"realization, qualified over [{domain.lower:g}, {domain.upper:g}]."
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
        label="OpenSim scaling and inverse-kinematics study",
        description=(
            "Scales the declared planar-leg OpenSim model and solves weighted marker inverse "
            "kinematics at researcher-chosen solver accuracy and marker weight."
        ),
        research_question=(
            "How do the declared IK solver accuracy and hip marker weight affect the solved "
            "canonical joint kinematics and marker fit residuals, and do the predeclared "
            "scaling and fit criteria hold?"
        ),
        analysis_plan=(
            "Each run is scaled with the declared marker-pair measurements, solved with the "
            "declared weighted IK task, normalized to the release canonical joint and "
            "residual quantities, numerically verified and assessed against the release "
            "metrics; runs are compared on the common 100 Hz grid."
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
                rationale="Every run performs OpenSim scaling and inverse kinematics.",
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
class OpenSimConfiguration:
    """One admissible configuration of the OpenSim scaling/IK realization."""

    ik_accuracy: float
    hip_marker_weight: float

    def as_json_object(self) -> dict[str, float]:
        return {
            "ik_accuracy": self.ik_accuracy,
            "hip_marker_weight": self.hip_marker_weight,
        }


_PARAMETER_FIELDS: Final = {
    "ik-accuracy": "ik_accuracy",
    "hip-marker-weight": "hip_marker_weight",
}


def configuration_from_values(values: dict[str, float]) -> OpenSimConfiguration:
    domains = {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}
    missing = sorted(set(domains) - set(values))
    extra = sorted(set(values) - set(domains))
    if missing or extra:
        raise pins.OpenSimAuthorityError(
            f"the configuration must assign exactly the OpenSim factors (missing {missing}, "
            f"unknown {extra})"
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
    return OpenSimConfiguration(**fields)


def configuration_from_assignments(
    assignments: Sequence[FactorAssignment],
) -> OpenSimConfiguration:
    domains = {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}
    values: dict[str, float] = {}
    for assignment in assignments:
        factor_id = str(assignment.factor_id)
        domain = domains.get(factor_id)
        if domain is None:
            raise pins.OpenSimAuthorityError(f"factor {factor_id!r} is not an OpenSim factor")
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
        raise pins.OpenSimAuthorityError(f"unknown OpenSim configuration factors: {unknown}")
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
