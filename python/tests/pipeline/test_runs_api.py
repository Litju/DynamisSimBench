"""Read-only runs list and evidence routes over verified RES-569 sealed bundles."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient

from dynamisbench.adapters.mujoco.squat import pins
from dynamisbench.api import API_V1_PREFIX, create_app
from dynamisbench.pipeline import squat
from dynamisbench.pipeline.derivation import derive_run, derived_run_id
from dynamisbench.pipeline.service import LocalRunService
from dynamisbench.workspace import PersistenceClass
from tests.api.workspace_routes import HEADERS, client, open_route
from tests.pipeline.support import build_execution


@contextmanager
def _client() -> Iterator[TestClient]:
    with TestClient(create_app(run_service=LocalRunService())) as api:
        yield api


def _prepared_workspace(tmp_path: Path, api: TestClient) -> tuple[str, Path, str]:
    root = tmp_path / "workspace"
    workspace, run_id = build_execution(root)
    sealed = derive_run(workspace, run_id)
    assert sealed.evidence_digest.hex
    opened = open_route(api, root / "source", root / "evidence")
    return str(opened["workspace_id"]), root, run_id


def test_the_evidence_route_returns_the_verified_canonical_slice_and_provenance(
    tmp_path: Path,
) -> None:
    with _client() as api:
        workspace_id, root, run_id = _prepared_workspace(tmp_path, api)
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs"

        listing = api.get(base, headers=HEADERS)
        assert listing.status_code == 200, listing.text
        assert listing.headers["cache-control"] == "no-store"
        runs = listing.json()["runs"]
        assert len(runs) == 1
        entry = runs[0]
        assert entry["run_id"] == run_id
        assert entry["status"] == "verified"
        assert entry["case_id"] == "sealed-execution"
        assert entry["progress"] is None
        assert entry["completed"] is True
        assert entry["timestep_s"] == 0.001
        assert entry["duration_s"] == 5.5
        assert entry["frame_count"] == 551
        assert entry["checks"] == {"pass": 1, "fail": 0, "not_evaluated": 0, "reported": 0}
        assert entry["metrics"] == {"pass": 0, "fail": 0, "not_evaluated": 0, "reported": 1}
        assert entry["verification"] == {"pass": 3, "fail": 0, "not_evaluated": 0, "reported": 0}
        assert entry["execution_evidence_digest"] is not None
        assert entry["derived_evidence_digest"] is not None
        assert entry["trajectory_sha256"] == "b" * 64

        evidence = api.get(f"{base}/{run_id}/evidence", headers=HEADERS)
        assert evidence.status_code == 200, evidence.text
        assert evidence.headers["cache-control"] == "no-store"
        body = evidence.json()
        assert body["run_id"] == run_id
        assert body["status"] == "verified"
        assert body["reasons"] == []
        assert body["execution"]["valid"] is True
        assert body["derived"]["valid"] is True
        assert body["run_record"]["failure"] is None
        assert body["run_record"]["factor_case"]["case_id"] == "sealed-execution"
        assert set(body["run_record"]["factor_case"]["values"]) == {
            domain.factor_id for domain in pins.FACTOR_DOMAINS
        }
        assert body["assessment"]["claim"] == squat.CANONICAL_SLICE_CLAIM
        assert body["provenance"]["execution"]["run_id"] == run_id
        assert body["provenance"]["execution"]["outcome"] == "succeeded"
        assert body["provenance"]["adapter"]["adapter_id"] == "dynamisbench.mujoco.squat"
        assert set(body["provenance"]["definitions"]) == {
            "benchmark",
            "scenario",
            "realization",
            "system_under_test",
            "environment",
        }
        assert body["provenance"]["source_documents"]["benchmark:db.squat.back-squat@1.0.0"] == (
            "inputs/definitions/benchmark.json"
        )
        assert [check["status"] for check in body["verification"]] == ["pass", "pass", "pass"]
        assert [check["check_id"] for check in body["verification"]] == [
            "time-grid",
            "canonical-roundtrip",
            "knee-flexion-oracle",
        ]
        assert body["assessment"]["metrics"][0]["metric_id"] == "m.squat.knee-flexion.maximum"
        assert body["assessment"]["metrics"][0]["status"] == "reported"
        assert body["assessment"]["adapter_checks"][0]["criterion_id"] == "momentum"

        trace = body["canonical_trace"]
        assert trace["quantity_id"] == "q.squat.knee-flexion-left"
        assert trace["quantity_version"] == "1.0.0"
        assert trace["unit"] == "1"
        assert trace["frame_id"] == "joint-hinge"
        assert trace["transform"] == "identity@1.0.0"
        assert trace["source"] == "joint.knee_flexion_l.angle"
        assert trace["rows"] == 551
        assert len(trace["samples"]) == 551
        assert trace["samples"][0]["t"] == 0.0
        assert trace["samples"][-1]["t"] == 5.5
        assert len(trace["series_sha256"]) == 64
        assert trace["claim"] == squat.CANONICAL_SLICE_CLAIM
        assert trace["limitations"]
        assert str(root) not in evidence.text
        assert str(root) not in listing.text


def test_unknown_runs_are_rejected_and_unknown_workspaces_are_404(tmp_path: Path) -> None:
    with _client() as api:
        workspace_id, _root, _run_id = _prepared_workspace(tmp_path, api)
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs"
        missing = api.get(f"{base}/run-0000000000-999/evidence", headers=HEADERS)
        assert missing.status_code == 200
        body = missing.json()
        assert body["status"] == "rejected"
        assert body["reasons"]
        assert body["canonical_trace"] is None
        assert body["verification"] == []

        unknown = api.get(f"{API_V1_PREFIX}/workspaces/not-open/runs", headers=HEADERS)
        assert unknown.status_code == 404


def test_tampered_derived_evidence_is_reported_rejected_by_api(tmp_path: Path) -> None:
    with _client() as api:
        workspace_id, root, run_id = _prepared_workspace(tmp_path, api)
        from dynamisbench.workspace import open_workspace

        workspace = open_workspace(root / "source", root / "evidence")
        derived_root = workspace.location(PersistenceClass.SEALED_EVIDENCE).path / derived_run_id(
            run_id
        )
        series_path = derived_root / "canonical" / "series.parquet"
        series_path.write_bytes(series_path.read_bytes() + b"tampered")

        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs"
        evidence = api.get(f"{base}/{run_id}/evidence", headers=HEADERS)
        assert evidence.status_code == 200
        body = evidence.json()
        assert body["status"] == "rejected"
        assert body["derived"]["valid"] is False
        assert any("payload" in reason for reason in body["reasons"])
        assert body["run_record"] == {}
        assert body["provenance"] == {}
        assert body["assessment"] == {}
        assert body["canonical_trace"] is None

        listing = api.get(base, headers=HEADERS)
        assert listing.status_code == 200
        entries = listing.json()["runs"]
        assert entries == [
            {
                **_entry_shape(entries[0]),
                "run_id": run_id,
                "status": "rejected",
            }
        ]
        assert entries[0]["execution_evidence_digest"] is not None
        assert entries[0]["derived_evidence_digest"] is None


def _entry_shape(entry: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in entry.items() if key not in {"run_id", "status"}}


def test_the_canonical_payload_is_identical_across_identical_native_fixtures(
    tmp_path: Path,
) -> None:
    first, first_run = build_execution(tmp_path / "fixture-a")
    second, second_run = build_execution(tmp_path / "fixture-b")
    first_sealed = derive_run(first, first_run)
    second_sealed = derive_run(second, second_run)
    from dynamisbench.evidence import parse_run_id, verify_sealed_bundle

    first_bundle = verify_sealed_bundle(first, parse_run_id(derived_run_id(first_run))).bundle
    second_bundle = verify_sealed_bundle(second, parse_run_id(derived_run_id(second_run))).bundle
    assert first_bundle is not None and second_bundle is not None
    assert first_sealed.reference == second_sealed.reference
    assert (first_bundle.path / "canonical" / "series.parquet").read_bytes() == (
        second_bundle.path / "canonical" / "series.parquet"
    ).read_bytes()
    assert (
        hashlib.sha256(
            (first_bundle.path / "canonical" / "series.parquet").read_bytes()
        ).hexdigest()
        == hashlib.sha256(
            (second_bundle.path / "canonical" / "series.parquet").read_bytes()
        ).hexdigest()
    )


def test_run_routes_answer_503_without_an_injected_run_service(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    build_execution(root)
    request = {"study_id": "st.squat.configuration", "case_id": "nominal", "values": {}}
    with client() as api:
        opened = open_route(api, root / "source", root / "evidence")
        workspace = f"{API_V1_PREFIX}/workspaces/{opened['workspace_id']}"
        base = f"{workspace}/runs"
        run = "run-0000000000-569"
        assert api.get(f"{workspace}/studies", headers=HEADERS).status_code == 503
        assert api.get(base, headers=HEADERS).status_code == 503
        assert api.post(f"{base}/preflight", json=request, headers=HEADERS).status_code == 503
        assert api.post(base, json=request, headers=HEADERS).status_code == 503
        assert api.get(f"{base}/{run}/evidence", headers=HEADERS).status_code == 503
        assert api.get(f"{base}/{run}/progress", headers=HEADERS).status_code == 503
        assert api.post(f"{base}/{run}/cancel", headers=HEADERS).status_code == 503
        assert api.get(f"{base}/{run}/recording", headers=HEADERS).status_code == 503
        assert api.get(f"{base}/{run}/model", headers=HEADERS).status_code == 503
        assert api.get(f"{base}/{run}/frames/pose", headers=HEADERS).status_code == 503
