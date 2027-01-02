"""Pinned engine, asset and claim contract of the RES-1010 optimal-control adapter.

Pure Python; no engine import. The three packaged fixture assets are verified
byte-for-byte against their pinned SHA-256 values every time they are read, so a modified
installation is refused rather than optimized.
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
    "REFERENCE_SHA256",
    "PROBLEM_SHA256",
    "MODEL_ASSET_PATH",
    "REFERENCE_ASSET_PATH",
    "PROBLEM_ASSET_PATH",
    "ASSET_SHA256",
    "OpenSimError",
    "OpenSimModelError",
    "OpenSimAuthorityError",
    "OpenSimEngineError",
    "asset_bytes",
    "model_bytes",
    "reference_bytes",
    "problem_bytes",
    "verify_package_assets",
]

ENGINE: Final = "opensim"
ENGINE_VERSION: Final = "4.6.0"
LICENSE: Final = "Apache-2.0"
DISTRIBUTION: Final = "PyPI wheel opensim==4.6 in the locked worker-opensim environment"

MODEL_ASSET_PATH: Final = "assets/swing_leg.osim"
REFERENCE_ASSET_PATH: Final = "assets/oc_reference.sto"
PROBLEM_ASSET_PATH: Final = "assets/oc_problem.json"

MODEL_SHA256: Final = "24b3f1db4a229d16b93dd6844a8f49b4c963d65f14713f87f5c3345a0d375ec6"
REFERENCE_SHA256: Final = "edf55a8e1b9dbb0655199812e8483bf5a422f324a12bbb831a751a18ce02db97"
PROBLEM_SHA256: Final = "561cf1bf47fd68a65bc2f441641adc0ed93705b8b45dc0ccc07b8c5227d24bde"

ASSET_SHA256: Final[dict[str, str]] = {
    MODEL_ASSET_PATH: MODEL_SHA256,
    REFERENCE_ASSET_PATH: REFERENCE_SHA256,
    PROBLEM_ASSET_PATH: PROBLEM_SHA256,
}

EXECUTION_CLAIM: Final = (
    "Numerical qualification of real OpenSim 4.6 Moco constrained optimal control "
    "(MocoCasADiSolver with IPOPT) on a declared authored synthetic planar swing-leg "
    "fixture. Native output reports the optimized states, controls, generalized torques, "
    "tracking reference, independent multiple-shooting Pontryagin oracle, independent "
    "dynamics defect, mesh ladder, gates and provenance. This is not human motion, not "
    "a controller, not measured data and not clinical or empirical validation."
)

CLAIM_LIMIT: Final = (
    "Authored synthetic planar two-link swing-leg fixture with two ideal torque actuators; "
    "numerical optimal-control verification only; no human motion, no subject-specific "
    "model, no measurement and no clinical or empirical validity claim."
)


class OpenSimError(Exception):
    """Base contract error for the OpenSim optimal-control adapter."""


class OpenSimModelError(OpenSimError):
    """The packaged model, reference or problem asset is absent or not pinned."""


class OpenSimAuthorityError(OpenSimError):
    """A request or host is not the pinned optimal-control authority."""


class OpenSimEngineError(OpenSimError):
    """The OpenSim Moco optimal-control computation failed or did not converge."""


def _asset_bytes(package_path: str, expected_sha256: str) -> bytes:
    try:
        content = (
            files("dynamisbench.adapters.opensim.optimal_control")
            .joinpath(package_path)
            .read_bytes()
        )
    except (FileNotFoundError, OSError) as error:
        raise OpenSimModelError(
            f"the optimal-control adapter asset {package_path!r} is absent"
        ) from error
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected_sha256:
        raise OpenSimModelError(
            f"the optimal-control adapter asset {package_path!r} digest {digest} is not "
            f"the reviewed {expected_sha256}"
        )
    return content


def asset_bytes(package_path: str) -> bytes:
    """Return one admitted asset's verified bytes, or refuse."""
    expected = ASSET_SHA256.get(package_path)
    if expected is None:
        raise OpenSimModelError(f"{package_path!r} is not an admitted optimal-control asset")
    return _asset_bytes(package_path, expected)


def model_bytes() -> bytes:
    """Return the reviewed swing-leg model bytes, or refuse."""
    return asset_bytes(MODEL_ASSET_PATH)


def reference_bytes() -> bytes:
    """Return the reviewed tracking reference bytes, or refuse."""
    return asset_bytes(REFERENCE_ASSET_PATH)


def problem_bytes() -> bytes:
    """Return the reviewed problem statement bytes, or refuse."""
    return asset_bytes(PROBLEM_ASSET_PATH)


def verify_package_assets() -> None:
    """Verify every packaged fixture asset against its pinned SHA-256, or refuse."""
    for package_path, expected in ASSET_SHA256.items():
        _asset_bytes(package_path, expected)
