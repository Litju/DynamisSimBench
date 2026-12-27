"""Recompile exported semantic snapshots in a fresh directory. Never execute a manifest."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from dynamisbench.adapters.mujoco.squat import contract, pins
from dynamisbench.domain.spec.realizations import RealizationDefinition
from dynamisbench.materialization.schema import (
    MAX_ASSETS,
    MAX_BYTES_PER_ASSET,
    MAX_TOTAL_ASSET_BYTES,
)
from dynamisbench.pipeline.service import LocalRunService, RunServiceError
from dynamisbench.workspace import (
    PersistenceClass,
    SourceCategory,
    initialize_workspace,
    open_workspace,
    validate_logical_reference,
)

# Source document destinations are fixed by type. Assets use the workspace path validator.
_FOLDERS = {
    "benchmark": "benchmarks/benchmark",
    "study": "studies/study",
    "realization": "realizations/realization",
    "environment": "realizations/environment",
    "sut": "realizations/sut",
}


def _rebuild(revision: dict[str, Any], root: Path, assets: Path | None) -> dict[str, Any]:
    source, evidence = root / "source", root / "evidence"
    initialize_workspace(source, evidence, sources=tuple(SourceCategory))
    expected = revision["plan"]
    docs = expected["documents"]
    if not isinstance(docs, list) or len(docs) > 512:
        raise ValueError("Invalid document count")
    for index, doc in enumerate(docs):
        folder = source / _FOLDERS[doc["kind"]]
        folder.mkdir(exist_ok=True, parents=True)
        (folder / f"snapshot_{index}.json").write_text(doc["canonical_json"], encoding="utf-8")
    if any(
        doc["kind"] == "realization"
        and doc["semantic_digest"] == pins.REALIZATION_SEMANTIC_DIGEST.hex
        for doc in docs
    ):
        asset = source / pins.MODEL_SOURCE_PATH
        asset.parent.mkdir(parents=True, exist_ok=True)
        asset.write_bytes(contract.model_bytes())
    elif assets is not None:
        model = next(doc for doc in docs if doc["kind"] == "realization")
        definition = RealizationDefinition.model_validate_json(model["canonical_json"])
        if len(definition.assets) > MAX_ASSETS:
            raise ValueError("Asset count exceeds policy")
        total = 0
        for item in definition.assets:
            if not item.sha256:
                raise ValueError("An external model asset has no content identity")
            segments = validate_logical_reference(
                item.path, persistence_class=PersistenceClass.SOURCE_AUTHORITY
            )
            target = source.joinpath(*segments)
            target.parent.mkdir(exist_ok=True, parents=True)
            # Only portable, typed asset paths in the fresh private tree. Refuse collisions.
            origin = assets / str(item.sha256)
            if not origin.is_file() or origin.is_symlink():
                raise ValueError("Missing external asset")
            with origin.open("rb") as src, target.open("xb") as out:
                size = 0
                while chunk := src.read(65536):
                    size += len(chunk)
                    total += len(chunk)
                    if size > MAX_BYTES_PER_ASSET or total > MAX_TOTAL_ASSET_BYTES:
                        raise ValueError("Asset exceeds policy")
                    out.write(chunk)
    service = LocalRunService()
    try:
        result = service.experiment(
            open_workspace(source, evidence),
            {"action": "preview", "study_id": revision["study_id"], "axes": revision["axes"]},
        )
    finally:
        service.close()
    for key in ("digest", "cases", "replicates", "documents"):
        if result[key] != expected[key]:
            raise ValueError(f"Recompiled {key} mismatch")
    if len(result["instances"]) != len(expected["instances"]):
        raise ValueError("Instance count mismatch")
    for current, recorded in zip(result["instances"], expected["instances"], strict=True):
        for key in current:
            if key not in ("attempts", "exclusion") and current[key] != recorded[key]:
                raise ValueError(f"Recompiled instance {key} mismatch")
    return result


def _project_provenance(provenance: dict[str, Any]) -> dict[str, Any]:
    """Match the workbench's projection while retaining all sealed provenance fields."""
    projected = dict(provenance)
    execution = projected.pop("execution")
    projected.update(
        execution_run_id=execution["run_id"],
        execution_evidence_digest=execution["evidence_digest"],
        execution_outcome=execution["outcome"],
        native=execution["native"],
        definitions={
            kind: {**identity, "semantic_digest": identity["semantic_digest"]["hex"]}
            for kind, identity in provenance["definitions"].items()
        },
    )
    return projected


