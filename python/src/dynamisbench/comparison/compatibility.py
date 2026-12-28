"""Executable comparison admission and discrepancy analysis for RES-571.

This module evaluates a comparison proposal against the versioned protocol and computes
the signed discrepancy report on identical canonical samples. It has no simulator import
and never mutates native evidence. A proposal that violates any protocol requirement is
refused with a closed code; an admissible comparison is reported as either
``agreement_within_declared_tolerance`` or ``discrepancy_observed`` without tuning the
predeclared tolerance or parameters.
"""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Annotated, Final, Literal, Self

from pydantic import Field, model_validator

from dynamisbench.comparison.protocol import (
    CanonicalQuantityRow,
    CapabilityMatrixRow,
    ComparisonClassification,
    ComparisonProtocol,
    OperationPairRule,
    comparison_protocol,
    protocol_digest,
)
from dynamisbench.domain.spec.base import DomainModel, NonEmptyText, ShortText, Token, keyed_by
from dynamisbench.domain.spec.quantities import CanonicalUnitExpression

__all__ = [
    "PROPOSAL_SCHEMA",
    "SERIES_SCHEMA",
    "ComparisonOutcome",
    "ComparisonProposal",
    "ComparisonSeries",
    "ComparisonSide",
    "CompatibilityDecision",
    "CompatibilityRefusal",
    "CompatibilityRefusalCode",
    "ConvergenceRecord",
    "DiscrepancyError",
    "DiscrepancyRefusalCode",
    "DiscrepancyReport",
    "ParameterValue",
    "PublishedMapping",
    "ToleranceSpec",
    "analyze_discrepancy",
    "check_proposal",
    "evaluate_comparison",
    "required_controls",
]

PROPOSAL_SCHEMA: Final = "dynamisbench.comparison-proposal/1"
SERIES_SCHEMA: Final = "dynamisbench.comparison-series/1"
REPORT_SCHEMA: Final = "dynamisbench.comparison-report/1"
OUTCOME_SCHEMA: Final = "dynamisbench.comparison-outcome/1"
DECISION_SCHEMA: Final = "dynamisbench.comparison-decision/1"

_HEX64: Final = r"^[0-9a-f]{64}$"


class CompatibilityRefusalCode(StrEnum):
    """Every reason a comparison proposal is refused admission."""

    PROTOCOL_MISMATCH = "protocol_mismatch"
    SIDE_ORDER_INVALID = "side_order_invalid"
    SAME_ENGINE_SIDES = "same_engine_sides"
    ENGINE_IDENTITY_MISMATCH = "engine_identity_mismatch"
    ADAPTER_IDENTITY_MISMATCH = "adapter_identity_mismatch"
    OPERATION_NOT_ADMITTED = "operation_not_admitted"
    UNKNOWN_OPERATION = "unknown_operation"
    OPERATION_NOT_COMPARABLE = "operation_not_comparable"
    OPERATION_PAIR_NOT_DECLARED = "operation_pair_not_declared"
    UNKNOWN_QUANTITY = "unknown_quantity"
    QUANTITY_NOT_COMPARABLE = "quantity_not_comparable"
    QUANTITY_NOT_APPLICABLE = "quantity_not_applicable"
    UNIT_MISMATCH = "unit_mismatch"
    FRAME_MISMATCH = "frame_mismatch"
    FRAME_TRANSFORM_MISSING = "frame_transform_missing"
    UNKNOWN_FRAME_TRANSFORM = "unknown_frame_transform"
    TRANSFORM_MISMATCH = "transform_mismatch"
    SIGN_CONVENTION_MISMATCH = "sign_convention_mismatch"
    TIME_BASIS_MISMATCH = "time_basis_mismatch"
    SAMPLING_MISMATCH = "sampling_mismatch"
    DEFINITION_MISMATCH = "definition_mismatch"
    BENCHMARK_MISMATCH = "benchmark_mismatch"
    SCENARIO_MISMATCH = "scenario_mismatch"
    REALIZATION_MISMATCH = "realization_mismatch"
    EVENT_MAPPING_MISMATCH = "event_mapping_mismatch"
    PARAMETER_CASE_MISMATCH = "parameter_case_mismatch"
    TOLERANCE_NOT_PREDECLARED = "tolerance_not_predeclared"
    NATIVE_EVIDENCE_MISSING = "native_evidence_missing"
    NATIVE_EVIDENCE_UNVERIFIED = "native_evidence_unverified"
    CONVERGENCE_MISSING = "convergence_missing"
    CONVERGENCE_FAILED = "convergence_failed"


class DiscrepancyRefusalCode(StrEnum):
    """Every reason a series pair cannot be analyzed on the common canonical grid."""

    EMPTY_SERIES = "empty_series"
    LENGTH_MISMATCH = "length_mismatch"
    GRID_MISMATCH = "grid_mismatch"
    NONFINITE_VALUE = "nonfinite_value"
    TOLERANCE_UNIT_MISMATCH = "tolerance_unit_mismatch"
    TOLERANCE_NOT_PREDECLARED = "tolerance_not_predeclared"
    TOLERANCE_MISMATCH = "tolerance_mismatch"
    QUANTITY_NOT_COMPARABLE = "quantity_not_comparable"
    QUANTITY_MISMATCH = "quantity_mismatch"
    PROVENANCE_MISMATCH = "provenance_mismatch"
    PROPOSAL_NOT_ADMISSIBLE = "proposal_not_admissible"


