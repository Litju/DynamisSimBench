"""Read-only run evidence routes for the RES-569 canonical slice.

The API is an adapter: it never imports the evidence or pipeline layers. The composition root
hands the application a run service, and these routes hand it the workspace their registry
holds and return what it answers. Every run read is re-verified from sealed evidence on every
request; a run whose seals, provenance chain or canonical series do not verify is answered as
*rejected* with its reasons, never as data. Without a service these routes answer 503.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, Literal, Protocol

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field

from dynamisbench.api.errors import ErrorResponse, refusal_responses
from dynamisbench.api.models import ApiModel
from dynamisbench.api.workspace_registry import WorkspaceNotFoundError
from dynamisbench.api.workspaces import RegisteredWorkspace

__all__ = ["RUN_SERVICE_ATTRIBUTE", "RunService", "run_router"]

RUN_SERVICE_ATTRIBUTE: Final = "run_service"
NO_RUN_SERVICE: Final = "Workspace runs are not available in this application session."
WORKSPACE_NOT_FOUND: Final = "The application has no open workspace with this identifier."
_MAX_MESSAGE: Final = 240

run_router = APIRouter()


class RunService(Protocol):
    """What the composition root provides; every method answers plain JSON-shaped values."""

    def runs(self, workspace: object) -> dict[str, Any]: ...

    def evidence(self, workspace: object, run_id: str) -> dict[str, Any]: ...

    def close(self) -> None: ...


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


def _service(request: Request) -> RunService:
    service = getattr(request.app.state, RUN_SERVICE_ATTRIBUTE, None)
    if service is None:
        raise HTTPException(status_code=503, detail=NO_RUN_SERVICE)
    return service  # type: ignore[no-any-return]


def _workspace(registry: Any, workspace_id: str) -> Any:
    try:
        return registry.registration(workspace_id).workspace
    except WorkspaceNotFoundError:
        raise HTTPException(status_code=404, detail=WORKSPACE_NOT_FOUND) from None


_STATUS_OF: Final = {"invalid": 422, "refused": 409, "rejected": 409, "not_found": 404}


def _call(function: Any, *arguments: Any) -> Any:
    """Call the service; its bounded refusals become HTTP failures with their message."""
    try:
        return function(*arguments)
    except Exception as error:  # noqa: BLE001 - the service's refusals carry a ``kind``
        kind = getattr(error, "kind", None)
        if kind in _STATUS_OF:
            message = str(error).strip() or "The request was refused."
            raise HTTPException(
                status_code=_STATUS_OF[kind], detail=message[:_MAX_MESSAGE]
            ) from None
        raise


_RESPONSES: Final = refusal_responses(
    {
        404: {"model": ErrorResponse, "description": "No such open workspace or run."},
        409: {"model": ErrorResponse, "description": "The request was refused."},
        503: {"model": ErrorResponse, "description": NO_RUN_SERVICE},
    }
)


def _counts(value: Mapping[str, int]) -> OutcomeCounts:
    return OutcomeCounts(
        pass_count=value.get("pass", 0),
        fail=value.get("fail", 0),
        not_evaluated=value.get("not_evaluated", 0),
        reported=value.get("reported", 0),
    )


def _entry(value: Mapping[str, Any]) -> RunEntry:
    payload = dict(value)
    payload["checks"] = _counts(value["checks"])
    payload["metrics"] = _counts(value["metrics"])
    payload["verification"] = _counts(value["verification"])
    return RunEntry(**payload)


@run_router.get(
    "/workspaces/{workspace_id}/runs",
    response_model=RunListResponse,
    responses=_RESPONSES,
)
def list_runs_route(
    workspace_id: str,
    registry: RegisteredWorkspace,
    request: Request,
    response: Response,
) -> RunListResponse:
    """Every sealed execution run of this workspace, re-verified on read."""
    response.headers["Cache-Control"] = "no-store"
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    result = _call(service.runs, workspace)
    return RunListResponse(runs=tuple(_entry(item) for item in result["runs"]))


@run_router.get(
    "/workspaces/{workspace_id}/runs/{run_id}/evidence",
    response_model=RunEvidenceResponse,
    responses=_RESPONSES,
)
def read_run_evidence_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    request: Request,
    response: Response,
) -> RunEvidenceResponse:
    """Re-verify the execution and derived seals and return the scientific evidence model."""
    response.headers["Cache-Control"] = "no-store"
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    result = _call(service.evidence, workspace, run_id)
    return RunEvidenceResponse(**result)
