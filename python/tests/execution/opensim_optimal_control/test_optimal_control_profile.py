"""The OpenSim optimal-control protected profile pins its exact configuration."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from dynamisbench.adapters.opensim.optimal_control import fixture, native_descriptors, pins
from dynamisbench.adapters.opensim.optimal_control.protected_profile import (
    build_protected_optimal_control_profile,
)
from tests.execution.opensim_optimal_control import support

_NOMINAL = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}


def _profile(identity: dict[str, object], values: dict[str, float]):
    return build_protected_optimal_control_profile(
        pins.platform_tag(),
        adapter_implementation_digest=str(identity["implementation_digest"]),
        engine_version=str(identity["engine_version"]),
        python_version=str(identity["python_version"]),
        factors=values,
    )


def test_every_declared_preset_is_admitted_by_its_pinned_profile(tmp_path: Path) -> None:
    identity = support.worker_identity()
    presets: dict[str, dict[str, float]] = {}
    for case_id, overrides in fixture.TASK_PRESETS.items():
        presets[case_id] = {
            **_NOMINAL,
            **{str(key): float(item) for key, item in overrides.items()},
        }
    assert set(presets) == {
        "prediction",
        "prediction-bounded",
        "tracking",
        "prediction-infeasible",
        "prediction-iteration-capped",
    }
    profiles = {}
    for index, (case_id, values) in enumerate(sorted(presets.items())):
        root = tmp_path / f"preset-{index}"
        root.mkdir()
        _fixture, admission, _native, _digest = support.optimal_control_setup(
            root,
            implementation_digest=str(identity["implementation_digest"]),
            values=values,
        )
        assert admission.ready and admission.request is not None
        profile = _profile(identity, values)
        assert profile.authority_refusals(admission.request) == (), case_id
        for domain in pins.FACTOR_DOMAINS:
            assert profile._factor_value(domain.factor_id) == values[domain.factor_id]
        configuration = profile._configuration()
        assert profile.admits_native_output(
            SimpleNamespace(
                policy=native_descriptors.OPENSIM_OC_POLICY,
                descriptor=native_descriptors.descriptor_for(configuration.mesh_intervals),
            )
        )
        assert profile.max_wall_seconds == fixture.WALL_SECONDS
        assert profile.max_cpu_seconds == fixture.CPU_SECONDS
        assert profile.max_memory_bytes == fixture.MEMORY_BYTES
        profiles[case_id] = profile
    assert profiles["prediction-bounded"].digest() != profiles["prediction"].digest()
    assert profiles["tracking"].digest() != profiles["prediction"].digest()
    assert profiles["prediction-infeasible"].digest() != profiles["prediction"].digest()
    assert profiles["prediction-iteration-capped"].digest() != profiles["prediction"].digest()
    assert profiles["prediction-bounded"]._configuration().control_bound == 0.24
    assert profiles["tracking"]._configuration().task == 1
    assert profiles["prediction-infeasible"]._configuration().control_bound == 0.05
    assert profiles["prediction-iteration-capped"]._configuration().max_iterations == 3


def test_a_nominal_profile_refuses_a_non_nominal_request_at_authority(tmp_path: Path) -> None:
    identity = support.worker_identity()
    non_nominal = {
        **_NOMINAL,
        **{
            str(key): float(value)
            for key, value in fixture.TASK_PRESETS["prediction-bounded"].items()
        },
    }
    _fixture, admission, _native, _digest = support.optimal_control_setup(
        tmp_path,
        implementation_digest=str(identity["implementation_digest"]),
        values=non_nominal,
    )
    assert admission.ready and admission.request is not None
    assert _profile(identity, _NOMINAL).authority_refusals(admission.request)
    assert _profile(identity, non_nominal).authority_refusals(admission.request) == ()
