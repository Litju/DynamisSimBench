"""The OpenSim musculoskeletal protected profile pins its exact configuration."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from dynamisbench.adapters.opensim.musculoskeletal import native_descriptors, pins
from dynamisbench.adapters.opensim.musculoskeletal.protected_profile import (
    build_protected_musculoskeletal_profile,
)
from dynamisbench.pipeline import opensim_musculoskeletal
from tests.execution.opensim_musculoskeletal import support

_NOMINAL = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}


def _profile(identity: dict[str, object], values: dict[str, float]):
    return build_protected_musculoskeletal_profile(
        pins.platform_tag(),
        adapter_implementation_digest=str(identity["implementation_digest"]),
        engine_version=str(identity["engine_version"]),
        python_version=str(identity["python_version"]),
        factors=values,
    )


def test_every_declared_study_preset_is_admitted_by_its_pinned_profile(tmp_path: Path) -> None:
    identity = support.worker_identity()
    presets: dict[str, dict[str, float]] = {"nominal": dict(_NOMINAL)}
    for case_id, values in opensim_musculoskeletal.STUDY_PRESETS.items():
        if case_id != "nominal":
            presets[case_id] = {
                **_NOMINAL,
                **{str(key): float(item) for key, item in values.items()},
            }
    assert set(presets) >= {
        "nominal",
        "low-activation-exponent",
        "high-activation-exponent",
        "limited-reserves",
        "amplified-reserves",
    }

    profiles = {}
    for index, (case_id, values) in enumerate(sorted(presets.items())):
        root = tmp_path / f"preset-{index}"
        root.mkdir()
        _fixture, admission, _native, _digest = support.musculoskeletal_setup(
            root,
            implementation_digest=str(identity["implementation_digest"]),
            values=values,
        )
        assert admission.ready and admission.request is not None
        profile = _profile(identity, values)
        assert profile.authority_refusals(admission.request) == (), case_id
        for domain in pins.FACTOR_DOMAINS:
            assert profile._factor_value(domain.factor_id) == values[domain.factor_id]
        assert profile.admits_native_output(
            SimpleNamespace(
                policy=native_descriptors.OPENSIM_MS_POLICY,
                descriptor=native_descriptors.OPENSIM_MS_DESCRIPTOR,
            )
        )
        profiles[case_id] = profile

    assert profiles["low-activation-exponent"].digest() != profiles["nominal"].digest()
    assert profiles["high-activation-exponent"].digest() != profiles["nominal"].digest()
    assert profiles["limited-reserves"].digest() != profiles["nominal"].digest()
    assert profiles["amplified-reserves"].digest() != profiles["nominal"].digest()
    assert profiles["low-activation-exponent"]._configuration().activation_exponent == 1.75
    assert profiles["high-activation-exponent"]._configuration().activation_exponent == 3.0
    assert profiles["limited-reserves"]._configuration().reserve_optimal_force_nm == 5.0
    assert profiles["amplified-reserves"]._configuration().reserve_optimal_force_nm == 35.0


def test_a_nominal_profile_refuses_a_non_nominal_request_at_authority(tmp_path: Path) -> None:
    identity = support.worker_identity()
    non_nominal = {
        **_NOMINAL,
        **{
            str(key): float(value)
            for key, value in opensim_musculoskeletal.STUDY_PRESETS[
                "high-activation-exponent"
            ].items()
        },
    }
    _fixture, admission, _native, _digest = support.musculoskeletal_setup(
        tmp_path,
        implementation_digest=str(identity["implementation_digest"]),
        values=non_nominal,
    )
    assert admission.ready and admission.request is not None
    assert _profile(identity, _NOMINAL).authority_refusals(admission.request)
    assert _profile(identity, non_nominal).authority_refusals(admission.request) == ()
