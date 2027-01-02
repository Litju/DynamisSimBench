"""Workspace study and run routes: catalogue, preflight, execute, cancel and read.

The API is an adapter: it never imports the layers that plan, execute, seal, normalize or
evaluate. The composition root hands the application a run service, and these routes hand it
the workspace their registry holds and return what it answers. Every sealed run read is
re-verified on every request; a run that does not verify is answered with its reasons, never
as data. Without a service these routes answer 503.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Final, Literal, Protocol

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field

from dynamisbench.api.errors import ErrorResponse, refusal_responses
from dynamisbench.api.laboratory import LaboratoryModelResponse, LaboratoryRecordingResponse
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

    def catalogue(self, workspace: object) -> dict[str, Any]: ...

    def experiment(self, workspace: object, body: Mapping[str, Any]) -> dict[str, Any]: ...

    def preflight(self, workspace: object, body: Mapping[str, Any]) -> dict[str, Any]: ...

    def start(self, workspace: object, body: Mapping[str, Any]) -> dict[str, Any]: ...

    def cancel(self, workspace: object, run_id: str) -> dict[str, Any]: ...

    def progress(self, workspace: object, run_id: str) -> dict[str, Any] | None: ...

    def runs(self, workspace: object) -> dict[str, Any]: ...

    def evidence(self, workspace: object, run_id: str) -> dict[str, Any]: ...

    def opensim_view(self, workspace: object, run_id: str) -> dict[str, Any]: ...

    def inverse_dynamics_view(self, workspace: object, run_id: str) -> dict[str, Any]: ...

    def musculoskeletal_view(self, workspace: object, run_id: str) -> dict[str, Any]: ...

    def optimal_control_view(self, workspace: object, run_id: str) -> dict[str, Any]: ...

    def solver_outcome(self, workspace: object, run_id: str) -> dict[str, Any]: ...

    def recording(self, workspace: object, run_id: str) -> dict[str, Any]: ...

    def model(self, workspace: object, run_id: str) -> dict[str, Any]: ...

    def frames(
        self, workspace: object, run_id: str, group: str
    ) -> list[tuple[str, list[float]]]: ...

    def close(self) -> None: ...


class RunConfigurationRequest(ApiModel):
    study_id: str
    case_id: str = "custom"
    values: dict[str, float] = Field(default_factory=dict)


class ExperimentCommand(ApiModel):
    action: Literal["preview", "start", "status", "retry", "cancel"]
    study_id: str = Field(default="", max_length=128)
    axes: list[Annotated[str, Field(max_length=4096)]] = Field(default_factory=list, max_length=16)
    digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    ordinal: int | None = Field(default=None, ge=0, lt=128, strict=True)
    attempt: int | None = Field(default=None, ge=1, le=8, strict=True)


class SnapshotDocument(ApiModel):
    kind: str
    identifier: str
    version: str
    semantic_digest: str
    canonical_json: str


class ExperimentAttempt(ApiModel):
    state: str
    run_id: str | None
    reason: str


class ExperimentInstance(ApiModel):
    ordinal: int
    case_id: str
    replicate: int
    seed: str
    environment: str
    fingerprint: str
    values: dict[str, float]
    units: dict[str, str]
    quantities: dict[str, str]
    exclusion: str
    attempts: tuple[ExperimentAttempt, ...]


class ExperimentView(ApiModel):
    digest: str
    documents: tuple[SnapshotDocument, ...]
    cases: int
    replicates: int
    instances: tuple[ExperimentInstance, ...]


class CatalogueFactor(ApiModel):
    factor_id: str
    label: str
    quantity_id: str
    unit: str
    lower: float
    upper: float
    nominal: float
    display: Literal["degree", "millisecond", "newton-metre", "second", "unitless"]
    choices: tuple[float, ...]


class CatalogueRealization(ApiModel):
    identifier: str
    version: str
    label: str


class CatalogueStudy(ApiModel):
    study_id: str
    version: str
    label: str
    research_question: str
    realization: CatalogueRealization
    platform: str
    environment: str
    executable: bool
    reason: str
    factors: tuple[CatalogueFactor, ...]
    presets: dict[str, dict[str, float]]
    limitations: tuple[str, ...]
    problem: dict[str, Any] | None = None


class StudyCatalogueResponse(ApiModel):
    studies: tuple[CatalogueStudy, ...]
    invalid_documents: int


class RunRefusal(ApiModel):
    code: str
    message: str


class DefinitionIdentity(ApiModel):
    identifier: str
    version: str
    semantic_digest: str


class AdapterIdentity(ApiModel):
    adapter_id: str
    adapter_version: str
    implementation_digest: str | None
    engine: str | None
    engine_version: str | None
    python_version: str | None
    platform: str | None
    dependency_closure_digest: str | None


class PreflightResponse(ApiModel):
    decision: Literal["ready", "refused"]
    refusals: tuple[RunRefusal, ...]
    request_digest: str | None
    execution_fingerprint: str
    study: DefinitionIdentity
    definitions: dict[str, DefinitionIdentity]
    configuration: dict[str, float]
    adapter: AdapterIdentity
    timeout_seconds: float


class SolverProgressView(ApiModel):
    level: int
    levels: int
    mesh_intervals: int
    max_iterations: int
    iteration: int
    objective: float | None
    inf_pr: float | None
    inf_du: float | None


class SolverOutcomeView(ApiModel):
    outcome: Literal["infeasible", "iteration_limit", "not_converged", "gate_failed"]
    solver_status: str
    level: int
    levels: int
    mesh_intervals: int
    max_iterations: int
    iterations: int
    constraint_violation: float | None
    rejected_objective: float | None
    reason: str


class RunProgressResponse(ApiModel):
    run_id: str
    study_id: str
    case_id: str
    configuration: dict[str, float]
    realization_id: str | None = None
    state: str
    active: bool
    lifecycle: tuple[str, ...]
    refusals: tuple[RunRefusal, ...] = ()
    message: str = ""
    execution_evidence_digest: str | None = None
    derived_evidence_digest: str | None = None
    derived_outcome: str | None = None
    solver: SolverProgressView | None = None
    solver_outcome: SolverOutcomeView | None = None
    elapsed_s: float = 0.0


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


class RunEntry(ApiModel):
    run_id: str
    status: str
    reasons: tuple[str, ...]
    study_id: str | None = None
    case_id: str | None
    configuration: dict[str, float]
    realization_id: str | None = None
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


class OpenSimSeries(ApiModel):
    name: str
    values: tuple[float, ...]


class OpenSimChannel(ApiModel):
    quantity_id: str
    quantity_version: str
    label: str
    description: str
    unit: str
    frame_id: str
    sign_convention: str
    transform: str
    source: str
    values: tuple[float, ...]


class OpenSimRunResponse(ApiModel):
    run_id: str
    status: Literal["verified"]
    rows: int
    sample_period_s: float
    duration_s: float
    claim: str
    limitations: tuple[str, ...]
    execution_evidence_digest: str | None
    derived_evidence_digest: str | None
    trajectory_sha256: str
    configuration: dict[str, float]
    model: dict[str, Any]
    scaling: dict[str, Any]
    ik: dict[str, Any]
    channels: tuple[OpenSimChannel, ...]
    series: tuple[OpenSimSeries, ...]


class OpenSimInverseDynamicsRunResponse(ApiModel):
    run_id: str
    status: Literal["verified"]
    rows: int
    sample_period_s: float
    duration_s: float
    claim: str
    limitations: tuple[str, ...]
    execution_evidence_digest: str | None
    derived_evidence_digest: str | None
    trajectory_sha256: str
    configuration: dict[str, float]
    model: dict[str, Any]
    kinematics: dict[str, Any]
    external_loads: dict[str, Any]
    differentiation: dict[str, Any]
    calibration: dict[str, Any]
    solver: dict[str, Any]
    summary: dict[str, float]
    channels: tuple[OpenSimChannel, ...]
    series: tuple[OpenSimSeries, ...]


class OpenSimMusculoskeletalRunResponse(ApiModel):
    run_id: str
    status: Literal["verified"]
    rows: int
    sample_period_s: float
    duration_s: float
    claim: str
    limitations: tuple[str, ...]
    execution_evidence_digest: str | None
    derived_evidence_digest: str | None
    trajectory_sha256: str
    configuration: dict[str, float]
    model: dict[str, Any]
    kinematics: dict[str, Any]
    external_loads: dict[str, Any]
    differentiation: dict[str, Any]
    calibration: dict[str, Any]
    methods: dict[str, Any]
    recruitment: dict[str, Any]
    summary: dict[str, float]
    channels: tuple[OpenSimChannel, ...]
    series: tuple[OpenSimSeries, ...]


class OpenSimOptimalControlRunResponse(ApiModel):
    run_id: str
    status: Literal["verified"]
    rows: int
    sample_period_s: float
    duration_s: float
    finest_mesh_intervals: int
    task: str
    task_statement: str
    problem: dict[str, Any]
    claim: str
    limitations: tuple[str, ...]
    execution_evidence_digest: str | None
    derived_evidence_digest: str | None
    trajectory_sha256: str
    configuration: dict[str, float]
    model: dict[str, Any]
    methods: dict[str, Any]
    solver: dict[str, Any]
    initial_guess: dict[str, Any]
    levels: tuple[dict[str, Any], ...]
    oracle: dict[str, Any]
    control_comparison: tuple[dict[str, Any], ...]
    gates: tuple[dict[str, Any], ...]
    progress_mode: str
    summary: dict[str, float]
    channels: tuple[OpenSimChannel, ...]
    series: tuple[OpenSimSeries, ...]
    verification: tuple[VerificationCheckView, ...]


class SolverOutcomeResponse(ApiModel):
    run_id: str
    status: Literal["failed"]
    execution_evidence_digest: str | None
    outcome: Literal["infeasible", "iteration_limit", "not_converged", "gate_failed"]
    solver_status: str
    level: int
    levels: int
    mesh_intervals: int
    max_iterations: int
    iterations: int
    constraint_violation: float | None
    rejected_objective: float | None
    reason: str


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
        409: {"model": ErrorResponse, "description": "The workflow refused the request."},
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


@run_router.post(
    "/workspaces/{workspace_id}/experiments",
    response_model=ExperimentView,
    responses=_RESPONSES,
)
def experiment_route(
    workspace_id: str,
    body: ExperimentCommand,
    registry: RegisteredWorkspace,
    request: Request,
    response: Response,
) -> ExperimentView:
    response.headers["Cache-Control"] = "no-store"
    space = _workspace(registry, workspace_id)
    result = _call(_service(request).experiment, space, body.model_dump())
    return ExperimentView(**result)


@run_router.get(
    "/workspaces/{workspace_id}/studies",
    response_model=StudyCatalogueResponse,
    responses=_RESPONSES,
)
def read_study_catalogue(
    workspace_id: str,
    registry: RegisteredWorkspace,
    request: Request,
) -> StudyCatalogueResponse:
    """The workspace's studies, whether each can run on this host, and its configuration."""
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    return StudyCatalogueResponse(**_call(service.catalogue, workspace))