def _membership(revision: dict[str, Any], run: dict[str, Any]) -> str:
    plan = revision["plan"]
    record = run["run_record"]
    link = record.get("experiment")
    if not link or link["plan_digest"] != plan["digest"]:
        return "Historical run · no membership in this experiment claimed"
    index, number = link["ordinal"], link["attempt"]
    if not 0 <= index < len(plan["instances"]) or not 1 <= number <= 8:
        raise ValueError("Invalid experiment position")
    row = plan["instances"][index]
    study = next(d for d in plan["documents"] if d["kind"] == "study")
    if (
        record["study"] != {k: study[k] for k in ("identifier", "version", "semantic_digest")}
        or row["fingerprint"] != run["provenance"]["execution_fingerprint"]
        or row["case_id"] != record["factor_case"]["case_id"]
        or row["values"] != record["factor_case"]["values"]
        or row["replicate"] != link["replicate"]
        or row["seed"] != link["seed"]
    ):
        raise ValueError("Sealed attempt does not belong to this instance")
    prefix = "Historical sealed plan"
    if len(row["attempts"]) >= number:
        attempt = row["attempts"][number - 1]
        if attempt["run_id"] != run["run_id"] or attempt["state"] != "completed":
            raise ValueError("Conflicting current attempt")
        prefix = "Current batch"
    return (
        f"{prefix} · instance {index} · {row['case_id']} · replicate {link['replicate']}"
        f" · attempt {number}"
    )


def _compare(
    data: dict[str, Any],
    results: list[dict[str, Any]],
    slots: list[str],
    path: Path,
    roots: list[Path],
) -> None:
    """Re-read original sealed bundles and rebuild the report without trusting exported values."""
    if len(roots) not in (1, 2) or len(data["evidence"]) != 2:
        raise ValueError("Provide --evidence for each original evidence directory")
    if data["evidence"][0]["execution"] == data["evidence"][1]["execution"]:
        raise ValueError("Choose distinct sealed executions")
    verified = []
    service = LocalRunService()
    try:
        for i, ref in enumerate(data["evidence"]):
            run_id = ref["run_id"]
            if not re.fullmatch(r"run-[0-9a-f]{10}-[0-9]{3}", run_id):
                raise ValueError("Invalid run identifier")
            slot = min(i, len(results) - 1)
            workspace = open_workspace(path / slots[slot] / "source", roots[min(i, len(roots) - 1)])
            run = service.evidence(workspace, run_id)
            if run["status"] != "verified" or not run["canonical_trace"]:
                raise ValueError("No verified canonical trace")
            fingerprint = run["provenance"]["execution_fingerprint"]
            if not any(row["fingerprint"] == fingerprint for row in results[slot]["instances"]):
                raise ValueError("Execution fingerprint does not match the recompiled grid")
            link = run["run_record"].get("experiment")
            if (
                ref["execution"] != run["execution"]["evidence_digest"]
                or ref["derived"] != run["derived"]["evidence_digest"]
                or ref["trace"] != run["canonical_trace"]
                or ref.get("experiment") != link
                or ref["metrics"] != run["assessment"]["metrics"]
                or ref["checks"] != run["assessment"]["adapter_checks"]
                or ref["provenance"] != _project_provenance(run["provenance"])
                or ref["case_id"] != run["run_record"]["factor_case"]["case_id"]
                or ref.get("study") != run["run_record"].get("study")
                or ref["membership"] != _membership(data["revisions"][slot], run)
                or ref["status"] != run["status"]
                or ref["reasons"] != run["reasons"]
            ):
                raise ValueError("Comparison differs from sealed evidence")
            checks = [
                {
                    k: v
                    for k, v in check.items()
                    if k not in ("version", "applicability", "capability")
                }
                for check in run["verification"]
            ]
            if checks != ref["verification"]:
                raise ValueError("Verification record mismatch")
            verified.append(run)
    finally:
        service.close()
    a, b = [r["canonical_trace"] for r in verified]
    if any(
        a[k] != b[k]
        for k in (
            "quantity_id",
            "quantity_version",
            "unit",
            "frame_id",
            "sign_convention",
            "sampling_kind",
            "time_basis",
            "transform",
            "source",
        )
    ):
        raise ValueError("Incompatible canonical metadata")
    rows = []
    for x, y in zip(a["samples"], b["samples"], strict=True):
        if x["t"] != y["t"]:
            raise ValueError("Different time grids")
        rows.append(
            {"t": x["t"], "a": x["value"], "b": y["value"], "residual": y["value"] - x["value"]}
        )
    if rows != data["samples"]:
        raise ValueError("Exported residuals differ from verified samples")
    report = [
        "DynamisSimBench · Reproduced comparison",
        a["quantity_id"] + " · " + a["unit"],
        "B minus A on identical timestamps",
    ]
    for r in verified:
        report.extend(
            [r["run_id"], r["execution"]["evidence_digest"], r["derived"]["evidence_digest"]]
        )
        for item in [
            *r["verification"],
            *r["assessment"]["metrics"],
            *r["assessment"]["adapter_checks"],
        ]:
            report.append(f"{item['label']} · {item['status']} · {item['value']} {item['unit']}")
    report.append("time (s)\tA\tB\tB minus A")
    report.extend("\t".join(map(str, row.values())) for row in rows)
    (path / "comparison.txt").write_text("\n".join(report), encoding="utf-8")
    (path / "comparison.json").write_text(
        json.dumps(
            {"runs": [r["run_id"] for r in verified], "samples": rows, "evidence": verified},
            allow_nan=False,
            sort_keys=True,
        ),
        encoding="utf-8",
    )


