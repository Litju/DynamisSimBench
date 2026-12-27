"""RES-962 run service: catalogue, preflight, replay, restart and refusal behaviour."""

from __future__ import annotations

import io
import json
import threading
from pathlib import Path

import pyarrow.ipc as ipc
import pytest
from fastapi.testclient import TestClient

from dynamisbench.adapters.mujoco.squat import contract, pins
from dynamisbench.api import API_V1_PREFIX, create_app
from dynamisbench.evidence import (
    RunOutcome,
    create_staging_bundle,
    finalize_bundle,
    parse_run_id,
)
from dynamisbench.execution import RefusalCode
from dynamisbench.execution.protected_launch import ProtectedLaunchError
from dynamisbench.pipeline.coordinator import RunCoordinator
from dynamisbench.pipeline.derivation import derive_run, derived_run_id
from dynamisbench.pipeline.environments import WorkerEnvironments
from dynamisbench.pipeline.service import LocalRunService, RunServiceError
from dynamisbench.workspace import PersistenceClass, Workspace, open_workspace
from tests.api.workspace_routes import HEADERS, open_route
from tests.execution.mujoco.support import worker_python
from tests.pipeline.support import build_execution


def _sealed_replay_workspace(tmp_path: Path) -> tuple[Workspace, Path, str]:
    root = tmp_path / "workspace"
    workspace, run_id = build_execution(root, replay=True)
    derive_run(workspace, run_id)
    return workspace, root, run_id


def _open_with_service(api: TestClient, root: Path) -> str:
    opened = open_route(api, root / "source", root / "evidence")
    return str(opened["workspace_id"])


def test_the_replay_routes_serve_a_verified_run_and_refuse_tampering(tmp_path: Path) -> None:
    _workspace, root, run_id = _sealed_replay_workspace(tmp_path)
    with TestClient(create_app(run_service=LocalRunService())) as api:
        workspace_id = _open_with_service(api, root)
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs/{run_id}"

        recording = api.get(f"{base}/recording", headers=HEADERS)
        assert recording.status_code == 200, recording.text
        body = recording.json()
        assert body["recording_id"] == run_id
        assert body["kind"] == "run"
        assert body["frame_count"] == 551
        assert body["sample_period_s"] == 0.01
        assert len(body["body_names"]) == 17
        assert {group: len(columns) for group, columns in body["frame_groups"].items()} == {
            "pose": 119,
            "kinematics": 104,
            "kinetics": 79,
        }
        assert body["checks"]
        assert body["phase_spans"]

        for group in ("pose", "kinematics", "kinetics"):
            frames = api.get(f"{base}/frames/{group}", headers=HEADERS)
            assert frames.status_code == 200, frames.text
            assert frames.headers["content-type"] == "application/vnd.apache.arrow.stream"
            table = ipc.open_stream(io.BytesIO(frames.content)).read_all()
            assert table.schema.names[0] == "t"
            assert table.schema.names[1:] == body["frame_groups"][group]
            assert table.num_rows == 551

        model = api.get(f"{base}/model", headers=HEADERS)
        assert model.status_code == 200, model.text
        assert model.json()["model_sha256"] == contract.MODEL_SHA256
        assert model.json()["bodies"]

        derived_series = (
            _workspace.location(PersistenceClass.SEALED_EVIDENCE).path
            / derived_run_id(run_id)
            / "canonical"
            / "series.parquet"
        )
        derived_series.write_bytes(derived_series.read_bytes() + b"tampered")
        for path in ("recording", "model", "frames/pose"):
            refused = api.get(f"{base}/{path}", headers=HEADERS)
            assert refused.status_code == 409, (path, refused.text)
        evidence = api.get(f"{base}/evidence", headers=HEADERS).json()
        assert evidence["status"] == "rejected"
        assert evidence["canonical_trace"] is None


