"""The OpenSim inverse-dynamics protected profile pins its exact configuration."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from dynamisbench.adapters.opensim.inverse_dynamics import native_descriptors, pins
from dynamisbench.adapters.opensim.inverse_dynamics.protected_profile import (
    build_protected_inverse_dynamics_profile,
)
from dynamisbench.pipeline import opensim_inverse_dynamics
from tests.execution.opensim_inverse_dynamics import support

_NOMINAL = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}


def _profile(identity: dict[str, object], values: dict[str, float]):
    return build_protected_inverse_dynamics_profile(
        pins.platform_tag(),
        adapter_implementation_digest=str(identity["implementation_digest"]),
        engine_version=str(identity["engine_version"]),
        python_version=str(identity["python_version"]),
        factors=values,
    )


def test_every_declared_study_preset_is_admitted_by_its_pinned_profile(tmp_path: Path) -> None:
    identity = support.worker_identity()
    presets: dict[str, dict[str, float]] = {"nominal": dict(_NOMINAL)}
    for case_id, values in opensim_inverse_dynamics.STUDY_PRESETS.items():
        if case_id != "nominal":
            presets[case_id] = {
                **_NOMINAL,
                **{str(key): float(item) for key, item in values.items()},
            }
    assert set(presets) >= {"nominal", "anterior-cop-offset", "posterior-cop-offset"}

    profiles = {}
    for index, (case_id, values) in enumerate(sorted(presets.items())):
        root = tmp_path / f"preset-{index}"
        root.mkdir()
        _fixture, admission, _native, _digest = support.opensim_id_setup(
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
                policy=native_descriptors.OPENSIM_ID_POLICY,
                descriptor=native_descriptors.OPENSIM_ID_DESCRIPTOR,
            )
        )
        profiles[case_id] = profile

    assert profiles["anterior-cop-offset"].digest() != profiles["nominal"].digest()
    assert profiles["posterior-cop-offset"].digest() != profiles["nominal"].digest()
    assert profiles["anterior-cop-offset"]._configuration().cop_offset_x_m == 0.005
    assert profiles["posterior-cop-offset"]._configuration().cop_offset_x_m == -0.005


def test_a_nominal_profile_refuses_a_non_nominal_request_at_authority(tmp_path: Path) -> None:
    identity = support.worker_identity()
    anterior = {
        **_NOMINAL,
        **{
            str(key): float(value)
            for key, value in opensim_inverse_dynamics.STUDY_PRESETS["anterior-cop-offset"].items()
        },
    }
    _fixture, admission, _native, _digest = support.opensim_id_setup(
        tmp_path,
        implementation_digest=str(identity["implementation_digest"]),
        values=anterior,
    )
    assert admission.ready and admission.request is not None
    assert _profile(identity, _NOMINAL).authority_refusals(admission.request)
    assert _profile(identity, anterior).authority_refusals(admission.request) == ()
