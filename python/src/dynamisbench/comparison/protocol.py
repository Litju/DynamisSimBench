"""Versioned MuJoCo versus OpenSim/Moco comparison protocol (RES-571).

This module defines the executable scientific protocol that decides whether two engine
realizations may be compared and how an observed discrepancy must be reported. It is
engine-independent: no simulator is imported here, and no engine-native object or state
vector crosses this boundary.

The protocol is deliberately not a claim that the engines are interchangeable. It declares:

* the version-pinned engine and adapter identities the protocol applies to;
* a capability matrix over forward dynamics, actuation, muscle models, contacts, scaling,
  inverse kinematics, inverse dynamics and Moco trajectory optimization;
* canonical quantity mappings with explicit units, frames, signs, time bases and
  transforms, including physically non-comparable states;
* declared world-frame transformations between engine conventions;
* numerical convergence, integration/tolerance, parameter/case matching and discrepancy
  analysis rules; and
* scientifically defensible acceptance criteria with an explicit claim ceiling.

Observed discrepancies are reported, never tuned away. A comparison is admissible only when
a proposal satisfies every declared requirement and both sides retain their sealed native
evidence.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Final, Literal, Self

from pydantic import Field, model_validator

from dynamisbench.domain.spec.base import (
    DomainModel,
    NonEmptyText,
    ShortText,
    Token,
    keyed_by,
    unique_items,
)
from dynamisbench.domain.spec.quantities import (
    BASE_DIMENSION_NAMES,
    CanonicalUnit,
    CompositeAggregation,
    PhysicalDimension,
    SamplingKind,
    SamplingSemantics,
    SignConvention,
    TimeBasis,
    TimeBasisKind,
    canonical_unit_dimension,
)

__all__ = [
    "PROTOCOL_ID",
    "PROTOCOL_SCHEMA",
    "PROTOCOL_VERSION",
    "AcceptanceCriteria",
    "AdapterAdmission",
    "CanonicalQuantityRow",
    "CapabilityMatrixRow",
    "CapabilityStatus",
    "ComparisonClassification",
    "ComparisonProtocol",
    "EngineMapping",
    "EnginePin",
    "EventMappingRow",
    "FrameTransform",
    "NumericalControls",
    "OperationPairRule",
    "comparison_protocol",
]

PROTOCOL_SCHEMA: Final = "dynamisbench.comparison-protocol/1"
PROTOCOL_ID: Final = "cc.mujoco-opensim-moco"
PROTOCOL_VERSION: Final = "1.0.0"


class CapabilityStatus(StrEnum):
    """What one engine can do for one capability row."""

    SUPPORTED = "supported"
    CONDITIONAL = "conditional"
    NOT_SUPPORTED = "not_supported"
    NOT_ADMITTED = "not_admitted"


class ComparisonClassification(StrEnum):
    """Whether a capability row is comparable under this protocol."""

    COMPARABLE_WITH_PROTOCOL = "comparable_with_protocol"
    CONDITIONAL = "conditional"
    NOT_COMPARABLE = "not_comparable"


class EnginePin(DomainModel):
    """One version-pinned engine, adapter and distribution identity."""

    engine: Token
    engine_version: Token
    adapter_id: Token
    adapter_version: Token
    component: ShortText
    license: ShortText
    distribution: NonEmptyText
    identity_binding: NonEmptyText


class AdapterAdmission(DomainModel):
    """The operations one version-pinned DynamisBench adapter is admitted to execute.

    Engine capability (what the engine can do in principle) is separate from the adapter
    admission (what this repository's qualified worker actually implements and declares).
    A proposal side must name a pinned adapter identity and an operation in its admitted set.
    """

    engine: Literal["mujoco", "opensim_moco"]
    adapter_id: Token
    adapter_version: Token
    admitted_operations: Annotated[tuple[Token, ...], unique_items()] = Field(min_length=1)
    qualification: NonEmptyText


class CapabilityMatrixRow(DomainModel):
    """One capability row comparing MuJoCo and OpenSim/Moco.

    ``capability_family`` names the accepted engine/SUT capability family the operation
    belongs to (``forward_dynamics``, ``analysis``, etc.). Engine capability is kept
    distinct from what the currently admitted DynamisBench adapter advertises.
    ``applicable_quantities`` and ``mandatory_controls`` make the protocol's structured
    matching rules executable rather than prose only.
    """

    operation: Token
    label: ShortText
    capability_family: Token
    description: NonEmptyText
    mujoco: CapabilityStatus
    mujoco_notes: NonEmptyText
    opensim_moco: CapabilityStatus
    opensim_moco_notes: NonEmptyText
    comparison: ComparisonClassification
    comparison_notes: NonEmptyText
    matching_requirements: tuple[NonEmptyText, ...] = ()
    applicable_quantities: tuple[Token, ...] = ()
    mandatory_controls: tuple[Token, ...] = ()
    same_definition_identity: bool = True


class EngineMapping(DomainModel):
    """How one engine's native output maps to a canonical quantity."""

    engine: Literal["mujoco", "opensim_moco"]
    native_source_pattern: Token
    native_unit: CanonicalUnit
    native_frame: ShortText
    native_sign: NonEmptyText
    native_time_basis: ShortText
    transform_name: Token
    transform_version: Token
    transform_summary: NonEmptyText
    notes: tuple[ShortText, ...] = ()


class CanonicalQuantityRow(DomainModel):
    """One common canonical quantity with engine-specific mappings.

    A quantity declares whether it is physically comparable across engines. When it is
    not comparable, ``non_comparability_reason`` is mandatory. When it is comparable, both
    engine mappings must exist and their canonical unit and dimension must agree with the
    declared canonical quantity.
    """

    quantity_id: Token
    label: ShortText
    description: NonEmptyText
    dimension: PhysicalDimension
    unit: CanonicalUnit
    frame_id: Token
    frame_description: ShortText
    sign_convention: SignConvention
    time_basis: TimeBasis
    sampling: SamplingSemantics
    body_aggregation: CompositeAggregation = CompositeAggregation.SINGLE
    comparable: bool
    non_comparability_reason: NonEmptyText | None = None
    matching_requirements: tuple[NonEmptyText, ...] = ()
    mujoco: EngineMapping | None = None
    opensim_moco: EngineMapping | None = None

    @model_validator(mode="after")
    def _mapping_matches_the_canonical_quantity(self) -> Self:
        declared = self.dimension.as_tuple()
        derived = canonical_unit_dimension(self.unit.expression)
        if declared != derived:
            raise ValueError(
                f"quantity {self.quantity_id!r} dimension "
                f"{dict(zip(BASE_DIMENSION_NAMES, declared, strict=True))} disagrees with "
                f"unit {self.unit.expression!r}"
            )
        if self.comparable:
            if self.non_comparability_reason is not None:
                raise ValueError(
                    f"comparable quantity {self.quantity_id!r} cannot carry a "
                    "non-comparability reason"
                )
            if self.mujoco is None or self.opensim_moco is None:
                raise ValueError(
                    f"comparable quantity {self.quantity_id!r} must declare both engine mappings"
                )
            for mapping in (self.mujoco, self.opensim_moco):
                if mapping.native_unit.expression != self.unit.expression:
                    raise ValueError(
                        f"quantity {self.quantity_id!r} mapping for {mapping.engine} uses unit "
                        f"{mapping.native_unit.expression!r}, not its canonical unit"
                    )
        else:
            if self.non_comparability_reason is None:
                raise ValueError(f"non-comparable quantity {self.quantity_id!r} must state why")
        return self


class FrameTransform(DomainModel):
    """An explicit invertible transform between two engine world frames.

    ``matrix`` maps a column vector expressed in ``source_frame`` into ``target_frame``.
    """

    transform_id: Token
    version: Token
    source_frame: ShortText
    target_frame: ShortText
    matrix: tuple[
        tuple[
            Annotated[float, Field(allow_inf_nan=False)],
            Annotated[float, Field(allow_inf_nan=False)],
            Annotated[float, Field(allow_inf_nan=False)],
        ],
        ...,
    ]
    determinant: Annotated[float, Field(allow_inf_nan=False)]
    summary: NonEmptyText

    @model_validator(mode="after")
    def _matrix_is_three_dimensional_and_rigid(self) -> Self:
        if len(self.matrix) != 3 or any(len(row) != 3 for row in self.matrix):
            raise ValueError("a frame transform matrix must be 3 x 3")
        rows = self.matrix
        computed = (
            rows[0][0] * (rows[1][1] * rows[2][2] - rows[1][2] * rows[2][1])
            - rows[0][1] * (rows[1][0] * rows[2][2] - rows[1][2] * rows[2][0])
            + rows[0][2] * (rows[1][0] * rows[2][1] - rows[1][1] * rows[2][0])
        )
        if abs(computed - 1.0) > 1e-9:
            raise ValueError("a frame transform must preserve orientation (determinant 1)")
        if abs(self.determinant - computed) > 1e-9:
            raise ValueError("the declared determinant does not equal the matrix determinant")
        for i in range(3):
            for j in range(3):
                dot = sum(rows[i][k] * rows[j][k] for k in range(3))
                if abs(dot - (1.0 if i == j else 0.0)) > 1e-9:
                    raise ValueError("a frame transform matrix must be orthonormal")
        return self


class EventMappingRow(DomainModel):
    """How one canonical event is defined in each engine, or why it is not comparable."""

    event_id: Token
    label: ShortText
    mujoco: NonEmptyText
    opensim_moco: NonEmptyText
    comparable: bool
    requirements: tuple[NonEmptyText, ...] = ()

    @model_validator(mode="after")
    def _non_comparable_event_states_why(self) -> Self:
        if not self.comparable and not self.requirements:
            raise ValueError("a non-comparable event must state its non-comparability reason")
        return self


class OperationPairRule(DomainModel):
    """One declared cross-operation comparison rule between the two engines.

    Some comparisons pair different operations: for example a MuJoCo forward-dynamics
    trajectory against an OpenSim inverse-kinematics trajectory inferred from declared
    marker observations. Such a pair is admissible only when this table declares it and its
    matching requirements are satisfied; the claim ceiling notes that differences combine
    model, task and solver effects.
    """

    pair_id: Token
    mujoco_operation: Token
    opensim_moco_operation: Token
    classification: ComparisonClassification
    description: NonEmptyText
    matching_requirements: tuple[NonEmptyText, ...] = ()
    applicable_quantities: tuple[Token, ...] = ()
    same_definition_identity: bool = False
    claim_note: NonEmptyText


class NumericalControls(DomainModel):
    """The numerical, tolerance, case-matching and discrepancy rules of the protocol."""

    common_time_grid: NonEmptyText
    grid_tolerance_s: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    integration_controls: tuple[NonEmptyText, ...] = Field(min_length=1)
    solver_tolerance_controls: tuple[NonEmptyText, ...] = Field(min_length=1)
    parameter_case_matching: tuple[NonEmptyText, ...] = Field(min_length=1)
    convergence_controls: tuple[NonEmptyText, ...] = Field(min_length=1)
    tolerance_declaration: tuple[NonEmptyText, ...] = Field(min_length=1)
    discrepancy_analysis: tuple[NonEmptyText, ...] = Field(min_length=1)
    prohibited_practices: tuple[NonEmptyText, ...] = Field(min_length=1)


class AcceptanceCriteria(DomainModel):
    """Scientifically defensible admissibility, agreement and claim-ceiling criteria."""

    admissibility: tuple[NonEmptyText, ...] = Field(min_length=1)
    agreement: tuple[NonEmptyText, ...] = Field(min_length=1)
    discrepancy_reporting: tuple[NonEmptyText, ...] = Field(min_length=1)
    claim_ceiling: NonEmptyText
    prohibited_claims: Annotated[tuple[ShortText, ...], unique_items()] = Field(min_length=1)


class ComparisonProtocol(DomainModel):
    """The complete versioned MuJoCo versus OpenSim/Moco comparison protocol."""

    schema_id: Literal["dynamisbench.comparison-protocol/1"] = PROTOCOL_SCHEMA
    protocol_id: Token
    protocol_version: Token
    title: ShortText
    scope: NonEmptyText
    sources: tuple[NonEmptyText, ...] = Field(min_length=1)
    engines: Annotated[tuple[EnginePin, ...], keyed_by("engine"), Field(min_length=2)]
    adapters: Annotated[tuple[AdapterAdmission, ...], keyed_by("adapter_id"), Field(min_length=2)]
    capability_matrix: Annotated[
        tuple[CapabilityMatrixRow, ...], keyed_by("operation"), Field(min_length=1)
    ]
    operation_pairs: Annotated[
        tuple[OperationPairRule, ...], keyed_by("pair_id"), Field(min_length=1)
    ]
    canonical_quantities: Annotated[
        tuple[CanonicalQuantityRow, ...], keyed_by("quantity_id"), Field(min_length=1)
    ]
    frame_transforms: Annotated[
        tuple[FrameTransform, ...], keyed_by("transform_id"), Field(min_length=1)
    ]
    event_mappings: Annotated[
        tuple[EventMappingRow, ...], keyed_by("event_id"), Field(min_length=1)
    ]
    non_comparable_states: tuple[NonEmptyText, ...] = Field(min_length=1)
    numerical_controls: NumericalControls
    acceptance_criteria: AcceptanceCriteria
    evidence_constraints: tuple[NonEmptyText, ...] = Field(min_length=1)
    notes: tuple[ShortText, ...] = ()

    @model_validator(mode="after")
    def _protocol_is_complete_and_engine_pinned(self) -> Self:
        engines = {pin.engine: pin for pin in self.engines}
        if set(engines) != {"mujoco", "opensim"}:
            raise ValueError("the protocol must pin exactly the MuJoCo and OpenSim/Moco engines")
        operations = {row.operation: row for row in self.capability_matrix}
        quantities = {row.quantity_id for row in self.canonical_quantities}
        transform_names = {row.transform_id for row in self.frame_transforms}
        adapters = {row.adapter_id: row for row in self.adapters}
        for pin in self.engines:
            expected_engine = "mujoco" if pin.engine == "mujoco" else "opensim_moco"
            admission = adapters.get(pin.adapter_id)
            if (
                admission is None
                or admission.engine != expected_engine
                or admission.adapter_version != pin.adapter_version
            ):
                raise ValueError(
                    f"engine pin {pin.engine!r} does not match an adapter admission record"
                )
        for row in self.capability_matrix:
            if row.comparison is not ComparisonClassification.NOT_COMPARABLE:
                if not row.matching_requirements:
                    raise ValueError(
                        f"comparable capability row {row.operation!r} must state its matching "
                        "requirements"
                    )
                if not row.applicable_quantities:
                    raise ValueError(
                        f"comparable capability row {row.operation!r} must declare applicable "
                        "quantities"
                    )
                if not row.mandatory_controls:
                    raise ValueError(
                        f"comparable capability row {row.operation!r} must declare mandatory "
                        "controls"
                    )
            unknown = sorted(set(row.applicable_quantities) - quantities)
            if unknown:
                raise ValueError(
                    f"capability row {row.operation!r} names unknown quantities {unknown}"
                )
        for admission in self.adapters:
            unknown_operations = sorted(set(admission.admitted_operations) - set(operations))
            if unknown_operations:
                raise ValueError(
                    f"adapter {admission.adapter_id!r} admits unknown operations "
                    f"{unknown_operations}"
                )
        for pair in self.operation_pairs:
            if pair.mujoco_operation not in operations:
                raise ValueError(
                    f"operation pair {pair.pair_id!r} names an unknown MuJoCo operation"
                )
            if pair.opensim_moco_operation not in operations:
                raise ValueError(
                    f"operation pair {pair.pair_id!r} names an unknown OpenSim operation"
                )
            unknown = sorted(set(pair.applicable_quantities) - quantities)
            if unknown:
                raise ValueError(
                    f"operation pair {pair.pair_id!r} names unknown quantities {unknown}"
                )
            if pair.classification is not ComparisonClassification.NOT_COMPARABLE:
                if not pair.matching_requirements:
                    raise ValueError(
                        f"comparable operation pair {pair.pair_id!r} must state its matching "
                        "requirements"
                    )
                if not pair.applicable_quantities:
                    raise ValueError(
                        f"comparable operation pair {pair.pair_id!r} must declare applicable "
                        "quantities"
                    )
        for quantity in self.canonical_quantities:
            if quantity.comparable and not quantity.matching_requirements:
                raise ValueError(
                    f"comparable quantity {quantity.quantity_id!r} must state its matching "
                    "requirements"
                )
            for mapping in (quantity.mujoco, quantity.opensim_moco):
                if mapping is None:
                    continue
                if mapping.transform_name in transform_names:
                    continue
                if mapping.transform_name == "joint-angle-sign-map":
                    continue
                raise ValueError(
                    f"quantity {quantity.quantity_id!r} names undeclared transform "
                    f"{mapping.transform_name!r}"
                )
        return self


_DIMENSIONLESS: Final = PhysicalDimension()
_FLEXION_SIGN: Final = SignConvention(
    positive_direction=(
        "anatomical flexion/dorsiflexion: a larger value is more of the named anatomical "
        "motion on the declared joint and side"
    )
)
_WORLD_SIGN: Final = SignConvention(positive_direction="along the positive canonical world axis")
_FLOOR_SIGN: Final = SignConvention(positive_direction="along the positive canonical floor axis")
_UNIFORM_100HZ: Final = SamplingSemantics(kind=SamplingKind.UNIFORM, rate_hz=100.0)
_UNIFORM_DECLARED: Final = SamplingSemantics(
    kind=SamplingKind.UNIFORM,
    rate_hz=100.0,
    notes=("the common 100 Hz canonical grid; both series must share its sample instants",),
)
_START: Final = TimeBasis(kind=TimeBasisKind.RELATIVE_TO_START)


def _unit(expression: str) -> CanonicalUnit:
    return CanonicalUnit(expression=expression)


def _dimension(expression: str) -> PhysicalDimension:
    exponents = canonical_unit_dimension(expression)
    return PhysicalDimension(
        **{
            name: value
            for name, value in zip(BASE_DIMENSION_NAMES, exponents, strict=True)
            if value
        }
    )


def _mapping(
    engine: Literal["mujoco", "opensim_moco"],
    source: str,
    *,
    unit: str = "1",
    frame: str,
    sign: str,
    transform_name: str,
    transform_version: str = "1.0.0",
    summary: str,
    notes: tuple[str, ...] = (),
) -> EngineMapping:
    return EngineMapping(
        engine=engine,
        native_source_pattern=source,
        native_unit=_unit(unit),
        native_frame=frame,
        native_sign=sign,
        native_time_basis="relative_to_start",
        transform_name=transform_name,
        transform_version=transform_version,
        transform_summary=summary,
        notes=notes,
    )


def _capability(
    operation: str,
    label: str,
    family: str,
    description: str,
    *,
    mujoco: CapabilityStatus,
    mujoco_notes: str,
    opensim: CapabilityStatus,
    opensim_notes: str,
    comparison: ComparisonClassification,
    comparison_notes: str,
    matching: tuple[str, ...] = (),
    applicable: tuple[str, ...] = (),
    controls: tuple[str, ...] = (),
    same_definition_identity: bool = True,
) -> CapabilityMatrixRow:
    return CapabilityMatrixRow(
        operation=operation,
        label=label,
        capability_family=family,
        description=description,
        mujoco=mujoco,
        mujoco_notes=mujoco_notes,
        opensim_moco=opensim,
        opensim_moco_notes=opensim_notes,
        comparison=comparison,
        comparison_notes=comparison_notes,
        matching_requirements=matching,
        applicable_quantities=applicable,
        mandatory_controls=controls,
        same_definition_identity=same_definition_identity,
    )


def _engine_pins() -> tuple[EnginePin, ...]:
    identity = (
        "RunSpec execution fingerprint; measured adapter implementation digest over the"
        " adapter source closure, model asset SHA-256, exact CPython patch, platform and"
        " verified dependency closure; sealed native evidence digest."
    )
    return (
        EnginePin(
            engine="mujoco",
            engine_version="3.17.0",
            adapter_id="dynamisbench.mujoco.squat",
            adapter_version="0.1.0",
            component="MuJoCo 3.17.0 core and fixed squat realization",
            license="Apache-2.0",
            distribution=(
                "PyPI wheel mujoco==3.17.0 installed only in the locked worker-mujoco uv "
                "project; never installed in the application runtime."
            ),
            identity_binding=identity,
        ),
        EnginePin(
            engine="opensim",
            engine_version="4.6",
            adapter_id="dynamisbench.opensim.scaling-ik",
            adapter_version="0.1.0",
            component="OpenSim 4.6 distribution including Moco 4.6",
            license="Apache-2.0",
            distribution=(
                "PyPI wheel opensim==4.6 installed only in the locked worker-opensim uv "
                "project; never installed in the application runtime."
            ),
            identity_binding=identity,
        ),
    )


def _adapters() -> tuple[AdapterAdmission, ...]:
    return (
        AdapterAdmission(
            engine="mujoco",
            adapter_id="dynamisbench.mujoco.squat",
            adapter_version="0.1.0",
            admitted_operations=("forward_dynamics",),
            qualification=(
                "RES-595 fixed squat realization through the protected worker; advertises "
                "the forward_dynamics capability only."
            ),
        ),
        AdapterAdmission(
            engine="opensim_moco",
            adapter_id="dynamisbench.opensim.scaling-ik",
            adapter_version="0.1.0",
            admitted_operations=("model_scaling", "inverse_kinematics"),
            qualification=(
                "RES-1006 planar measurement-scaling and inverse-kinematics realization; "
                "capability family analysis with explicit admitted operations only; no "
                "forward dynamics, actuation, contacts or Moco is advertised."
            ),
        ),
    )


def _operation_pairs() -> tuple[OperationPairRule, ...]:
    return (
        OperationPairRule(
            pair_id="pair.forward-dynamics-vs-inverse-kinematics",
            mujoco_operation="forward_dynamics",
            opensim_moco_operation="inverse_kinematics",
            classification=ComparisonClassification.CONDITIONAL,
            description=(
                "Compare a MuJoCo forward-dynamics canonical joint trajectory with an "
                "OpenSim inverse-kinematics joint trajectory inferred from declared marker "
                "observations."
            ),
            matching_requirements=(
                "Both sides publish the same canonical joint quantity definition: identical "
                "canonical_source joint/side identifier, hinge axis and zero-pose mapping, "
                "with the explicit sign transform declared per side.",
                "Both series use the same canonical unit, frame, sign convention, relative "
                "time basis and uniform 100 Hz sample grid with no interpolation.",
                "The proposal declares the model difference explicitly: MuJoCo predicts the "
                "motion by forward dynamics while OpenSim fits it to marker observations, so "
                "a difference combines model realization, task and solver effects and cannot "
                "be attributed to either engine alone.",
                "Each side supplies its mandatory convergence controls (timestep refinement "
                "and solver convergence for forward dynamics; solver accuracy for IK) and "
                "sealed, verified native evidence.",
                "A per-quantity tolerance is predeclared with written justification before "
                "the two series are observed.",
            ),
            applicable_quantities=(
                "q.comparison.joint-angle",
                "q.comparison.joint-angular-velocity",
                "q.comparison.segment-origin-position",
                "q.comparison.segment-orientation",
            ),
            same_definition_identity=True,
            claim_note=(
                "Bounded canonical joint-trajectory difference between one declared MuJoCo "
                "forward-dynamics realization and one declared OpenSim inverse-kinematics "
                "realization; not engine equivalence or empirical validation."
            ),
        ),
    )


def _capability_matrix() -> tuple[CapabilityMatrixRow, ...]:
    return (
        _capability(
            "forward_dynamics",
            "Forward dynamics",
            "forward_dynamics",
            "Integrate joint or generalized-coordinate equations of motion under declared "
            "initial conditions, controls and external forces.",
            mujoco=CapabilityStatus.SUPPORTED,
            mujoco_notes=(
                "Admitted by the fixed MuJoCo squat adapter through the protected worker; "
                "implicitfast integrator, Newton solver, elliptic friction cone, 0.25-1 ms "
                "steps. One compiled synthetic model only."
            ),
            opensim=CapabilityStatus.SUPPORTED,
            opensim_notes=(
                "OpenSim Manager integrates the declared multibody model; the RES-1006 "
                "DynamisBench adapter advertises only analysis (scaling and inverse "
                "kinematics), so forward dynamics is not admitted until a separate issue."
            ),
            comparison=ComparisonClassification.CONDITIONAL,
            comparison_notes=(
                "Admissible only for two realizations that both advertise forward_dynamics "
                "of the same declared model semantics. Different engines, integrators, "
                "contact laws and constraint formulations mean trajectories are not "
                "interchangeable; differences are measured and reported."
            ),
            matching=(
                "Both realizations advertise forward_dynamics and admit the same scenario "
                "semantic digest.",
                "Model geometry, mass properties, degrees of freedom, joint axes/zero poses "
                "and coordinate mappings are declared equivalent; none is assumed from a "
                "shared identifier.",
                "Initial conditions, event definitions, external forces and controls match on "
                "the declared canonical quantities and units.",
                "Integrator family, step size, solver tolerances and convergence evidence are "
                "declared per side and pass the protocol convergence controls.",
                "Compared canonical quantities are comparable rows of this protocol on an "
                "identical time grid with predeclared tolerances.",
            ),
            applicable=(
                "q.comparison.joint-angle",
                "q.comparison.joint-angular-velocity",
                "q.comparison.segment-origin-position",
                "q.comparison.segment-orientation",
                "q.comparison.joint-generalized-force",
                "q.comparison.ground-reaction-force",
                "q.comparison.centre-of-pressure",
            ),
            controls=("timestep-refinement", "solver-convergence"),
        ),
        _capability(
            "actuation_torque",
            "Torque and generalized-force actuation",
            "forward_dynamics",
            "Apply actuator torques, generalized forces or prescribed coordinate actuators "
            "to the multibody system.",
            mujoco=CapabilityStatus.SUPPORTED,
            mujoco_notes=(
                "The squat realization uses torque actuators with first-order activation "
                "dynamics and declared activation capacity at each hinge."
            ),
            opensim=CapabilityStatus.SUPPORTED,
            opensim_notes=(
                "OpenSim CoordinateActuator / controller pathways can apply generalized "
                "forces; the RES-1006 scaling/IK adapter admits no actuation and refuses "
                "actuated forward runs."
            ),
            comparison=ComparisonClassification.CONDITIONAL,
            comparison_notes=(
                "Admissible only when both sides declare the same actuator set, force "
                "units, transmission/moment-arm mapping and activation dynamics. A torque "
                "actuator is not assumed equivalent to a muscle actuator."
            ),
            matching=(
                "Actuator identifier-to-coordinate mapping, sign convention and force unit "
                "match on canonical quantities.",
                "Activation/control dynamics and capacity limits are declared equivalent or "
                "explicitly excluded from the comparison.",
                "Commanded events and time origin are mapped to the same canonical event.",
            ),
            applicable=(
                "q.comparison.joint-generalized-force",
                "q.comparison.joint-angle",
                "q.comparison.joint-angular-velocity",
            ),
            controls=("timestep-refinement", "solver-convergence"),
        ),
        _capability(
            "muscle_models",
            "Hill-type muscle models and activation dynamics",
            "forward_dynamics",
            "Model muscle-tendon force generation, activation and contraction dynamics.",
            mujoco=CapabilityStatus.NOT_SUPPORTED,
            mujoco_notes=(
                "MuJoCo core has no native Hill-type muscle model; the admitted squat "
                "realization has torque actuators only."
            ),
            opensim=CapabilityStatus.SUPPORTED,
            opensim_notes=(
                "OpenSim provides Thelen2003/Millard2012 and related muscle models; none is "
                "admitted by the RES-1006 scaling/IK adapter."
            ),
            comparison=ComparisonClassification.NOT_COMPARABLE,
            comparison_notes=(
                "A MuJoCo realization without an independently validated muscle "
                "implementation has no physically equivalent state; muscle activation and "
                "muscle force are non-comparable."
            ),
        ),
        _capability(
            "contacts",
            "Contact mechanics and friction",
            "forward_dynamics",
            "Resolve foot-floor or body-environment contact forces, friction and penetration.",
            mujoco=CapabilityStatus.SUPPORTED,
            mujoco_notes=(
                "Soft-constraint compliant contacts with elliptic friction cone; the squat "
                "realization declares ten plantar contact points and friction coefficients."
            ),
            opensim=CapabilityStatus.SUPPORTED,
            opensim_notes=(
                "OpenSim supports Hunt-Crossley and elastic-foundation contact models; the "
                "RES-1006 scaling/IK adapter admits no contact force model."
            ),
            comparison=ComparisonClassification.CONDITIONAL,
            comparison_notes=(
                "Only external contact resultants may be compared, and only when both sides "
                "declare the same contact geometry, contact law and parameters. Internal "
                "contact forces, penetration and friction-cone utilization are not "
                "comparable."
            ),
            matching=(
                "Contact geometry, floor plane, friction coefficient and contact-law "
                "parameters are declared per side and matched or explicitly reported as "
                "different.",
                "External force resultants use the same canonical world frame, sign and "
                "body inclusion.",
                "Time samples coincide on the declared common grid; contact events are "
                "reported, not aligned by interpolation.",
            ),
            applicable=(
                "q.comparison.ground-reaction-force",
                "q.comparison.centre-of-pressure",
            ),
            controls=("timestep-refinement", "solver-convergence"),
        ),
        _capability(
            "contact_internal_state",
            "Internal contact and constraint state",
            "forward_dynamics",
            "Internal solver contact normal/tangential decomposition, penetration, "
            "impulses and constraint reactions.",
            mujoco=CapabilityStatus.SUPPORTED,
            mujoco_notes=(
                "MuJoCo reports per-contact normal and tangential force components, "
                "positions and solver diagnostics."
            ),
            opensim=CapabilityStatus.CONDITIONAL,
            opensim_notes=(
                "OpenSim contact reports depend on the chosen contact model and geometry; "
                "no single internal state schema."
            ),
            comparison=ComparisonClassification.NOT_COMPARABLE,
            comparison_notes=(
                "These are solver- and contact-law-specific states; equal numbers would "
                "not mean the same physical quantity."
            ),
        ),
        _capability(
            "inverse_kinematics",
            "Inverse kinematics from marker observations",
            "analysis",
            "Solve generalized coordinates that minimize weighted marker observation error "
            "for a declared model, marker set and weights.",
            mujoco=CapabilityStatus.NOT_SUPPORTED,
            mujoco_notes=(
                "MuJoCo core exposes forward kinematics and dynamics, not an IK solver; the "
                "admitted squat adapter advertises forward_dynamics only."
            ),
            opensim=CapabilityStatus.SUPPORTED,
            opensim_notes=(
                "OpenSim InverseKinematicsTool solves weighted least-squares marker "
                "tracking; admitted in RES-1006 for the declared synthetic planar model, "
                "marker set and recording only."
            ),
            comparison=ComparisonClassification.NOT_COMPARABLE,
            comparison_notes=(
                "IK is not a capability both admitted adapters provide, so an IK output "
                "cannot be compared as an engine-equivalent quantity. IK coordinates may "
                "feed a separately declared comparison only through the canonical "
                "joint-angle rows."
            ),
            applicable=(
                "q.comparison.joint-angle",
                "q.comparison.joint-angular-velocity",
                "q.comparison.segment-origin-position",
                "q.comparison.segment-orientation",
            ),
            controls=("solver-accuracy",),
        ),
        _capability(
            "model_scaling",
            "Musculoskeletal model scaling",
            "analysis",
            "Scale segment geometry and inertia from declared anthropometric measurements.",
            mujoco=CapabilityStatus.NOT_SUPPORTED,
            mujoco_notes=(
                "MuJoCo core has no measurement-based model scaling tool; the admitted "
                "squat model is already compiled at one fixed scale."
            ),
            opensim=CapabilityStatus.SUPPORTED,
            opensim_notes=(
                "OpenSim ScaleTool measurement-based scaling; admitted in RES-1006 for the "
                "declared planar fixtures and declared marker-pair measurements only."
            ),
            comparison=ComparisonClassification.NOT_COMPARABLE,
            comparison_notes=(
                "Model scaling has no MuJoCo counterpart; scaled model geometry from one "
                "engine is not a comparable output of the other."
            ),
        ),
        _capability(
            "inverse_dynamics",
            "Inverse dynamics and net joint moments",
            "inverse_dynamics",
            "Compute generalized forces or net joint moments required to reproduce a "
            "measured or solved motion.",
            mujoco=CapabilityStatus.CONDITIONAL,
            mujoco_notes=(
                "MuJoCo provides inverse dynamics for its own model and state; the admitted "
                "squat adapter does not advertise it."
            ),
            opensim=CapabilityStatus.SUPPORTED,
            opensim_notes=(
                "OpenSim InverseDynamicsTool computes net joint moments from motion and "
                "external loads; planned for RES-1007, not admitted by RES-1006."
            ),
            comparison=ComparisonClassification.CONDITIONAL,
            comparison_notes=(
                "Admissible only with matching model inertial properties, kinematics, "
                "external loads and residual-force handling. Net joint moments do not "
                "identify muscle forces."
            ),
            matching=(
                "Same canonical motion trajectory, model mass/inertia properties and "
                "external load mapping on both sides.",
                "Same residual-force policy and coordinate frame/sign conventions.",
                "Predeclared tolerance with declared inertial-property uncertainty.",
            ),
            applicable=(
                "q.comparison.joint-generalized-force",
                "q.comparison.joint-angle",
            ),
            controls=("solver-accuracy",),
        ),
        _capability(
            "trajectory_optimization",
            "Trajectory optimization (Moco)",
            "trajectory_optimization",
            "Solve an optimal-control problem over a discretized trajectory with declared "
            "cost, dynamics and constraints.",
            mujoco=CapabilityStatus.NOT_SUPPORTED,
            mujoco_notes=(
                "MuJoCo core has no native optimal-control solver; the admitted squat "
                "adapter runs forward rollouts only."
            ),
            opensim=CapabilityStatus.SUPPORTED,
            opensim_notes=(
                "OpenSim Moco provides direct collocation/trajectory optimization; planned "
                "for RES-1010 and not admitted by RES-1006."
            ),
            comparison=ComparisonClassification.NOT_COMPARABLE,
            comparison_notes=(
                "An optimization objective, dual variables, mesh and solver tolerance have "
                "no equivalent in a forward MuJoCo rollout; optimization output is not "
                "comparable to simulation output without an explicit, separately specified "
                "problem equivalence."
            ),
        ),
        _capability(
            "native_state_vector",
            "Engine-native state vector",
            "state_snapshot",
            "The engine's own generalized coordinates, speeds, activations or internal "
            "state arrays.",
            mujoco=CapabilityStatus.SUPPORTED,
            mujoco_notes="qpos, qvel and act arrays in MuJoCo layout and ordering.",
            opensim=CapabilityStatus.SUPPORTED,
            opensim_notes=(
                "OpenSim coordinate values/speeds and muscle states in model coordinate ordering."
            ),
            comparison=ComparisonClassification.NOT_COMPARABLE,
            comparison_notes=(
                "Native layouts, constraint parameterizations and state semantics differ "
                "between engines; only explicitly mapped canonical quantities are "
                "comparable."
            ),
        ),
    )


def _quantities() -> tuple[CanonicalQuantityRow, ...]:
    return (
        CanonicalQuantityRow(
            quantity_id="q.comparison.joint-angle",
            label="Joint angle",
            description=(
                "Angle of one named joint about its declared hinge axis from the declared "
                "zero pose, in SI radians."
            ),
            dimension=_DIMENSIONLESS,
            unit=_unit("1"),
            frame_id="joint-hinge",
            frame_description="Each joint's own hinge axis fixed in its child segment.",
            sign_convention=_FLEXION_SIGN,
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=True,
            matching_requirements=(
                "Same joint and side, same hinge axis, same zero pose and same parent/child "
                "body definition, declared by both realizations.",
                "Both mappings declare an explicit sign transform to the canonical "
                "flexion-positive convention; the transform is applied, never inferred.",
                "Both canonical series use the same sample period and identical time stamps.",
            ),
            mujoco=_mapping(
                "mujoco",
                "joint.<joint>.angle",
                frame="joint-hinge",
                sign="anatomical positive per squat quantity definition",
                transform_name="joint-angle-sign-map",
                summary="Identity when the native hinge angle already follows the declared "
                "anatomical positive direction; otherwise the realization's declared negate "
                "transform applies.",
                notes=("MuJoCo coordinate is SI radians; no unit conversion.",),
            ),
            opensim_moco=_mapping(
                "opensim_moco",
                "coordinate.<coordinate>.angle",
                frame="joint-hinge",
                sign="OpenSim coordinate sign about the declared PinJoint axis; knee "
                "flexion is negative about +z",
                transform_name="joint-angle-sign-map",
                summary="The realization mapping declares identity or negate per coordinate "
                "before the common canonical convention is published; OpenSim .mot degrees "
                "are converted to SI radians at the recorded boundary.",
                notes=(
                    "The admitted OpenSim model uses PinJoint rotations about +z with "
                    "declared coordinate ranges; the realization mapping names any sign "
                    "change explicitly.",
                ),
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.joint-angular-velocity",
            label="Joint angular velocity",
            description="Time derivative of the canonical joint angle.",
            dimension=_dimension("s^-1"),
            unit=_unit("s^-1"),
            frame_id="joint-hinge",
            frame_description="Each joint's own hinge axis fixed in its child segment.",
            sign_convention=_FLEXION_SIGN,
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=True,
            matching_requirements=(
                "Same joint-angle mapping conditions as q.comparison.joint-angle.",
                "The numerical derivative definition and sample spacing are identical or "
                "the difference is included in the predeclared tolerance.",
                "No interpolation between engine steps; samples lie on the common grid.",
            ),
            mujoco=_mapping(
                "mujoco",
                "joint.<joint>.velocity",
                unit="s^-1",
                frame="joint-hinge",
                sign="anatomical positive per squat quantity definition",
                transform_name="joint-angle-sign-map",
                summary="Identity or the declared sign transform matching joint angle.",
                notes=("MuJoCo generalized speed in SI rad/s.",),
            ),
            opensim_moco=_mapping(
                "opensim_moco",
                "coordinate.<coordinate>.velocity",
                unit="s^-1",
                frame="joint-hinge",
                sign="same sign transform as the OpenSim coordinate angle",
                transform_name="joint-angle-sign-map",
                summary="Derived from the solved coordinate trajectory with the same "
                "declared derivative rule and sign transform as the angle.",
                notes=("OpenSim coordinate speed in SI rad/s after recorded conversion.",),
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.segment-origin-position",
            label="Segment origin position",
            description=(
                "World position of a named segment frame origin (its proximal joint centre)."
            ),
            dimension=_dimension("m"),
            unit=_unit("m"),
            frame_id="world",
            frame_description=(
                "Canonical right-handed world frame: x anterior, y left, z up, gravity -z."
            ),
            sign_convention=_WORLD_SIGN,
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=True,
            matching_requirements=(
                "Same named body/segment origin definition on both sides.",
                "An explicit frame transform maps the OpenSim ground frame to the canonical "
                "MuJoCo-aligned world frame; no axis permutation is implicit.",
                "Identical time stamps; no interpolation or re-gridding.",
            ),
            mujoco=_mapping(
                "mujoco",
                "body.<body>.position.{x,y,z}",
                unit="m",
                frame="world (x anterior, y left, z up)",
                sign="along positive world axis",
                transform_name="world-frame-map",
                summary="MuJoCo world already equals the canonical world frame; no axis change.",
                notes=("Body frame origin is the proximal joint centre.",),
            ),
            opensim_moco=_mapping(
                "opensim_moco",
                "body.<body>.origin.{x,y,z}",
                unit="m",
                frame="ground (x forward, y up, z right)",
                sign="along positive OpenSim ground axis",
                transform_name="world-frame-map",
                summary="Apply the declared rigid transform from OpenSim ground to the "
                "canonical world frame: (x,y,z)_canonical = (x, -z, y)_OpenSim.",
                notes=(
                    "OpenSim ground is right-handed with y up; the transform is a pure "
                    "proper rotation with determinant 1.",
                ),
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.segment-orientation",
            label="Segment orientation",
            description=(
                "Unit quaternion (w, x, y, z) rotating the named segment frame into the "
                "canonical world frame."
            ),
            dimension=_DIMENSIONLESS,
            unit=_unit("1"),
            frame_id="world",
            frame_description=(
                "Canonical right-handed world frame: x anterior, y left, z up, gravity -z."
            ),
            sign_convention=SignConvention(
                positive_direction=(
                    "active rotation from segment frame to canonical world frame; quaternion "
                    "sign q and -q represent the same rotation and are not normalized"
                )
            ),
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=True,
            matching_requirements=(
                "Same named segment frame definition and origin on both sides.",
                "The world-frame transform and quaternion convention are applied explicitly.",
                "Quaternion sign ambiguity is handled by comparing the rotation, not raw "
                "component signs; the comparison report states the method.",
            ),
            mujoco=_mapping(
                "mujoco",
                "body.<body>.quaternion.{w,x,y,z}",
                unit="1",
                frame="world (x anterior, y left, z up)",
                sign="active body-to-world quaternion",
                transform_name="world-frame-map",
                summary="Identity orientation transform in the canonical world frame.",
                notes=("MuJoCo quaternion ordering is w, x, y, z in the squat samples.",),
            ),
            opensim_moco=_mapping(
                "opensim_moco",
                "body.<body>.quaternion.{w,x,y,z}",
                unit="1",
                frame="ground (x forward, y up, z right)",
                sign="OpenSim body rotation in ground; canonicalized to active body-to-world",
                transform_name="world-frame-map",
                summary="Apply the declared ground-to-canonical rotation on the left of the "
                "OpenSim body rotation before publishing the quaternion.",
                notes=("No raw component comparison across engine conventions.",),
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.joint-generalized-force",
            label="Joint generalized force",
            description=(
                "Generalized force acting about one named joint hinge in the declared "
                "actuator or constraint model."
            ),
            dimension=_dimension("N*m"),
            unit=_unit("N*m"),
            frame_id="joint-hinge",
            frame_description="Each joint's own hinge axis fixed in its child segment.",
            sign_convention=_FLEXION_SIGN,
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=True,
            matching_requirements=(
                "Both sides declare the same actuation/force mechanism (torque actuator, "
                "generalized force or externally applied moment); muscle force is excluded "
                "and governed by q.comparison.muscle-force.",
                "The actuator-to-coordinate mapping, sign convention and unit match.",
                "Constraint reaction and residual-force handling is declared and matched.",
            ),
            mujoco=_mapping(
                "mujoco",
                "joint.<joint>.torque",
                unit="N*m",
                frame="joint-hinge",
                sign="anatomical positive per squat quantity definition",
                transform_name="joint-angle-sign-map",
                summary="Identity or declared sign transform matching the joint-angle "
                "convention; value is the actuator torque about the hinge.",
                notes=("An extensor moment is the negative of the flexion-axis torque.",),
            ),
            opensim_moco=_mapping(
                "opensim_moco",
                "coordinate.<coordinate>.actuator-force",
                unit="N*m",
                frame="joint-hinge",
                sign="per declared coordinate sign and actuator model",
                transform_name="joint-angle-sign-map",
                summary="Publish only when the realization declares a matching generalized "
                "force model; OpenSim actuator/muscle terms are not mapped to torque by "
                "assumption.",
                notes=(
                    "OpenSim generalized force depends on the declared actuator or "
                    "constraint; the transform is identity only for a matched torque "
                    "actuator.",
                ),
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.ground-reaction-force",
            label="External ground reaction force",
            description=(
                "Resultant external force the floor applies to the model on the declared "
                "contact set."
            ),
            dimension=_dimension("N"),
            unit=_unit("N"),
            frame_id="world",
            frame_description=(
                "Canonical right-handed world frame: x anterior, y left, z up, gravity -z."
            ),
            sign_convention=SignConvention(
                positive_direction="external force on the model along the positive world axis"
            ),
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=True,
            matching_requirements=(
                "Same declared contact set and support/floor definition on both sides.",
                "Contact geometry, contact law and friction parameters are declared; "
                "differences are reported with the comparison.",
                "External resultant is compared only through the declared world-frame "
                "transform on identical time stamps; individual contact-point forces are "
                "not comparable.",
            ),
            mujoco=_mapping(
                "mujoco",
                "grf.{left,right}.{x,y,z}",
                unit="N",
                frame="world (x anterior, y left, z up)",
                sign="external force on the model along positive world axis",
                transform_name="world-frame-map",
                summary="Identity in the canonical world frame.",
                notes=("Sum of the declared plantar contact points for the named foot.",),
            ),
            opensim_moco=_mapping(
                "opensim_moco",
                "external.<foot>.force.{x,y,z}",
                unit="N",
                frame="ground (x forward, y up, z right)",
                sign="external force on the model along positive ground axis",
                transform_name="world-frame-map",
                summary="Apply the declared ground-to-canonical world rotation before "
                "comparison; only admitted external resultant definitions may be published.",
                notes=(
                    "No OpenSim contact-force realization is admitted by RES-1006; this "
                    "mapping is declared for a future separately admitted contact model.",
                ),
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.centre-of-pressure",
            label="Centre of pressure",
            description="Centre of pressure of the declared loaded support on the floor.",
            dimension=_dimension("m"),
            unit=_unit("m"),
            frame_id="floor",
            frame_description="The floor plane with canonical world x and y axes.",
            sign_convention=_FLOOR_SIGN,
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=True,
            matching_requirements=(
                "Same floor plane, loaded contact set and centre-of-pressure aggregation.",
                "Same canonical floor frame; explicit axis mapping from the engine ground.",
                "Predeclared tolerance and identical time stamps; no interpolation.",
            ),
            mujoco=_mapping(
                "mujoco",
                "cop.both.{x,y}",
                unit="m",
                frame="floor with canonical world x and y",
                sign="along positive floor axis",
                transform_name="world-frame-map",
                summary="Identity in the canonical floor frame.",
                notes=("Bilateral centre of pressure over the loaded plantar points.",),
            ),
            opensim_moco=_mapping(
                "opensim_moco",
                "external.cop.{x,z}",
                unit="m",
                frame="floor in OpenSim ground (x forward, z right)",
                sign="along positive OpenSim ground axis",
                transform_name="world-frame-map",
                summary="Map OpenSim floor coordinates (x, z) into canonical floor (x, -z) "
                "before comparison.",
                notes=(
                    "Requires an admitted contact/force realization; not admitted by RES-1006.",
                ),
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.contact-force",
            label="Internal contact force components",
            description=(
                "Per-contact-point normal/tangential force decomposition, penetration or "
                "friction-cone utilization."
            ),
            dimension=_dimension("N"),
            unit=_unit("N"),
            frame_id="contact",
            frame_description="Each contact point's local normal/tangential frame.",
            sign_convention=SignConvention(
                positive_direction="compressive normal force on the declared contact point"
            ),
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=False,
            non_comparability_reason=(
                "MuJoCo soft-constraint contact components and OpenSim Hunt-Crossley / "
                "elastic-foundation contact states are solver- and law-specific; there is "
                "no physically equivalent per-point decomposition."
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.muscle-activation",
            label="Muscle activation",
            description="Excitation/activation state of a declared muscle actuator.",
            dimension=_DIMENSIONLESS,
            unit=_unit("1"),
            frame_id="muscle",
            frame_description="Each declared muscle-tendon actuator.",
            sign_convention=SignConvention(
                positive_direction="excitation/activation from 0 to 1 in the declared muscle model"
            ),
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=False,
            non_comparability_reason=(
                "The admitted MuJoCo squat realization has torque actuators with a "
                "first-order activation state, not muscle activation; the state variables "
                "describe different physical mechanisms."
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.muscle-force",
            label="Muscle-tendon force",
            description="Force produced by a declared muscle-tendon actuator.",
            dimension=_dimension("N"),
            unit=_unit("N"),
            frame_id="muscle",
            frame_description="Each declared muscle-tendon actuator.",
            sign_convention=SignConvention(
                positive_direction="tensile force along the declared muscle-tendon path"
            ),
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=False,
            non_comparability_reason=(
                "MuJoCo core has no native Hill-type muscle model and the admitted squat "
                "realization produces no muscle force; muscle force states cannot be "
                "compared across these engines."
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.native-state-vector",
            label="Engine-native state vector",
            description="Raw engine generalized coordinates, speeds, activations or state.",
            dimension=_DIMENSIONLESS,
            unit=_unit("1"),
            frame_id="native",
            frame_description="Engine-private vector layout.",
            sign_convention=SignConvention(
                positive_direction="engine-native convention, not canonicalized"
            ),
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=False,
            non_comparability_reason=(
                "Native state vectors have different dimensions, layouts, constraint "
                "parameterizations and semantics (MuJoCo qpos/qvel/act versus OpenSim "
                "coordinate values/speeds/activations); they are never directly comparable."
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.solver-diagnostic",
            label="Solver diagnostic",
            description=(
                "Solver iterations, constraint impulses, convergence residuals or optimizer duals."
            ),
            dimension=_DIMENSIONLESS,
            unit=_unit("1"),
            frame_id="solver",
            frame_description="Engine-internal solver workspace.",
            sign_convention=SignConvention(
                positive_direction="engine-specific diagnostic value, no canonical sign"
            ),
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=False,
            non_comparability_reason=(
                "Solver internals depend on the algorithm, tolerances, constraints and "
                "implementation; they describe numerical process, not physical state."
            ),
        ),
        CanonicalQuantityRow(
            quantity_id="q.comparison.ik-marker-residual",
            label="Inverse-kinematics marker residual",
            description=(
                "Weighted least-squares residual between model markers and observed marker "
                "positions for a declared IK problem."
            ),
            dimension=_dimension("m"),
            unit=_unit("m"),
            frame_id="world",
            frame_description=(
                "Canonical right-handed world frame: x anterior, y left, z up, gravity -z."
            ),
            sign_convention=SignConvention(
                positive_direction="Euclidean distance magnitude from model marker to "
                "observed marker"
            ),
            time_basis=_START,
            sampling=_UNIFORM_DECLARED,
            comparable=False,
            non_comparability_reason=(
                "Residuals are properties of a declared IK problem (model, marker set, "
                "weights and solver); MuJoCo has no admitted IK solver and matching two "
                "arbitrary IK fits does not establish engine equivalence."
            ),
        ),
    )


def _frame_transforms() -> tuple[FrameTransform, ...]:
    return (
        FrameTransform(
            transform_id="world-frame-map",
            version="1.0.0",
            source_frame="OpenSim ground: x forward, y up, z right (right-handed)",
            target_frame="Canonical world: x anterior, y left, z up (right-handed)",
            matrix=((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
            determinant=1.0,
            summary=(
                "Maps an OpenSim ground-frame vector into the canonical MuJoCo-aligned "
                "world frame: x_canonical = x_ground, y_canonical = -z_ground, "
                "z_canonical = y_ground."
            ),
        ),
    )


def _event_mappings() -> tuple[EventMappingRow, ...]:
    return (
        EventMappingRow(
            event_id="event.trial-start",
            label="Trial start",
            mujoco="t = 0 of the admitted forward-dynamics rollout.",
            opensim_moco="First sample instant of the admitted inverse-kinematics recording.",
            comparable=True,
            requirements=(
                "Both canonical time bases are relative_to_start with the declared same "
                "sample period and grid origin.",
            ),
        ),
        EventMappingRow(
            event_id="event.trial-end",
            label="Trial end",
            mujoco="Final sample instant of the declared integration horizon.",
            opensim_moco="Final sample instant of the admitted IK recording.",
            comparable=True,
            requirements=(
                "Both series cover the same declared duration and last sample instant; no "
                "extrapolation or interpolation.",
            ),
        ),
        EventMappingRow(
            event_id="event.commanded-phase",
            label="Commanded movement phase transition",
            mujoco=(
                "Commanded phase change from the squat controller (descent, bottom, ascent, "
                "return)."
            ),
            opensim_moco=(
                "No commanded phase or controller exists in the admitted scaling/IK realization."
            ),
            comparable=False,
            requirements=(
                "Non-comparable: OpenSim IK has no commanded phase; a future realization "
                "would need an equivalent declared event detector before comparison.",
            ),
        ),
        EventMappingRow(
            event_id="event.measured-bottom",
            label="Measured bottom of movement",
            mujoco="Measured instance of maximum knee flexion in the squat rollout.",
            opensim_moco=(
                "No event detector is declared by the admitted IK realization; the "
                "trajectory may reach a maximum but detection is not a declared output."
            ),
            comparable=False,
            requirements=(
                "Non-comparable until both realizations declare the same event definition, "
                "detection rule and tolerance on the canonical quantity.",
            ),
        ),
    )


def _numerical_controls() -> NumericalControls:
    return NumericalControls(
        common_time_grid=(
            "Both sides publish canonical samples on one declared uniform time grid. A "
            "comparison requires identical sample counts and per-sample time agreement "
            "within the declared grid tolerance; samples are never interpolated, "
            "re-gridded or shifted onto another clock."
        ),
        grid_tolerance_s=1e-9,
        integration_controls=(
            "Each side declares integrator name, step size, solver, solver tolerance and "
            "floating-point precision in its realization configuration.",
            "A forward-dynamics comparison declares a convergence check: halving the step "
            "or tightening the solver tolerance changes the compared canonical quantity by "
            "less than the predeclared numerical convergence allowance before observed "
            "differences are attributed to the engines.",
            "A timestep or solver setting is chosen from the declared qualified domain "
            "before observation; it is never tuned to minimize the observed discrepancy.",
        ),
        solver_tolerance_controls=(
            "Analyses (scaling, inverse kinematics, inverse dynamics) declare their solver "
            "accuracy/tolerance and maximum iterations in the realization configuration.",
            "IK fit criteria are declared before execution: marker weights and maximum "
            "allowed RMS/max marker residual for the admitted fixture; a failed fit is "
            "recorded as a failed criterion, not hidden or re-run with tuned weights.",
            "Solver convergence, residual norm and termination status are preserved in "
            "native evidence; a non-converged solution cannot enter a comparison.",
        ),
        parameter_case_matching=(
            "The proposal lists every compared parameter as a canonical name/value/unit "
            "triple; both sides must declare identical canonical parameter sets and values.",
            "Engine-specific native parameter names are admitted only with a declared, "
            "reviewed mapping to the canonical parameter; unmapped native settings are "
            "reported as declared differences, not assumed equal.",
            "Realization, benchmark, scenario and environment semantic digests are "
            "recorded per side; a shared identifier with a different version or semantic "
            "digest is a mismatch.",
            "A factor configured in one side and absent or differently valued in the other "
            "makes the comparison inadmissible.",
        ),
        convergence_controls=(
            "A side's convergence record names the control exercised, the observed "
            "quantity and value, the predeclared threshold and a pass/fail outcome.",
            "The comparison requires a passing convergence record for every control the "
            "protocol marks mandatory for the operation (for example timestep refinement "
            "for forward dynamics, solver accuracy for analyses).",
            "A convergence failure makes the comparison inadmissible; the protocol never "
            "proceeds on an unconverged solution.",
        ),
        tolerance_declaration=(
            "Each compared canonical quantity declares an absolute tolerance and/or a "
            "relative tolerance in the quantity's canonical unit, with a written scientific "
            "justification and a declared_before_observation flag.",
            "The effective per-sample allowance is absolute + relative * max(|left|, "
            "|right|) in the canonical unit; the formula is fixed by this protocol.",
            "Tolerances and rationale are predeclared and recorded in the proposal before the "
            "two series are observed; a tolerance derived from or revised after observing the "
            "current difference is refused.",
        ),
        discrepancy_analysis=(
            "Compute the signed residual right - left sample by sample on identical time "
            "stamps; never interpolate or resample.",
            "Report sample count, maximum absolute residual, time of maximum absolute "
            "residual, mean signed residual, RMS residual and maximum tolerance excess "
            "(|residual| - allowance).",
            "Report excluded/unmatched samples, missing values and non-finite values with "
            "their reason; never substitute, fill or silently drop a sample.",
            "A residual exceeding the allowance is reported as an observed discrepancy with "
            "the complete statistics and both native evidence digests; it is not tuned "
            "away, truncated or hidden.",
        ),
        prohibited_practices=(
            "Do not describe MuJoCo and OpenSim/Moco as interchangeable engines.",
            "Do not infer parameter, model or state equivalence from a shared name, "
            "identifier or file format.",
            "Do not compare native state vectors or internal solver/contact diagnostics as "
            "if they were canonical quantities.",
            "Do not revise a predeclared tolerance, timestep or parameter after observing a "
            "discrepancy to make the comparison pass.",
            "Do not rank, blend or substitute one engine's result for the other's without "
            "a separately reviewed realization.",
        ),
    )


def _acceptance() -> AcceptanceCriteria:
    return AcceptanceCriteria(
        admissibility=(
            "The proposal orders the canonical sides: left is the MuJoCo side and right is "
            "the OpenSim/Moco side; the signed residual is right - left and a reversed "
            "ordering is refused.",
            "Both sides bind the protocol's version-pinned engine and adapter admission "
            "identities with measured implementation digests; each side's operation is in "
            "that adapter's admitted operations.",
            "Same-operation comparisons use a comparable or conditional capability row; "
            "cross-operation comparisons use a declared operation pair rule and both "
            "matching requirements are satisfied. The selected canonical quantity is "
            "applicable to that row or pair.",
            "The selected canonical quantity is declared comparable, the same canonical "
            "unit/frame/sign/time basis/sampling is published by both sides, any required "
            "frame transform is declared, both sides declare the same canonical source "
            "definition and its per-side sign transform, and the quantity's matching "
            "requirements are met.",
            "The parameter case matches on canonical parameters and units. Benchmark and "
            "scenario definitions must match when the rule requires shared definition "
            "identity; a shared benchmark or scenario identifier with a different version or "
            "semantic digest is always a mismatch.",
            "Both sides have sealed and verified successful native evidence, preserved "
            "unchanged, with a recorded native evidence digest.",
            "Each mandatory convergence control has a record whose observed value is <= its "
            "predeclared threshold and whose passed flag agrees with that comparison.",
            "A per-quantity tolerance with written justification and "
            "declared_before_observation=true is recorded before comparing the series.",
            "The common time grid matches within the grid tolerance at the quantity's "
            "declared uniform sampling rate, each series declares consistent canonical "
            "provenance, and all compared values are finite.",
        ),
        agreement=(
            "A comparison is admissible-first; agreement is a statement about the declared "
            "canonical quantities on the declared grid and case only.",
            "Agreement_within_declared_tolerance requires every admissible condition and "
            "maximum tolerance excess <= 0 for every compared sample.",
            "Agreement does not by itself establish empirical validity, correctness of "
            "either model, or equivalence of the engines.",
        ),
        discrepancy_reporting=(
            "If an admissible comparison has maximum tolerance excess > 0, report "
            "discrepancy_observed with the full signed residual statistics, the "
            "predeclared tolerance and both native evidence digests.",
            "A reported discrepancy remains part of the evidence; a later rerun or "
            "different tolerance is a separate proposal with its own recorded rationale.",
            "An inadmissible proposal is refused with a closed refusal code and no "
            "comparison verdict; it is never reported as agreement or discrepancy.",
        ),
        claim_ceiling=(
            "The protocol supports bounded numerical comparison of declared canonical "
            "quantities between two named realizations and their declared operations on a "
            "declared configuration and grid. It does not establish model validity, "
            "subject-specific accuracy, empirical validity, solver correctness, "
            "engine equivalence or interchangeability; a cross-operation comparison "
            "difference combines model, task and solver effects."
        ),
        prohibited_claims=(
            "interchangeable engines",
            "engine equivalence",
            "validated human motion",
            "subject-specific validity",
            "empirical validation",
        ),
    )


def comparison_protocol() -> ComparisonProtocol:
    """Return the pinned RES-571 MuJoCo versus OpenSim/Moco comparison protocol."""
    return ComparisonProtocol(
        protocol_id=PROTOCOL_ID,
        protocol_version=PROTOCOL_VERSION,
        title="MuJoCo versus OpenSim/Moco capability and quantity comparison protocol",
        scope=(
            "Version-pinned scientific comparison protocol for the admitted MuJoCo "
            "realizations and OpenSim/Moco realizations. It defines capability boundaries, "
            "canonical quantity mappings, non-comparable states, numerical controls and "
            "acceptance criteria before any cross-engine comparison claim is made."
        ),
        sources=(
            "Linear P-RES-35 Engine, SUT & Execution Contracts v0.1 (capability contracts; "
            "no native engine object in core).",
            "Linear P-RES-35 Evidence & Provenance Model v0.3 (native, canonical and "
            "assessment layers remain separate).",
            "Linear P-RES-35 Architecture v1.0 sections 5 and 6 (separate model/scenario "
            "parity from platform identity; same engine-independent evidence lifecycle).",
            "RES-565 gravity metadata correction and RES-569 first canonical quantity slice.",
        ),
        engines=_engine_pins(),
        adapters=_adapters(),
        capability_matrix=_capability_matrix(),
        operation_pairs=_operation_pairs(),
        canonical_quantities=_quantities(),
        frame_transforms=_frame_transforms(),
        event_mappings=_event_mappings(),
        non_comparable_states=(
            "Raw engine state vectors (MuJoCo qpos/qvel/act versus OpenSim coordinates, "
            "speeds and muscle states): different layout, constraints and semantics.",
            "Muscle activation and muscle-tendon force: MuJoCo core has no native Hill "
            "muscle model and the admitted squat realization has torque actuators only.",
            "Internal contact normal/tangential decomposition, penetration, friction-cone "
            "utilization and solver impulses: contact-law- and solver-specific.",
            "Constraint reactions, solver iteration counts, convergence residuals, "
            "generalized accelerations and optimizer duals/mesh variables: numerical process "
            "state, not shared physical state.",
            "Moco optimization objectives, decision variables, mesh intervals and solver "
            "logs versus a forward-dynamics rollout: different mathematical problems.",
            "Models with different geometry, anthropometry, mass properties, joint axes or "
            "zero poses, even when they share an identifier or nominal label.",
            "Event times detected by engine-specific heuristics without a declared common "
            "event definition and tolerance.",
        ),
        numerical_controls=_numerical_controls(),
        acceptance_criteria=_acceptance(),
        evidence_constraints=(
            "Both engines' native output is retained unchanged as sealed native evidence "
            "with its own descriptor, verification and digest; one engine's state never "
            "becomes the platform-wide schema.",
            "Canonical series are derived artifacts separate from native evidence, carrying "
            "the exact unit/frame/sign/time/transform provenance and source digest in "
            "column metadata.",
            "A comparison records the protocol id/version and protocol semantic digest, both "
            "sides' definition and implementation digests, native evidence digests, the "
            "published canonical mappings and series provenance, the predeclared tolerance, "
            "convergence records, compatibility decision and discrepancy report.",
            "Native evidence, canonical derivation and the comparison report remain "
            "separate stages; an assessment or comparison never rewrites native bytes.",
            "Missing, unverified, failed or non-converged native evidence refuses the "
            "comparison with a closed refusal code.",
        ),
        notes=(
            "This protocol is not a benchmark release and declares no empirical claim.",
            "A second engine is a separately realized implementation; same benchmark and "
            "different realization do not imply numerical equivalence.",
        ),
    )


def protocol_digest(protocol: ComparisonProtocol | None = None) -> str:
    """The semantic SHA-256 of the protocol or one protocol document."""
    from dynamisbench.identity import semantic_sha256

    return semantic_sha256(protocol if protocol is not None else comparison_protocol()).hex