@run_router.post(
    "/workspaces/{workspace_id}/runs/preflight",
    response_model=PreflightResponse,
    responses=_RESPONSES,
)
def preflight_run_route(
    workspace_id: str,
    body: RunConfigurationRequest,
    registry: RegisteredWorkspace,
    request: Request,
) -> PreflightResponse:
    """Plan one configuration and ask the execution boundary's preflight; starts nothing."""
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    result = _call(service.preflight, workspace, body.model_dump())
    return PreflightResponse(**result)


@run_router.post(
    "/workspaces/{workspace_id}/runs",
    response_model=RunProgressResponse,
    status_code=202,
    responses=_RESPONSES,
)
def start_run_route(
    workspace_id: str,
    body: RunConfigurationRequest,
    registry: RegisteredWorkspace,
    request: Request,
) -> RunProgressResponse:
    """Admit and start one run in the isolated worker; answers at once with its progress."""
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    return RunProgressResponse(**_call(service.start, workspace, body.model_dump()))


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
    "/workspaces/{workspace_id}/runs/{run_id}/progress",
    response_model=RunProgressResponse,
    responses=_RESPONSES,
)
def run_progress_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    request: Request,
) -> RunProgressResponse:
    """The progress of a run this session started."""
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    result = _call(service.progress, workspace, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="This session did not start that run.")
    return RunProgressResponse(**result)


