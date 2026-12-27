"""RES-963 preview and admission at the API and run service boundaries."""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tools.mujoco_squat_authority import write_workspace

from dynamisbench.api import API_V1_PREFIX, create_app
from dynamisbench.pipeline.service import LocalRunService, RunServiceError
from dynamisbench.workspace import SourceCategory, initialize_workspace, open_workspace
from tests.api.workspace_routes import HEADERS, open_route
from tests.execution.mujoco.support import worker_python

STIFFNESS = {"study_id": "study.m1.qualification", "axes": ["f.m1.stiffness=0.9,1,1.1"]}
SQUAT = {
    "study_id": "st.squat.configuration",
    "axes": ["f.squat.integration-timestep=0.001,0.0005"],
}


def m1(root: Path) -> None:
    initial = Path(__file__).parents[1] / "fixtures/m1_qualification"
    initialize_workspace(root / "source", root / "evidence", sources=tuple(SourceCategory))
    for kind in ("study", "benchmark", "realization", "sut", "environment"):
        category = {"study": "studies", "benchmark": "benchmarks"}.get(kind, "realizations")
        target = root / "source" / category / kind
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy(initial / f"{kind}.json", target / "input.json")


def test_grid_matches_cli_and_refuses_unsupported_execution(tmp_path: Path) -> None:
    m1(tmp_path)
    with TestClient(create_app(run_service=LocalRunService())) as api:
        space = open_route(api, tmp_path / "source", tmp_path / "evidence")["workspace_id"]
        route = f"{API_V1_PREFIX}/workspaces/{space}/experiments"
        preview = api.post(route, headers=HEADERS, json={"action": "preview", **STIFFNESS})
        assert preview.status_code == 200, preview.text
        plan = preview.json()
        assert plan["cases"] == 3 and plan["replicates"] == 2
        rows = plan["instances"]
        assert len(rows) == 6 and len({r["fingerprint"] for r in rows}) == 3
        assert all("No reviewed adapter" in r["exclusion"] for r in rows)
        assert all(r["seed"] == "11" for r in rows)
        assert str(tmp_path) not in preview.text
        assert (
            api.post(
                route,
                headers=HEADERS,
                json={"action": "start", **STIFFNESS, "digest": plan["digest"]},
            ).status_code
            == 409
        )
        for axis in ("0.9,0.90", "NaN", "inf", "2", ",".join(str(i) for i in range(65))):
            result = api.post(
                route,
                headers=HEADERS,
                json={
                    "action": "preview",
                    "study_id": STIFFNESS["study_id"],
                    "axes": ["f.m1.stiffness=" + axis],
                },
            )
            assert result.status_code == 409
        assert (
            api.post(
                route, headers=HEADERS, json={"action": "preview", **STIFFNESS, "path": "extra"}
            ).status_code
            == 422
        )


def test_fresh_session_determinism_and_changed_source_refusal(tmp_path: Path) -> None:
    for name in ("a", "b"):
        m1(tmp_path / name)

    def preview(name: str, levels: str) -> dict[str, Any]:
        ws = open_workspace(tmp_path / name / "source", tmp_path / name / "evidence")
        return LocalRunService().experiment(
            ws, {**STIFFNESS, "action": "preview", "axes": ["f.m1.stiffness=" + levels]}
        )

    a = preview("a", "1,0.9,1.1")
    assert a == preview("b", "0.9,1.1,1")
    path = tmp_path / "b/source/realizations/realization/input.json"
    model = json.loads(path.read_text())
    model["description"] = "External revision B"
    path.write_text(json.dumps(model))
    b = preview("b", "0.9,1.1,1")
    assert a["digest"] != b["digest"]
    assert a["instances"][0]["fingerprint"] != b["instances"][0]["fingerprint"]
    with pytest.raises(RunServiceError, match="snapshot changed"):
        LocalRunService().experiment(
            open_workspace(tmp_path / "b/source", tmp_path / "b/evidence"),
            {**STIFFNESS, "action": "start", "digest": a["digest"]},
        )


