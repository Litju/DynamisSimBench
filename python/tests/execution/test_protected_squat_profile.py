"""The candidate squat profile is a separate measured authority, not the pendulum pin."""

from __future__ import annotations

from pathlib import Path

from dynamisbench.adapters.mujoco.squat import contract, native, pins
from dynamisbench.execution.native_descriptors import SQUAT_DESCRIPTOR, SQUAT_POLICY
from dynamisbench.execution.native_harvest import NativeHarvestRequest
from dynamisbench.execution.protected_profile import build_protected_profile
from dynamisbench.execution.protected_squat_profile import (
    PinnedSquatProfile,
    build_protected_squat_profile,
    measure_squat_worker_identity,
)
from dynamisbench.planning.runspec import run_spec_fingerprint
from tests.execution.mujoco.support import worker_python
from tests.execution.mujoco_squat.test_squat_native_worker import _squat_setup


def _profile(identity: dict) -> PinnedSquatProfile:
    return build_protected_squat_profile(
        pins.platform_tag(),
        adapter_implementation_digest=identity["implementation_digest"],
        engine_version=identity["engine_version"],
        python_version=identity["python_version"],
    )


def _profile_for_digest(digest: str) -> PinnedSquatProfile:
    measured = measure_squat_worker_identity(worker_python())
    return build_protected_squat_profile(
        pins.platform_tag(),
        adapter_implementation_digest=digest,
        engine_version=measured["engine_version"],
        python_version=measured["python_version"],
    )


def test_the_measured_squat_identity_reconstructs_from_the_source() -> None:
    import dynamisbench

    identity = measure_squat_worker_identity(worker_python())
    profile = _profile(identity)

    assert profile.profile_family == "squat"
    assert profile.evidence_mode == "native"
    assert profile.adapter_implementation_digest == identity["implementation_digest"]
    assert profile.model_sha256 == contract.MODEL_SHA256
    assert profile.model_asset_relative == f"squat/{contract.MODEL_ASSET_PATH}"
    assert profile.steps == 5500
    assert profile.duration_s == 5.5
    assert profile.python_version == identity["python_version"]
    assert (
        profile.verify_production_identity(Path(dynamisbench.__file__).resolve().parent.parent)
        == identity["implementation_digest"]
    )


def test_the_profile_is_not_the_pendulum_profile() -> None:
    profile = _profile(measure_squat_worker_identity(worker_python()))
    pendulum = build_protected_profile(pins.platform_tag())

    assert profile.digest() != pendulum.digest()
    assert profile.model_sha256 != pendulum.model_sha256
    assert profile.adapter_id != pendulum.adapter_id
    assert profile.worker_relative_path != pendulum.worker_relative_path
    assert pendulum.evidence_mode == "receipt"
    assert pendulum.admits_native_output(object()) is False


def test_the_nominal_request_is_the_squat_authority(tmp_path: Path) -> None:
    _fixture, admission, _native, identity = _squat_setup(tmp_path)
    request = admission.request
    assert request is not None
    profile = _profile_for_digest(identity)

    assert profile.authority_refusals(request) == ()


def test_a_changed_configuration_is_refused(tmp_path: Path) -> None:
    _fixture, admission, _native, identity = _squat_setup(tmp_path)
    request = admission.request
    assert request is not None
    profile = _profile_for_digest(identity)
    target = next(
        index
        for index, factor in enumerate(request.run_spec.factors)
        if str(factor.factor_id) == "f.squat.descent-duration"
    )
    factor = request.run_spec.factors[target].model_copy(update={"value": 0.5})
    factors = (*request.run_spec.factors[:target], factor, *request.run_spec.factors[target + 1 :])
    spec = request.run_spec.model_copy(update={"factors": factors})
    changed = request.model_copy(
        update={"run_spec": spec, "execution_fingerprint": run_spec_fingerprint(spec)}
    )

    assert "f.squat.descent-duration value" in profile.authority_refusals(changed)


