"""Deterministic grid previews and a session-owned, single-worker experiment queue."""

from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from dynamisbench.adapters.mujoco.squat import case, pins
from dynamisbench.cli_support import CliInputError
from dynamisbench.execution.protected_squat_profile import experiment_clock
from dynamisbench.identity import canonical_semantic_bytes, semantic_sha256
from dynamisbench.materialization.errors import MaterializationError
from dynamisbench.materialization.materialize import verify_declared_assets
from dynamisbench.pipeline import squat
from dynamisbench.pipeline.authority import load_workspace_authority
from dynamisbench.pipeline.coordinator import PipelineError, RunBusyError, RunCoordinator
from dynamisbench.planning import PlanningContext, plan_study
from dynamisbench.planning.errors import PlanningError
from dynamisbench.planning.plan import PlannedRun, StudyPlan
from dynamisbench.sweep import grid_cases
from dynamisbench.workspace import Workspace

MAX_INSTANCES = 128
MAX_ATTEMPTS = 8
MAX_BATCHES = 16


def _local(run: PlannedRun) -> bool:
    try:
        return str(run.spec.environment.identifier) == pins.environment_id_for(pins.platform_tag())
    except pins.SquatAuthorityError:
        return False


def _values(run: PlannedRun) -> dict[str, float]:
    return {str(f.factor_id): f.value for f in run.spec.factors}


def compile_grid(workspace: Workspace, body: Mapping[str, Any]) -> StudyPlan:
    """Only resolve references from the registered workspace. Bound before expansion."""
    authority = load_workspace_authority(workspace)
    matches = [s for s in authority.studies if s.study_id == body["study_id"]]
    if len(matches) != 1:
        raise PipelineError("Select one unambiguous study. Missing or duplicate study identifier.")
    study = matches[0]
    if len(study.realizations) != 1 or len(study.benchmarks) != 1:
        raise PipelineError("Select a study with one benchmark and one realization per revision.")
    try:
        context = PlanningContext(
            benchmarks=authority.benchmarks,
            realizations=authority.realizations,
            systems_under_test=authority.systems_under_test,
            environments=authority.environments,
        )
        benchmark = context.resolve_benchmark(study.benchmarks[0]).definition
        cases = grid_cases(body["axes"])
        count = (
            len(cases)
            * study.replicates
            * len(study.seeds)
            * len(study.environments)
            * len(study.systems_under_test)
            * len(benchmark.scenarios)
        )
        if count > MAX_INSTANCES:
            raise PipelineError(
                "Grid exceeds 128 instances including replicas, seeds and environments."
            )
        ref = study.realizations[0]
        if squat.supports_realization(str(ref.identifier), ref.version):
            cases = tuple(
                case.factor_case(str(c.case_id), {str(v.factor_id): v.value for v in c.values})
                for c in cases
            )
            for c in cases:
                case.configuration_from_values({str(v.factor_id): v.value for v in c.values})
        return plan_study(study, context, factor_cases=cases)
    except (PlanningError, CliInputError, pins.SquatAuthorityError) as error:
        raise PipelineError(str(error)[:240]) from error
    except ValueError as error:
        raise PipelineError("Invalid or ambiguous planning authority.") from error


def _documents(workspace: Workspace, plan: StudyPlan) -> list[dict[str, str]]:
    """Export the validated semantic snapshots identified by the plan, never host paths."""
    authority = load_workspace_authority(workspace)
    refs = [
        ("study", plan.study, authority.studies),
        ("realization", plan.bindings[0].realization, authority.realizations),
        ("benchmark", plan.benchmarks[0], authority.benchmarks),
        *(("sut", ref, authority.systems_under_test) for ref in plan.systems_under_test),
        *(("environment", ref, authority.environments) for ref in plan.environments),
    ]
    result = []
    total = 0
    for kind, ref, candidates in refs:
        digest = str(ref.semantic_digest.hex)
        matches = [x for x in candidates if semantic_sha256(x).hex == digest]
        if len(matches) != 1:
            raise PipelineError("Authority changed during compilation. Preview again.")
        if kind == "realization":
            try:
                verify_declared_assets(workspace, matches[0])
            except (MaterializationError, OSError) as error:
                raise PipelineError(
                    "Model asset missing, unpinned, unreadable or different from declared SHA-256."
                ) from error
        payload = canonical_semantic_bytes(matches[0])
        total += len(payload)
        if total > 2_000_000:
            raise PipelineError("Combined input snapshot exceeds the 2 MB export limit.")
        result.append(
            {
                "kind": kind,
                "identifier": str(ref.identifier),
                "version": str(ref.version),
                "semantic_digest": digest,
                "canonical_json": payload.decode("utf-8"),
            }
        )
    return result