@run_router.post(
    "/workspaces/{workspace_id}/runs/{run_id}/cancel",
    response_model=RunProgressResponse,
    responses=_RESPONSES,
)
def cancel_run_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    request: Request,
) -> RunProgressResponse:
    """Ask the supervisor to terminate the run's worker; the run is sealed as canceled."""
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    return RunProgressResponse(**_call(service.cancel, workspace, run_id))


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


@run_router.get(
    "/workspaces/{workspace_id}/runs/{run_id}/recording",
    response_model=LaboratoryRecordingResponse,
    responses=_RESPONSES,
)
def run_recording_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    request: Request,
) -> LaboratoryRecordingResponse:
    """A verified run as a laboratory recording (the packaged recordings' shape)."""
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    return LaboratoryRecordingResponse(**_call(service.recording, workspace, run_id))


@run_router.get(
    "/workspaces/{workspace_id}/runs/{run_id}/opensim",
    response_model=OpenSimRunResponse,
    responses=_RESPONSES,
)
def run_opensim_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    request: Request,
    response: Response,
) -> OpenSimRunResponse:
    """The verified OpenSim scaling/IK model, canonical channels and synchronized geometry."""
    response.headers["Cache-Control"] = "no-store"
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    return OpenSimRunResponse(**_call(service.opensim_view, workspace, run_id))


