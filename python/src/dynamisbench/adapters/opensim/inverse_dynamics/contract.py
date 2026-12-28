"""Pinned engine, asset and claim contract of the RES-1007 OpenSim inverse-dynamics adapter.

Pure Python; no engine import. The five packaged fixture assets are verified byte-for-byte
against their pinned SHA-256 values every time they are read, so a modified installation is
refused rather than differentiated or solved.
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

MODEL_ASSET_PATH: Final = "assets/planar_leg.osim"
KINEMATICS_ASSET_PATH: Final = "assets/id_kinematics.mot"
EXTERNAL_LOADS_ASSET_PATH: Final = "assets/id_external_loads.mot"
EXTERNAL_LOADS_XML_ASSET_PATH: Final = "assets/id_external_loads.xml"
METADATA_ASSET_PATH: Final = "assets/id_subject_metadata.json"

MODEL_SHA256: Final = "e907243048d595e9f230777ef928421913e1042bb9e26f263c4799cec4c0e613"
KINEMATICS_SHA256: Final = "096979ee7d64684089406a067ff14227a5db3c6dac410d90c37839ee949b4416"
EXTERNAL_LOADS_SHA256: Final = "69c7f76923deb9ff89961d8145db402a73a1f8d1e00d252f7bb96a4efd773d85"
EXTERNAL_LOADS_XML_SHA256: Final = (
    "5c19169cdeeac2e8b9965ecc061b4c6f1608f1a5da6f479b635dcc18e113cf74"
)
METADATA_SHA256: Final = "41bb688bc1971d281b9f480b942202f10d71a9b61d1116cda54b4cf6f4a3a755"

ASSET_SHA256: Final[dict[str, str]] = {
    MODEL_ASSET_PATH: MODEL_SHA256,
    KINEMATICS_ASSET_PATH: KINEMATICS_SHA256,
    EXTERNAL_LOADS_ASSET_PATH: EXTERNAL_LOADS_SHA256,
    EXTERNAL_LOADS_XML_ASSET_PATH: EXTERNAL_LOADS_XML_SHA256,
    METADATA_ASSET_PATH: METADATA_SHA256,
}

EXECUTION_CLAIM: Final = (
    "Numerical qualification of OpenSim 4.6 measured-motion inverse dynamics on a declared "
    "synthetic planar-leg fixture with synchronized ground-reaction force, moment and "
    "centre-of-pressure inputs. Native output of one admitted execution reports net "
    "generalized joint moments only; not muscles, joint contact loads, human motion, "
    "empirical validation or subject-specific estimates."
)

CLAIM_LIMIT: Final = (
    "Synthetic planar three-segment OpenSim fixture; net generalized joint moments under "
    "one declared ground-frame external wrench only. No contacts, muscles, actuators, joint "
    "reaction loads, empirical validity or clinical claim."
)


class OpenSimError(Exception):
    """Base contract error for the OpenSim inverse-dynamics adapter."""


class OpenSimModelError(OpenSimError):
    """The packaged model, kinematics, load or metadata asset is absent or not pinned."""


class OpenSimAuthorityError(OpenSimError):
    """A request or host is not the pinned OpenSim inverse-dynamics authority."""


class OpenSimEngineError(OpenSimError):
    """The OpenSim inverse-dynamics computation failed or did not converge."""


def _asset_bytes(package_path: str, expected_sha256: str) -> bytes:
    try:
        content = (
            files("dynamisbench.adapters.opensim.inverse_dynamics")
            .joinpath(package_path)
            .read_bytes()
        )
    except (FileNotFoundError, OSError) as error:
        raise OpenSimModelError(
            f"the inverse-dynamics adapter asset {package_path!r} is absent"
        ) from error
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected_sha256:
        raise OpenSimModelError(
            f"the inverse-dynamics adapter asset {package_path!r} digest {digest} is not "
            f"the reviewed {expected_sha256}"
        )
    return content


def asset_bytes(package_path: str) -> bytes:
    """Return one admitted asset's verified bytes, or refuse."""
    expected = ASSET_SHA256.get(package_path)
    if expected is None:
        raise OpenSimModelError(f"{package_path!r} is not an admitted inverse-dynamics asset")
    return _asset_bytes(package_path, expected)


def model_bytes() -> bytes:
    """Return the reviewed planar-leg model bytes, or refuse."""
    return asset_bytes(MODEL_ASSET_PATH)


def verify_package_assets() -> None:
    """Verify every packaged fixture asset against its pinned SHA-256, or refuse."""
    for package_path, expected in ASSET_SHA256.items():
        _asset_bytes(package_path, expected)