def test_cancel_retry_and_revalidate_queued_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_workspace(tmp_path)
    ws = open_workspace(tmp_path / "source", tmp_path / "evidence")
    service = LocalRunService.with_worker_program(worker_python())
    plan = service.experiment(ws, {"action": "preview", **SQUAT})
    ids = [r["ordinal"] for r in plan["instances"] if not r["exclusion"]]
    assert len(ids) == 2
    gate = threading.Event()
    original = service.coordinator.prepare

    def hold(*args: Any, **kwargs: Any) -> Any:
        assert gate.wait(20)
        return original(*args, **kwargs)

    monkeypatch.setattr(service.coordinator, "prepare", hold)
    key = {"digest": plan["digest"]}
    try:
        service.experiment(ws, {"action": "start", **SQUAT, **key})
        with pytest.raises(RunServiceError, match="already has"):
            service.experiment(ws, {"action": "start", **SQUAT, **key})
        target = {**key, "ordinal": ids[1], "attempt": 1}
        service.experiment(ws, {"action": "cancel", **target})
        service.experiment(ws, {"action": "retry", **target})
        with pytest.raises(RunServiceError, match="current attempt"):
            service.experiment(ws, {"action": "cancel", **target})
        path = tmp_path / "source/studies/study/squat_configuration.json"
        study = json.loads(path.read_text())
        study["label"] = "Changed after preview"
        path.write_text(json.dumps(study))
        gate.set()
        import time

        attempts: list[list[dict[str, Any]]] = []
        for _ in range(500):
            status = service.experiment(ws, {"action": "status", **key})
            attempts = [status["instances"][i]["attempts"] for i in ids]
            if all(a[-1]["state"] == "refused" for a in attempts):
                break
            time.sleep(0.05)
        assert attempts[1][0]["state"] == "canceled"
        assert all("Study changed" in a[-1]["reason"] and a[-1]["run_id"] is None for a in attempts)
        assert not service.coordinator.session_runs(ws)
    finally:
        gate.set()
        service.close()


def test_reconstruct_two_revisions_and_refuse_modified_metadata(tmp_path: Path) -> None:
    from tools.reproduce_experiment import reproduce

    source = tmp_path / "original"
    m1(source)
    space = open_workspace(source / "source", source / "evidence")
    service = LocalRunService()
    a = service.experiment(space, {"action": "preview", **STIFFNESS})
    model = source / "source/realizations/realization/input.json"
    definition = json.loads(model.read_text())
    definition["description"] = "Revised input"
    definition["engine_configuration"] = [{"name": "integrator", "value": "implicitfast"}]
    definition["version"] = "1.1.0"
    study = source / "source/studies/study/input.json"
    revised_study = json.loads(study.read_text())
    revised_study["realizations"][0]["version"] = "1.1.0"
    study.write_text(json.dumps(revised_study))
    model.write_text(json.dumps(definition))
    b = service.experiment(space, {"action": "preview", **STIFFNESS})
    export = tmp_path / "experiment.json"
    manifest = {
        "schema": "dynamissimbench.experiment/1",
        "revisions": [{**STIFFNESS, "plan": v} for v in (a, b)],
    }
    export.write_text(json.dumps(manifest))
    result = reproduce(export, tmp_path / "clean")
    assert [p["digest"] for p in result["plans"]] == [a["digest"], b["digest"]]
    assert len(set(result["model_revisions"])) == 2
    assert result["plans"][0]["instances"] == 6
    with pytest.raises(ValueError, match="new destination"):
        reproduce(export, tmp_path / "clean")
    export.write_text(
        json.dumps({**manifest, "revisions": [{**STIFFNESS, "plan": b, "slot": "B"}]})
    )
    reproduce(export, tmp_path / "single")
    assert (tmp_path / "single/B/source").is_dir()
    assert not (tmp_path / "single/A").exists()
    a["instances"][0]["seed"] = "999"
    export.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="seed mismatch"):
        reproduce(export, tmp_path / "tampered")
    assert not (tmp_path / "tampered").exists()


