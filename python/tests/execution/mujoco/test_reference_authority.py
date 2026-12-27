"""Independent verification of the pinned RES-550 reference authority.

The adapter refuses a request whose resolved semantic digests are not the reviewed
definitions it was compiled for. These tests prove that the pins are current and that the
accepted test fixture independently re-authors the same meaning. They do not run MuJoCo;
the real-process refusal tests live in ``test_adversarial_authority.py``.
"""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from pathlib import Path

import pytest

from dynamisbench.adapters.mujoco import reference, reference_case
from dynamisbench.domain.spec.benchmark import BenchmarkRelease
from dynamisbench.domain.spec.quantities import Handedness, QuantityDefinition, SignConvention
from dynamisbench.identity import semantic_sha256
from dynamisbench.planning.runspec import run_spec_fingerprint
from tests.execution.mujoco.support import (
    ExecutionFixture,
    _qualification_environment,
    benchmark_release,
    environment_definition,
    historical_benchmark_release,
    historical_realization_definition,
    realization_definition,
    system_under_test,
    worker_python,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
RES565_GOLDEN = REPO_ROOT / "evidence" / "RES-565" / "gravity-metadata-golden.json"


def _pinned() -> dict[str, str]:
    return {
        "benchmark": reference.BENCHMARK_SEMANTIC_DIGEST.hex,
        "scenario": reference.SCENARIO_SEMANTIC_DIGEST.hex,
        "realization": reference.REALIZATION_SEMANTIC_DIGEST.hex,
        "system_under_test": reference.SUT_SEMANTIC_DIGEST.hex,
        "environment_windows_x86_64": reference.ENVIRONMENT_SEMANTIC_DIGESTS["windows-x86-64"].hex,
        "environment_linux_x86_64": reference.ENVIRONMENT_SEMANTIC_DIGESTS["linux-x86-64"].hex,
    }


def test_the_pins_are_the_digests_of_the_canonical_definitions() -> None:
    observed = reference_case.reference_authority_matches_definitions()

    assert observed == _pinned()


def test_the_accepted_fixture_reauthors_the_pinned_reference_meaning(
    mujoco_identity: dict,
) -> None:
    """The qualification fixture is an independent re-authoring, not an import of the pins.

    ``tests.execution.mujoco.support`` constructs the definitions itself from the physical
    constants and the installed identity. If either the fixture or the production canonical
    definitions change meaning, this comparison fails and the pin must be reviewed.
    """
    benchmark = benchmark_release()
    realization = realization_definition(
        asset_sha256=reference.MODEL_SHA256,
        engine_version=mujoco_identity["engine_version"],
    )
    sut = system_under_test(asset_sha256=reference.MODEL_SHA256)
    environment = environment_definition(mujoco_identity)

    assert semantic_sha256(benchmark) == reference.BENCHMARK_SEMANTIC_DIGEST
    assert semantic_sha256(benchmark.scenarios[0]) == reference.SCENARIO_SEMANTIC_DIGEST
    assert semantic_sha256(realization) == reference.REALIZATION_SEMANTIC_DIGEST
    assert semantic_sha256(sut) == reference.SUT_SEMANTIC_DIGEST
    assert semantic_sha256(environment) == reference.environment_semantic_digest_for(
        reference.platform_tag()
    )


def test_the_planned_reference_execution_is_the_canonical_run_spec(
    mujoco_fixture: ExecutionFixture,
) -> None:
    """Planning the accepted fixture must produce the canonical reference execution."""
    canonical = reference_case.run_spec(platform_tag=reference.platform_tag())

    assert mujoco_fixture.run.spec == canonical
    assert mujoco_fixture.run.fingerprint == run_spec_fingerprint(canonical)
    assert canonical.seed == reference.SEED
    assert canonical.outcomes == (reference.OUTCOME,)
    assert canonical.factors[0].value == reference.GRAVITY_M_S2


def test_the_reference_model_is_the_declared_realization_asset() -> None:
    realization = reference_case.realization_definition()

    assert realization.assets[0].path == reference.MODEL_SOURCE_PATH
    assert realization.assets[0].sha256 == reference.MODEL_SHA256
    assert semantic_sha256(reference_case.benchmark_release()) == (
        reference.BENCHMARK_SEMANTIC_DIGEST
    )


def test_the_two_qualified_platforms_have_independent_environment_authority() -> None:
    windows = reference_case.environment_definition(platform_tag="windows-x86-64")
    linux = reference_case.environment_definition(platform_tag="linux-x86-64")

    assert windows.environment_id != linux.environment_id
    assert semantic_sha256(windows) != semantic_sha256(linux)
    assert reference.expected_environment_id_for("windows-x86-64") == str(windows.environment_id)


def test_the_isolated_worker_discovers_its_qualified_platform_without_ambient_state(
    tmp_path: Path,
) -> None:
    try:
        expected = reference.platform_tag()
    except reference.ReferencePlatformError as error:
        pytest.skip(str(error))
    script = (
        "import platform;"
        "setattr(platform, '_wmi_query', "
        "lambda *a, **k: (_ for _ in ()).throw(OSError('simulated WMI failure')));"
        "setattr(platform, '_uname_cache', None);"
        "from dynamisbench.adapters.mujoco import reference;"
        "print(reference.platform_tag())"
    )
    environment = _qualification_environment(tmp_path)
    assert "PROCESSOR_ARCHITECTURE" not in environment
    assert "PROCESSOR_ARCHITEW6432" not in environment
    completed = subprocess.run(
        [str(worker_python()), "-I", "-c", script],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == expected
    if sys.platform != "win32":
        assert expected == f"linux-{platform.machine().lower().replace('_', '-')}"


def _gravity(benchmark: BenchmarkRelease) -> QuantityDefinition:
    return next(
        quantity
        for quantity in benchmark.quantities
        if str(quantity.quantity_id) == "q.pendulum.gravity"
    )


def test_the_gravity_metadata_declares_scalar_magnitude_along_world_minus_z() -> None:
    gravity = _gravity(reference_case.benchmark_release())

    assert gravity.version == "1.0.1"
    assert gravity.unit.expression == reference.GRAVITY_UNIT
    assert gravity.dimension.length == 1
    assert gravity.dimension.time == -2
    assert gravity.frame.frame_id == "world"
    assert gravity.frame.parent == "global"
    assert gravity.frame.handedness is Handedness.RIGHT
    assert gravity.sign_convention.positive_direction == (
        "positive scalar magnitude of gravitational acceleration along world -z (downward)"
    )
    assert gravity.sign_convention.notes == (
        "The world-frame vector is (0, 0, -g); the canonical quantity value is the positive "
        "scalar magnitude in m/s^2.",
    )
    assert "world-frame vector (0, 0, -g)" in gravity.description
    assert "positive scalar magnitude" in gravity.description

    for quantity_id in ("q.pendulum.hinge-angle", "q.pendulum.hinge-angular-velocity"):
        quantity = next(
            item
            for item in reference_case.benchmark_release().quantities
            if str(item.quantity_id) == quantity_id
        )
        assert quantity.version == "1.0.0"
        assert quantity.sign_convention.positive_direction == (
            "positive rotation about +y by the right-hand rule"
        )
        assert quantity.sign_convention.notes == ()


def test_a_changed_gravity_sign_convention_changes_the_benchmark_identity() -> None:
    benchmark = reference_case.benchmark_release()
    quantities: list[dict[str, object]] = []
    for quantity in benchmark.quantities:
        payload = quantity.model_dump(mode="python")
        if str(quantity.quantity_id) == "q.pendulum.gravity":
            payload["sign_convention"] = SignConvention(
                positive_direction="positive rotation about +y by the right-hand rule"
            ).model_dump(mode="python")
        quantities.append(payload)
    payload = benchmark.model_dump(mode="python")
    payload["quantities"] = tuple(quantities)
    changed = benchmark.model_validate(payload)

    assert changed.version == benchmark.version == "1.0.1"
    assert semantic_sha256(changed) != reference.BENCHMARK_SEMANTIC_DIGEST


def test_the_historical_1_0_0_definitions_reproduce_the_historical_digests() -> None:
    historical_benchmark = historical_benchmark_release()
    historical_realization = historical_realization_definition(
        asset_sha256=reference.MODEL_SHA256,
        engine_version=reference.ENGINE_VERSION,
    )

    assert (
        semantic_sha256(historical_benchmark)
        == (reference.HISTORICAL_BENCHMARK_SEMANTIC_DIGESTS["1.0.0"])
    )
    assert (
        semantic_sha256(historical_realization)
        == (reference.HISTORICAL_REALIZATION_SEMANTIC_DIGESTS["1.0.0"])
    )
    assert reference.BENCHMARK_VERSION == "1.0.1"
    assert reference.REALIZATION_VERSION == "1.0.1"
    assert reference.SCENARIO_VERSION == "1.0.0"
    assert reference.SUT_VERSION == "1.0.0"
    assert reference.ENVIRONMENT_VERSION == "1.0.0"
    assert semantic_sha256(historical_benchmark) != reference.BENCHMARK_SEMANTIC_DIGEST
    assert semantic_sha256(historical_realization) != reference.REALIZATION_SEMANTIC_DIGEST


def test_the_res565_gravity_golden_vector_reproduces() -> None:
    committed = json.loads(RES565_GOLDEN.read_text(encoding="utf-8"))

    assert committed == reference_case.gravity_metadata_golden_vector()
