"""Pinned engine, asset and claim contract of the RES-1009 musculoskeletal adapter.

Pure Python; no engine import. The five packaged fixture assets are verified byte-for-byte
against their pinned SHA-256 values every time they are read, so a modified installation is
refused rather than solved.
"""

from __future__ import annotations

import hashlib
from importlib.resources import files
from typing import Final

__all__ = [
    "ENGINE",
    "ENGINE_VERSION",
    "EXECUTION_CLAIM",
    "CLAIM_LIMIT",
    "LICENSE",
    "DISTRIBUTION",
    "MODEL_SHA256",
    "KINEMATICS_SHA256",
    "EXTERNAL_LOADS_SHA256",
    "EXTERNAL_LOADS_XML_SHA256",
    "METADATA_SHA256",
    "MODEL_ASSET_PATH",
    "KINEMATICS_ASSET_PATH",
    "EXTERNAL_LOADS_ASSET_PATH",
    "EXTERNAL_LOADS_XML_ASSET_PATH",
    "METADATA_ASSET_PATH",
    "ASSET_SHA256",
    "OpenSimError",
    "OpenSimModelError",
    "OpenSimAuthorityError",
    "OpenSimEngineError",
    "asset_bytes",
    "model_bytes",
    "verify_package_assets",
]

ENGINE: Final = "opensim"
ENGINE_VERSION: Final = "4.6.0"
LICENSE: Final = "Apache-2.0"
DISTRIBUTION: Final = "PyPI wheel opensim==4.6 in the locked worker-opensim environment"

MODEL_ASSET_PATH: Final = "assets/planar_leg_muscles.osim"
KINEMATICS_ASSET_PATH: Final = "assets/ms_kinematics.mot"
EXTERNAL_LOADS_ASSET_PATH: Final = "assets/ms_external_loads.mot"
EXTERNAL_LOADS_XML_ASSET_PATH: Final = "assets/ms_external_loads.xml"
METADATA_ASSET_PATH: Final = "assets/ms_subject_metadata.json"

MODEL_SHA256: Final = "a86016c74b6d7948e8fb13f084edf469e44a00bbbfbf2aa4aac3300b56c85404"
KINEMATICS_SHA256: Final = "4520c7367823b1270e4fef7e299fabcfaf468bc7bf375eabbf0c89c21f6717dd"
EXTERNAL_LOADS_SHA256: Final = "dae6f7713cf14c67b64502bf8679f1296aa8f04291521f3f23f09c8e0fc8b905"
EXTERNAL_LOADS_XML_SHA256: Final = (
    "c4d5c118045d1c88036dfbd6490c2b3928423a0307dd3341e3758f33e6f2ffee"
)
METADATA_SHA256: Final = "423ad586699d26bbc77da809c25c4a797e03570688251cfb4acb7f5738bfe3f6"

ASSET_SHA256: Final[dict[str, str]] = {
    MODEL_ASSET_PATH: MODEL_SHA256,
    KINEMATICS_ASSET_PATH: KINEMATICS_SHA256,
    EXTERNAL_LOADS_ASSET_PATH: EXTERNAL_LOADS_SHA256,
    EXTERNAL_LOADS_XML_ASSET_PATH: EXTERNAL_LOADS_XML_SHA256,
    METADATA_ASSET_PATH: METADATA_SHA256,
}

EXECUTION_CLAIM: Final = (
    "Numerical qualification of OpenSim 4.6 muscle-force estimation (StaticOptimization), "
    "muscle activation analysis (MuscleAnalysis) and modeled joint reaction analysis "
    "(JointReaction) on a declared synthetic planar-leg muscle-actuated fixture. Native output "
    "reports estimated muscle forces and activations, modeled joint reactions, reserve "
    "actuator use and numerical balance residuals. Estimated muscle forces are not measured "
    "forces or EMG, not net joint moments; modeled joint reactions are not measured joint "
    "contact forces; no human motion, empirical validation or clinical claim."
)

CLAIM_LIMIT: Final = (
    "Synthetic planar three-segment OpenSim fixture with eight authored two-point Thelen2003 "
    "muscles and three ideal reserve actuators. Estimated muscle forces/activations and "
    "modeled joint reactions only; no measured muscle force, EMG, joint contact load, "
    "subject-specific model, empirical validity or clinical claim."
)


class OpenSimError(Exception):
    """Base contract error for the OpenSim musculoskeletal adapter."""


class OpenSimModelError(OpenSimError):
    """The packaged model, kinematics, load or metadata asset is absent or not pinned."""


class OpenSimAuthorityError(OpenSimError):
    """A request or host is not the pinned musculoskeletal authority."""


class OpenSimEngineError(OpenSimError):
    """The OpenSim musculoskeletal computation failed or did not converge."""


def _asset_bytes(package_path: str, expected_sha256: str) -> bytes:
    try:
        content = (
            files("dynamisbench.adapters.opensim.musculoskeletal")
            .joinpath(package_path)
            .read_bytes()
        )
    except (FileNotFoundError, OSError) as error:
        raise OpenSimModelError(
            f"the musculoskeletal adapter asset {package_path!r} is absent"
        ) from error
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected_sha256:
        raise OpenSimModelError(
            f"the musculoskeletal adapter asset {package_path!r} digest {digest} is not "
            f"the reviewed {expected_sha256}"
        )
    return content


def asset_bytes(package_path: str) -> bytes:
    """Return one admitted asset's verified bytes, or refuse."""
    expected = ASSET_SHA256.get(package_path)
    if expected is None:
        raise OpenSimModelError(f"{package_path!r} is not an admitted musculoskeletal asset")
    return _asset_bytes(package_path, expected)


def model_bytes() -> bytes:
    """Return the reviewed muscle-actuated model bytes, or refuse."""
    return asset_bytes(MODEL_ASSET_PATH)


def verify_package_assets() -> None:
    """Verify every packaged fixture asset against its pinned SHA-256, or refuse."""
    for package_path, expected in ASSET_SHA256.items():
        _asset_bytes(package_path, expected)