def reproduce(
    manifest: Path,
    destination: Path,
    *,
    assets: Path | None = None,
    evidence: list[Path] | None = None,
) -> dict[str, Any]:
    """Reconstruct only source authority. Existing destinations are never reused."""
    if manifest.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Manifest exceeds 16 MiB")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if data["schema"] != "dynamissimbench.experiment/1" or len(data["revisions"]) not in (1, 2):
        raise ValueError("Invalid experiment schema or revision count")
    if destination.exists():
        raise ValueError("Choose a new destination")
    with TemporaryDirectory(dir=destination.parent) as temp:
        path = Path(temp) / "reconstructed"
        path.mkdir()
        slots = [item.get("slot", "AB"[i]) for i, item in enumerate(data["revisions"])]
        if slots not in (["A"], ["B"], ["A", "B"]):
            raise ValueError("Invalid revision slots")
        results = [
            _rebuild(item, path / slot, assets)
            for item, slot in zip(data["revisions"], slots, strict=True)
        ]
        if data.get("evidence") is not None:
            _compare(data, results, slots, path, evidence or [])
        # Commit only the verified workspace inputs. No downloaded run or verdict is trusted.
        path.rename(destination)
    models = [next(d for d in p["documents"] if d["kind"] == "realization") for p in results]
    return {
        "scope": "Recompiled inputs and reproduced the comparison from sealed evidence."
        if data.get("evidence") is not None
        else "Recompiled plans only. No run results imported.",
        "plans": [
            {
                "digest": p["digest"],
                "instances": len(p["instances"]),
                "fingerprints": [r["fingerprint"] for r in p["instances"]],
            }
            for p in results
        ],
        "model_revisions": [m["semantic_digest"] for m in models],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--assets", type=Path, help="Directory containing model assets named by SHA-256"
    )
    parser.add_argument(
        "--evidence",
        type=Path,
        action="append",
        help="Sealed evidence root, once for shared runs or once per side",
    )
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                reproduce(
                    args.manifest, args.destination, assets=args.assets, evidence=args.evidence
                ),
                sort_keys=True,
            )
        )
    except (KeyError, ValueError, TypeError, RunServiceError, OSError) as error:
        parser.exit(
            2,
            f"Experiment refused ({type(error).__name__}). Check snapshots and destination.\n",
        )
