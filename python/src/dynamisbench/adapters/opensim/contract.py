"""Pinned engine, asset and claim contract of the RES-1006 OpenSim adapter.

Pure Python; no engine import. The four packaged fixture assets are verified byte-for-byte
against their pinned SHA-256 values every time they are read, so a modified installation is
refused rather than scaled or solved.
"""

from __future__ import annotations

import hashlib
from importlib.resources import files
from typing import Final

__all__ = [
    "ENGINE",
    "ENGINE_VERSION",
    "EXECUTION_CLAIM",
    "LICENSE",
    "MODEL_SHA256",
    "MODEL_ASSET_PATH",
    "STATIC_TRC_ASSET_PATH",
    "IK_TRC_ASSET_PATH",
    "METADATA_ASSET_PATH",
    "STATIC_TRC_SHA256",
    "IK_TRC_SHA256",
    "METADATA_SHA256",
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
"""Normalized three-component adapter pin for the upstream OpenSim 4.6 release.

``opensim.GetVersionAndDate()`` reports the upstream release as ``4.6``; the workbench
adapter protocol requires ``major.minor.patch``, so the qualified engine release is recorded
as ``4.6.0`` everywhere in the adapter and its definitions. The worker still verifies the
actual native library reports major/minor 4.6.
"""
LICENSE: Final = "Apache-2.0"
DISTRIBUTION: Final = "PyPI wheel opensim==4.6 in the locked worker-opensim environment"
"""The pinned OpenSim distribution (includes Moco 4.6)."""

MODEL_ASSET_PATH: Final = "assets/planar_leg.osim"
STATIC_TRC_ASSET_PATH: Final = "assets/static_scaling.trc"
IK_TRC_ASSET_PATH: Final = "assets/ik_trial.trc"
METADATA_ASSET_PATH: Final = "assets/subject_metadata.json"

MODEL_SHA256: Final = "00731e689448fc823a93bc49530322ae9083c75d243a56a4b7fa35f863f549cb"
STATIC_TRC_SHA256: Final = "1ec5984dff0fa12be2caf5170796a095b842fc7fbeff147a31ef9f5b0051de5c"
IK_TRC_SHA256: Final = "6beede2fde69b56637a850f0ccabc55398fda9c7edf6ddd8480e9f1213cca85d"
METADATA_SHA256: Final = "35c7d4608bfcbab01cad990a55f7c4f4ac47cff345f5f6422cb6bf2482f47ecd"

ASSET_SHA256: Final[dict[str, str]] = {
    MODEL_ASSET_PATH: MODEL_SHA256,
    STATIC_TRC_ASSET_PATH: STATIC_TRC_SHA256,
    IK_TRC_ASSET_PATH: IK_TRC_SHA256,
    METADATA_ASSET_PATH: METADATA_SHA256,
}

EXECUTION_CLAIM: Final = (
    "Numerical qualification of measurement-based OpenSim 4.6 model scaling and weighted "
    "marker inverse kinematics on a declared synthetic planar-leg fixture. Native output "
    "of one admitted execution; not human motion, not empirical validation and not "
    "subject-specific."
)

CLAIM_LIMIT: Final = (
    "Synthetic planar three-segment OpenSim fixture; scaling and inverse kinematics only. "
    "No contacts, muscles, actuators, external loads or dynamics; no human or clinical "
    "claim."
)


class OpenSimError(Exception):
    """Base contract error for the OpenSim scaling/IK adapter."""


class OpenSimModelError(OpenSimError):
    """The packaged model or fixture asset is absent, malformed or not the pinned bytes."""


class OpenSimAuthorityError(OpenSimError):
    """A request or host is not the pinned OpenSim scaling/IK authority."""


class OpenSimEngineError(OpenSimError):
    """The OpenSim scaling or inverse-kinematics computation failed or did not converge."""


def _asset_bytes(package_path: str, expected_sha256: str) -> bytes:
    try:
        content = files("dynamisbench.adapters.opensim").joinpath(package_path).read_bytes()
    except (FileNotFoundError, OSError) as error:
        raise OpenSimModelError(f"the OpenSim adapter asset {package_path!r} is absent") from error
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected_sha256:
        raise OpenSimModelError(
            f"the OpenSim adapter asset {package_path!r} digest {digest} is not the reviewed "
            f"{expected_sha256}"
        )
    return content


def asset_bytes(package_path: str) -> bytes:
    """Return one admitted asset's verified bytes, or refuse."""
    expected = ASSET_SHA256.get(package_path)
    if expected is None:
        raise OpenSimModelError(f"{package_path!r} is not an admitted OpenSim fixture asset")
    return _asset_bytes(package_path, expected)


def model_bytes() -> bytes:
    """Return the reviewed planar-leg model bytes, or refuse."""
    return asset_bytes(MODEL_ASSET_PATH)


def verify_package_assets() -> None:
    """Verify every packaged fixture asset against its pinned SHA-256, or refuse."""
    for package_path in ASSET_SHA256:
        _asset_bytes(package_path, ASSET_SHA256[package_path])
