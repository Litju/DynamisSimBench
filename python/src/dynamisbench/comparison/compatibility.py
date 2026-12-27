"""Executable comparison admission and discrepancy analysis for RES-571.

This module evaluates a comparison proposal against the versioned protocol and computes
the signed discrepancy report on identical canonical samples. It has no simulator import
and never mutates native evidence. A proposal that violates any protocol requirement is
refused with a closed code; an admissible comparison is reported as either
``agreement_within_declared_tolerance`` or ``discrepancy_observed`` without tuning the
predeclared tolerance or parameters.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Annotated, Final, Literal, Self

from pydantic import Field, model_validator

from dynamisbench.comparison.protocol import (
    PROTOCOL_ID,
    PROTOCOL_VERSION,
    CanonicalQuantityRow,
    CapabilityMatrixRow,
    ComparisonClassification,
    ComparisonProtocol,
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

_HEX64: Final = r"^[0-9a-f]{64}$"


class CompatibilityRefusalCode(StrEnum):
    """Every reason a comparison proposal is refused admission."""

    PROTOCOL_MISMATCH = "protocol_mismatch"
    ENGINE_IDENTITY_MISMATCH = "engine_identity_mismatch"
    ADAPTER_IDENTITY_MISMATCH = "adapter_identity_mismatch"
    SAME_ENGINE_SIDES = "same_engine_sides"
    UNKNOWN_OPERATION = "unknown_operation"
    OPERATION_NOT_COMPARABLE = "operation_not_comparable"
    UNKNOWN_QUANTITY = "unknown_quantity"
    QUANTITY_NOT_COMPARABLE = "quantity_not_comparable"
    UNIT_MISMATCH = "unit_mismatch"
    FRAME_MISMATCH = "frame_mismatch"
    FRAME_TRANSFORM_MISSING = "frame_transform_missing"
    UNKNOWN_FRAME_TRANSFORM = "unknown_frame_transform"
    TRANSFORM_MISMATCH = "transform_mismatch"
    SIGN_CONVENTION_MISMATCH = "sign_convention_mismatch"
    TIME_BASIS_MISMATCH = "time_basis_mismatch"
    SAMPLING_MISMATCH = "sampling_mismatch"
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
    """The canonical mapping one side declares it actually published."""

    unit: CanonicalUnitExpression
    frame_id: Token
    sign_convention: ShortText
    time_basis: ShortText
    sampling_kind: ShortText
    transform: ShortText


class ComparisonSide(DomainModel):
    """One engine realization in a comparison proposal."""

    engine: Literal["mujoco", "opensim_moco"]
    engine_version: Token
    adapter_id: Token
    adapter_version: Token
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
    """One side's declared numerical convergence observation."""

    side: Literal["left", "right"]
    control: Token
    observed: Annotated[float, Field(allow_inf_nan=False)]
    threshold: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    passed: bool
    detail: NonEmptyText


class ComparisonProposal(DomainModel):
    """A proposed cross-engine comparison submitted to the protocol checker."""

    schema_id: Literal["dynamisbench.comparison-proposal/1"] = PROPOSAL_SCHEMA
    protocol_id: Token
    protocol_version: Token
    operation: Token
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

    schema_id: Literal["dynamisbench.comparison-decision/1"] = "dynamisbench.comparison-decision/1"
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
    """One canonical series on its declared time grid."""

    schema_id: Literal["dynamisbench.comparison-series/1"] = SERIES_SCHEMA
    quantity_id: Token
    t: tuple[Annotated[float, Field(allow_inf_nan=False)], ...]
    values: tuple[Annotated[float, Field(allow_inf_nan=False)], ...]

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
    operation: Token
    quantity_id: Token
    unit: ShortText
    status: Literal[
        "agreement_within_declared_tolerance",
        "discrepancy_observed",
    ]
    samples: int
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
    tolerance_justification: NonEmptyText


class ComparisonOutcome(DomainModel):
    """The decision and, when admissible, the signed discrepancy report."""

    schema_id: Literal["dynamisbench.comparison-outcome/1"] = "dynamisbench.comparison-outcome/1"
    decision: CompatibilityDecision
    report: DiscrepancyReport | None = None


