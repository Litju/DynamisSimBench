"""Mechanical-consistency comparison with the equivalent MuJoCo model (RES-1010)."""

from __future__ import annotations

import copy
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from tools import opensim_moco_mujoco_comparison as tool

from dynamisbench.adapters.opensim.optimal_control import fixture
from dynamisbench.comparison.pins import PROTOCOL_SEMANTIC_DIGEST

PYTHON_DIRECTORY = Path(__file__).resolve().parents[3]
WORKER_PYTHON = (
    PYTHON_DIRECTORY
    / "worker-mujoco"
    / ".venv"
    / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
)


def test_equivalent_model_xml_declares_the_fixture_model_without_contacts() -> None:
    xml = tool.equivalent_model_xml_bytes().decode("utf-8")
    assert f"0 {-fixture.GRAVITY_M_S2:.12g} 0" in xml
    assert "<geom" not in xml and "contact" not in xml
    assert 'damping="0"' in xml and 'armature="0"' in xml
    for spec in fixture.BODY_SPECS:
        assert f'name="{spec.name}"' in xml
        assert f'mass="{spec.mass_kg:.12g}"' in xml
        inertia = " ".join(f"{value:.12g}" for value in spec.inertia_kg_m2[:3])
        assert f'diaginertia="{inertia}"' in xml
    for actuator in fixture.ACTUATOR_SPECS:
        assert f'name="{actuator.name}"' in xml
        assert f'gear="{actuator.optimal_force_nm:.12g}"' in xml


def test_pinned_res571_protocol_refuses_these_operations_without_change() -> None:
    admission = tool.protocol_admission()
    assert admission["protocol_digest"]["hex"] == PROTOCOL_SEMANTIC_DIGEST.hex
    assert admission["admitted"] is False
    assert admission["pinned_protocol_changed"] is False
    assert "separate mechanical-consistency check" in admission["classification"]
    assert "separate mechanical-consistency check" in admission["conclusion"]
    acceleration = admission["probes"]["instantaneous_acceleration_same_operation"]
    assert acceleration["admissible"] is False
    assert "unknown_quantity" in acceleration["refusal_codes"]
    assert "adapter_identity_mismatch" in acceleration["refusal_codes"]
    optimal_control = admission["probes"]["optimal_control_operation"]
    assert optimal_control["admissible"] is False
    assert "operation_not_comparable" in optimal_control["refusal_codes"]
    assert "adapter_identity_mismatch" in optimal_control["refusal_codes"]
    refusals = {entry["quantity"]: entry for entry in admission["non_comparable_quantities"]}
    assert set(refusals) == {"objective_values", "optimal_controls", "solver_residuals"}
    assert all(entry["status"] == "refused_non_comparable" for entry in refusals.values())
    assert all(entry["reason"].strip() for entry in refusals.values())
    assert "optimization" in refusals["objective_values"]["reason"].lower()