@dataclass
class Attempt:
    state: str = "queued"
    run_id: str | None = None
    reason: str = ""


@dataclass
class Batch:
    space: Workspace
    plan: StudyPlan
    rows: list[dict[str, Any]]
    documents: list[dict[str, str]]
    attempts: dict[int, list[Attempt]] = field(default_factory=dict)

    @property
    def digest(self) -> str:
        return str(semantic_sha256(self.plan).hex)

    def view(self) -> dict[str, Any]:
        return {
            "digest": self.digest,
            "documents": self.documents,
            "cases": len(self.plan.factor_cases),
            "replicates": max(r.replicate_index for r in self.plan.runs) + 1,
            "instances": [
                {**row, "attempts": [vars(a).copy() for a in self.attempts.get(i, [])]}
                for i, row in enumerate(self.rows)
            ],
        }


def _preview(workspace: Workspace, body: Mapping[str, Any], coordinator: RunCoordinator) -> Batch:
    plan = compile_grid(workspace, body)
    rows = []
    for r in plan.runs:
        model = r.spec.realization
        exclusion = ""
        if not squat.supports_realization(str(model.identifier), model.version):
            exclusion = "Planning only. No reviewed adapter executes this realization."
        elif model.semantic_digest != pins.REALIZATION_SEMANTIC_DIGEST:
            exclusion = "The model revision is outside the qualified adapter identity."
        elif not _local(r):
            exclusion = "Different execution platform."
        elif (
            r.spec.benchmark.semantic_digest != pins.BENCHMARK_SEMANTIC_DIGEST
            or r.spec.scenario.semantic_digest != pins.SCENARIO_SEMANTIC_DIGEST
            or r.spec.system_under_test.semantic_digest != pins.SUT_SEMANTIC_DIGEST
            or r.spec.environment.semantic_digest
            != pins.environment_semantic_digest_for(pins.platform_tag())
            or tuple(r.spec.outcomes) != (pins.OUTCOME,)
        ):
            exclusion = "The execution authority differs from the protected model's pins."
        elif not coordinator.environments.available():
            exclusion = "The isolated worker is unavailable."
        elif r.spec.seed != pins.SEED:
            exclusion = "Seed differs from the protected model's fixed seed."
        else:
            try:
                experiment_clock(case.configuration_from_values(_values(r)))
            except (ValueError, pins.SquatAuthorityError) as error:
                exclusion = str(error)[:240]
        rows.append(
            {
                "ordinal": r.ordinal,
                "case_id": str(r.factor_case),
                "replicate": r.replicate_index,
                "seed": str(r.spec.seed),
                "environment": str(r.spec.environment.identifier),
                "fingerprint": str(r.fingerprint.hex),
                "values": _values(r),
                "units": {str(f.factor_id): str(f.unit.expression) for f in r.spec.factors},
                "quantities": {str(f.factor_id): str(f.quantity) for f in r.spec.factors},
                "exclusion": exclusion,
            }
        )
    return Batch(workspace, plan, rows, _documents(workspace, plan))