def test_a_fresh_session_reopens_the_same_verified_run_from_disk(tmp_path: Path) -> None:
    _workspace, root, run_id = _sealed_replay_workspace(tmp_path)
    with TestClient(create_app(run_service=LocalRunService())) as first:
        first_id = _open_with_service(first, root)
        before = first.get(
            f"{API_V1_PREFIX}/workspaces/{first_id}/runs/{run_id}/evidence",
            headers=HEADERS,
        ).json()
    with TestClient(create_app(run_service=LocalRunService())) as second:
        second_id = _open_with_service(second, root)
        after = second.get(
            f"{API_V1_PREFIX}/workspaces/{second_id}/runs/{run_id}/evidence",
            headers=HEADERS,
        ).json()
        recording = second.get(
            f"{API_V1_PREFIX}/workspaces/{second_id}/runs/{run_id}/recording",
            headers=HEADERS,
        )
        assert recording.status_code == 200
    assert after["status"] == "verified"
    assert after["execution"]["evidence_digest"] == before["execution"]["evidence_digest"]
    assert after["derived"]["evidence_digest"] == before["derived"]["evidence_digest"]
    assert after["provenance"] == before["provenance"]
    assert after["canonical_trace"] == before["canonical_trace"]


def test_incomplete_and_failed_sealed_runs_never_appear_verified(tmp_path: Path) -> None:
    root = tmp_path / "incomplete"
    workspace, run_id = build_execution(root, replay=True)
    service = LocalRunService()
    assert service.evidence(workspace, run_id)["status"] == "incomplete"
    assert service.evidence(workspace, run_id)["canonical_trace"] is None
    with pytest.raises(RunServiceError) as error:
        service.recording(workspace, run_id)
    assert error.value.kind == "not_found"

    failed_root = tmp_path / "failed"
    from tools.mujoco_squat_authority import write_workspace

    write_workspace(failed_root)
    failed_workspace = open_workspace(failed_root / "source", failed_root / "evidence")
    failed_id = "run-0000000000-570"
    staging = create_staging_bundle(failed_workspace, parse_run_id(failed_id))
    staging.write_payload(
        "diagnostics.json",
        json.dumps(
            {
                "schema_version": 1,
                "run_id": failed_id,
                "state": "canceled",
                "refusals": [{"code": "worker_canceled", "message": "canceled"}],
            }
        ).encode(),
    )
    staging.write_payload("logs/worker.stderr.txt", b"")
    finalize_bundle(staging, RunOutcome.FAILED)
    read = service.evidence(failed_workspace, failed_id)
    assert read["status"] == "failed"
    assert read["canonical_trace"] is None
    assert read["reasons"]
    with pytest.raises(RunServiceError) as failed_error:
        service.recording(failed_workspace, failed_id)
    assert failed_error.value.kind == "rejected"


def test_catalogue_and_preflight_bind_study_revision_worker_and_factors(tmp_path: Path) -> None:
    root = tmp_path / "squat"
    from tools.mujoco_squat_authority import write_workspace

    write_workspace(root)
    service = LocalRunService.with_worker_program(worker_python())
    with TestClient(create_app(run_service=service)) as api:
        workspace_id = _open_with_service(api, root)
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}"
        catalogue = api.get(f"{base}/studies", headers=HEADERS)
        assert catalogue.status_code == 200, catalogue.text
        studies = catalogue.json()["studies"]
        assert len(studies) == 1
        study = studies[0]
        assert study["study_id"] == "st.squat.configuration"
        assert study["executable"] is True
        assert study["reason"] == ""
        assert len(study["factors"]) == 6
        assert "nominal" in study["presets"]

        ready = api.post(
            f"{base}/runs/preflight",
            headers=HEADERS,
            json={"study_id": "st.squat.configuration", "case_id": "nominal", "values": {}},
        )
        assert ready.status_code == 200, ready.text
        first = ready.json()
        assert first["decision"] == "ready"
        assert first["refusals"] == []
        assert first["study"]["identifier"] == "st.squat.configuration"
        assert set(first["definitions"]) == {
            "benchmark",
            "scenario",
            "realization",
            "system_under_test",
            "environment",
        }
        assert first["adapter"]["adapter_id"] == pins.ADAPTER_ID
        assert first["configuration"]["f.squat.integration-timestep"] == 0.001

        changed = api.post(
            f"{base}/runs/preflight",
            headers=HEADERS,
            json={
                "study_id": "st.squat.configuration",
                "case_id": "half",
                "values": {"f.squat.integration-timestep": 0.0005},
            },
        )
        assert changed.status_code == 200, changed.text
        second = changed.json()
        assert second["decision"] == "ready"
        assert second["execution_fingerprint"] != first["execution_fingerprint"]
        assert second["configuration"]["f.squat.integration-timestep"] == 0.0005

        invalid = api.post(
            f"{base}/runs/preflight",
            headers=HEADERS,
            json={
                "study_id": "st.squat.configuration",
                "case_id": "invalid",
                "values": {"f.squat.descent-duration": 9.0},
            },
        )
        assert invalid.status_code == 409
        assert "outside the qualified range" in invalid.json()["error"]["message"]
        unknown = api.post(
            f"{base}/runs/preflight",
            headers=HEADERS,
            json={"study_id": "st.unknown", "case_id": "x", "values": {}},
        )
        assert unknown.status_code == 409

    # A changed study revision changes the bound semantic identity and fingerprint.
    study_path = root / "source" / "studies" / "study" / "squat_configuration.json"
    document = json.loads(study_path.read_text(encoding="utf-8"))
    document["description"] = document["description"] + " (revised)"
    study_path.write_text(json.dumps(document, indent=2), encoding="utf-8")
    with TestClient(
        create_app(run_service=LocalRunService.with_worker_program(worker_python()))
    ) as api:
        workspace_id = _open_with_service(api, root)
        changed_study = api.post(
            f"{API_V1_PREFIX}/workspaces/{workspace_id}/runs/preflight",
            headers=HEADERS,
            json={"study_id": "st.squat.configuration", "case_id": "nominal", "values": {}},
        ).json()
        assert changed_study["decision"] == "ready"
        assert changed_study["study"]["semantic_digest"] != first["study"]["semantic_digest"]


