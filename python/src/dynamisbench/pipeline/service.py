"""Read-only run evidence facade for the application API (RES-569).

The API is an adapter: it never imports the evidence or pipeline layers. The composition
root hands the application this service, and the run routes ask it for plain JSON-shaped
values. Every value is read from validated authority or from sealed evidence re-verified on
the read; nothing is cached between requests.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from dynamisbench.evidence import VerificationResult
from dynamisbench.pipeline.reading import RunRead, list_run_ids, read_run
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


class LocalRunService:
    """Read-only run evidence for one application session (RES-569)."""

    def close(self) -> None:
        return None

    def runs(self, workspace: object) -> dict[str, Any]:
        space = _as_workspace(workspace)
        entries = [
            self._entry(read_run(space, run_id, with_series=False))
            for run_id in list_run_ids(space)
        ]
        entries.sort(key=lambda entry: entry["run_id"])
        return {"runs": entries}

    def _entry(self, read: RunRead) -> dict[str, Any]:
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
        metrics = _metric_views(read)
        adapter_checks = _adapter_check_views(read)
        verification = _verification_views(read)
        return {
            "run_id": read.run_id,
            "status": read.status,
            "reasons": list(read.reasons),
            "case_id": case_id,
            "configuration": configuration,
            "progress": None,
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
