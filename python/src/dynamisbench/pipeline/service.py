"""Read-only run evidence facade for the application API (RES-569).

The API is an adapter: it never imports the evidence or pipeline layers. The composition
root hands the application this service, and the run routes ask it for plain JSON-shaped
values. Every value is read from validated authority or from sealed evidence re-verified on
the read; nothing is cached between requests.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dynamisbench.adapters.opensim import native_descriptors as opensim_native
from dynamisbench.adapters.opensim.inverse_dynamics import (
    native_descriptors as opensim_id_native,
)
from dynamisbench.adapters.opensim.musculoskeletal import (
    native_descriptors as opensim_ms_native,
)
from dynamisbench.adapters.opensim.optimal_control import (
    native_descriptors as opensim_oc_native,
)
from dynamisbench.adapters.opensim.optimal_control import (
    pins as opensim_oc_pins,
)
from dynamisbench.evidence import RunOutcome, VerificationResult
from dynamisbench.execution.solver_progress import (
    OUTCOME_PREFIX_BYTES,
    parse_solver_outcome_line,
)
from dynamisbench.normalization.canonical import NormalizationError, read_native_columns
from dynamisbench.pipeline.coordinator import PipelineError, RunCoordinator
from dynamisbench.pipeline.environments import WorkerEnvironments
from dynamisbench.pipeline.experiments import ExperimentQueue
from dynamisbench.pipeline.reading import (
    RunRead,
    execution_bytes,
    list_run_ids,
    read_run,
)
from dynamisbench.pipeline.views import frame_columns, replay_from_native
from dynamisbench.workspace import Workspace

__all__ = ["LocalRunService", "RunServiceError"]


class RunServiceError(Exception):
    """A request the workflow refuses, with a bounded, path-free reason and an HTTP-ish kind."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def _as_workspace(value: object) -> Workspace:
    if not isinstance(value, Workspace):
        raise RunServiceError("invalid", "not a workspace")
    return value


def _sealed_problem_statement(read: RunRead, record: Mapping[str, Any]) -> dict[str, Any]:
    """Parse the problem asset sealed with this run and bind it to the native record."""
    record_digest = record.get("problem_sha256")
    source_assets = record.get("source_asset_sha256")
    source_digest = source_assets.get("problem") if isinstance(source_assets, Mapping) else None
    if (
        not isinstance(record_digest, str)
        or not isinstance(source_digest, str)
        or record_digest != source_digest
    ):
        raise RunServiceError(
            "rejected", "the native record does not bind one sealed problem digest"
        )
    relative = f"inputs/assets/{opensim_oc_pins.PROBLEM_SOURCE_PATH}"
    try:
        content = execution_bytes(read, relative)
    except NormalizationError as error:
        raise RunServiceError("rejected", str(error)[:240]) from error
    digest = hashlib.sha256(content).hexdigest()
    if digest != record_digest:
        raise RunServiceError(
            "rejected",
            "the sealed problem asset digest is not the one the native record binds",
        )
    try:
        parsed = json.loads(content)
    except (ValueError, UnicodeDecodeError) as error:
        raise RunServiceError("rejected", "the sealed problem asset is not JSON") from error
    if not isinstance(parsed, dict):
        raise RunServiceError("rejected", "the sealed problem asset is not a JSON object")
    return parsed


def _bundle_view(result: VerificationResult | None) -> dict[str, Any]:
    if result is None:
        return {"valid": False, "defects": ["the bundle was not read"], "files": []}
    bundle = result.bundle
    if bundle is None:
        return {
            "valid": False,
            "defects": [str(defect)[:240] for defect in result.defects],
            "files": [],
        }
    return {
        "valid": result.is_valid,
        "defects": [str(defect)[:240] for defect in result.defects],
        "run_id": str(bundle.run_id),
        "outcome": bundle.manifest.outcome.value,
        "evidence_digest": bundle.evidence_digest.hex,
        "files": [
            {
                "path": str(entry.relative_path),
                "sha256": str(entry.sha256),
                "size_bytes": int(entry.size_bytes),
            }
            for entry in bundle.manifest.files
        ],
    }


def _definition(value: object) -> dict[str, Any] | None:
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
    return {
        "identifier": identifier,
        "version": version,
        "semantic_digest": {"algorithm": "sha256", "hex": digest},
    }


def _string_map(value: object) -> dict[str, str] | None:
    if not isinstance(value, Mapping):
        return None
    result: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            return None
        result[key] = item
    return result


def _provenance(value: Mapping[str, Any]) -> dict[str, Any] | None:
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
    definitions: dict[str, Any] = {}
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
    return {
        "execution": {
            "run_id": str(required_strings["run_id"]),
            "evidence_digest": str(required_strings["evidence_digest"]),
            "outcome": str(required_strings["outcome"]),
            "native": native,
        },
        "source_documents": source_documents,
        "definitions": definitions,
        "execution_fingerprint": str(required_strings["execution_fingerprint"]),
        "input_manifest_digest": str(required_strings["input_manifest_digest"]),
        "preflight_request_digest": request_digest,
        "adapter": {
            "adapter_id": str(required_strings["adapter_id"]),
            "adapter_version": str(required_strings["adapter_version"]),
            "engine": str(required_strings["engine"]),
            "engine_version": str(required_strings["engine_version"]),
            "implementation_digest": implementation,
        },
        "trajectory_sha256": trajectory,
        "canonical": canonical,
        "derivation_implementation": derivation,
        "claim": str(required_strings["claim"]),
    }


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