def _synthetic_view_script(view_path: Path, report_path: Path) -> str:
    return f"""
import json
import sys
from pathlib import Path

sys.path.insert(0, {str(PYTHON_DIRECTORY)!r})
from dynamisbench.adapters.opensim.optimal_control import analytic, fixture
from tools.opensim_moco_mujoco_comparison import compare_view, validate_report

mesh = 20
oracle = analytic.solve_oracle(0, 1.0)
rows = 2 * mesh + 1
times = [index * fixture.DURATION_S / (2 * mesh) for index in range(rows)]
states, controls = oracle.evaluate(times)
series = {{}}
def add(name, values):
    series[name] = list(values)
add("state.hip_angle", [state[0] for state in states])
add("state.knee_angle", [state[1] for state in states])
add("state.hip_speed", [state[2] for state in states])
add("state.knee_speed", [state[3] for state in states])
add("control.tau_hip", [control[0] for control in controls])
add("control.tau_knee", [control[1] for control in controls])
for name in (
    "body.thigh.origin",
    "body.thigh.com",
    "body.shank.origin",
    "body.shank.com",
    "joint.hip.position",
    "joint.knee.position",
):
    values = [analytic.body_positions(state[0], state[1])[name] for state in states]
    add(f"{{name}}.x", [value[0] for value in values])
    add(f"{{name}}.y", [value[1] for value in values])
    add(f"{{name}}.z", [0.0 for _ in values])
view = {{
    "run_id": "run-0001",
    "task": "prediction",
    "execution_evidence_digest": "a" * 64,
    "derived_evidence_digest": "b" * 64,
    "trajectory_sha256": "c" * 64,
    "rows": rows,
    "sample_period_s": fixture.DURATION_S / (2 * mesh),
    "duration_s": fixture.DURATION_S,
    "finest_mesh_intervals": mesh,
    "configuration": {{}},
    "problem": fixture.problem_object(),
    "series": [{{"name": name, "values": values}} for name, values in series.items()],
}}
report = compare_view(view)
problems = validate_report(report)
Path({str(report_path)!r}).write_text(
    json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
)
print(json.dumps({{
    "problems": problems,
    "overall": report["overall_status"],
    "acceleration": report["instantaneous_acceleration"]["status"],
    "positions": report["instantaneous_positions"]["status"],
    "replay": report["forward_replay"]["status"],
    "accel_error": report["instantaneous_acceleration"]["max_abs_error_rad_s2"],
    "position_error": report["instantaneous_positions"]["max_abs_error_m"],
    "replay_angle": report["forward_replay"]["max_abs_angle_error_rad"],
    "replay_speed": report["forward_replay"]["max_abs_speed_error_rad_s"],
}}))
"""


def test_real_mujoco_mechanical_comparison_passes_predeclared_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not WORKER_PYTHON.is_file():
        pytest.skip("the isolated worker-mujoco environment is not provisioned")
    script = tmp_path / "compare.py"
    report_path = tmp_path / "comparison.json"
    script.write_text(_synthetic_view_script(tmp_path / "view.json", report_path), encoding="utf-8")
    completed = subprocess.run(
        [str(WORKER_PYTHON), "-I", str(script)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-3000:]
    result: dict[str, Any] = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result["problems"] == []
    assert result["overall"] == "pass"
    assert result["acceleration"] == "pass"
    assert result["positions"] == "pass"
    assert result["replay"] == "pass"
    assert 0.0 <= result["accel_error"] <= tool.ACCELERATION_ABSOLUTE_LIMIT_RAD_S2
    assert 0.0 <= result["position_error"] <= tool.POSITION_ABSOLUTE_LIMIT_M
    assert 0.0 <= result["replay_angle"] <= tool.REPLAY_ANGLE_LIMIT_RAD
    assert 0.0 <= result["replay_speed"] <= tool.REPLAY_SPEED_LIMIT_RAD_S
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["forward_replay"]["not_an_optimization"] is True
    assert report["forward_replay"]["label"].startswith("forward replay")
    assert report["protocol_admission"]["admitted"] is False
    assert tool.validate_report(report) == []
    assert tool.main(["--check", str(report_path)]) == 0

    tampered = copy.deepcopy(report)
    tampered["predeclared_limits"]["instantaneous_acceleration_rad_s2"]["limit"] = 1.0
    assert "predeclared_limits.instantaneous_acceleration_rad_s2" in tool.validate_report(tampered)
    tampered = copy.deepcopy(report)
    tampered["forward_replay"]["not_an_optimization"] = False
    assert "forward_replay.status" in tool.validate_report(tampered)
    tampered = copy.deepcopy(report)
    tampered["protocol_admission"]["admitted"] = True
    assert "protocol_admission.admitted" in tool.validate_report(tampered)
    tampered = copy.deepcopy(report)
    tampered["explicit_refusals"] = [
        item for item in tampered["explicit_refusals"] if item["quantity"] != "solver_residuals"
    ]
    assert "explicit_refusals.quantities" in tool.validate_report(tampered)
    tampered = copy.deepcopy(report)
    tampered["instantaneous_acceleration"]["status"] = "fail"
    assert "instantaneous_acceleration.status" in tool.validate_report(tampered)
