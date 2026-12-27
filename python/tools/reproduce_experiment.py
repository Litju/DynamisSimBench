"""Recompile exported semantic snapshots in a fresh directory. Never execute a manifest."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from dynamisbench.adapters.mujoco.squat import contract, pins
from dynamisbench.pipeline.service import LocalRunService, RunServiceError
from dynamisbench.workspace import SourceCategory, initialize_workspace, open_workspace

# Filenames and destinations are fixed here. Manifest strings are never paths.
_FOLDERS = {
    "benchmark": "benchmarks/benchmark",
    "study": "studies/study",
    "realization": "realizations/realization",
    "environment": "realizations/environment",
    "sut": "realizations/sut",
}


def _rebuild(revision: dict[str, Any], root: Path) -> dict[str, Any]:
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
    if any(
        doc["kind"] == "realization"
        and doc["semantic_digest"] == pins.REALIZATION_SEMANTIC_DIGEST.hex
        for doc in docs
    ):
        asset = source / pins.MODEL_SOURCE_PATH
        asset.parent.mkdir(parents=True, exist_ok=True)
        asset.write_bytes(contract.model_bytes())
    return result


def reproduce(manifest: Path, destination: Path) -> dict[str, Any]:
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
        results = [
            _rebuild(item, path / slot)
            for item, slot in zip(data["revisions"], ("A", "B"), strict=False)
        ]
        # Commit only the verified workspace inputs. No downloaded run or verdict is trusted.
        path.rename(destination)
    models = [next(d for d in p["documents"] if d["kind"] == "realization") for p in results]
    return {
        "scope": "Recompiled plans only. No results, verdicts or external assets imported.",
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
    args = parser.parse_args()
    try:
        print(json.dumps(reproduce(args.manifest, args.destination), sort_keys=True))
    except (KeyError, ValueError, TypeError, RunServiceError, OSError) as error:
        parser.exit(
            2,
            f"Experiment refused ({type(error).__name__}). Check snapshots and destination.\n",
        )