@run_router.get(
    "/workspaces/{workspace_id}/runs/{run_id}/inverse-dynamics",
    response_model=OpenSimInverseDynamicsRunResponse,
    responses=_RESPONSES,
)
def run_inverse_dynamics_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    request: Request,
    response: Response,
) -> OpenSimInverseDynamicsRunResponse:
    """The verified OpenSim inverse-dynamics model, inputs, canonical channels and samples."""
    response.headers["Cache-Control"] = "no-store"
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    return OpenSimInverseDynamicsRunResponse(
        **_call(service.inverse_dynamics_view, workspace, run_id)
    )


@run_router.get(
    "/workspaces/{workspace_id}/runs/{run_id}/musculoskeletal",
    response_model=OpenSimMusculoskeletalRunResponse,
    responses=_RESPONSES,
)
def run_musculoskeletal_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    request: Request,
    response: Response,
) -> OpenSimMusculoskeletalRunResponse:
    """The verified OpenSim musculoskeletal model, methods, canonical channels and samples."""
    response.headers["Cache-Control"] = "no-store"
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    return OpenSimMusculoskeletalRunResponse(
        **_call(service.musculoskeletal_view, workspace, run_id)
    )


@run_router.get(
    "/workspaces/{workspace_id}/runs/{run_id}/optimal-control",
    response_model=OpenSimOptimalControlRunResponse,
    responses=_RESPONSES,
)
def run_optimal_control_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    request: Request,
    response: Response,
) -> OpenSimOptimalControlRunResponse:
    """The verified OpenSim Moco optimal-control problem, gates, channels and samples."""
    response.headers["Cache-Control"] = "no-store"
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    return OpenSimOptimalControlRunResponse(
        **_call(service.optimal_control_view, workspace, run_id)
    )


@run_router.get(
    "/workspaces/{workspace_id}/runs/{run_id}/solver-outcome",
    response_model=SolverOutcomeResponse,
    responses=_RESPONSES,
)
def run_solver_outcome_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    request: Request,
    response: Response,
) -> SolverOutcomeResponse:
    """The sealed structured solver outcome of a failed run."""
    response.headers["Cache-Control"] = "no-store"
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    return SolverOutcomeResponse(**_call(service.solver_outcome, workspace, run_id))


@run_router.get(
    "/workspaces/{workspace_id}/runs/{run_id}/model",
    response_model=LaboratoryModelResponse,
    responses=_RESPONSES,
)
def run_model_route(
    workspace_id: str,
    run_id: str,
    registry: RegisteredWorkspace,
    request: Request,
) -> LaboratoryModelResponse:
    """The compiled model exactly as the run executed it."""
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    return LaboratoryModelResponse(**_call(service.model, workspace, run_id))


@run_router.get(
    "/workspaces/{workspace_id}/runs/{run_id}/frames/{group}",
    responses={
        200: {"content": {"application/vnd.apache.arrow.stream": {}}},
        **_RESPONSES,
    },
)
def run_frames_route(
    workspace_id: str,
    run_id: str,
    group: str,
    registry: RegisteredWorkspace,
    request: Request,
) -> Response:
    """One frame group of a verified run as an Arrow IPC stream (``t`` first)."""
    workspace = _workspace(registry, workspace_id)
    service = _service(request)
    columns = _call(service.frames, workspace, run_id, group)
    from dynamisbench.transport.arrow import (
        ARROW_IPC_STREAM_CONTENT_TYPE,
        encode_float_columns,
    )

    return Response(
        content=encode_float_columns(columns),
        media_type=ARROW_IPC_STREAM_CONTENT_TYPE,
    )