class CompatibilityRefusal(DomainModel):
    """One bounded reason a comparison proposal is inadmissible."""

    code: CompatibilityRefusalCode
    field: ShortText
    message: ShortText


class ParameterValue(DomainModel):
    """One compared canonical parameter, in canonical units."""

    name: Token
    value: Annotated[float, Field(allow_inf_nan=False)]
    unit: CanonicalUnitExpression


class PublishedMapping(DomainModel):
    """The canonical mapping one side declares it actually published.

    ``canonical_source`` names the shared canonical definition (for example a particular
    joint and side). ``native_source`` names the engine-native channel. ``sign_transform``
    is the explicit engine-to-canonical sign decision (``identity`` or ``negate``); it is
    recorded, never inferred.
    """

    unit: CanonicalUnitExpression
    frame_id: Token
    sign_convention: ShortText
    time_basis: ShortText
    sampling_kind: ShortText
    transform: ShortText
    canonical_source: Token
    native_source: Token
    sign_transform: Literal["identity", "negate"]


class ComparisonSide(DomainModel):
    """One engine realization and declared operation in a comparison proposal."""

    engine: Literal["mujoco", "opensim_moco"]
    engine_version: Token
    adapter_id: Token
    adapter_version: Token
    operation: Token
    implementation_digest: Annotated[str, Field(pattern=_HEX64)]
    benchmark_id: Token
    benchmark_version: Token
    benchmark_semantic_digest: Annotated[str, Field(pattern=_HEX64)]
    scenario_id: Token
    scenario_version: Token
    scenario_semantic_digest: Annotated[str, Field(pattern=_HEX64)]
    realization_id: Token
    realization_version: Token
    realization_semantic_digest: Annotated[str, Field(pattern=_HEX64)]
    execution_fingerprint: Annotated[str, Field(pattern=_HEX64)]
    mapping: PublishedMapping
    parameters: Annotated[tuple[ParameterValue, ...], keyed_by("name")]
    native_evidence_digest: Annotated[str, Field(pattern=_HEX64)]
    native_evidence_sealed: bool
    native_evidence_verified: bool


class ToleranceSpec(DomainModel):
    """A per-quantity tolerance declared before observing the two series."""

    absolute: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    relative: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    unit: CanonicalUnitExpression
    justification: NonEmptyText
    declared_before_observation: bool

    @model_validator(mode="after")
    def _bound_is_positive(self) -> Self:
        if self.absolute == 0.0 and self.relative == 0.0:
            raise ValueError("a tolerance must declare a positive absolute or relative bound")
        return self


class ConvergenceRecord(DomainModel):
    """One side's declared numerical convergence observation.

    ``passed`` must agree with the declared threshold comparison so a record cannot assert
    a pass while its own observed value exceeds its threshold.
    """

    side: Literal["left", "right"]
    control: Token
    observed: Annotated[float, Field(allow_inf_nan=False)]
    threshold: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    passed: bool
    detail: NonEmptyText

    @model_validator(mode="after")
    def _pass_flag_agrees_with_threshold(self) -> Self:
        if self.passed != (self.observed <= self.threshold):
            raise ValueError(
                f"convergence control {self.control!r} passed={self.passed} disagrees with "
                f"observed {self.observed} <= threshold {self.threshold}"
            )
        return self


class ComparisonProposal(DomainModel):
    """A proposed cross-engine comparison submitted to the protocol checker.

    Left is canonically the MuJoCo side and right the OpenSim/Moco side; the signed
    discrepancy report is right minus left. A reversed ordering is refused.
    """

    schema_id: Literal["dynamisbench.comparison-proposal/1"] = PROPOSAL_SCHEMA
    protocol_id: Token
    protocol_version: Token
    quantity_id: Token
    left: ComparisonSide
    right: ComparisonSide
    frame_transform_id: Token | None = None
    events: tuple[Token, ...] = ()
    tolerance: ToleranceSpec
    convergence_records: tuple[ConvergenceRecord, ...] = ()
    notes: tuple[ShortText, ...] = ()


class CompatibilityDecision(DomainModel):
    """The protocol's closed decision about one proposal."""

    schema_id: Literal["dynamisbench.comparison-decision/1"] = DECISION_SCHEMA
    protocol_id: Token
    protocol_version: Token
    protocol_digest: Annotated[str, Field(pattern=_HEX64)]
    admissible: bool
    refusals: tuple[CompatibilityRefusal, ...] = ()

    @model_validator(mode="after")
    def _decision_is_complete(self) -> Self:
        if self.admissible and self.refusals:
            raise ValueError("an admissible decision cannot carry refusals")
        if not self.admissible and not self.refusals:
            raise ValueError("a refused decision must state at least one refusal")
        return self