def _verification_views(read: RunRead) -> list[dict[str, Any]]:
    views: list[dict[str, Any]] = []
    for item in read.verification:
        try:
            views.append(
                {
                    "check_id": str(item["check_id"]),
                    "category": str(item["category"]),
                    "label": str(item["label"]),
                    "method": str(item["method"]),
                    "unit": str(item["unit"]),
                    "value": None if item.get("value") is None else float(item["value"]),
                    "tolerance": None
                    if item.get("tolerance") is None
                    else float(item["tolerance"]),
                    "status": str(item["status"]),
                    "detail": str(item.get("detail", "")),
                    "version": str(item.get("version", "1.0.0")),
                    "applicability": str(
                        item.get(
                            "applicability",
                            "one synthetic squat run; canonical knee-flexion slice",
                        )
                    ),
                    "capability": str(item.get("capability", "forward_dynamics")),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return views


def _metric_views(read: RunRead) -> list[dict[str, Any]]:
    metrics = read.assessment.get("metrics")
    if not isinstance(metrics, list):
        return []
    views: list[dict[str, Any]] = []
    for item in metrics:
        if not isinstance(item, Mapping):
            continue
        try:
            views.append(
                {
                    "metric_id": str(item["metric_id"]),
                    "quantity_id": str(item["quantity_id"]),
                    "label": str(item["label"]),
                    "description": str(item["description"]),
                    "aggregation": str(item["aggregation"]),
                    "unit": str(item["unit"]),
                    "value": None if item.get("value") is None else float(item["value"]),
                    "operator": None if item.get("operator") is None else str(item["operator"]),
                    "threshold": None
                    if item.get("threshold") is None
                    else float(item["threshold"]),
                    "status": str(item["status"]),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return views


def _adapter_check_views(read: RunRead) -> list[dict[str, Any]]:
    checks = read.assessment.get("adapter_checks")
    if not isinstance(checks, list):
        return []
    views: list[dict[str, Any]] = []
    for item in checks:
        if not isinstance(item, Mapping):
            continue
        try:
            value = item.get("value")
            number = None if value is None else float(value)
            views.append(
                {
                    "criterion_id": str(item["criterion_id"]),
                    "group": str(item["group"]),
                    "label": str(item["label"]),
                    "unit": str(item["unit"]),
                    "bound": str(item["bound"]),
                    "rationale": str(item["rationale"]),
                    "value": number,
                    "status": str(item["status"]),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return views


def _canonical_trace(read: RunRead) -> dict[str, Any] | None:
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
    samples = [
        {"t": float(t), "value": float(value)}
        for t, value in zip(read.series.t, column.values, strict=True)
    ]
    limitations = read.catalogue.get("limitations")
    return {
        "quantity_id": str(mapping.get("quantity_id", column.quantity_id)),
        "quantity_version": str(mapping.get("quantity_version", column.quantity_version)),
        "label": str(quantity.get("label", "")),
        "description": str(quantity.get("description", "")),
        "unit": str(mapping.get("unit", column.unit)),
        "frame_id": str(mapping.get("frame_id", column.frame_id)),
        "sign_convention": str(mapping.get("sign_convention", column.sign_convention)),
        "sampling_kind": str(mapping.get("sampling_kind", column.sampling_kind)),
        "time_basis": str(mapping.get("time_basis", column.time_basis)),
        "transform": str(mapping.get("transform", column.transform)),
        "source": str(mapping.get("source", column.source)),
        "rows": len(read.series.t),
        "series_sha256": series_sha,
        "catalogue_schema": str(read.catalogue.get("schema", "")),
        "native_samples_sha256": str(read.catalogue.get("native_samples_sha256", "")),
        "claim": str(read.catalogue.get("claim", "")),
        "limitations": [str(item) for item in limitations] if isinstance(limitations, list) else [],
        "samples": samples,
    }


def _count_statuses(items: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"pass": 0, "fail": 0, "not_evaluated": 0, "reported": 0}
    for item in items:
        status = str(item.get("status", ""))
        if status in ("pass", "fail", "reported"):
            counts[status] += 1
        else:
            counts["not_evaluated"] += 1
    return counts


def _finite_or_none(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if math.isfinite(number):
            return number
    return None


def _bound_text(operator: str | None, threshold: float | None) -> str:
    symbols = {
        "less": "<",
        "less_or_equal": "≤",
        "equal": "=",
        "not_equal": "≠",
        "greater_or_equal": "≥",
        "greater": ">",
    }
    if operator is None or threshold is None:
        return "reported"
    return f"{symbols.get(operator, operator)} {threshold:.6g}"


def _laboratory_check(
    criterion_id: str,
    group: str,
    label: str,
    unit: str,
    bound: str,
    rationale: str,
    value: Any,
    status: str,
) -> dict[str, Any]:
    number = _finite_or_none(value)
    resolved = status if status in ("pass", "fail") else "not_evaluated"
    if resolved == "not_evaluated" or number is None:
        resolved = "not_evaluated"
        number = None
    return {
        "criterion_id": str(criterion_id)[:96],
        "group": str(group)[:96],
        "label": str(label)[:200],
        "unit": str(unit)[:64],
        "bound": str(bound)[:96],
        "rationale": str(rationale)[:500],
        "value": number,
        "status": resolved,
    }


class LocalRunService:
    """The session's run workflow and read-only evidence facade."""

    def __init__(self, coordinator: RunCoordinator | None = None) -> None:
        self._coordinator = coordinator if coordinator is not None else RunCoordinator()
        self._experiments = ExperimentQueue(self._coordinator)

    @classmethod
    def with_worker_program(cls, program: Path | None) -> LocalRunService:
        return cls(RunCoordinator(WorkerEnvironments(program)))

    @property
    def coordinator(self) -> RunCoordinator:
        return self._coordinator

    def close(self) -> None:
        self._experiments.close()
        self._coordinator.close()

    def experiment(self, workspace: object, body: Mapping[str, Any]) -> dict[str, Any]:
        try:
            return self._experiments.command(_as_workspace(workspace), body)
        except PipelineError as error:
            raise RunServiceError("refused", str(error)[:240]) from error

    def catalogue(self, workspace: object) -> dict[str, Any]:
        return self._coordinator.catalogue(_as_workspace(workspace))

    def _request(self, body: Mapping[str, Any]) -> tuple[str, str, dict[str, float]]:
        study = body.get("study_id")
        if not isinstance(study, str) or not study.strip():
            raise RunServiceError("invalid", "a study identifier is required")
        raw_case = body.get("case_id", "custom")
        case_id = (raw_case if isinstance(raw_case, str) else "custom").strip() or "custom"
        if len(case_id) > 128:
            raise RunServiceError("invalid", "the case identifier is too long")
        values = body.get("values", {})
        if not isinstance(values, Mapping):
            raise RunServiceError("invalid", "configuration values must be an object")
        configuration: dict[str, float] = {}
        for key, value in values.items():
            number = _finite_or_none(value)
            if not isinstance(key, str) or not key or number is None:
                raise RunServiceError("invalid", "configuration values must be finite numbers")
            configuration[key] = number
        return study.strip(), case_id, configuration

    def preflight(self, workspace: object, body: Mapping[str, Any]) -> dict[str, Any]:
        study_id, case_id, values = self._request(body)
        try:
            return self._coordinator.preflight(_as_workspace(workspace), study_id, case_id, values)
        except PipelineError as error:
            raise RunServiceError("refused", str(error)[:240]) from error

    def start(self, workspace: object, body: Mapping[str, Any]) -> dict[str, Any]:
        study_id, case_id, values = self._request(body)
        try:
            return self._coordinator.start(_as_workspace(workspace), study_id, case_id, values)
        except PipelineError as error:
            raise RunServiceError("refused", str(error)[:240]) from error

    def cancel(self, workspace: object, run_id: str) -> dict[str, Any]:
        if self._coordinator.progress(_as_workspace(workspace), run_id) is None:
            raise RunServiceError("not_found", "this workspace is not running that run")
        progress = self._coordinator.cancel(run_id)
        if progress is None:
            raise RunServiceError("not_found", "this session is not running that run")
        return progress

    def progress(self, workspace: object, run_id: str) -> dict[str, Any] | None:
        return self._coordinator.progress(_as_workspace(workspace), run_id)

    def runs(self, workspace: object) -> dict[str, Any]:
        space = _as_workspace(workspace)
        session = {item["run_id"]: item for item in self._coordinator.session_runs(space)}
        entries: list[dict[str, Any]] = []
        for run_id in list_run_ids(space):
            read = read_run(space, run_id, with_series=False)
            entries.append(self._entry(read, session.pop(run_id, None)))
        for progress in session.values():
            entries.append(
                {
                    "run_id": progress["run_id"],
                    "status": progress["state"],
                    "reasons": [progress["message"]] if progress["message"] else [],
                    "study_id": progress.get("study_id"),
                    "case_id": progress["case_id"],
                    "configuration": progress["configuration"],
                    "realization_id": progress.get("realization_id"),
                    "progress": progress,
                    "execution_evidence_digest": None,
                    "derived_evidence_digest": None,
                    "trajectory_sha256": None,
                    "completed": None,
                    "timestep_s": None,
                    "duration_s": None,
                    "frame_count": None,
                    "checks": _count_statuses([]),
                    "metrics": _count_statuses([]),
                    "verification": _count_statuses([]),
                }
            )
        entries.sort(key=lambda entry: entry["run_id"])
        return {"runs": entries}

    def _entry(self, read: RunRead, progress: dict[str, Any] | None = None) -> dict[str, Any]:
        case_id, configuration = _configuration(read.run_record)
        if not configuration and progress is not None:
            case_id = str(progress.get("case_id", "")) or None
            configuration = dict(progress.get("configuration", {}))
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
        if not isinstance(trajectory, str):
            trajectory = read.record.get("trajectory_sha256")
        trajectory_digest = trajectory if isinstance(trajectory, str) else None
        record = read.run_record or read.record
        completed_value = record.get("completed")
        completed = completed_value if isinstance(completed_value, bool) else None
        timestep = _finite_or_none(record.get("timestep_s"))
        duration = _finite_or_none(record.get("duration_s"))
        frames_value = record.get("frame_count", read.catalogue.get("rows"))
        frames = (
            frames_value
            if isinstance(frames_value, int)
            and not isinstance(frames_value, bool)
            and frames_value >= 0
            else None
        )
        metrics = _metric_views(read)
        adapter_checks = _adapter_check_views(read)
        verification = _verification_views(read)
        status = read.status
        if progress is not None:
            if progress.get("active"):
                status = progress.get("state", status)
            elif progress.get("state") in ("canceled", "timed_out") and status != "verified":
                status = progress["state"]
        realization_id: str | None = None
        run_realization = read.run_record.get("realization")
        if isinstance(run_realization, Mapping) and isinstance(
            run_realization.get("identifier"), str
        ):
            realization_id = str(run_realization["identifier"])
        else:
            definitions_raw = read.provenance.get("definitions")
            if isinstance(definitions_raw, Mapping):
                realization_def = definitions_raw.get("realization")
                if isinstance(realization_def, Mapping) and isinstance(
                    realization_def.get("identifier"), str
                ):
                    realization_id = str(realization_def["identifier"])
        if realization_id is None:
            realization_id = read.realization_id
        if realization_id is None and progress is not None:
            raw_realization = progress.get("realization_id")
            if isinstance(raw_realization, str) and raw_realization:
                realization_id = raw_realization
        study_id: str | None = None
        run_study = read.run_record.get("study")
        if isinstance(run_study, Mapping) and isinstance(run_study.get("identifier"), str):
            study_id = str(run_study["identifier"])
        if study_id is None and progress is not None:
            raw_study = progress.get("study_id")
            if isinstance(raw_study, str) and raw_study:
                study_id = raw_study
        return {
            "run_id": read.run_id,
            "status": status,
            "reasons": list(read.reasons),
            "study_id": study_id,
            "case_id": case_id,
            "configuration": configuration,
            "realization_id": realization_id,
            "progress": progress,
            "execution_evidence_digest": execution_digest,
            "derived_evidence_digest": derived_digest,
            "trajectory_sha256": trajectory_digest,
            "completed": completed,
            "timestep_s": timestep,
            "duration_s": duration,
            "frame_count": frames,
            "checks": _count_statuses(adapter_checks),
            "metrics": _count_statuses(metrics),
            "verification": _count_statuses(verification),
        }

    def _verified(self, workspace: object, run_id: str) -> RunRead:
        read = read_run(_as_workspace(workspace), run_id)
        if read.status != "verified" or read.series is None:
            kind = "not_found" if read.status == "incomplete" else "rejected"
            message = "; ".join(read.reasons)[:240] or f"the run is {read.status}"
            raise RunServiceError(kind, message)
        return read

    def recording(self, workspace: object, run_id: str) -> dict[str, Any]:
        """A verified run as the existing Laboratory recording read model."""
        read = self._verified(workspace, run_id)
        record = read.record
        try:
            replay = replay_from_native(record, execution_bytes(read, "native/samples.parquet"))
        except NormalizationError as error:
            raise RunServiceError(
                "rejected",
                "the verified run's native samples are not a squat replay recording",
            ) from error
        configuration = record.get("configuration")
        if not isinstance(configuration, Mapping):
            configuration = {}
        depth_deg = math.degrees(float(configuration.get("bottom_knee_flexion_rad", 0.0)))
        timestep = float(configuration.get("timestep_s", 0.001))
        friction = float(configuration.get("sole_friction_time_constant_s", 0.0))
        case_id, _ = _configuration(read.run_record)
        description = (
            f"Sealed run {run_id}; native replay of the verified execution bundle. "
            f"Configuration: depth {depth_deg:.1f} deg, "
            f"descent {configuration.get('descent_s')} s, "
            f"ascent {configuration.get('ascent_s')} s, dt {timestep * 1000:g} ms, "
            f"internal-model gain {configuration.get('internal_model_gain')}, "
            f"sole friction {friction * 1000:g} ms. Canonical slice: "
            "q.squat.knee-flexion-left only; verification is internal numerical consistency, "
            "not empirical validation."
        )
        checks: list[dict[str, Any]] = []
        raw_checks = record.get("checks")
        if isinstance(raw_checks, list):
            for item in raw_checks:
                if not isinstance(item, Mapping):
                    continue
                checks.append(
                    _laboratory_check(
                        str(item.get("criterion_id", "")),
                        str(item.get("group", "")),
                        str(item.get("label", "")),
                        str(item.get("unit", "")),
                        str(item.get("bound", "")),
                        str(item.get("rationale", "")),
                        item.get("value"),
                        str(item.get("status", "")),
                    )
                )
        for item in _metric_views(read):
            if item["status"] not in ("pass", "fail"):
                continue
            checks.append(
                _laboratory_check(
                    item["metric_id"],
                    "Benchmark metrics",
                    item["label"],
                    item["unit"],
                    _bound_text(item["operator"], item["threshold"]),
                    item["description"],
                    item["value"],
                    item["status"],
                )
            )
        for item in read.verification:
            tolerance = item.get("tolerance")
            checks.append(
                _laboratory_check(
                    str(item.get("check_id", "")),
                    "Verification",
                    str(item.get("label", "")),
                    str(item.get("unit", "")),
                    f"≤ {float(tolerance):.3g}" if tolerance is not None else "",
                    str(item.get("method", "")),
                    item.get("value"),
                    str(item.get("status", "")),
                )
            )
        summary = record.get("summary")
        extrema_raw = record.get("extrema")
        work = record.get("work")
        events = record.get("command_events")
        bodies = record.get("body_names")
        trajectory = read.provenance.get("trajectory_sha256") or record.get("trajectory_sha256")
        return {
            "recording_id": read.run_id,
            "label": f"{case_id or 'run'} · {read.run_id}",
            "kind": "run",
            "description": description[:2000],
            "timestep_s": float(record.get("timestep_s", 0.0)),
            "duration_s": float(record.get("duration_s", 0.0)),
            "steps": int(record.get("steps", 0)),
            "completed": bool(record.get("completed", False)),
            "failure": str(record.get("failure") or ""),
            "trajectory_sha256": str(trajectory or ""),
            "command_events": events if isinstance(events, list) else [],
            "phase_spans": list(replay.phase_spans),
            "summary": summary if isinstance(summary, Mapping) else {},
            "extrema": {
                str(key): number
                for key, value in (extrema_raw.items() if isinstance(extrema_raw, Mapping) else ())
                if (number := _finite_or_none(value)) is not None
            },
            "work": work if isinstance(work, Mapping) else {},
            "numerics": {},
            "checks": checks,
            "frame_count": len(replay.t),
            "sample_period_s": float(record.get("sample_period_s", 0.0)),
            "body_names": list(bodies) if isinstance(bodies, list) else [],
            "frame_groups": {group: list(columns) for group, columns in replay.groups.items()},
        }

    def model(self, workspace: object, run_id: str) -> dict[str, Any]:
        read = self._verified(workspace, run_id)
        if not read.model:
            raise RunServiceError("rejected", "the verified execution carries no model descriptor")
        return dict(read.model)

    def frames(self, workspace: object, run_id: str, group: str) -> list[tuple[str, list[float]]]:
        read = self._verified(workspace, run_id)
        try:
            replay = replay_from_native(
                read.record, execution_bytes(read, "native/samples.parquet")
            )
            return frame_columns(replay, group)
        except KeyError:
            raise RunServiceError("not_found", "the run has no such frame group") from None
        except NormalizationError as error:
            raise RunServiceError("rejected", str(error)[:240]) from error

    def opensim_view(self, workspace: object, run_id: str) -> dict[str, Any]:
        """The verified OpenSim scaling/IK model, canonical channels and synchronized geometry."""
        read = self._verified(workspace, run_id)
        if read.record.get("schema") != opensim_native.RECORD_SCHEMA:
            raise RunServiceError(
                "invalid", "the verified run is not the OpenSim scaling/IK realization"
            )
        record = read.record
        catalogue = read.catalogue
        samples = execution_bytes(read, "native/samples.parquet")
        try:
            native = read_native_columns(samples, columns=opensim_native.OPENSIM_SAMPLE_COLUMNS)
        except NormalizationError as error:
            raise RunServiceError("rejected", str(error)[:240]) from error
        quantities = {
            str(item["quantity_id"]): item
            for item in catalogue.get("quantities", [])
            if isinstance(item, Mapping) and isinstance(item.get("quantity_id"), str)
        }
        channels: list[dict[str, Any]] = []
        for column in read.series.columns if read.series is not None else ():
            quantity = quantities.get(column.quantity_id, {})
            channels.append(
                {
                    "quantity_id": column.quantity_id,
                    "quantity_version": column.quantity_version,
                    "label": str(quantity.get("label", "")),
                    "description": str(quantity.get("description", "")),
                    "unit": column.unit,
                    "frame_id": column.frame_id,
                    "sign_convention": column.sign_convention,
                    "transform": column.transform,
                    "source": column.source,
                    "values": list(column.values),
                }
            )
        series = tuple(
            {
                "name": name,
                "values": list(native.columns[name]),
            }
            for name in opensim_native.OPENSIM_SAMPLE_COLUMNS
            if name != "t" and not name.startswith("coordinate.")
        )
        _, configuration = _configuration(read.run_record)
        if not configuration:
            raw_configuration = record.get("configuration")
            if isinstance(raw_configuration, Mapping):
                configuration = {
                    str(key): float(value)
                    for key, value in raw_configuration.items()
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                }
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
        trajectory = read.provenance.get("trajectory_sha256") or record.get("trajectory_sha256")
        limitations = catalogue.get("limitations")
        claim = read.claim or str(catalogue.get("claim", ""))
        model = read.model
        if not isinstance(model, Mapping):
            raise RunServiceError("rejected", "the verified execution carries no model descriptor")
        scaling = record.get("scaling")
        ik = record.get("ik")
        return {
            "run_id": read.run_id,
            "status": "verified",
            "rows": len(native.t),
            "sample_period_s": float(record.get("sample_period_s", 0.0)),
            "duration_s": float(record.get("duration_s", 0.0)),
            "claim": claim,
            "limitations": [str(item) for item in limitations]
            if isinstance(limitations, list)
            else [],
            "execution_evidence_digest": execution_digest,
            "derived_evidence_digest": derived_digest,
            "trajectory_sha256": str(trajectory or ""),
            "configuration": configuration,
            "model": dict(model),
            "scaling": scaling if isinstance(scaling, Mapping) else {},
            "ik": ik if isinstance(ik, Mapping) else {},
            "channels": channels,
            "series": series,
        }

    def inverse_dynamics_view(self, workspace: object, run_id: str) -> dict[str, Any]:
        """The verified OpenSim inverse-dynamics model, inputs, canonical channels and samples."""
        read = self._verified(workspace, run_id)
        if read.record.get("schema") != opensim_id_native.RECORD_SCHEMA:
            raise RunServiceError(
                "invalid",
                "the verified run is not the OpenSim inverse-dynamics realization",
            )
        record = read.record
        catalogue = read.catalogue
        samples = execution_bytes(read, "native/samples.parquet")
        try:
            native = read_native_columns(
                samples, columns=opensim_id_native.OPENSIM_ID_SAMPLE_COLUMNS
            )
        except NormalizationError as error:
            raise RunServiceError("rejected", str(error)[:240]) from error
        quantities = {
            str(item["quantity_id"]): item
            for item in catalogue.get("quantities", [])
            if isinstance(item, Mapping) and isinstance(item.get("quantity_id"), str)
        }
        channels: list[dict[str, Any]] = []
        for column in read.series.columns if read.series is not None else ():
            quantity = quantities.get(column.quantity_id, {})
            channels.append(
                {
                    "quantity_id": column.quantity_id,
                    "quantity_version": column.quantity_version,
                    "label": str(quantity.get("label", "")),
                    "description": str(quantity.get("description", "")),
                    "unit": column.unit,
                    "frame_id": column.frame_id,
                    "sign_convention": column.sign_convention,
                    "transform": column.transform,
                    "source": column.source,
                    "values": list(column.values),
                }
            )
        series = tuple(
            {
                "name": name,
                "values": list(native.columns[name]),
            }
            for name in opensim_id_native.OPENSIM_ID_SAMPLE_COLUMNS
            if name != "t"
        )
        _, configuration = _configuration(read.run_record)
        if not configuration:
            raw_configuration = record.get("configuration")
            if isinstance(raw_configuration, Mapping):
                configuration = {
                    str(key): float(value)
                    for key, value in raw_configuration.items()
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                }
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
        trajectory = read.provenance.get("trajectory_sha256") or record.get("trajectory_sha256")
        limitations = catalogue.get("limitations")
        claim = read.claim or str(catalogue.get("claim", ""))
        model = read.model
        if not isinstance(model, Mapping):
            raise RunServiceError("rejected", "the verified execution carries no model descriptor")
        summary = {
            key: float(record[key])
            for key in (
                "moment_residual_max_nm",
                "synchronization_time_error_max_s",
                "kinetic_energy_max_j",
            )
            if isinstance(record.get(key), (int, float)) and not isinstance(record.get(key), bool)
        }
        return {
            "run_id": read.run_id,
            "status": "verified",
            "rows": len(native.t),
            "sample_period_s": float(record.get("sample_period_s", 0.0)),
            "duration_s": float(record.get("duration_s", 0.0)),
            "claim": claim,
            "limitations": [str(item) for item in limitations]
            if isinstance(limitations, list)
            else [],
            "execution_evidence_digest": execution_digest,
            "derived_evidence_digest": derived_digest,
            "trajectory_sha256": str(trajectory or ""),
            "configuration": configuration,
            "model": dict(model),
            "kinematics": dict(record["kinematics"])
            if isinstance(record.get("kinematics"), Mapping)
            else {},
            "external_loads": dict(record["external_loads"])
            if isinstance(record.get("external_loads"), Mapping)
            else {},
            "differentiation": dict(record["differentiation"])
            if isinstance(record.get("differentiation"), Mapping)
            else {},
            "calibration": dict(record["calibration"])
            if isinstance(record.get("calibration"), Mapping)
            else {},
            "solver": dict(record["solver"]) if isinstance(record.get("solver"), Mapping) else {},
            "summary": summary,
            "channels": channels,
            "series": series,
        }

    def musculoskeletal_view(self, workspace: object, run_id: str) -> dict[str, Any]:
        """The verified OpenSim musculoskeletal model, methods, channels and samples."""
        read = self._verified(workspace, run_id)
        if read.record.get("schema") != opensim_ms_native.RECORD_SCHEMA:
            raise RunServiceError(
                "invalid",
                "the verified run is not the OpenSim musculoskeletal realization",
            )
        record = read.record
        catalogue = read.catalogue
        samples = execution_bytes(read, "native/samples.parquet")
        try:
            native = read_native_columns(
                samples, columns=opensim_ms_native.OPENSIM_MS_SAMPLE_COLUMNS
            )
        except NormalizationError as error:
            raise RunServiceError("rejected", str(error)[:240]) from error
        quantities = {
            str(item["quantity_id"]): item
            for item in catalogue.get("quantities", [])
            if isinstance(item, Mapping) and isinstance(item.get("quantity_id"), str)
        }
        channels: list[dict[str, Any]] = []
        for column in read.series.columns if read.series is not None else ():
            quantity = quantities.get(column.quantity_id, {})
            channels.append(
                {
                    "quantity_id": column.quantity_id,
                    "quantity_version": column.quantity_version,
                    "label": str(quantity.get("label", "")),
                    "description": str(quantity.get("description", "")),
                    "unit": column.unit,
                    "frame_id": column.frame_id,
                    "sign_convention": column.sign_convention,
                    "transform": column.transform,
                    "source": column.source,
                    "values": list(column.values),
                }
            )
        series = tuple(
            {
                "name": name,
                "values": list(native.columns[name]),
            }
            for name in opensim_ms_native.OPENSIM_MS_SAMPLE_COLUMNS
            if name != "t"
        )
        _, configuration = _configuration(read.run_record)
        if not configuration:
            raw_configuration = record.get("configuration")
            if isinstance(raw_configuration, Mapping):
                configuration = {
                    str(key): float(value)
                    for key, value in raw_configuration.items()
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                }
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
        trajectory = read.provenance.get("trajectory_sha256") or record.get("trajectory_sha256")
        limitations = catalogue.get("limitations")
        claim = read.claim or str(catalogue.get("claim", ""))
        model = read.model
        if not isinstance(model, Mapping):
            raise RunServiceError("rejected", "the verified execution carries no model descriptor")
        summary_raw = record.get("summary")
        summary = (
            {
                str(key): float(value)
                for key, value in summary_raw.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            }
            if isinstance(summary_raw, Mapping)
            else {}
        )
        return {
            "run_id": read.run_id,
            "status": "verified",
            "rows": len(native.t),
            "sample_period_s": float(record.get("sample_period_s", 0.0)),
            "duration_s": float(record.get("duration_s", 0.0)),
            "claim": claim,
            "limitations": [str(item) for item in limitations]
            if isinstance(limitations, list)
            else [],
            "execution_evidence_digest": execution_digest,
            "derived_evidence_digest": derived_digest,
            "trajectory_sha256": str(trajectory or ""),
            "configuration": configuration,
            "model": dict(model),
            "kinematics": dict(record["kinematics"])
            if isinstance(record.get("kinematics"), Mapping)
            else {},
            "external_loads": dict(record["external_loads"])
            if isinstance(record.get("external_loads"), Mapping)
            else {},
            "differentiation": dict(record["differentiation"])
            if isinstance(record.get("differentiation"), Mapping)
            else {},
            "calibration": dict(record["calibration"])
            if isinstance(record.get("calibration"), Mapping)
            else {},
            "methods": dict(record["methods"])
            if isinstance(record.get("methods"), Mapping)
            else {},
            "recruitment": dict(record["recruitment"])
            if isinstance(record.get("recruitment"), Mapping)
            else {},
            "summary": summary,
            "channels": channels,
            "series": series,
        }

    def optimal_control_view(self, workspace: object, run_id: str) -> dict[str, Any]:
        """The verified OpenSim Moco optimal-control problem, gates, channels and samples."""
        read = self._verified(workspace, run_id)
        if read.record.get("schema") != opensim_oc_native.RECORD_SCHEMA:
            raise RunServiceError(
                "invalid",
                "the verified run is not the OpenSim optimal-control realization",
            )
        record = read.record
        catalogue = read.catalogue
        problem = _sealed_problem_statement(read, record)
        samples = execution_bytes(read, "native/samples.parquet")
        try:
            native = read_native_columns(
                samples, columns=opensim_oc_native.OPENSIM_OC_SAMPLE_COLUMNS
            )
        except NormalizationError as error:
            raise RunServiceError("rejected", str(error)[:240]) from error
        quantities = {
            str(item["quantity_id"]): item
            for item in catalogue.get("quantities", [])
            if isinstance(item, Mapping) and isinstance(item.get("quantity_id"), str)
        }
        channels: list[dict[str, Any]] = []
        for column in read.series.columns if read.series is not None else ():
            quantity = quantities.get(column.quantity_id, {})
            channels.append(
                {
                    "quantity_id": column.quantity_id,
                    "quantity_version": column.quantity_version,
                    "label": str(quantity.get("label", "")),
                    "description": str(quantity.get("description", "")),
                    "unit": column.unit,
                    "frame_id": column.frame_id,
                    "sign_convention": column.sign_convention,
                    "transform": column.transform,
                    "source": column.source,
                    "values": list(column.values),
                }
            )
        series = tuple(
            {
                "name": name,
                "values": list(native.columns[name]),
            }
            for name in opensim_oc_native.OPENSIM_OC_SAMPLE_COLUMNS
            if name != "t"
        )
        _, configuration = _configuration(read.run_record)
        if not configuration:
            raw_configuration = record.get("configuration")
            if isinstance(raw_configuration, Mapping):
                configuration = {
                    str(key): float(value)
                    for key, value in raw_configuration.items()
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                }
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
        trajectory = read.provenance.get("trajectory_sha256") or record.get("trajectory_sha256")
        limitations = catalogue.get("limitations")
        claim = read.claim or str(catalogue.get("claim", ""))
        model = read.model
        if not isinstance(model, Mapping):
            raise RunServiceError("rejected", "the verified execution carries no model descriptor")
        summary_raw = record.get("summary")
        summary = (
            {
                str(key): float(value)
                for key, value in summary_raw.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            }
            if isinstance(summary_raw, Mapping)
            else {}
        )

        def _mapping(value: Any) -> dict[str, Any]:
            return dict(value) if isinstance(value, Mapping) else {}

        def _list(value: Any) -> list[Any]:
            return list(value) if isinstance(value, list) else []

        return {
            "run_id": read.run_id,
            "status": "verified",
            "rows": len(native.t),
            "sample_period_s": float(
                record.get("sample_spacing_s", record.get("sample_period_s", 0.0))
            ),
            "duration_s": float(record.get("duration_s", 0.0)),
            "finest_mesh_intervals": int(record.get("finest_mesh_intervals", 0)),
            "task": str(record.get("task", "")),
            "task_statement": str(record.get("task_statement", "")),
            "problem": problem,
            "claim": claim,
            "limitations": [str(item) for item in limitations]
            if isinstance(limitations, list)
            else [],
            "execution_evidence_digest": execution_digest,
            "derived_evidence_digest": derived_digest,
            "trajectory_sha256": str(trajectory or ""),
            "configuration": configuration,
            "model": dict(model),
            "methods": _mapping(record.get("methods")),
            "solver": _mapping(record.get("solver")),
            "initial_guess": _mapping(record.get("initial_guess")),
            "levels": _list(record.get("levels")),
            "oracle": _mapping(record.get("oracle")),
            "control_comparison": _list(record.get("control_comparison")),
            "gates": _list(record.get("gates")),
            "progress_mode": str(record.get("progress_mode", "")),
            "summary": summary,
            "channels": channels,
            "series": series,
            "verification": _verification_views(read),
        }

    def solver_outcome(self, workspace: object, run_id: str) -> dict[str, Any]:
        """Read the single sealed structured solver outcome line of a failed run."""
        read = read_run(_as_workspace(workspace), run_id, with_series=False)
        execution = read.execution
        if execution is None or not execution.is_valid or execution.bundle is None:
            reasons = "; ".join(read.reasons)[:240] or "the execution bundle does not verify"
            kind = "not_found" if read.status == "incomplete" else "rejected"
            raise RunServiceError(kind, reasons)
        if execution.bundle.manifest.outcome is not RunOutcome.FAILED:
            raise RunServiceError(
                "not_found",
                "the sealed run did not end as a failure and has no solver outcome",
            )
        try:
            diagnostic_bytes = execution_bytes(read, "diagnostics.json")
            diagnostic = json.loads(diagnostic_bytes)
        except (NormalizationError, ValueError, UnicodeDecodeError) as error:
            raise RunServiceError(
                "rejected", "the sealed execution has no readable lifecycle diagnostic"
            ) from error
        if not isinstance(diagnostic, Mapping):
            raise RunServiceError(
                "rejected", "the sealed execution lifecycle diagnostic is not an object"
            )
        lifecycle_state = str(diagnostic.get("state", ""))
        if lifecycle_state in {"canceled", "timed_out"}:
            raise RunServiceError(
                "not_found",
                f"the sealed run ended as {lifecycle_state} and has no solver outcome",
            )
        if lifecycle_state != "failed":
            raise RunServiceError(
                "rejected",
                f"the sealed run lifecycle state {lifecycle_state!r} is not a failed solve",
            )
        try:
            log_bytes = execution_bytes(read, "logs/worker.stderr.txt")
        except NormalizationError as error:
            raise RunServiceError(
                "not_found", "the sealed execution has no worker stderr log"
            ) from error
        outcome_lines = [
            line for line in log_bytes.splitlines() if line.startswith(OUTCOME_PREFIX_BYTES)
        ]
        if not outcome_lines:
            raise RunServiceError(
                "not_found", "the sealed execution has no structured solver outcome line"
            )
        if len(outcome_lines) != 1:
            raise RunServiceError(
                "rejected", "the sealed execution has more than one solver outcome line"
            )
        parsed = parse_solver_outcome_line(outcome_lines[0])
        if parsed is None:
            raise RunServiceError(
                "rejected", "the sealed solver outcome line is not a valid protocol-v1 line"
            )
        return {
            "run_id": read.run_id,
            "status": "failed",
            "execution_evidence_digest": execution.bundle.evidence_digest.hex,
            **parsed.as_json_object(),
        }

    def evidence(self, workspace: object, run_id: str) -> dict[str, Any]:
        read = read_run(_as_workspace(workspace), run_id)
        provenance = _provenance(read.provenance)
        return {
            "run_id": read.run_id,
            "status": read.status,
            "reasons": list(read.reasons),
            "execution": _bundle_view(read.execution),
            "derived": _bundle_view(read.derived),
            "run_record": dict(read.run_record),
            "provenance": {} if provenance is None else provenance,
            "verification": _verification_views(read),
            "assessment": dict(read.assessment),
            "canonical_trace": _canonical_trace(read) if read.status == "verified" else None,
        }