def _rows_by_id(
    rows: Sequence[CapabilityMatrixRow] | Sequence[CanonicalQuantityRow],
    field: str,
) -> dict[str, object]:
    return {str(getattr(row, field)): row for row in rows}


def required_controls(operation: str, protocol: ComparisonProtocol) -> frozenset[str]:
    """The convergence controls this protocol requires for one operation."""
    rows = _rows_by_id(protocol.capability_matrix, "operation")
    row = rows.get(operation)
    if not isinstance(row, CapabilityMatrixRow):
        return frozenset()
    if row.capability_family == "forward_dynamics":
        return frozenset({"timestep-refinement", "solver-convergence"})
    if row.capability_family in {
        "analysis",
        "inverse_kinematics",
        "inverse_dynamics",
        "trajectory_optimization",
    }:
        return frozenset({"solver-accuracy"})
    return frozenset()


def _refuse(
    refusal_list: list[CompatibilityRefusal],
    code: CompatibilityRefusalCode,
    field: str,
    message: str,
) -> None:
    refusal_list.append(CompatibilityRefusal(code=code, field=field[:256], message=message[:256]))


def check_proposal(
    proposal: ComparisonProposal, protocol: ComparisonProtocol | None = None
) -> CompatibilityDecision:
    """Evaluate every protocol admissibility rule for one proposal."""
    active = protocol if protocol is not None else comparison_protocol()
    refusals: list[CompatibilityRefusal] = []
    digest = protocol_digest(active)

    if proposal.protocol_id != PROTOCOL_ID or proposal.protocol_version != PROTOCOL_VERSION:
        _refuse(
            refusals,
            CompatibilityRefusalCode.PROTOCOL_MISMATCH,
            "protocol",
            f"proposal names {proposal.protocol_id}@{proposal.protocol_version}, not the "
            f"pinned {PROTOCOL_ID}@{PROTOCOL_VERSION}",
        )

    engines = {pin.engine: pin for pin in active.engines}
    for label, side in (("left", proposal.left), ("right", proposal.right)):
        expected_engine = "mujoco" if side.engine == "mujoco" else "opensim"
        pin = engines.get(expected_engine)
        if pin is None or side.engine_version != pin.engine_version:
            _refuse(
                refusals,
                CompatibilityRefusalCode.ENGINE_IDENTITY_MISMATCH,
                f"{label}.engine_version",
                f"{side.engine} version {side.engine_version!r} is not the pinned "
                f"{pin.engine_version if pin else 'unknown'!r}",
            )
        if pin is not None and (
            side.adapter_id != pin.adapter_id or side.adapter_version != pin.adapter_version
        ):
            _refuse(
                refusals,
                CompatibilityRefusalCode.ADAPTER_IDENTITY_MISMATCH,
                f"{label}.adapter",
                f"{side.adapter_id}@{side.adapter_version} is not the pinned "
                f"{pin.adapter_id}@{pin.adapter_version}",
            )
    if {proposal.left.engine, proposal.right.engine} != {"mujoco", "opensim_moco"}:
        _refuse(
            refusals,
            CompatibilityRefusalCode.SAME_ENGINE_SIDES,
            "sides",
            "a comparison must pair a MuJoCo side with an OpenSim/Moco side",
        )

    capabilities = _rows_by_id(active.capability_matrix, "operation")
    capability = capabilities.get(proposal.operation)
    if not isinstance(capability, CapabilityMatrixRow):
        _refuse(
            refusals,
            CompatibilityRefusalCode.UNKNOWN_OPERATION,
            "operation",
            f"operation {proposal.operation!r} is not declared in the capability matrix",
        )
    elif capability.comparison is ComparisonClassification.NOT_COMPARABLE:
        _refuse(
            refusals,
            CompatibilityRefusalCode.OPERATION_NOT_COMPARABLE,
            "operation",
            f"operation {proposal.operation!r} is not comparable under this protocol",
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
        mappings = {"left": proposal.left.mapping, "right": proposal.right.mapping}
        engine_rows = {
            "left": quantity.mujoco,
            "right": quantity.opensim_moco,
        }
        for label, published in mappings.items():
            expected = engine_rows[label]
            if expected is None:
                _refuse(
                    refusals,
                    CompatibilityRefusalCode.QUANTITY_NOT_COMPARABLE,
                    f"{label}.mapping",
                    f"quantity {proposal.quantity_id!r} has no {label} engine mapping",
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
                elif proposal.frame_transform_id not in transforms:
                    # Already reported as unknown transform; keep the rule explicit.
                    pass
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

    required = required_controls(proposal.operation, active)
    for label in ("left", "right"):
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

    The time arrays must agree sample-by-sample within the protocol grid tolerance;
    no interpolation, re-gridding or sample substitution is performed. A tolerance
    excess greater than zero is reported as ``discrepancy_observed``.
    """
    active = protocol if protocol is not None else comparison_protocol()
    grid_tolerance = (
        active.numerical_controls.grid_tolerance_s if grid_tolerance_s is None else grid_tolerance_s
    )
    quantities = _rows_by_id(active.canonical_quantities, "quantity_id")
    quantity = quantities.get(proposal.quantity_id)
    if not isinstance(quantity, CanonicalQuantityRow):
        raise DiscrepancyError(
            DiscrepancyRefusalCode.TOLERANCE_UNIT_MISMATCH,
            "the proposal quantity is not declared by the protocol",
        )
    if tolerance.unit != quantity.unit.expression:
        raise DiscrepancyError(
            DiscrepancyRefusalCode.TOLERANCE_UNIT_MISMATCH,
            f"tolerance unit {tolerance.unit!r} is not {quantity.unit.expression!r}",
        )
    if not left.t or not right.t:
        raise DiscrepancyError(DiscrepancyRefusalCode.EMPTY_SERIES, "a series has no samples")
    if len(left.t) != len(right.t):
        raise DiscrepancyError(
            DiscrepancyRefusalCode.LENGTH_MISMATCH,
            f"left has {len(left.t)} samples and right has {len(right.t)}",
        )
    if len(left.values) != len(left.t) or len(right.values) != len(right.t):
        raise DiscrepancyError(DiscrepancyRefusalCode.LENGTH_MISMATCH, "values and times differ")
    grid_deviation = max(abs(a - b) for a, b in zip(left.t, right.t, strict=True))
    if grid_deviation > grid_tolerance:
        raise DiscrepancyError(
            DiscrepancyRefusalCode.GRID_MISMATCH,
            f"time stamps differ by {grid_deviation!r} s, above {grid_tolerance!r} s",
        )
    for series in (left, right):
        for value in series.values:
            if not math.isfinite(value):
                raise DiscrepancyError(
                    DiscrepancyRefusalCode.NONFINITE_VALUE, "a series value is not finite"
                )

    residuals: list[float] = []
    excesses: list[float] = []
    for t_value, a, b in zip(left.t, left.values, right.values, strict=True):
        del t_value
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
        operation=proposal.operation,
        quantity_id=proposal.quantity_id,
        unit=quantity.unit.expression,
        status=(
            "agreement_within_declared_tolerance" if max_excess <= 0.0 else "discrepancy_observed"
        ),
        samples=len(residuals),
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
        tolerance_justification=tolerance.justification,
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
    if left.quantity_id != proposal.quantity_id or right.quantity_id != proposal.quantity_id:
        raise DiscrepancyError(
            DiscrepancyRefusalCode.GRID_MISMATCH,
            "a series names another quantity than the proposal",
        )
    report = analyze_discrepancy(
        left=left,
        right=right,
        tolerance=proposal.tolerance,
        proposal=proposal,
        protocol=active,
    )
    return ComparisonOutcome(decision=decision, report=report)


def fixture_digest(data: bytes) -> str:
    """SHA-256 of one raw fixture byte string, for pin checks."""
    return hashlib.sha256(data).hexdigest()


def lookup_fixture(mapping: Mapping[str, object], key: str) -> object:
    """Narrow one fixture object, refusing a missing key."""
    if key not in mapping:
        raise KeyError(f"fixture lacks {key!r}")
    return mapping[key]