class ComparisonSeries(DomainModel):
    """One canonical series on its declared uniform time grid with provenance."""

    schema_id: Literal["dynamisbench.comparison-series/1"] = SERIES_SCHEMA
    quantity_id: Token
    t: tuple[Annotated[float, Field(allow_inf_nan=False)], ...]
    values: tuple[Annotated[float, Field(allow_inf_nan=False)], ...]
    sample_period_s: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    mapping: PublishedMapping
    source_native_evidence_digest: Annotated[str, Field(pattern=_HEX64)]

    @model_validator(mode="after")
    def _columns_align(self) -> Self:
        if len(self.t) != len(self.values):
            raise ValueError("a comparison series must have one value per time stamp")
        if not self.t:
            raise ValueError("a comparison series must have at least one sample")
        for index in range(1, len(self.t)):
            if self.t[index] <= self.t[index - 1]:
                raise ValueError("comparison time must be strictly increasing")
        return self


class DiscrepancyError(ValueError):
    """Two canonical series cannot be compared on the common grid."""

    def __init__(self, code: DiscrepancyRefusalCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class DiscrepancyReport(DomainModel):
    """The signed right-minus-left discrepancy of an admissible comparison."""

    schema_id: Literal["dynamisbench.comparison-report/1"] = REPORT_SCHEMA
    protocol_id: Token
    protocol_version: Token
    protocol_digest: Annotated[str, Field(pattern=_HEX64)]
    quantity_id: Token
    unit: ShortText
    status: Literal[
        "agreement_within_declared_tolerance",
        "discrepancy_observed",
    ]
    left_operation: Token
    right_operation: Token
    left_adapter_id: Token
    right_adapter_id: Token
    left_implementation_digest: Annotated[str, Field(pattern=_HEX64)]
    right_implementation_digest: Annotated[str, Field(pattern=_HEX64)]
    left_benchmark_semantic_digest: Annotated[str, Field(pattern=_HEX64)]
    right_benchmark_semantic_digest: Annotated[str, Field(pattern=_HEX64)]
    left_scenario_semantic_digest: Annotated[str, Field(pattern=_HEX64)]
    right_scenario_semantic_digest: Annotated[str, Field(pattern=_HEX64)]
    left_realization_semantic_digest: Annotated[str, Field(pattern=_HEX64)]
    right_realization_semantic_digest: Annotated[str, Field(pattern=_HEX64)]
    left_execution_fingerprint: Annotated[str, Field(pattern=_HEX64)]
    right_execution_fingerprint: Annotated[str, Field(pattern=_HEX64)]
    canonical_source: Token
    left_native_source: Token
    right_native_source: Token
    left_sign_transform: Literal["identity", "negate"]
    right_sign_transform: Literal["identity", "negate"]
    samples: int
    sample_period_s: float
    grid_max_deviation_s: float
    tolerance_absolute: float
    tolerance_relative: float
    max_abs_residual: float
    time_of_max_abs_residual_s: float
    mean_signed_residual: float
    rms_residual: float
    max_tolerance_excess: float
    left_range: tuple[float, float]
    right_range: tuple[float, float]
    left_native_evidence_digest: Annotated[str, Field(pattern=_HEX64)]
    right_native_evidence_digest: Annotated[str, Field(pattern=_HEX64)]
    convergence_records: tuple[ConvergenceRecord, ...]
    tolerance_justification: NonEmptyText
    claim_ceiling: NonEmptyText


class ComparisonOutcome(DomainModel):
    """The decision and, when admissible, the signed discrepancy report."""

    schema_id: Literal["dynamisbench.comparison-outcome/1"] = OUTCOME_SCHEMA
    decision: CompatibilityDecision
    report: DiscrepancyReport | None = None


def _rows_by_id(
    rows: tuple[CapabilityMatrixRow, ...] | tuple[CanonicalQuantityRow, ...],
    field: str,
) -> dict[str, object]:
    return {str(getattr(row, field)): row for row in rows}


def required_controls(operation: str, protocol: ComparisonProtocol) -> frozenset[str]:
    """The convergence controls this protocol declares mandatory for one operation."""
    rows = _rows_by_id(protocol.capability_matrix, "operation")
    row = rows.get(operation)
    if not isinstance(row, CapabilityMatrixRow):
        return frozenset()
    return frozenset(row.mandatory_controls)


def _refuse(
    refusal_list: list[CompatibilityRefusal],
    code: CompatibilityRefusalCode,
    field: str,
    message: str,
) -> None:
    refusal_list.append(CompatibilityRefusal(code=code, field=field[:256], message=message[:256]))


def _matching_pair(
    proposal: ComparisonProposal, protocol: ComparisonProtocol
) -> tuple[OperationPairRule | None, CapabilityMatrixRow | None]:
    """The declared rule for this proposal's operation pair, or ``None``."""
    capabilities = _rows_by_id(protocol.capability_matrix, "operation")
    if proposal.left.operation == proposal.right.operation:
        row = capabilities.get(proposal.left.operation)
        return None, row if isinstance(row, CapabilityMatrixRow) else None
    mujoco_side = proposal.left if proposal.left.engine == "mujoco" else proposal.right
    opensim_side = proposal.left if proposal.left.engine == "opensim_moco" else proposal.right
    for pair in protocol.operation_pairs:
        if (
            pair.mujoco_operation == mujoco_side.operation
            and pair.opensim_moco_operation == opensim_side.operation
        ):
            return pair, None
    return None, None


def check_proposal(
    proposal: ComparisonProposal, protocol: ComparisonProtocol | None = None
) -> CompatibilityDecision:
    """Evaluate every protocol admissibility rule for one proposal."""
    active = protocol if protocol is not None else comparison_protocol()
    refusals: list[CompatibilityRefusal] = []
    digest = protocol_digest(active)

    if proposal.protocol_id != active.protocol_id or proposal.protocol_version != (
        active.protocol_version
    ):
        _refuse(
            refusals,
            CompatibilityRefusalCode.PROTOCOL_MISMATCH,
            "protocol",
            f"proposal names {proposal.protocol_id}@{proposal.protocol_version}, not the "
            f"active {active.protocol_id}@{active.protocol_version}",
        )

    if proposal.left.engine != "mujoco" or proposal.right.engine != "opensim_moco":
        _refuse(
            refusals,
            CompatibilityRefusalCode.SIDE_ORDER_INVALID,
            "sides",
            "a proposal must order left = MuJoCo and right = OpenSim/Moco; the signed "
            "residual is right - left",
        )
    if {proposal.left.engine, proposal.right.engine} != {"mujoco", "opensim_moco"}:
        _refuse(
            refusals,
            CompatibilityRefusalCode.SAME_ENGINE_SIDES,
            "sides",
            "a comparison must pair a MuJoCo side with an OpenSim/Moco side",
        )

    engines = {pin.engine: pin for pin in active.engines}
    adapters = {row.adapter_id: row for row in active.adapters}
    capabilities = _rows_by_id(active.capability_matrix, "operation")
    side_rows: dict[str, CapabilityMatrixRow | None] = {}
    for label, side in (("left", proposal.left), ("right", proposal.right)):
        engine_key = "mujoco" if side.engine == "mujoco" else "opensim"
        pin = engines.get(engine_key)
        admission = adapters.get(side.adapter_id)
        if pin is None or side.engine_version != pin.engine_version:
            _refuse(
                refusals,
                CompatibilityRefusalCode.ENGINE_IDENTITY_MISMATCH,
                f"{label}.engine_version",
                f"{side.engine} version {side.engine_version!r} is not the pinned "
                f"{pin.engine_version if pin else 'unknown'!r}",
            )
        if (
            admission is None
            or admission.engine != side.engine
            or admission.adapter_version != side.adapter_version
            or (pin is not None and (side.adapter_id != pin.adapter_id))
        ):
            _refuse(
                refusals,
                CompatibilityRefusalCode.ADAPTER_IDENTITY_MISMATCH,
                f"{label}.adapter",
                f"{side.adapter_id}@{side.adapter_version} is not a pinned adapter admission "
                f"for {side.engine}",
            )
        row = capabilities.get(side.operation)
        side_rows[label] = row if isinstance(row, CapabilityMatrixRow) else None
        if row is None:
            _refuse(
                refusals,
                CompatibilityRefusalCode.UNKNOWN_OPERATION,
                f"{label}.operation",
                f"operation {side.operation!r} is not declared in the capability matrix",
            )
        elif admission is not None and side.operation not in admission.admitted_operations:
            _refuse(
                refusals,
                CompatibilityRefusalCode.OPERATION_NOT_ADMITTED,
                f"{label}.operation",
                f"adapter {side.adapter_id}@{side.adapter_version} does not admit operation "
                f"{side.operation!r}",
            )

    pair_rule, same_rule = _matching_pair(proposal, active)
    if same_rule is None and pair_rule is None:
        both_known = all(side_rows[label] is not None for label in ("left", "right"))
        if both_known and proposal.left.operation != proposal.right.operation:
            _refuse(
                refusals,
                CompatibilityRefusalCode.OPERATION_PAIR_NOT_DECLARED,
                "operations",
                f"no operation pair rule declares ({proposal.left.operation!r}, "
                f"{proposal.right.operation!r})",
            )
    rule_comparison: ComparisonClassification | None = None
    applicable_quantities: tuple[str, ...] = ()
    same_definition_identity = False
    if same_rule is not None:
        rule_comparison = same_rule.comparison
        applicable_quantities = same_rule.applicable_quantities
        same_definition_identity = same_rule.same_definition_identity
    elif pair_rule is not None:
        rule_comparison = pair_rule.classification
        applicable_quantities = pair_rule.applicable_quantities
        same_definition_identity = pair_rule.same_definition_identity
    if rule_comparison is ComparisonClassification.NOT_COMPARABLE:
        _refuse(
            refusals,
            CompatibilityRefusalCode.OPERATION_NOT_COMPARABLE,
            "operations",
            "the declared operation combination is not comparable under this protocol",
        )

    quantities = _rows_by_id(active.canonical_quantities, "quantity_id")
    quantity = quantities.get(proposal.quantity_id)
    if not isinstance(quantity, CanonicalQuantityRow):
        _refuse(
            refusals,
            CompatibilityRefusalCode.UNKNOWN_QUANTITY,
            "quantity_id",
            f"quantity {proposal.quantity_id!r} is not declared by the protocol",
        )
        return CompatibilityDecision(
            protocol_id=active.protocol_id,
            protocol_version=active.protocol_version,
            protocol_digest=digest,
            admissible=False,
            refusals=tuple(refusals),
        )

    if not quantity.comparable:
        _refuse(
            refusals,
            CompatibilityRefusalCode.QUANTITY_NOT_COMPARABLE,
            "quantity_id",
            f"quantity {proposal.quantity_id!r} is physically non-comparable: "
            f"{quantity.non_comparability_reason}",
        )
    else:
        if applicable_quantities and proposal.quantity_id not in applicable_quantities:
            _refuse(
                refusals,
                CompatibilityRefusalCode.QUANTITY_NOT_APPLICABLE,
                "quantity_id",
                f"quantity {proposal.quantity_id!r} is not applicable to the declared "
                "operation combination",
            )
        expected_unit = quantity.unit.expression
        if proposal.tolerance.unit != expected_unit:
            _refuse(
                refusals,
                CompatibilityRefusalCode.UNIT_MISMATCH,
                "tolerance.unit",
                f"tolerance unit {proposal.tolerance.unit!r} is not the canonical "
                f"unit {expected_unit!r}",
            )
        transforms = {item.transform_id: item for item in active.frame_transforms}
        if proposal.frame_transform_id is not None:
            if proposal.frame_transform_id not in transforms:
                _refuse(
                    refusals,
                    CompatibilityRefusalCode.UNKNOWN_FRAME_TRANSFORM,
                    "frame_transform_id",
                    f"frame transform {proposal.frame_transform_id!r} is not declared",
                )
        for label, side in (("left", proposal.left), ("right", proposal.right)):
            published = side.mapping
            expected = quantity.mujoco if side.engine == "mujoco" else quantity.opensim_moco
            if expected is None:
                _refuse(
                    refusals,
                    CompatibilityRefusalCode.QUANTITY_NOT_COMPARABLE,
                    f"{label}.mapping",
                    f"quantity {proposal.quantity_id!r} has no {side.engine} mapping",
                )
                continue
            if published.unit != expected_unit:
                _refuse(
                    refusals,
                    CompatibilityRefusalCode.UNIT_MISMATCH,
                    f"{label}.mapping.unit",
                    f"{label} publishes unit {published.unit!r}, not {expected_unit!r}",
                )
            if published.frame_id != quantity.frame_id:
                _refuse(
                    refusals,
                    CompatibilityRefusalCode.FRAME_MISMATCH,
                    f"{label}.mapping.frame_id",
                    f"{label} publishes frame {published.frame_id!r}, not {quantity.frame_id!r}",
                )
            expected_transform = f"{expected.transform_name}@{expected.transform_version}"
            if published.transform != expected_transform:
                _refuse(
                    refusals,
                    CompatibilityRefusalCode.TRANSFORM_MISMATCH,
                    f"{label}.mapping.transform",
                    f"{label} publishes transform {published.transform!r}, not "
                    f"{expected_transform!r}",
                )
            if expected.transform_name == "world-frame-map":
                if proposal.frame_transform_id is None:
                    _refuse(
                        refusals,
                        CompatibilityRefusalCode.FRAME_TRANSFORM_MISSING,
                        "frame_transform_id",
                        f"{label} requires the declared world-frame-map transform",
                    )
            if published.sign_convention != quantity.sign_convention.positive_direction:
                _refuse(
                    refusals,
                    CompatibilityRefusalCode.SIGN_CONVENTION_MISMATCH,
                    f"{label}.mapping.sign_convention",
                    f"{label} sign convention differs from the declared canonical sign",
                )
            if published.time_basis != quantity.time_basis.kind.value:
                _refuse(
                    refusals,
                    CompatibilityRefusalCode.TIME_BASIS_MISMATCH,
                    f"{label}.mapping.time_basis",
                    f"{label} time basis {published.time_basis!r} is not "
                    f"{quantity.time_basis.kind.value!r}",
                )
            if published.sampling_kind != quantity.sampling.kind.value:
                _refuse(
                    refusals,
                    CompatibilityRefusalCode.SAMPLING_MISMATCH,
                    f"{label}.mapping.sampling_kind",
                    f"{label} sampling kind {published.sampling_kind!r} is not "
                    f"{quantity.sampling.kind.value!r}",
                )

    if proposal.left.mapping.canonical_source != proposal.right.mapping.canonical_source:
        _refuse(
            refusals,
            CompatibilityRefusalCode.DEFINITION_MISMATCH,
            "mapping.canonical_source",
            "the two sides publish different canonical source definitions",
        )

    benchmark_left = (
        proposal.left.benchmark_id,
        proposal.left.benchmark_version,
        proposal.left.benchmark_semantic_digest,
    )
    benchmark_right = (
        proposal.right.benchmark_id,
        proposal.right.benchmark_version,
        proposal.right.benchmark_semantic_digest,
    )
    if same_definition_identity:
        if benchmark_left != benchmark_right:
            _refuse(
                refusals,
                CompatibilityRefusalCode.BENCHMARK_MISMATCH,
                "benchmark",
                "the operation rule requires the same benchmark release and semantic digest",
            )
    elif (
        proposal.left.benchmark_id == proposal.right.benchmark_id
        and benchmark_left != benchmark_right
    ):
        _refuse(
            refusals,
            CompatibilityRefusalCode.BENCHMARK_MISMATCH,
            "benchmark",
            "a shared benchmark identifier or version has a different semantic digest",
        )
    scenario_left = (
        proposal.left.scenario_id,
        proposal.left.scenario_version,
        proposal.left.scenario_semantic_digest,
    )
    scenario_right = (
        proposal.right.scenario_id,
        proposal.right.scenario_version,
        proposal.right.scenario_semantic_digest,
    )
    if same_definition_identity:
        if scenario_left != scenario_right:
            _refuse(
                refusals,
                CompatibilityRefusalCode.SCENARIO_MISMATCH,
                "scenario",
                "the operation rule requires the same scenario definition and semantic digest",
            )
    elif (
        proposal.left.scenario_id == proposal.right.scenario_id and scenario_left != scenario_right
    ):
        _refuse(
            refusals,
            CompatibilityRefusalCode.SCENARIO_MISMATCH,
            "scenario",
            "a shared scenario identifier or version has a different semantic digest",
        )
    if proposal.left.realization_id == proposal.right.realization_id and (
        proposal.left.realization_version != proposal.right.realization_version
        or proposal.left.realization_semantic_digest != proposal.right.realization_semantic_digest
    ):
        _refuse(
            refusals,
            CompatibilityRefusalCode.REALIZATION_MISMATCH,
            "realization",
            "a shared realization identifier or version has a different semantic digest",
        )

    left_parameters = {(item.name, item.value, item.unit) for item in proposal.left.parameters}
    right_parameters = {(item.name, item.value, item.unit) for item in proposal.right.parameters}
    if left_parameters != right_parameters:
        _refuse(
            refusals,
            CompatibilityRefusalCode.PARAMETER_CASE_MISMATCH,
            "parameters",
            "the compared canonical parameter sets, values or units differ between sides",
        )

    if not proposal.tolerance.declared_before_observation:
        _refuse(
            refusals,
            CompatibilityRefusalCode.TOLERANCE_NOT_PREDECLARED,
            "tolerance.declared_before_observation",
            "the tolerance must be declared before the two series are observed",
        )

    events = {item.event_id: item for item in active.event_mappings}
    for event_id in proposal.events:
        row = events.get(event_id)
        if row is None or not row.comparable:
            _refuse(
                refusals,
                CompatibilityRefusalCode.EVENT_MAPPING_MISMATCH,
                f"events.{event_id}",
                f"event {event_id!r} has no comparable declared mapping",
            )

    for label, side in (("left", proposal.left), ("right", proposal.right)):
        if not side.native_evidence_sealed:
            _refuse(
                refusals,
                CompatibilityRefusalCode.NATIVE_EVIDENCE_MISSING,
                f"{label}.native_evidence_sealed",
                f"{label} has no sealed native evidence",
            )
        elif not side.native_evidence_verified:
            _refuse(
                refusals,
                CompatibilityRefusalCode.NATIVE_EVIDENCE_UNVERIFIED,
                f"{label}.native_evidence_verified",
                f"{label} native evidence is not independently verified",
            )

    for label in ("left", "right"):
        row = side_rows[label]
        if row is None:
            continue
        required = set(row.mandatory_controls)
        records = [item for item in proposal.convergence_records if item.side == label]
        failing = [item for item in records if not item.passed]
        if failing:
            _refuse(
                refusals,
                CompatibilityRefusalCode.CONVERGENCE_FAILED,
                f"convergence_records.{label}",
                f"{label} has a failed convergence control {failing[0].control!r}",
            )
        passed_controls = {item.control for item in records if item.passed}
        missing = sorted(required - passed_controls)
        if missing:
            _refuse(
                refusals,
                CompatibilityRefusalCode.CONVERGENCE_MISSING,
                f"convergence_records.{label}",
                f"{label} lacks a passing mandatory convergence control: {missing}",
            )

    return CompatibilityDecision(
        protocol_id=active.protocol_id,
        protocol_version=active.protocol_version,
        protocol_digest=digest,
        admissible=not refusals,
        refusals=tuple(refusals),
    )


def _check_grid(
    series: ComparisonSeries,
    *,
    label: str,
    grid_tolerance: float,
    expected_period_s: float | None,
) -> None:
    if not series.t:
        raise DiscrepancyError(DiscrepancyRefusalCode.EMPTY_SERIES, f"{label} has no samples")
    if len(series.t) != len(series.values):
        raise DiscrepancyError(
            DiscrepancyRefusalCode.LENGTH_MISMATCH,
            f"{label} values and times differ",
        )
    for value in series.values:
        if not math.isfinite(value):
            raise DiscrepancyError(
                DiscrepancyRefusalCode.NONFINITE_VALUE, f"a {label} value is not finite"
            )
    if expected_period_s is not None and (
        abs(series.sample_period_s - expected_period_s) > grid_tolerance
    ):
        raise DiscrepancyError(
            DiscrepancyRefusalCode.GRID_MISMATCH,
            f"{label} sample period {series.sample_period_s!r} s is not the quantity's "
            f"declared canonical sampling period {expected_period_s!r} s",
        )
    if abs(series.t[0]) > grid_tolerance:
        raise DiscrepancyError(
            DiscrepancyRefusalCode.GRID_MISMATCH,
            f"{label} does not start at relative time zero",
        )
    for index in range(1, len(series.t)):
        step = series.t[index] - series.t[index - 1]
        if abs(step - series.sample_period_s) > grid_tolerance:
            raise DiscrepancyError(
                DiscrepancyRefusalCode.GRID_MISMATCH,
                f"{label} time step {step!r} s is not the declared sample period "
                f"{series.sample_period_s!r} s",
            )


def analyze_discrepancy(
    *,
    left: ComparisonSeries,
    right: ComparisonSeries,
    tolerance: ToleranceSpec,
    proposal: ComparisonProposal,
    protocol: ComparisonProtocol | None = None,
    grid_tolerance_s: float | None = None,
) -> DiscrepancyReport:
    """Compute the signed right-minus-left discrepancy on identical samples.

    The time arrays must agree sample-by-sample within the protocol grid tolerance and
    each series must be uniform on its declared sample period; no interpolation,
    re-gridding or sample substitution is performed. The tolerance must be predeclared,
    and the series must carry the exact canonical mapping and native evidence digest of
    their proposal sides. A tolerance excess greater than zero is reported as
    ``discrepancy_observed``.
    """
    active = protocol if protocol is not None else comparison_protocol()
    grid_tolerance = (
        active.numerical_controls.grid_tolerance_s if grid_tolerance_s is None else grid_tolerance_s
    )
    decision = check_proposal(proposal, active)
    if not decision.admissible:
        codes_seen = {refusal.code for refusal in decision.refusals}
        if CompatibilityRefusalCode.TOLERANCE_NOT_PREDECLARED in codes_seen:
            raise DiscrepancyError(
                DiscrepancyRefusalCode.TOLERANCE_NOT_PREDECLARED,
                "a tolerance must be declared before observing the two series",
            )
        if CompatibilityRefusalCode.QUANTITY_NOT_COMPARABLE in codes_seen:
            raise DiscrepancyError(
                DiscrepancyRefusalCode.QUANTITY_NOT_COMPARABLE,
                f"quantity {proposal.quantity_id!r} is refused as non-comparable",
            )
        if any(
            refusal.code is CompatibilityRefusalCode.UNIT_MISMATCH
            and refusal.field == "tolerance.unit"
            for refusal in decision.refusals
        ):
            raise DiscrepancyError(
                DiscrepancyRefusalCode.TOLERANCE_UNIT_MISMATCH,
                "the proposal tolerance unit is not the canonical quantity unit",
            )
        first = decision.refusals[0]
        raise DiscrepancyError(
            DiscrepancyRefusalCode.PROPOSAL_NOT_ADMISSIBLE,
            f"the proposal is not admissible: {first.code.value}: {first.message}",
        )
    quantities = _rows_by_id(active.canonical_quantities, "quantity_id")
    quantity = quantities.get(proposal.quantity_id)
    if not isinstance(quantity, CanonicalQuantityRow):
        raise DiscrepancyError(
            DiscrepancyRefusalCode.QUANTITY_NOT_COMPARABLE,
            "the proposal quantity is not declared by the protocol",
        )
    if tolerance.unit != quantity.unit.expression:
        raise DiscrepancyError(
            DiscrepancyRefusalCode.TOLERANCE_UNIT_MISMATCH,
            f"tolerance unit {tolerance.unit!r} is not {quantity.unit.expression!r}",
        )
    if tolerance != proposal.tolerance:
        raise DiscrepancyError(
            DiscrepancyRefusalCode.TOLERANCE_MISMATCH,
            "the analyzed tolerance is not the proposal's predeclared tolerance",
        )
    if left.quantity_id != proposal.quantity_id or right.quantity_id != proposal.quantity_id:
        raise DiscrepancyError(
            DiscrepancyRefusalCode.QUANTITY_MISMATCH,
            "a series names another quantity than the proposal",
        )
    if (
        left.mapping != proposal.left.mapping
        or right.mapping != proposal.right.mapping
        or left.source_native_evidence_digest != proposal.left.native_evidence_digest
        or right.source_native_evidence_digest != proposal.right.native_evidence_digest
    ):
        raise DiscrepancyError(
            DiscrepancyRefusalCode.PROVENANCE_MISMATCH,
            "a series canonical mapping or native evidence digest is not its proposal side",
        )
    expected_period_s: float | None = None
    if quantity.sampling.kind.value == "uniform" and quantity.sampling.rate_hz is not None:
        expected_period_s = 1.0 / quantity.sampling.rate_hz
    _check_grid(
        left,
        label="left",
        grid_tolerance=grid_tolerance,
        expected_period_s=expected_period_s,
    )
    _check_grid(
        right,
        label="right",
        grid_tolerance=grid_tolerance,
        expected_period_s=expected_period_s,
    )
    if left.sample_period_s != right.sample_period_s:
        raise DiscrepancyError(
            DiscrepancyRefusalCode.GRID_MISMATCH,
            "the two series declare different sample periods",
        )
    if len(left.t) != len(right.t):
        raise DiscrepancyError(
            DiscrepancyRefusalCode.LENGTH_MISMATCH,
            f"left has {len(left.t)} samples and right has {len(right.t)}",
        )
    grid_deviation = max(abs(a - b) for a, b in zip(left.t, right.t, strict=True))
    if grid_deviation > grid_tolerance:
        raise DiscrepancyError(
            DiscrepancyRefusalCode.GRID_MISMATCH,
            f"time stamps differ by {grid_deviation!r} s, above {grid_tolerance!r} s",
        )

    residuals: list[float] = []
    excesses: list[float] = []
    for a, b in zip(left.values, right.values, strict=True):
        residual = b - a
        allowance = tolerance.absolute + tolerance.relative * max(abs(a), abs(b))
        residuals.append(residual)
        excesses.append(abs(residual) - allowance)
    max_abs_index = max(range(len(residuals)), key=lambda index: abs(residuals[index]))
    max_abs = abs(residuals[max_abs_index])
    mean_signed = sum(residuals) / len(residuals)
    rms = math.sqrt(sum(value * value for value in residuals) / len(residuals))
    max_excess = max(excesses)
    return DiscrepancyReport(
        protocol_id=active.protocol_id,
        protocol_version=active.protocol_version,
        protocol_digest=protocol_digest(active),
        quantity_id=proposal.quantity_id,
        unit=quantity.unit.expression,
        status=(
            "agreement_within_declared_tolerance" if max_excess <= 0.0 else "discrepancy_observed"
        ),
        left_operation=proposal.left.operation,
        right_operation=proposal.right.operation,
        left_adapter_id=proposal.left.adapter_id,
        right_adapter_id=proposal.right.adapter_id,
        left_implementation_digest=proposal.left.implementation_digest,
        right_implementation_digest=proposal.right.implementation_digest,
        left_benchmark_semantic_digest=proposal.left.benchmark_semantic_digest,
        right_benchmark_semantic_digest=proposal.right.benchmark_semantic_digest,
        left_scenario_semantic_digest=proposal.left.scenario_semantic_digest,
        right_scenario_semantic_digest=proposal.right.scenario_semantic_digest,
        left_realization_semantic_digest=proposal.left.realization_semantic_digest,
        right_realization_semantic_digest=proposal.right.realization_semantic_digest,
        left_execution_fingerprint=proposal.left.execution_fingerprint,
        right_execution_fingerprint=proposal.right.execution_fingerprint,
        canonical_source=proposal.left.mapping.canonical_source,
        left_native_source=proposal.left.mapping.native_source,
        right_native_source=proposal.right.mapping.native_source,
        left_sign_transform=proposal.left.mapping.sign_transform,
        right_sign_transform=proposal.right.mapping.sign_transform,
        samples=len(residuals),
        sample_period_s=left.sample_period_s,
        grid_max_deviation_s=grid_deviation,
        tolerance_absolute=tolerance.absolute,
        tolerance_relative=tolerance.relative,
        max_abs_residual=max_abs,
        time_of_max_abs_residual_s=left.t[max_abs_index],
        mean_signed_residual=mean_signed,
        rms_residual=rms,
        max_tolerance_excess=max_excess,
        left_range=(min(left.values), max(left.values)),
        right_range=(min(right.values), max(right.values)),
        left_native_evidence_digest=proposal.left.native_evidence_digest,
        right_native_evidence_digest=proposal.right.native_evidence_digest,
        convergence_records=proposal.convergence_records,
        tolerance_justification=tolerance.justification,
        claim_ceiling=active.acceptance_criteria.claim_ceiling,
    )


def evaluate_comparison(
    proposal: ComparisonProposal,
    left: ComparisonSeries,
    right: ComparisonSeries,
    protocol: ComparisonProtocol | None = None,
) -> ComparisonOutcome:
    """Check admission first, then report the signed discrepancy for an admissible pair."""
    active = protocol if protocol is not None else comparison_protocol()
    decision = check_proposal(proposal, active)
    if not decision.admissible:
        return ComparisonOutcome(decision=decision, report=None)
    report = analyze_discrepancy(
        left=left,
        right=right,
        tolerance=proposal.tolerance,
        proposal=proposal,
        protocol=active,
    )
    return ComparisonOutcome(decision=decision, report=report)
