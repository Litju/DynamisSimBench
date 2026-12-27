"""Read-only run evidence routes for the RES-569 canonical slice.

The API is an adapter over the verified pipeline read model: every request re-verifies the
execution and derived seals and their provenance link, and answers a rejected/incomplete run
with its reasons, never with data. Execution commands remain unavailable in this slice; this
router exposes only the sealed runs a workspace already holds.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, Final, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import Field

from dynamisbench.api.errors import ErrorResponse, refusal_responses
from dynamisbench.api.models import ApiModel, SemanticDigestView
from dynamisbench.api.workspace_registry import WorkspaceNotFoundError
from dynamisbench.api.workspaces import RegisteredWorkspace
from dynamisbench.evidence import VerificationResult
from dynamisbench.pipeline.reading import RunRead, list_run_ids, read_run

__all__ = ["run_router"]

run_router = APIRouter()

WORKSPACE_NOT_FOUND: Final = "The application has no open workspace with this identifier."
_RESPONSES: Final = refusal_responses(
    {
        404: {"model": ErrorResponse, "description": "No such open workspace."},
    }
)


class BundleFile(ApiModel):
    path: str
    sha256: str
    size_bytes: int


class BundleVerification(ApiModel):
    valid: bool
    defects: tuple[str, ...]
    run_id: str | None = None
    outcome: str | None = None
    evidence_digest: str | None = None
    files: tuple[BundleFile, ...]


class ProvenanceExecution(ApiModel):
    run_id: str
    evidence_digest: str
    outcome: str
    native: dict[str, str]


class ProvenanceAdapter(ApiModel):
    adapter_id: str
    adapter_version: str
    engine: str
    engine_version: str
    implementation_digest: str | None


class ProvenanceDefinition(ApiModel):
    identifier: str
    version: str
    semantic_digest: SemanticDigestView


class ProvenanceView(ApiModel):
    execution: ProvenanceExecution
    source_documents: dict[str, str]
    definitions: dict[str, ProvenanceDefinition]
    execution_fingerprint: str
    input_manifest_digest: str
    preflight_request_digest: str | None
    adapter: ProvenanceAdapter
    trajectory_sha256: str | None
    canonical: dict[str, str]
    derivation_implementation: dict[str, str]
    claim: str


class VerificationCheckView(ApiModel):
    check_id: str
    category: str
    label: str
    method: str
    unit: str
    value: float | None
    tolerance: float | None
    status: str
    detail: str
    version: str = "1.0.0"
    applicability: str = "one synthetic squat run; canonical knee-flexion slice"
    capability: str = "forward_dynamics"


class MetricView(ApiModel):
    metric_id: str
    quantity_id: str
    label: str
    description: str
    aggregation: str
    unit: str
    value: float | None
    operator: str | None
    threshold: float | None
    status: str


class AdapterCheckView(ApiModel):
    criterion_id: str
    group: str
    label: str
    unit: str
    bound: str
    rationale: str
    value: float | None
    status: str


class CanonicalTraceSample(ApiModel):
    t: float
    value: float


class CanonicalTraceView(ApiModel):
    quantity_id: str
    quantity_version: str
    label: str
    description: str
    unit: str
    frame_id: str
    sign_convention: str
    sampling_kind: str
    time_basis: str
    transform: str
    source: str
    rows: int
    series_sha256: str
    catalogue_schema: str
    native_samples_sha256: str
    claim: str
    limitations: tuple[str, ...]
    samples: tuple[CanonicalTraceSample, ...]


class RunEvidenceResponse(ApiModel):
    run_id: str
    status: Literal["verified", "failed", "rejected", "incomplete"]
    reasons: tuple[str, ...]
    execution: BundleVerification
    derived: BundleVerification
    run_record: dict[str, Any]
    provenance: dict[str, Any]
    verification: tuple[VerificationCheckView, ...]
    assessment: dict[str, Any]
    canonical_trace: CanonicalTraceView | None = None


class OutcomeCounts(ApiModel):
    pass_count: int = Field(0, serialization_alias="pass")
    fail: int = 0
    not_evaluated: int = 0
    reported: int = 0


class RunProgressResponse(ApiModel):
    run_id: str
    study_id: str
    case_id: str
    configuration: dict[str, float]
    state: str
    active: bool
    lifecycle: tuple[str, ...]
    refusals: tuple[tuple[str, str], ...] = ()
    message: str = ""
    execution_evidence_digest: str | None = None
    derived_evidence_digest: str | None = None
    derived_outcome: str | None = None
    elapsed_s: float = 0.0


class RunEntry(ApiModel):
    run_id: str
    status: str
    reasons: tuple[str, ...]
    case_id: str | None
    configuration: dict[str, float]
    progress: RunProgressResponse | None
    execution_evidence_digest: str | None
    derived_evidence_digest: str | None
    trajectory_sha256: str | None
    completed: bool | None
    timestep_s: float | None
    duration_s: float | None
    frame_count: int | None
    checks: OutcomeCounts
    metrics: OutcomeCounts
    verification: OutcomeCounts


class RunListResponse(ApiModel):
    runs: tuple[RunEntry, ...]


def _bundle_view(result: VerificationResult | None) -> BundleVerification:
    if result is None:
        return BundleVerification(valid=False, defects=("the bundle was not read",), files=())
    bundle = result.bundle
    if bundle is None:
        return BundleVerification(
            valid=False,
            defects=tuple(str(defect)[:240] for defect in result.defects),
            files=(),
        )
    return BundleVerification(
        valid=result.is_valid,
        defects=tuple(str(defect)[:240] for defect in result.defects),
        run_id=str(bundle.run_id),
        outcome=bundle.manifest.outcome.value,
        evidence_digest=bundle.evidence_digest.hex,
        files=tuple(
            BundleFile(
                path=str(entry.relative_path),
                sha256=str(entry.sha256),
                size_bytes=int(entry.size_bytes),
            )
            for entry in bundle.manifest.files
        ),
    )


def _definition(value: object) -> ProvenanceDefinition | None:
    if not isinstance(value, Mapping):
        return None
    identifier = value.get("identifier")
    version = value.get("version")
    semantic = value.get("semantic_digest")
    if (
        not isinstance(identifier, str)
        or not isinstance(version, str)
        or not isinstance(semantic, Mapping)
    ):
        return None
    digest = semantic.get("hex")
    if not isinstance(digest, str) or len(digest) != 64:
        return None
    return ProvenanceDefinition(
        identifier=identifier,
        version=version,
        semantic_digest=SemanticDigestView(algorithm="sha256", hex=digest),
    )


def _string_map(value: object) -> dict[str, str] | None:
    if not isinstance(value, Mapping):
        return None
    result: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            return None
        result[key] = item
    return result


def _provenance(value: Mapping[str, Any]) -> ProvenanceView | None:
    if not value:
        return None
    execution = value.get("execution")
    adapter = value.get("adapter")
    definitions_raw = value.get("definitions")
    if (
        not isinstance(execution, Mapping)
        or not isinstance(adapter, Mapping)
        or not isinstance(definitions_raw, Mapping)
    ):
        return None
    native = _string_map(execution.get("native"))
    definitions: dict[str, ProvenanceDefinition] = {}
    for key, item in definitions_raw.items():
        if not isinstance(key, str):
            return None
        parsed = _definition(item)
        if parsed is None:
            return None
        definitions[key] = parsed
    source_documents = _string_map(value.get("source_documents"))
    canonical = _string_map(value.get("canonical"))
    derivation = _string_map(value.get("derivation_implementation"))
    if native is None or source_documents is None or canonical is None or derivation is None:
        return None
    request_digest = value.get("preflight_request_digest")
    trajectory = value.get("trajectory_sha256")
    if request_digest is not None and not isinstance(request_digest, str):
        return None
    if trajectory is not None and not isinstance(trajectory, str):
        return None
    required_strings = {
        "run_id": execution.get("run_id"),
        "evidence_digest": execution.get("evidence_digest"),
        "outcome": execution.get("outcome"),
        "execution_fingerprint": value.get("execution_fingerprint"),
        "input_manifest_digest": value.get("input_manifest_digest"),
        "adapter_id": adapter.get("adapter_id"),
        "adapter_version": adapter.get("adapter_version"),
        "engine": adapter.get("engine"),
        "engine_version": adapter.get("engine_version"),
        "claim": value.get("claim"),
    }
    if not all(isinstance(item, str) for item in required_strings.values()):
        return None
    implementation = adapter.get("implementation_digest")
    if implementation is not None and not isinstance(implementation, str):
        return None
    return ProvenanceView(
        execution=ProvenanceExecution(
            run_id=str(required_strings["run_id"]),
            evidence_digest=str(required_strings["evidence_digest"]),
            outcome=str(required_strings["outcome"]),
            native=native,
        ),
        source_documents=source_documents,
        definitions=definitions,
        execution_fingerprint=str(required_strings["execution_fingerprint"]),
        input_manifest_digest=str(required_strings["input_manifest_digest"]),
        preflight_request_digest=request_digest,
        adapter=ProvenanceAdapter(
            adapter_id=str(required_strings["adapter_id"]),
            adapter_version=str(required_strings["adapter_version"]),
            engine=str(required_strings["engine"]),
            engine_version=str(required_strings["engine_version"]),
            implementation_digest=implementation,
        ),
        trajectory_sha256=trajectory,
        canonical=canonical,
        derivation_implementation=derivation,
        claim=str(required_strings["claim"]),
    )


def _configuration(run_record: Mapping[str, Any]) -> tuple[str | None, dict[str, float]]:
    factor_case = run_record.get("factor_case")
    if not isinstance(factor_case, Mapping):
        return None, {}
    case_id = factor_case.get("case_id")
    values = factor_case.get("values")
    configuration: dict[str, float] = {}
    if isinstance(values, Mapping):
        for key, value in values.items():
            if not isinstance(key, str):
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            number = float(value)
            if math.isfinite(number):
                configuration[key] = number
    resolved_case = case_id if isinstance(case_id, str) and case_id else None
    return resolved_case, configuration


def _verification_views(read: RunRead) -> tuple[VerificationCheckView, ...]:
    views: list[VerificationCheckView] = []
    for item in read.verification:
        try:
            views.append(
                VerificationCheckView(
                    check_id=str(item["check_id"]),
                    category=str(item["category"]),
                    label=str(item["label"]),
                    method=str(item["method"]),
                    unit=str(item["unit"]),
                    value=None if item.get("value") is None else float(item["value"]),
                    tolerance=None if item.get("tolerance") is None else float(item["tolerance"]),
                    status=str(item["status"]),
                    detail=str(item.get("detail", "")),
                    version=str(item.get("version", "1.0.0")),
                    applicability=str(
                        item.get(
                            "applicability",
                            "one synthetic squat run; canonical knee-flexion slice",
                        )
                    ),
                    capability=str(item.get("capability", "forward_dynamics")),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return tuple(views)


def _metric_views(read: RunRead) -> tuple[MetricView, ...]:
    metrics = read.assessment.get("metrics")
    if not isinstance(metrics, list):
        return ()
    views: list[MetricView] = []
    for item in metrics:
        if not isinstance(item, Mapping):
            continue
        try:
            views.append(
                MetricView(
                    metric_id=str(item["metric_id"]),
                    quantity_id=str(item["quantity_id"]),
                    label=str(item["label"]),
                    description=str(item["description"]),
                    aggregation=str(item["aggregation"]),
                    unit=str(item["unit"]),
                    value=None if item.get("value") is None else float(item["value"]),
                    operator=None if item.get("operator") is None else str(item["operator"]),
                    threshold=None if item.get("threshold") is None else float(item["threshold"]),
                    status=str(item["status"]),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return tuple(views)


def _adapter_check_views(read: RunRead) -> tuple[AdapterCheckView, ...]:
    checks = read.assessment.get("adapter_checks")
    if not isinstance(checks, list):
        return ()
    views: list[AdapterCheckView] = []
    for item in checks:
        if not isinstance(item, Mapping):
            continue
        try:
            value = item.get("value")
            number = None if value is None else float(value)
            views.append(
                AdapterCheckView(
                    criterion_id=str(item["criterion_id"]),
                    group=str(item["group"]),
                    label=str(item["label"]),
                    unit=str(item["unit"]),
                    bound=str(item["bound"]),
                    rationale=str(item["rationale"]),
                    value=number,
                    status=str(item["status"]),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return tuple(views)


def _canonical_trace(read: RunRead) -> CanonicalTraceView | None:
    if read.series is None or not read.catalogue or len(read.series.columns) != 1:
        return None
    quantity = read.catalogue.get("quantity")
    mapping = read.catalogue.get("mapping")
    canonical = read.provenance.get("canonical")
    if (
        not isinstance(quantity, Mapping)
        or not isinstance(mapping, Mapping)
        or not isinstance(canonical, Mapping)
    ):
        return None
    series_sha = canonical.get("canonical/series.parquet")
    if not isinstance(series_sha, str):
        return None
    column = read.series.columns[0]
    samples = tuple(
        CanonicalTraceSample(t=float(t), value=float(value))
        for t, value in zip(read.series.t, column.values, strict=True)
    )
    limitations = read.catalogue.get("limitations")
    return CanonicalTraceView(
        quantity_id=str(mapping.get("quantity_id", column.quantity_id)),
        quantity_version=str(mapping.get("quantity_version", column.quantity_version)),
        label=str(quantity.get("label", "")),
        description=str(quantity.get("description", "")),
        unit=str(mapping.get("unit", column.unit)),
        frame_id=str(mapping.get("frame_id", column.frame_id)),
        sign_convention=str(mapping.get("sign_convention", column.sign_convention)),
        sampling_kind=str(mapping.get("sampling_kind", column.sampling_kind)),
        time_basis=str(mapping.get("time_basis", column.time_basis)),
        transform=str(mapping.get("transform", column.transform)),
        source=str(mapping.get("source", column.source)),
        rows=len(read.series.t),
        series_sha256=series_sha,
        catalogue_schema=str(read.catalogue.get("schema", "")),
        native_samples_sha256=str(read.catalogue.get("native_samples_sha256", "")),
        claim=str(read.catalogue.get("claim", "")),
        limitations=tuple(str(item) for item in limitations)
        if isinstance(limitations, list)
        else (),
        samples=samples,
    )


def _workspace(registry: RegisteredWorkspace, workspace_id: str) -> Any:
    try:
        return registry.registration(workspace_id).workspace
    except WorkspaceNotFoundError:
        raise HTTPException(status_code=404, detail=WORKSPACE_NOT_FOUND) from None


def _evidence_response(read: RunRead) -> RunEvidenceResponse:
    provenance = _provenance(read.provenance)
    return RunEvidenceResponse(
        run_id=read.run_id,
        status=read.status,
        reasons=tuple(read.reasons),
        execution=_bundle_view(read.execution),
        derived=_bundle_view(read.derived),
        run_record=dict(read.run_record),
        provenance={} if provenance is None else provenance.model_dump(mode="json"),
        verification=_verification_views(read),
        assessment=dict(read.assessment),
        canonical_trace=_canonical_trace(read) if read.status == "verified" else None,
    )


def _count_statuses(items: tuple[Any, ...]) -> OutcomeCounts:
    counts = {"pass_count": 0, "fail": 0, "not_evaluated": 0, "reported": 0}
    for item in items:
        status = getattr(item, "status", "")
        if status == "pass":
            counts["pass_count"] += 1
        elif status == "fail":
            counts["fail"] += 1
        elif status == "reported":
            counts["reported"] += 1
        else:
            counts["not_evaluated"] += 1
    return OutcomeCounts(**counts)


def _run_entry(read: RunRead) -> RunEntry:
    case_id, configuration = _configuration(read.run_record)
    execution_digest = (
        read.execution.bundle.evidence_digest.hex
        if read.execution is not None and read.execution.bundle is not None
        else None
    )
    derived_digest = (
        read.derived.bundle.evidence_digest.hex
        if read.derived is not None and read.derived.bundle is not None
        else None
    )
    trajectory = read.provenance.get("trajectory_sha256")
    trajectory_digest = trajectory if isinstance(trajectory, str) else None
    completed_value = read.run_record.get("completed")
    completed = completed_value if isinstance(completed_value, bool) else None
    timestep_value = read.run_record.get("timestep_s")
    timestep = (
        float(timestep_value)
        if isinstance(timestep_value, (int, float)) and not isinstance(timestep_value, bool)
        else None
    )
    duration_value = read.run_record.get("duration_s")
    duration = (
        float(duration_value)
        if isinstance(duration_value, (int, float)) and not isinstance(duration_value, bool)
        else None
    )
    frames_value = read.run_record.get("frame_count")
    frames = frames_value if isinstance(frames_value, int) and frames_value >= 0 else None
    verification = _verification_views(read)
    metrics = _metric_views(read)
    adapter_checks = _adapter_check_views(read)
    return RunEntry(
        run_id=read.run_id,
        status=read.status,
        reasons=tuple(read.reasons),
        case_id=case_id,
        configuration=configuration,
        progress=None,
        execution_evidence_digest=execution_digest,
        derived_evidence_digest=derived_digest,
        trajectory_sha256=trajectory_digest,
        completed=completed,
        timestep_s=timestep,
        duration_s=duration,
        frame_count=frames,
        checks=_count_statuses(adapter_checks),
        metrics=_count_statuses(metrics),
        verification=_count_statuses(verification),
    )


@run_router.get(
    "/workspaces/{workspace_id}/runs",
    response_model=RunListResponse,
    responses=_RESPONSES,
)
def list_runs_route(
    workspace_id: str,
    registry: RegisteredWorkspace,
    response: Response,
) -> RunListResponse:
    """Every sealed execution run of this workspace, each re-verified on read."""
    response.headers["Cache-Control"] = "no-store"
    workspace = _workspace(registry, workspace_id)
    entries = tuple(
        _run_entry(read_run(workspace, run_id, with_series=False))
        for run_id in list_run_ids(workspace)
    )
    return RunListResponse(runs=entries)


@run_router.get(
    "/workspaces/{workspace_id}/runs/{run_id}/evidence",
    response_model=RunEvidenceResponse,
    responses=_RESPONSES,
)
def read_run_evidence_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    response: Response,
) -> RunEvidenceResponse:
    """Re-verify the execution and derived seals and return the scientific evidence model."""
    response.headers["Cache-Control"] = "no-store"
    workspace = _workspace(registry, workspace_id)
    return _evidence_response(read_run(workspace, run_id))
