"""Pinned identities of the OpenSim planar-leg inverse-dynamics realization (RES-1007).

Pure Python; no engine import. The definitions those semantic digests are taken over live
in :mod:`.case`; ``python/tools/opensim_id_authority.py`` regenerates workspace documents
and these pins, and the qualification suite recomputes every digest against the pin.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.mujoco.platform_identity import host_machine
from dynamisbench.adapters.opensim.inverse_dynamics import contract
from dynamisbench.domain.spec.capability import Capability
from dynamisbench.identity import SemanticDigest

__all__ = [
    "ADAPTER_ID",
    "ADAPTER_SOURCE_FILES",
    "ADAPTER_VERSION",
    "BENCHMARK_ID",
    "BENCHMARK_SEMANTIC_DIGEST",
    "BENCHMARK_VERSION",
    "CAPABILITIES",
    "ENVIRONMENT_SEMANTIC_DIGESTS",
    "ENVIRONMENT_VERSION",
    "EXTERNAL_LOADS_SOURCE_PATH",
    "EXTERNAL_LOADS_XML_SOURCE_PATH",
    "FACTOR_DOMAINS",
    "IMPLEMENTATION_IDENTITY_SCHEMA",
    "KINEMATICS_SOURCE_PATH",
    "METADATA_SOURCE_PATH",
    "MODEL_SOURCE_PATH",
    "OUTCOME",
    "PACKAGED_ASSET_FILES",
    "PYTHON_SERIES",
    "REALIZATION_ID",
    "REALIZATION_SEMANTIC_DIGEST",
    "REALIZATION_VERSION",
    "SCENARIO_ID",
    "SCENARIO_SEMANTIC_DIGEST",
    "SCENARIO_VERSION",
    "SEED",
    "SUT_ID",
    "SUT_SEMANTIC_DIGEST",
    "SUT_VERSION",
    "STUDY_ID",
    "STUDY_VERSION",
    "FactorDomain",
    "OpenSimAuthorityError",
    "environment_id_for",
    "environment_semantic_digest_for",
    "platform_tag",
]

OpenSimAuthorityError = contract.OpenSimAuthorityError

ADAPTER_ID: Final = "dynamisbench.opensim.inverse-dynamics"
ADAPTER_VERSION: Final = "0.1.0"
CAPABILITIES: Final = (Capability.INVERSE_DYNAMICS,)

BENCHMARK_ID: Final = "db.opensim.planar-leg-inverse-dynamics"
BENCHMARK_VERSION: Final = "1.0.0"
SCENARIO_ID: Final = "sc.opensim.inverse-dynamics"
SCENARIO_VERSION: Final = "1.0.0"
REALIZATION_ID: Final = "rl.opensim.planar-leg-inverse-dynamics"
REALIZATION_VERSION: Final = "1.0.0"
SUT_ID: Final = "sut.opensim.planar-leg-inverse-dynamics"
SUT_VERSION: Final = "1.0.0"
ENVIRONMENT_VERSION: Final = "1.0.0"
STUDY_ID: Final = "st.opensim.inverse-dynamics"
STUDY_VERSION: Final = "1.0.0"
OUTCOME: Final = "inverse-dynamics-record"
SEED: Final = 0
PYTHON_SERIES: Final = ("3.12.0", "3.13.0")

MODEL_SOURCE_PATH: Final = "models/opensim/planar_leg.osim"
KINEMATICS_SOURCE_PATH: Final = "data/opensim/id_kinematics.mot"
EXTERNAL_LOADS_SOURCE_PATH: Final = "data/opensim/id_external_loads.mot"
EXTERNAL_LOADS_XML_SOURCE_PATH: Final = "data/opensim/id_external_loads.xml"
METADATA_SOURCE_PATH: Final = "data/opensim/id_subject_metadata.json"
IMPLEMENTATION_IDENTITY_SCHEMA: Final = (
    "dynamisbench.opensim.inverse-dynamics.implementation-identity/1"
)

PACKAGED_ASSET_FILES: Final = (
    contract.MODEL_ASSET_PATH,
    contract.KINEMATICS_ASSET_PATH,
    contract.EXTERNAL_LOADS_ASSET_PATH,
    contract.EXTERNAL_LOADS_XML_ASSET_PATH,
    contract.METADATA_ASSET_PATH,
)

ADAPTER_SOURCE_FILES: Final = (
    "__init__.py",
    "analytic.py",
    "case.py",
    "contract.py",
    "engine.py",
    "fixture.py",
    "generate.py",
    "identity.py",
    "motion.py",
    "native_descriptors.py",
    "pins.py",
    "protected_profile.py",
    "protected_view.py",
    "protected_worker.py",
    "worker.py",
    *PACKAGED_ASSET_FILES,
)
"""Every file (relative to ``dynamisbench.adapters.opensim.inverse_dynamics``) whose bytes
are part of the inverse-dynamics implementation identity."""


@dataclass(frozen=True, slots=True)
class FactorDomain:
    """One configurable parameter: factor, canonical quantity, unit and qualified range."""

    factor_id: str
    quantity_id: str
    unit: str
    parameter: str
    label: str
    lower: float
    upper: float
    nominal: float


FACTOR_DOMAINS: Final = (
    FactorDomain(
        "f.opensim.id-cop-offset-x",
        "q.opensim.id-cop-offset-x",
        "m",
        "cop-offset-x",
        "CoP x-offset",
        -0.01,
        0.01,
        0.0,
    ),
)
"""Qualified configuration domain; the CoP offset is an explicit sensitivity parameter."""

# --- pinned semantic digests (regenerate with python/tools/opensim_id_authority.py) ------

BENCHMARK_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="a8400571e4af24a25dd4a4bbe130257aa7fca064bc3ccd9306445bf6ffca3f42"
)
SCENARIO_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="289ea038a0fac61fe43cd3ecbebcd2c378c1de91bdf14a5818550e91c5742110"
)
REALIZATION_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="5ce4281e34c125772bf3878cca44793a52f0de4f14ab002a23f087aa19665e9a"
)
SUT_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="999f1162e6c39c1ea31f83e4dbaed1a2ad83b2d06421290c5ea96213eefb4fe3"
)
ENVIRONMENT_SEMANTIC_DIGESTS: Final = {
    "windows-x86-64": SemanticDigest(
        hex="91e0deebcf64cc6bb35a42269a7b72b65fe153a142dc32720e26fcd51079e8f4"
    ),
    "linux-x86-64": SemanticDigest(
        hex="fa126332debb9b49ed7bd1168753a2acbc48c9cdf7ce8d852ff73d1b1617a2ec"
    ),
}


def platform_tag() -> str:
    """The qualified platform identity: Windows x86-64 or Linux x86-64, nothing else."""
    observed_machine = host_machine()
    machine = observed_machine.lower()
    if sys.platform == "win32" and machine in {"amd64", "x86_64", "x64"}:
        return "windows-x86-64"
    if sys.platform.startswith("linux") and machine in {"x86_64", "amd64"}:
        return "linux-x86-64"
    raise OpenSimAuthorityError(
        "the OpenSim inverse-dynamics adapter is qualified on Windows x86-64 and Linux "
        f"x86-64 only; observed sys.platform={sys.platform!r}, machine={observed_machine!r}"
    )


def environment_id_for(platform_name: str) -> str:
    if platform_name not in ENVIRONMENT_SEMANTIC_DIGESTS:
        raise OpenSimAuthorityError(
            f"no OpenSim inverse-dynamics environment authority for platform {platform_name!r}"
        )
    return f"env.opensim.inverse-dynamics.{platform_name}"


def environment_semantic_digest_for(platform_name: str) -> SemanticDigest:
    try:
        return ENVIRONMENT_SEMANTIC_DIGESTS[platform_name]
    except KeyError as error:
        raise OpenSimAuthorityError(
            f"no OpenSim inverse-dynamics environment authority for platform {platform_name!r}"
        ) from error