def test_one_active_run_queue_cancel_and_missing_route_are_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "squat"
    from tools.mujoco_squat_authority import write_workspace

    write_workspace(root)
    workspace = open_workspace(root / "source", root / "evidence")
    coordinator = RunCoordinator(WorkerEnvironments(worker_python()))
    entered = threading.Event()
    release = threading.Event()

    def blocked_route(prepared: object) -> object:
        entered.set()
        release.wait(5)
        raise ProtectedLaunchError(RefusalCode.WORKER_START_FAILED, "test refusal")

    monkeypatch.setattr(coordinator, "_route_for", blocked_route)
    service = LocalRunService(coordinator)
    try:
        started = service.start(
            workspace,
            {"study_id": "st.squat.configuration", "case_id": "nominal", "values": {}},
        )
        run_id = started["run_id"]
        assert started["active"] is True
        assert entered.wait(10), "the run did not reach the protected route"
        with pytest.raises(RunServiceError) as queued:
            service.start(
                workspace,
                {"study_id": "st.squat.configuration", "case_id": "nominal", "values": {}},
            )
        assert queued.value.kind == "refused"
        assert "already executing" in str(queued.value)

        canceling = service.cancel(workspace, run_id)
        assert canceling["state"] == "canceling"
        assert canceling["active"] is True
        release.set()
        coordinator.wait(run_id, timeout=10)
        final = service.progress(workspace, run_id)
        assert final is not None
        assert final["state"] == "canceled"
        assert final["active"] is False
        assert "canceled before the worker started" in final["message"]
        listed = service.runs(workspace)["runs"]
        assert [entry["run_id"] for entry in listed] == [run_id]
        assert listed[0]["status"] == "canceled"
        assert listed[0]["progress"]["state"] == "canceled"
    finally:
        release.set()
        service.close()


def test_study_and_run_routes_answer_503_without_a_service(tmp_path: Path) -> None:
    root = tmp_path / "squat"
    from tools.mujoco_squat_authority import write_workspace

    write_workspace(root)
    with TestClient(create_app()) as api:
        workspace_id = _open_with_service(api, root)
        base = f"{API_V1_PREFIX}/workspaces/{workspace_id}"
        assert api.get(f"{base}/studies", headers=HEADERS).status_code == 503
        response = api.post(
            f"{base}/runs/preflight",
            headers=HEADERS,
            json={"study_id": "st.squat.configuration", "case_id": "nominal", "values": {}},
        )
        assert response.status_code == 503
        started = api.post(
            f"{base}/runs",
            headers=HEADERS,
            json={"study_id": "st.squat.configuration", "case_id": "nominal", "values": {}},
        )
        assert started.status_code == 503
        assert (
            api.get(f"{base}/runs/run-0000000000-001/progress", headers=HEADERS).status_code == 503
        )
        assert (
            api.post(f"{base}/runs/run-0000000000-001/cancel", headers=HEADERS).status_code == 503
        )
