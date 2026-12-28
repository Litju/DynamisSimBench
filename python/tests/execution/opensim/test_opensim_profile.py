"""The OpenSim protected profile pins the exact configuration it is built for."""

from __future__ import annotations

from pathlib import Path

from dynamisbench.adapters.opensim import pins
from dynamisbench.adapters.opensim.protected_profile import build_protected_opensim_profile
from dynamisbench.pipeline import opensim
from tests.execution.opensim import support

_NOMINAL = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}


def _profile(identity: dict[str, object], values: dict[str, float]):
    return build_protected_opensim_profile(
        pins.platform_tag(),
        adapter_implementation_digest=str(identity["implementation_digest"]),
        engine_version=str(identity["engine_version"]),
        python_version=str(identity["python_version"]),
        factors=values,
    )


def test_every_declared_study_preset_is_admitted_by_its_pinned_profile(tmp_path: Path) -> None:
    identity = support.worker_identity()
    presets: dict[str, dict[str, float]] = {"nominal": dict(_NOMINAL)}
    for case_id, values in opensim.STUDY_PRESETS.items():
        if case_id != "nominal":
            presets[case_id] = {
                **_NOMINAL,
                **{str(key): float(item) for key, item in values.items()},
            }
    assert set(presets) >= {"nominal", "high-ik-accuracy", "low-hip-weight", "high-hip-weight"}

    profiles = {}
    for index, (case_id, values) in enumerate(sorted(presets.items())):
        root = tmp_path / f"preset-{index}"
        root.mkdir()
        _fixture, admission, _native, _digest = support.opensim_setup(
            root,
            implementation_digest=str(identity["implementation_digest"]),
            values=values,
        )
        assert admission.ready and admission.request is not None
        profile = _profile(identity, values)
        assert profile.authority_refusals(admission.request) == (), case_id
        for domain in pins.FACTOR_DOMAINS:
            assert profile._factor_value(domain.factor_id) == values[domain.factor_id]
        profiles[case_id] = profile

    assert profiles["high-ik-accuracy"].digest() != profiles["nominal"].digest()
    assert profiles["high-ik-accuracy"]._configuration().ik_accuracy == 0.001
    assert profiles["low-hip-weight"]._configuration().hip_marker_weight == 0.25
    assert profiles["high-hip-weight"]._configuration().hip_marker_weight == 4.0


def test_a_nominal_profile_refuses_a_non_nominal_request_at_authority(tmp_path: Path) -> None:
    identity = support.worker_identity()
    high = {
        **_NOMINAL,
        **{str(k): float(v) for k, v in opensim.STUDY_PRESETS["high-ik-accuracy"].items()},
    }
    _fixture, admission, _native, _digest = support.opensim_setup(
        tmp_path,
        implementation_digest=str(identity["implementation_digest"]),
        values=high,
    )
    assert admission.ready and admission.request is not None
    assert _profile(identity, _NOMINAL).authority_refusals(admission.request)
    assert _profile(identity, high).authority_refusals(admission.request) == ()