def test_no_expansion_of_changed_study(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from dynamisbench.pipeline import coordinator
    from dynamisbench.pipeline.experiments import compile_grid

    write_workspace(tmp_path)
    ws = open_workspace(tmp_path / "source", tmp_path / "evidence")
    snapshot = compile_grid(ws, SQUAT)
    study_path = tmp_path / "source/studies/study/squat_configuration.json"
    study = json.loads(study_path.read_text())
    study["replicates"] = 1000
    study_path.write_text(json.dumps(study))

    def reject(*args: Any, **kwargs: Any) -> None:
        pytest.fail("changed authority reached expansion")

    monkeypatch.setattr(coordinator, "plan_study", reject)
    with pytest.raises(coordinator.PipelineError, match="Study changed"):
        coordinator.RunCoordinator().prepare(
            ws, "st.squat.configuration", "grid-0001", {}, snapshot=snapshot
        )


def test_late_cancel_does_not_overwrite_terminal_state() -> None:
    from dynamisbench.pipeline.coordinator import RunCoordinator, RunProgress

    progress = RunProgress("run-0000000000-001", "ws", "study", "case", {})
    coordinator = RunCoordinator()
    coordinator._runs[progress.run_id] = progress
    assert coordinator.cancel(progress.run_id)["state"] == "canceling"  # type: ignore[index]
    assert progress.state == "planning"
    progress.state = "completed"
    assert coordinator.cancel(progress.run_id)["state"] == "completed"  # type: ignore[index]
    assert progress.state == "completed"


def test_busy_slot_requeues_without_spending_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dynamisbench.pipeline.coordinator import PipelineError, RunBusyError

    write_workspace(tmp_path)
    ws = open_workspace(tmp_path / "source", tmp_path / "evidence")
    service = LocalRunService.with_worker_program(worker_python())
    req = {"study_id": "st.squat.configuration", "axes": ["f.squat.integration-timestep=0.001"]}
    preview = service.experiment(ws, {"action": "preview", **req})
    seen = []

    def busy_then_refuse(*args: Any, **kwargs: Any) -> None:
        seen.append(kwargs["attempt"])
        if len(seen) == 1:
            raise RunBusyError("busy")
        raise PipelineError("admission refused")

    monkeypatch.setattr(service.coordinator, "prepare", busy_then_refuse)
    service.experiment(ws, {"action": "start", **req, "digest": preview["digest"]})
    worker = service._experiments.worker
    if worker is not None:
        worker.join(10)
    result = service.experiment(ws, {"action": "status", "digest": preview["digest"]})
    assert seen == [1, 1]
    assert [a for row in result["instances"] for a in row["attempts"]] == [
        {"state": "refused", "reason": "admission refused", "run_id": None}
    ]
    service.close()


def test_preview_requires_asset_bytes_and_declared_identity(tmp_path: Path) -> None:
    import hashlib

    m1(tmp_path)
    model = tmp_path / "source/realizations/realization/input.json"
    asset = tmp_path / "source/realizations/model.xml"
    asset.write_bytes(b"<mujoco/>")
    definition = json.loads(model.read_text())
    declaration = {
        "asset_id": "geometry",
        "path": "realizations/model.xml",
        "description": "Synthetic geometry",
    }
    definition["assets"] = [declaration]
    model.write_text(json.dumps(definition))
    service = LocalRunService()
    space = open_workspace(tmp_path / "source", tmp_path / "evidence")
    request = {"action": "preview", **STIFFNESS}
    with pytest.raises(RunServiceError, match="asset"):
        service.experiment(space, request)
    declaration["sha256"] = hashlib.sha256(asset.read_bytes()).hexdigest()
    model.write_text(json.dumps(definition))
    original = service.experiment(space, request)
    asset.write_bytes(b"<mujoco><worldbody/></mujoco>")
    with pytest.raises(RunServiceError, match="asset"):
        service.experiment(space, request)
    declaration["sha256"] = hashlib.sha256(asset.read_bytes()).hexdigest()
    model.write_text(json.dumps(definition))
    assert service.experiment(space, request)["digest"] != original["digest"]
    service.close()


def test_sealed_membership_and_distinct_execution_required(tmp_path: Path) -> None:
    from tools.reproduce_experiment import _compare, _membership

    m1(tmp_path)
    ws = open_workspace(tmp_path / "source", tmp_path / "evidence")
    plan = LocalRunService().experiment(ws, {"action": "preview", **STIFFNESS})
    row = plan["instances"][1]
    study = next(d for d in plan["documents"] if d["kind"] == "study")
    link = {
        "plan_digest": plan["digest"],
        "ordinal": 1,
        "attempt": 1,
        "replicate": row["replicate"],
        "seed": row["seed"],
    }
    record = {
        "study": {k: study[k] for k in ("identifier", "version", "semantic_digest")},
        "factor_case": {"case_id": row["case_id"], "values": row["values"]},
        "experiment": link,
    }
    run = {
        "run_id": "run-0000000000-001",
        "run_record": record,
        "provenance": {"execution_fingerprint": row["fingerprint"]},
    }
    assert _membership({"plan": plan}, run).startswith("Historical sealed plan")
    row["attempts"].append({"state": "completed", "run_id": run["run_id"]})
    assert _membership({"plan": plan}, run).startswith("Current batch")
    row["attempts"][0]["run_id"] = "run-0000000000-002"
    with pytest.raises(ValueError, match="Conflicting current attempt"):
        _membership({"plan": plan}, run)
    link["seed"] = "999"
    with pytest.raises(ValueError, match="does not belong"):
        _membership({"plan": plan}, run)
    with pytest.raises(ValueError, match="distinct sealed executions"):
        _compare({"evidence": [{"execution": "a" * 64}] * 2}, [plan], ["A"], tmp_path, [tmp_path])
