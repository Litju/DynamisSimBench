"""The researcher workflow: catalogue, configure, preflight, execute, seal, derive, read.

One :class:`RunCoordinator` per application session. It owns no scientific state of its own:
plans are compiled from the workspace's validated authority on every call, admission is the
execution boundary's preflight, the only process it causes to start is the isolated worker the
supervisor launches through the protected route, and every result it reports is read back from
sealed evidence. Its memory holds only the *progress* of runs this session started, which is
operator information and is lost — correctly — when the session ends; the sealed bundles are not.

Only one run executes at a time in a session: a worker occupies a CPU for its whole duration
and a second start is refused with a reason rather than queued silently.
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from dynamisbench.adapters.mujoco.squat import case, pins
from dynamisbench.domain.spec import (
    BenchmarkRelease,
    EnvironmentDefinition,
    RealizationDefinition,
    ScenarioDefinition,
    StudyDefinition,
    SUTDefinition,
)
from dynamisbench.evidence import parse_run_id
from dynamisbench.execution import (
    PreflightDecision,
    PreflightRefusedError,
    RunLifecycleState,
    execute_preflighted,
    preflight_run,
    prepare_execution_inputs,
)
from dynamisbench.execution.native_descriptors import SQUAT_DESCRIPTOR, SQUAT_POLICY
from dynamisbench.execution.native_harvest import NativeHarvestRequest
from dynamisbench.execution.protected_launch import (
    ProtectedExecutionRoute,
    ProtectedLaunchError,
    ProtectedRun,
    prepare_protected_route,
)
from dynamisbench.execution.protected_squat_profile import (
    build_protected_squat_profile,
    pin_experiment_configuration,
)
from dynamisbench.execution.solver_progress import (
    SolverOutcome,
    SolverProgress,
    parse_solver_line,
)
from dynamisbench.identity import semantic_sha256
from dynamisbench.materialization import MaterializationError
from dynamisbench.pipeline import (
    opensim,
    opensim_inverse_dynamics,
    opensim_musculoskeletal,
    opensim_optimal_control,
    squat,
)
from dynamisbench.pipeline.authority import WorkspaceAuthority, load_workspace_authority
from dynamisbench.pipeline.derivation import DerivationError, derive_run
from dynamisbench.pipeline.environments import EnvironmentSelection, WorkerEnvironments
from dynamisbench.pipeline.reading import read_run
from dynamisbench.planning import FactorCase, PlanningContext, plan_study
from dynamisbench.planning.errors import PlanningError
from dynamisbench.planning.plan import PlannedRun, StudyPlan
from dynamisbench.workspace import PersistenceClass, Workspace

__all__ = ["PipelineError", "PreparedRun", "RunCoordinator", "RunProgress"]

_ACTIVE: Final = frozenset(
    {"planning", "preflight", "starting", "running", "canceling", "sealing", "deriving"}
)


class PipelineError(Exception):
    """A run request cannot be prepared: bounded, operator-readable, no path."""


class RunBusyError(PipelineError):
    """The worker is in use. A queued attempt can wait without consuming a retry."""


@dataclass(slots=True)
class RunProgress:
    """The operator-visible progress of one run this session started."""

    run_id: str
    workspace_key: str
    study_id: str
    case_id: str
    configuration: dict[str, float]
    realization_id: str | None = None
    state: str = "planning"
    lifecycle: list[str] = field(default_factory=list)
    refusals: list[dict[str, str]] = field(default_factory=list)
    message: str = ""
    execution_digest: str | None = None
    derived_digest: str | None = None
    derived_outcome: str | None = None
    solver: SolverProgress | None = None
    solver_outcome: SolverOutcome | None = None
    started: float = field(default_factory=time.monotonic)
    finished: float | None = None
    cancel: threading.Event = field(default_factory=threading.Event)

    def as_json_object(self) -> dict[str, Any]:
        end = self.finished if self.finished is not None else time.monotonic()
        state = self.state
        if self.cancel.is_set() and state in _ACTIVE:
            state = "canceling"
        return {
            "run_id": self.run_id,
            "study_id": self.study_id,
            "case_id": self.case_id,
            "configuration": dict(self.configuration),
            "realization_id": self.realization_id,
            "state": state,
            "active": state in _ACTIVE,
            "lifecycle": list(self.lifecycle),
            "refusals": list(self.refusals),
            "message": self.message,
            "execution_evidence_digest": self.execution_digest,
            "derived_evidence_digest": self.derived_digest,
            "derived_outcome": self.derived_outcome,
            "solver": None if self.solver is None else self.solver.as_json_object(),
            "solver_outcome": (
                None if self.solver_outcome is None else self.solver_outcome.as_json_object()
            ),
            "elapsed_s": round(max(0.0, end - self.started), 3),
        }


def _solver_progress_observer(progress: RunProgress) -> Callable[[bytes], None]:
    """Map each valid solver line to the latest progress or the outcome on the run."""

    def observe(line: bytes) -> None:
        parsed = parse_solver_line(line)
        if isinstance(parsed, SolverProgress):
            progress.solver = parsed
        elif isinstance(parsed, SolverOutcome):
            progress.solver_outcome = parsed

    return observe


def _failed_execution_message(progress: RunProgress) -> str:
    outcome = progress.solver_outcome
    if outcome is not None:
        return (
            f"optimization unsuccessful: {outcome.outcome}; "
            "sealed as evidence of a failed execution"
        )
    return "sealed as evidence of a failed execution"


@dataclass(frozen=True, slots=True)
class PreparedRun:
    """A compiled, environment-selected run ready for preflight."""

    authority: WorkspaceAuthority
    study: StudyDefinition
    plan: StudyPlan
    planned_run: PlannedRun
    factor_case: FactorCase
    case_id: str
    configuration: dict[str, float]
    benchmark: BenchmarkRelease
    scenario: ScenarioDefinition
    realization: RealizationDefinition
    system_under_test: SUTDefinition
    environment: EnvironmentDefinition
    selection: EnvironmentSelection
    experiment: dict[str, Any] | None = None


def _workspace_key(workspace: Workspace) -> str:
    return f"{workspace.source_root}\n{workspace.evidence_root}"


def _find(items: Any, attribute: str, identifier: str, version: str) -> Any:
    for item in items:
        if str(getattr(item, attribute)) == identifier and item.version == version:
            return item
    return None


ROUTE_PREPARATION_MESSAGE: Final = (
    "preparing and measuring the isolated runtime for this configuration; this can take "
    "several minutes, and a cancellation takes effect when it ends"
)


def _scratch_root() -> Path | None:
    for name in (
        "DYNAMISBENCH_PROTECTED_SCRATCH_ROOT",
        "DYNAMISBENCH_RES555_B2_SCRATCH_ROOT",
    ):
        value = os.environ.get(name)
        if value:
            return Path(value)
    return None


def _adapter_for(identifier: str, version: str) -> Any | None:
    """The reviewed executable adapter for one realization identity, if any."""
    if squat.supports_realization(identifier, version):
        return squat
    if opensim.supports_realization(identifier, version):
        return opensim
    if opensim_inverse_dynamics.supports_realization(identifier, version):
        return opensim_inverse_dynamics
    if opensim_musculoskeletal.supports_realization(identifier, version):
        return opensim_musculoskeletal
    if opensim_optimal_control.supports_realization(identifier, version):
        return opensim_optimal_control
    return None


def _is_opensim_adapter(adapter: Any) -> bool:
    return (
        adapter is opensim
        or adapter is opensim_inverse_dynamics
        or adapter is opensim_musculoskeletal
        or adapter is opensim_optimal_control
    )


def _adapter_platform_tag(adapter: Any) -> str:
    if _is_opensim_adapter(adapter):
        return str(adapter.platform_tag())
    return str(pins.platform_tag())


def _adapter_environment_id(adapter: Any, platform: str) -> str:
    if _is_opensim_adapter(adapter):
        return str(adapter.environment_id_for(platform))
    return str(pins.environment_id_for(platform))


def _adapter_environment_version(adapter: Any) -> str:
    if _is_opensim_adapter(adapter):
        return str(adapter.ENVIRONMENT_VERSION)
    return str(pins.ENVIRONMENT_VERSION)


def _adapter_factor_domains(adapter: Any) -> tuple[Any, ...]:
    if _is_opensim_adapter(adapter):
        return tuple(adapter.FACTOR_DOMAINS)
    return pins.FACTOR_DOMAINS


def _adapter_configuration(adapter: Any, values: Mapping[str, float]) -> Any:
    try:
        if _is_opensim_adapter(adapter):
            return adapter.configuration_from_values(dict(values))
        return case.configuration_from_values(dict(values))
    except Exception as error:  # noqa: BLE001 - bounded operator refusal
        raise PipelineError(str(error)[:300]) from error


def _adapter_factor_case(adapter: Any, case_id: str, values: Mapping[str, float]) -> FactorCase:
    if _is_opensim_adapter(adapter):
        return adapter.factor_case(case_id, dict(values))
    return case.factor_case(case_id, dict(values))


class RunCoordinator:
    """The session's run workflow. Thread-safe; at most one run executes at a time."""

    def __init__(self, environments: WorkerEnvironments | None = None) -> None:
        self._environments = environments if environments is not None else WorkerEnvironments()
        self._lock = threading.RLock()
        self._runs: dict[str, RunProgress] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._route: ProtectedExecutionRoute | None = None
        self._route_key: str | None = None
        self._closed = False

    @property
    def environments(self) -> WorkerEnvironments:
        return self._environments

    # --- catalogue ------------------------------------------------------------------------

    def catalogue(self, workspace: Workspace) -> dict[str, Any]:
        """Studies of this workspace and whether each can run here, with its configuration."""
        authority = load_workspace_authority(workspace)
        studies: list[dict[str, Any]] = []
        for study in authority.studies:
            for reference in study.realizations:
                adapter = _adapter_for(str(reference.identifier), reference.version)
                supported = adapter is not None
                realization = _find(
                    authority.realizations,
                    "realization_id",
                    str(reference.identifier),
                    reference.version,
                )
                reason = ""
                platform = ""
                environment = ""
                if not supported:
                    reason = "no reviewed adapter executes this realization"
                elif realization is None:
                    reason = "the realization is not a valid document of this workspace"
                else:
                    try:
                        platform = _adapter_platform_tag(adapter)
                        environment = _adapter_environment_id(adapter, platform)
                    except Exception:  # noqa: BLE001 - an unsupported host is a refusal reason
                        reason = "this host is not a qualified execution platform"
                if (
                    not reason
                    and adapter is not None
                    and _find(
                        authority.environments,
                        "environment_id",
                        environment,
                        _adapter_environment_version(adapter),
                    )
                    is None
                ):
                    reason = "the host environment is not a valid document of this workspace"
                if (
                    not reason
                    and adapter is not None
                    and not self._environments.available(adapter.ADAPTER_ID)
                ):
                    reason = "the isolated worker environment is not provisioned on this host"
                studies.append(
                    {
                        "study_id": str(study.study_id),
                        "version": study.version,
                        "label": study.label,
                        "research_question": study.research_question,
                        "realization": {
                            "identifier": str(reference.identifier),
                            "version": reference.version,
                            "label": realization.label
                            if realization is not None
                            else str(reference.identifier),
                        },
                        "platform": platform,
                        "environment": environment,
                        "executable": reason == "",
                        "reason": reason,
                        "factors": adapter.catalogue_factors() if supported else [],
                        "presets": {
                            name: dict(values) for name, values in adapter.STUDY_PRESETS.items()
                        }
                        if supported
                        else {},
                        "limitations": list(adapter.LIMITATIONS) if supported else [],
                        "problem": (
                            opensim_optimal_control.pinned_problem_statement()
                            if adapter is opensim_optimal_control
                            else None
                        ),
                    }
                )
        return {"studies": studies, "invalid_documents": authority.invalid}

    # --- preparation and preflight ------------------------------------------------------

    def prepare(
        self,
        workspace: Workspace,
        study_id: str,
        case_id: str,
        values: Mapping[str, float],
        *,
        snapshot: StudyPlan | None = None,
        ordinal: int = 0,
        attempt: int = 1,
    ) -> PreparedRun:
        """Compile the study for one factor case and select this host's environment."""
        authority = load_workspace_authority(workspace)
        study = authority.study(study_id)
        if study is None:
            raise PipelineError(f"the workspace has no valid study {study_id!r}")
        instance = snapshot.runs[ordinal] if snapshot is not None else None
        if snapshot is not None and (
            sum(s.study_id == study_id for s in authority.studies) != 1
            or semantic_sha256(study) != snapshot.study.semantic_digest
        ):
            raise PipelineError("Study changed after preview. Recompile before execution.")
        if len(study.realizations) != 1:
            raise PipelineError("the study must name exactly one realization to be run here")
        reference = study.realizations[0]
        adapter = _adapter_for(str(reference.identifier), reference.version)
        if adapter is None:
            raise PipelineError("no reviewed adapter executes this study's realization")
        if snapshot is not None and adapter is not squat:
            raise PipelineError("study snapshots are admitted only for the squat realization")
        nominal = {domain.factor_id: domain.nominal for domain in _adapter_factor_domains(adapter)}
        unknown = sorted(set(values) - set(nominal))
        if unknown:
            raise PipelineError(f"unknown configuration factors: {unknown}")
        configuration = dict(nominal)
        for key, raw in values.items():
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise PipelineError(f"configuration factor {key!r} is not a finite number")
            number = float(raw)
            if not math.isfinite(number):
                raise PipelineError(f"configuration factor {key!r} is not a finite number")
            configuration[key] = number
        _adapter_configuration(adapter, configuration)
        factor_case = _adapter_factor_case(adapter, case_id, configuration)
        try:
            context = PlanningContext(
                benchmarks=authority.benchmarks,
                realizations=authority.realizations,
                systems_under_test=authority.systems_under_test,
                environments=authority.environments,
            )
            if instance is not None:
                benchmark_ref = context.resolve_benchmark(study.benchmarks[0])
                if (
                    benchmark_ref.reference.semantic_digest
                    != instance.spec.benchmark.semantic_digest
                ):
                    raise PipelineError(
                        "Benchmark changed after preview. Recompile before execution."
                    )
                # The study and benchmark fix the entire expansion cardinality.
                # Bound the single-case recompile even for a changed workspace.
                if (
                    len(benchmark_ref.definition.scenarios)
                    * len(study.environments)
                    * len(study.systems_under_test)
                    * study.replicates
                    * len(study.seeds)
                    > 128
                ):
                    raise PipelineError("Experiment expansion exceeds 128 instances.")
            plan = plan_study(study, context, factor_cases=(factor_case,))
        except (PlanningError, ValueError) as error:
            raise PipelineError(f"the study could not be planned: {str(error)[:300]}") from error
        try:
            platform = _adapter_platform_tag(adapter)
            environment_id = _adapter_environment_id(adapter, platform)
        except Exception as error:  # noqa: BLE001 - host refusal, bounded message
            raise PipelineError("this host is not a qualified execution platform") from error
        planned = [
            run for run in plan.runs if str(run.spec.environment.identifier) == environment_id
        ]
        if instance is not None:
            planned = [
                run
                for run in planned
                if run.fingerprint == instance.fingerprint
                and run.factor_case == instance.factor_case
                and run.replicate_index == instance.replicate_index
            ]
            if not planned:
                raise PipelineError("The execution inputs no longer match the preview.")
        if len(planned) != 1:
            raise PipelineError(
                f"the plan has {len(planned)} runs for this host's environment {environment_id!r}"
            )
        planned_run = planned[0]
        spec = planned_run.spec
        benchmark = _find(
            authority.benchmarks,
            "benchmark_id",
            str(spec.benchmark.identifier),
            spec.benchmark.version,
        )
        realization = _find(
            authority.realizations,
            "realization_id",
            str(spec.realization.identifier),
            spec.realization.version,
        )
        sut = _find(
            authority.systems_under_test,
            "sut_id",
            str(spec.system_under_test.identifier),
            spec.system_under_test.version,
        )
        environment = _find(
            authority.environments,
            "environment_id",
            str(spec.environment.identifier),
            spec.environment.version,
        )
        if benchmark is None or realization is None or sut is None or environment is None:
            raise PipelineError("the planned run names a definition the workspace does not hold")
        scenario = next(
            (
                item
                for item in benchmark.scenarios
                if str(item.scenario_id) == str(spec.scenario.identifier)
                and item.version == spec.scenario.version
            ),
            None,
        )
        if scenario is None:
            raise PipelineError("the planned scenario is not embedded in the benchmark release")
        if not self._environments.available(adapter.ADAPTER_ID):
            raise PipelineError("the isolated worker environment is not provisioned on this host")
        try:
            selection = self._environments.select(spec.environment, platform, adapter.ADAPTER_ID)
        except Exception as error:  # noqa: BLE001 - never echo a host path
            raise PipelineError(
                "the isolated worker environment could not be identified"
            ) from error
        return PreparedRun(
            authority=authority,
            study=study,
            plan=plan,
            planned_run=planned_run,
            factor_case=factor_case,
            case_id=case_id,
            configuration=configuration,
            benchmark=benchmark,
            scenario=scenario,
            realization=realization,
            system_under_test=sut,
            environment=environment,
            selection=selection,
            experiment={
                "plan_digest": semantic_sha256(snapshot).hex,
                "ordinal": ordinal,
                "replicate": planned_run.replicate_index,
                "attempt": attempt,
                "seed": str(planned_run.spec.seed),
            }
            if snapshot is not None
            else None,
        )

    def preflight(
        self, workspace: Workspace, study_id: str, case_id: str, values: Mapping[str, float]
    ) -> dict[str, Any]:
        """Read-only admission of one configuration: plan, environment and preflight report."""
        prepared = self.prepare(workspace, study_id, case_id, values)
        run_id = self._next_run_id(workspace, prepared, reserve=False)
        admission = preflight_run(
            run_id,
            prepared.planned_run,
            realization=prepared.realization,
            environment=prepared.environment,
            manifest=prepared.selection.manifest,
            workspace=workspace,
        )
        return self._preflight_object(prepared, admission.report)

    def _preflight_object(self, prepared: PreparedRun, report: Any) -> dict[str, Any]:
        identity = prepared.selection.identity
        adapter = prepared.selection.manifest.adapter
        spec = prepared.planned_run.spec
        closure = identity.get("dependency_closure")
        closure_digest = closure.get("digest") if isinstance(closure, Mapping) else None
        return {
            "decision": report.decision.value,
            "refusals": [
                {"code": item.code.value, "message": item.message[:240]} for item in report.refusals
            ],
            "request_digest": None if report.request_digest is None else report.request_digest.hex,
            "execution_fingerprint": prepared.planned_run.fingerprint.hex,
            "study": {
                "identifier": str(prepared.study.study_id),
                "version": prepared.study.version,
                "semantic_digest": semantic_sha256(prepared.study).hex,
            },
            "definitions": {
                name: {
                    "identifier": str(ref.identifier),
                    "version": ref.version,
                    "semantic_digest": ref.semantic_digest.hex,
                }
                for name, ref in (
                    ("benchmark", spec.benchmark),
                    ("scenario", spec.scenario),
                    ("realization", spec.realization),
                    ("system_under_test", spec.system_under_test),
                    ("environment", spec.environment),
                )
            },
            "configuration": prepared.configuration,
            "adapter": {
                "adapter_id": adapter.adapter_id,
                "adapter_version": adapter.adapter_version,
                "implementation_digest": adapter.implementation_digest,
                "engine": identity.get("engine"),
                "engine_version": identity.get("engine_version"),
                "python_version": identity.get("python_version"),
                "platform": identity.get("platform"),
                "dependency_closure_digest": closure_digest,
            },
            "timeout_seconds": prepared.selection.manifest.timeout_seconds,
        }

    # --- execution ----------------------------------------------------------------------

    def _next_run_id(self, workspace: Workspace, prepared: PreparedRun, *, reserve: bool) -> str:
        prefix = f"run-{prepared.planned_run.fingerprint.hex[:10]}"
        sealed = workspace.location(PersistenceClass.SEALED_EVIDENCE).path
        staging = workspace.location(PersistenceClass.STAGING).path
        with self._lock:
            for number in range(1, 1000):
                candidate = f"{prefix}-{number:03d}"
                taken = (
                    candidate in self._runs
                    or (sealed / candidate).exists()
                    or (staging / candidate).exists()
                    or (sealed / f"{candidate}-derived").exists()
                )
                if not taken:
                    if reserve:
                        self._runs[candidate] = RunProgress(
                            run_id=candidate,
                            workspace_key=_workspace_key(workspace),
                            study_id=str(prepared.study.study_id),
                            case_id=prepared.case_id,
                            configuration=dict(prepared.configuration),
                            realization_id=str(prepared.realization.realization_id),
                        )
                    return candidate
        raise PipelineError("this configuration has been run 999 times in this workspace")

    def start(
        self, workspace: Workspace, study_id: str, case_id: str, values: Mapping[str, float]
    ) -> dict[str, Any]:
        """Prepare, reserve a run id and execute on a background thread."""
        prepared = self.prepare(workspace, study_id, case_id, values)
        return self.start_prepared(workspace, prepared)

    def start_prepared(self, workspace: Workspace, prepared: PreparedRun) -> dict[str, Any]:
        """Reserve and start the exact prepared inputs checked by the caller."""
        with self._lock:
            if self._closed:
                raise PipelineError("the application is stopping; no run can start")
            if any(progress.state in _ACTIVE for progress in self._runs.values()):
                raise RunBusyError("a run is already executing in this session; wait or cancel it")
            run_id = self._next_run_id(workspace, prepared, reserve=True)
            progress = self._runs[run_id]
            thread = threading.Thread(
                target=self._execute,
                args=(workspace, prepared, progress),
                name=f"dynamisbench-run-{run_id}",
                daemon=True,
            )
            self._threads[run_id] = thread
            thread.start()
        return progress.as_json_object()

    def _route_for(self, prepared: PreparedRun) -> ProtectedExecutionRoute:
        identity = prepared.selection.identity
        adapter = _adapter_for(
            str(prepared.realization.realization_id), prepared.realization.version
        )
        if adapter is None:
            raise PipelineError("no reviewed adapter executes this study's realization")
        if _is_opensim_adapter(adapter):
            profile = adapter.build_profile(
                _adapter_platform_tag(adapter), identity=identity, values=prepared.configuration
            )
        else:
            profile = build_protected_squat_profile(
                pins.platform_tag(),
                adapter_implementation_digest=str(identity["implementation_digest"]),
                engine_version=str(identity["engine_version"]),
                python_version=str(identity["python_version"]),
            )
            if prepared.experiment:
                profile = pin_experiment_configuration(profile, prepared.configuration)
        key = profile.digest()
        with self._lock:
            if self._route is not None and self._route_key == key:
                return self._route
        route = prepare_protected_route(
            worker_python=self._environments.program_for(adapter.ADAPTER_ID),
            profile=profile,
            scratch_root=_scratch_root(),
        )
        with self._lock:
            previous = self._route
            self._route = route
            self._route_key = key
        if previous is not None:
            previous.close()
        return route

    def _execute(self, workspace: Workspace, prepared: PreparedRun, progress: RunProgress) -> None:
        try:
            progress.state = "preflight"
            admission = preflight_run(
                parse_run_id(progress.run_id),
                prepared.planned_run,
                realization=prepared.realization,
                environment=prepared.environment,
                manifest=prepared.selection.manifest,
                workspace=workspace,
            )
            if (
                admission.report.decision is not PreflightDecision.READY
                or admission.request is None
            ):
                progress.state = "refused"
                progress.refusals = [
                    {"code": item.code.value, "message": item.message[:240]}
                    for item in admission.report.refusals
                ]
                progress.message = "preflight refused the run; nothing was started or sealed"
                return
            if progress.cancel.is_set():
                progress.state = "canceled"
                progress.message = "canceled before the worker started"
                return
            try:
                materialized = prepare_execution_inputs(
                    admission.request.run_id,
                    prepared.planned_run,
                    benchmark=prepared.benchmark,
                    scenario=prepared.scenario,
                    realization=prepared.realization,
                    system_under_test=prepared.system_under_test,
                    environment=prepared.environment,
                    manifest=prepared.selection.manifest,
                    workspace=workspace,
                )
            except PreflightRefusedError as error:
                progress.state = "refused"
                progress.refusals = [
                    {"code": item.code.value, "message": item.message[:240]}
                    for item in error.report.refusals
                ]
                progress.message = "preflight refused the materialized run; nothing was sealed"
                return
            except MaterializationError as error:
                progress.state = "refused"
                progress.refusals = [{"code": error.code.value, "message": error.message[:240]}]
                progress.message = "the run inputs could not be materialized; nothing was started"
                return
            # Copying and measuring the isolated runtime can take minutes on a busy host, and a
            # cancellation is honored only after it. Say so instead of appearing to hang.
            progress.message = ROUTE_PREPARATION_MESSAGE
            route = self._route_for(prepared)
            progress.message = ""
            if progress.cancel.is_set():
                progress.state = "canceled"
                progress.message = "canceled before the worker started"
                return

            def observe(state: RunLifecycleState) -> None:
                progress.lifecycle.append(state.value)
                if state in (
                    RunLifecycleState.STARTING,
                    RunLifecycleState.RUNNING,
                    RunLifecycleState.CANCELING,
                ):
                    progress.state = state.value

            progress.state = "starting"
            request = admission.request
            adapter = _adapter_for(
                str(prepared.realization.realization_id), prepared.realization.version
            )
            if adapter is None:
                raise PipelineError("no reviewed adapter executes this study's realization")
            if adapter is opensim_optimal_control:
                policy = adapter.native_policy()
                descriptor = adapter.native_descriptor(prepared.configuration)
            elif _is_opensim_adapter(adapter):
                policy = adapter.native_policy()
                descriptor = adapter.native_descriptor()
            else:
                policy = SQUAT_POLICY
                descriptor = SQUAT_DESCRIPTOR
            reports_solver_progress = bool(getattr(adapter, "REPORTS_SOLVER_PROGRESS", False))
            stderr_observer = (
                _solver_progress_observer(progress) if reports_solver_progress else None
            )
            supervised = execute_preflighted(
                admission,
                cancel_event=progress.cancel,
                observer=observe,
                stderr_line_observer=stderr_observer,
                protected=ProtectedRun(route=route, prepared=materialized),
                native_output=NativeHarvestRequest(
                    policy=policy,
                    descriptor=descriptor,
                    run_id=request.run_id,
                    execution_fingerprint=request.execution_fingerprint,
                    adapter=request.adapter,
                ),
            )
            result = supervised.result
            progress.refusals = [
                {"code": item.code.value, "message": item.message[:240]} for item in result.refusals
            ]
            progress.state = "sealing"
            execution = supervised.finalize()
            progress.execution_digest = execution.evidence_digest.hex
            if result.state is not RunLifecycleState.COMPLETED:
                if result.state is RunLifecycleState.CANCELED:
                    progress.state = "canceled"
                    progress.message = "canceled; sealed as evidence of the cancellation"
                elif result.state is RunLifecycleState.TIMED_OUT:
                    progress.state = "timed_out"
                    progress.message = "timed out; sealed as evidence of the timeout"
                else:
                    progress.state = "failed"
                    progress.message = _failed_execution_message(progress)
                return
            progress.state = "deriving"
            study = {
                "identifier": str(prepared.study.study_id),
                "version": prepared.study.version,
                "semantic_digest": semantic_sha256(prepared.study).hex,
            }
            try:
                derived = derive_run(
                    workspace,
                    progress.run_id,
                    case_id=prepared.case_id,
                    study=study,
                    experiment=prepared.experiment,
                )
            except DerivationError as error:
                progress.state = "failed"
                progress.message = (
                    f"the sealed execution could not be normalized: {str(error)[:180]}"
                )
                return
            progress.derived_digest = derived.evidence_digest.hex
            progress.derived_outcome = derived.manifest.outcome.value
            read = read_run(workspace, progress.run_id, with_series=False)
            if read.status != "verified":
                progress.state = "failed"
                failed_checks = [
                    str(item.get("check_id", "unknown"))
                    for item in read.verification
                    if item.get("status") != "pass"
                ]
                if failed_checks:
                    progress.message = (
                        "derived verification failed checks: " + ", ".join(failed_checks)
                    )[:180]
                else:
                    progress.message = (
                        "the derived bundle did not verify: " + "; ".join(read.reasons[:2])[:180]
                    )
                return
            progress.state = "completed"
            progress.message = "executed, sealed, normalized, verified and assessed"
        except ProtectedLaunchError:
            if progress.cancel.is_set():
                progress.state = "canceled"
                progress.message = "canceled before the worker started"
            else:
                progress.state = "error"
                progress.message = "the protected execution route is unavailable on this host"
        except Exception as error:  # noqa: BLE001 - reported to the operator, never a traceback
            if progress.cancel.is_set():
                progress.state = "canceled"
                progress.message = "canceled before the worker started"
            else:
                progress.state = "error"
                progress.message = f"the pipeline stopped: {type(error).__name__}"
        finally:
            progress.finished = time.monotonic()

    def cancel(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            progress = self._runs.get(run_id)
        if progress is None:
            return None
        # The execution thread alone publishes states. A simultaneous terminal
        # publication must never be overwritten by a late cancellation request.
        progress.cancel.set()
        return progress.as_json_object()

    def progress(self, workspace: Workspace, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            progress = self._runs.get(run_id)
        if progress is None or progress.workspace_key != _workspace_key(workspace):
            return None
        return progress.as_json_object()

    def session_runs(self, workspace: Workspace) -> list[dict[str, Any]]:
        key = _workspace_key(workspace)
        with self._lock:
            runs = [progress for progress in self._runs.values() if progress.workspace_key == key]
        return [progress.as_json_object() for progress in runs]

    def wait(self, run_id: str, timeout: float | None = None) -> None:
        """Join one run's thread (tests and tools)."""
        with self._lock:
            thread = self._threads.get(run_id)
        if thread is not None:
            thread.join(timeout)

    def close(self, timeout: float = 30.0) -> None:
        """Cancel every active run and wait for its worker to be terminated and sealed."""
        with self._lock:
            self._closed = True
            active = list(self._runs.values())
            threads = list(self._threads.values())
            route = self._route
            self._route = None
            self._route_key = None
        for progress in active:
            if progress.state in _ACTIVE:
                progress.cancel.set()
        deadline = time.monotonic() + timeout
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        if route is not None:
            route.close()