class ExperimentQueue:
    """Keep attempt history until session end. Sealed data stays with the run service."""

    def __init__(self, coordinator: RunCoordinator) -> None:
        self.coordinator = coordinator
        self.lock = threading.RLock()
        self.batches: dict[tuple[str, str, str], Batch] = {}
        self.worker: threading.Thread | None = None
        self.closed = False
        self.stopping = threading.Event()

    def close(self) -> None:
        with self.lock:
            self.closed = True
            self.stopping.set()
            worker = self.worker
        if worker is not None:
            worker.join(2)

    def command(self, space: Workspace, body: Mapping[str, Any]) -> dict[str, Any]:
        action = body["action"]
        preview = (
            _preview(space, body, self.coordinator) if action in ("preview", "start") else None
        )
        digest = str(body.get("digest", ""))
        if preview is not None:
            if action == "start" and digest != preview.digest:
                raise PipelineError("The snapshot changed. Review the new grid before starting.")
            digest = preview.digest
        key = (str(space.source_root), str(space.evidence_root), digest)
        with self.lock:
            if self.closed:
                raise PipelineError("The session is closing.")
            batch = self.batches.get(key)
            if action == "preview" and preview is not None:
                return (batch or preview).view()
            if action == "start" and preview is not None:
                if batch is not None:
                    raise PipelineError("This plan already has a batch. Inspect its attempts.")
                if len(self.batches) >= MAX_BATCHES:
                    raise PipelineError("This session already contains 16 batches.")
                for i, row in enumerate(preview.rows):
                    if not row["exclusion"]:
                        preview.attempts[i] = [Attempt()]
                if not preview.attempts:
                    raise PipelineError("No instance has an admitted local execution route.")
                batch = self.batches[key] = preview
                self._schedule()
            if batch is None:
                raise PipelineError("This session has no such batch in this workspace.")
            if action in ("retry", "cancel"):
                attempts = batch.attempts.get(body["ordinal"])
                if not attempts or body["attempt"] != len(attempts):
                    raise PipelineError("No matching current attempt.")
                item = attempts[-1]
                if action == "retry":
                    if item.state not in ("refused", "failed", "timed_out", "error", "canceled"):
                        raise PipelineError("Only unsuccessful terminal instances can be retried.")
                    if len(attempts) >= MAX_ATTEMPTS:
                        raise PipelineError("The eight-attempt limit has been reached.")
                    attempts.append(Attempt())
                    self._schedule()
                elif item.state in ("queued", "preparing"):
                    item.state = "canceled"
                    item.reason = "Canceled before launch."
                elif item.run_id and item.state not in (
                    "completed",
                    "error",
                    "failed",
                    "refused",
                    "timed_out",
                    "canceled",
                ):
                    self.coordinator.cancel(item.run_id)
                else:
                    raise PipelineError("The attempt has already ended.")
            return batch.view()

    def _schedule(self) -> None:
        if self.worker is None:
            self.worker = threading.Thread(target=self._drain, daemon=True, name="experiment-queue")
            self.worker.start()

    def _drain(self) -> None:
        while True:
            with self.lock:
                pending = next(
                    (
                        (b, i, a[-1])
                        for b in self.batches.values()
                        for i, a in b.attempts.items()
                        if a[-1].state == "queued"
                    ),
                    None,
                )
                if self.closed or pending is None:
                    self.worker = None
                    return
                batch, index, attempt = pending
                attempt.state = "preparing"
            row = batch.rows[index]
            try:
                prepared = self.coordinator.prepare(
                    batch.space,
                    str(batch.plan.study.identifier),
                    row["case_id"],
                    row["values"],
                    snapshot=batch.plan,
                    ordinal=index,
                    attempt=len(batch.attempts[index]),
                )
                if prepared.plan.study != batch.plan.study:
                    raise PipelineError("Study changed after preview. Recompile before execution.")
                with self.lock:
                    if self.closed or attempt.state == "canceled":
                        continue
                    result = self.coordinator.start_prepared(batch.space, prepared)
                    run_id = str(result["run_id"])
                    attempt.run_id = run_id
                    attempt.state = result["state"]
                while True:
                    self.coordinator.wait(run_id, 0.25)
                    progress = self.coordinator.progress(batch.space, run_id)
                    if progress is None:
                        raise PipelineError("The run service lost this attempt.")
                    with self.lock:
                        attempt.state = progress["state"]
                        attempt.reason = (
                            "; ".join(r["message"] for r in progress["refusals"])
                            or progress["message"]
                        )
                    if not progress["active"]:
                        break
            except RunBusyError:
                with self.lock:
                    if attempt.state == "preparing":
                        attempt.state = "queued"
                self.stopping.wait(0.5)
            except Exception as error:  # noqa: BLE001 - keep the remaining queue operable
                with self.lock:
                    if attempt.state != "canceled":
                        attempt.state = "refused" if isinstance(error, PipelineError) else "error"
                        attempt.reason = (
                            str(error)[:240]
                            if isinstance(error, PipelineError)
                            else "Run preparation failed."
                        )