def test_a_changed_implementation_digest_is_refused(tmp_path: Path) -> None:
    _fixture, admission, _native, identity = _squat_setup(tmp_path)
    request = admission.request
    assert request is not None
    profile = _profile_for_digest(identity)
    changed = request.model_copy(
        update={"adapter": request.adapter.model_copy(update={"implementation_digest": "0" * 64})}
    )

    assert "adapter implementation digest" in profile.authority_refusals(changed)


def test_only_the_pinned_native_policy_and_descriptor_are_admitted(tmp_path: Path) -> None:
    _fixture, admission, _native, identity = _squat_setup(tmp_path)
    request = admission.request
    assert request is not None
    profile = _profile_for_digest(identity)
    admitted = NativeHarvestRequest(
        policy=SQUAT_POLICY,
        descriptor=SQUAT_DESCRIPTOR,
        run_id=request.run_id,
        execution_fingerprint=request.execution_fingerprint,
        adapter=request.adapter,
    )
    assert profile.admits_native_output(admitted) is True

    changed = NativeHarvestRequest(
        policy=SQUAT_POLICY.model_copy(update={"max_rows": 10}),
        descriptor=SQUAT_DESCRIPTOR,
        run_id=request.run_id,
        execution_fingerprint=request.execution_fingerprint,
        adapter=request.adapter,
    )
    assert profile.admits_native_output(changed) is False


def test_the_producer_record_is_correlated_with_the_profile(tmp_path: Path) -> None:
    _fixture, admission, _native, identity = _squat_setup(tmp_path)
    request = admission.request
    assert request is not None
    profile = _profile_for_digest(identity)
    record = {
        "schema": native.RECORD_SCHEMA,
        "run_id": str(request.run_id),
        "execution_fingerprint": request.execution_fingerprint.hex,
        "implementation_digest": request.adapter.implementation_digest,
        "model_sha256": contract.MODEL_SHA256,
        "engine": contract.ENGINE,
        "engine_version": contract.ENGINE_VERSION,
        "completed": True,
        "failure": "",
        "steps": 5500,
        "duration_s": 5.5,
        "timestep_s": 0.001,
        "sample_period_s": 0.01,
    }

    assert profile.native_record_refusals(record, request) == ()
    assert "completed" in profile.native_record_refusals({**record, "completed": False}, request)
    assert "steps" in profile.native_record_refusals({**record, "steps": 5501}, request)
    assert "model digest" in profile.native_record_refusals(
        {**record, "model_sha256": "0" * 64}, request
    )


def test_experiment_profile_pins_clock_and_configuration(tmp_path: Path) -> None:
    from dynamisbench.adapters.mujoco.squat import case
    from dynamisbench.execution.protected_squat_profile import pin_experiment_configuration

    _fixture, admission, _native, identity = _squat_setup(tmp_path)
    request = admission.request
    assert request is not None
    profile = _profile_for_digest(identity)
    values = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}
    assert pin_experiment_configuration(profile, values) is profile
    values["f.squat.integration-timestep"] = 0.0005
    fine = pin_experiment_configuration(profile, values)
    assert fine.steps == 11001 and abs(fine.duration_s - 5.5005) < 1e-9
    assert fine.digest() != profile.digest()
    assert fine.model_sha256 == profile.model_sha256
    assert fine.native_policy_sha256 == profile.native_policy_sha256
    assert "f.squat.integration-timestep value" in fine.authority_refusals(request)
    factors = tuple(
        f.model_copy(update={"value": values[str(f.factor_id)]}) for f in request.run_spec.factors
    )
    spec = request.run_spec.model_copy(update={"factors": factors})
    changed = request.model_copy(
        update={"run_spec": spec, "execution_fingerprint": run_spec_fingerprint(spec)}
    )
    assert fine.authority_refusals(changed) == ()
    assert "f.squat.integration-timestep value" in profile.authority_refusals(changed)
    record = {
        "configuration": case.configuration_from_values(values).as_json_object(),
        "steps": fine.steps,
        "duration_s": fine.duration_s,
    }
    assert "configuration" not in fine.native_record_refusals(record, changed)
    assert "configuration" in fine.native_record_refusals({**record, "configuration": {}}, changed)
    assert "steps" in fine.native_record_refusals({**record, "steps": 11000}, changed)
