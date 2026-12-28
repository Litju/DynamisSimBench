"""Pinned identities of the OpenSim planar-leg scaling/IK realization (RES-1006).

Pure Python; no engine import. The definitions those semantic digests are taken over live
in :mod:`.case`; ``python/tools/opensim_authority.py`` regenerates workspace documents and
these pins, and the qualification suite recomputes every digest against the pin.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.mujoco.platform_identity import host_machine
from dynamisbench.adapters.opensim import contract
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
    "FACTOR_DOMAINS",
    "IMPLEMENTATION_IDENTITY_SCHEMA",
    "IK_TRC_SOURCE_PATH",
    "METADATA_SOURCE_PATH",
    "MODEL_SOURCE_PATH",
    "OUTCOME",
    "PYTHON_SERIES",
    "REALIZATION_ID",
    "REALIZATION_SEMANTIC_DIGEST",
    "REALIZATION_VERSION",
    "SCENARIO_ID",
    "SCENARIO_SEMANTIC_DIGEST",
    "SCENARIO_VERSION",
    "SEED",
    "STATIC_TRC_SOURCE_PATH",
    "STUDY_ID",
    "STUDY_VERSION",
    "SUT_ID",
    "SUT_SEMANTIC_DIGEST",
    "SUT_VERSION",
    "FactorDomain",
    "OpenSimAuthorityError",
    "environment_id_for",
    "environment_semantic_digest_for",
    "platform_tag",
]

ADAPTER_ID: Final = "dynamisbench.opensim.scaling-ik"
ADAPTER_VERSION: Final = "0.1.0"
CAPABILITIES: Final = (Capability.ANALYSIS,)

BENCHMARK_ID: Final = "db.opensim.planar-leg-scaling-ik"
BENCHMARK_VERSION: Final = "1.0.0"
SCENARIO_ID: Final = "sc.opensim.marker-tracking"
SCENARIO_VERSION: Final = "1.0.0"
REALIZATION_ID: Final = "rl.opensim.planar-leg-scaling-ik"
REALIZATION_VERSION: Final = "1.0.0"
SUT_ID: Final = "sut.opensim.planar-leg-model"
SUT_VERSION: Final = "1.0.0"
ENVIRONMENT_VERSION: Final = "1.0.0"
STUDY_ID: Final = "st.opensim.scaling-ik"
STUDY_VERSION: Final = "1.0.0"
OUTCOME: Final = "scaling-ik-record"
SEED: Final = 0
PYTHON_SERIES: Final = ("3.12.0", "3.13.0")

MODEL_SOURCE_PATH: Final = "models/opensim/planar_leg.osim"
STATIC_TRC_SOURCE_PATH: Final = "data/opensim/static_scaling.trc"
IK_TRC_SOURCE_PATH: Final = "data/opensim/ik_trial.trc"
METADATA_SOURCE_PATH: Final = "data/opensim/subject_metadata.json"
IMPLEMENTATION_IDENTITY_SCHEMA: Final = "dynamisbench.opensim.implementation-identity/1"

ADAPTER_SOURCE_FILES: Final = (
    "__init__.py",
    "case.py",
    "contract.py",
    "dependencies.py",
    "engine.py",
    "fixture.py",
    "generate.py",
    "identity.py",
    "model_subset.py",
    "native_descriptors.py",
    "pins.py",
    "protected_profile.py",
    "protected_view.py",
    "protected_worker.py",
    "trc.py",
    "worker.py",
    f"{contract.MODEL_ASSET_PATH}",
    f"{contract.STATIC_TRC_ASSET_PATH}",
    f"{contract.IK_TRC_ASSET_PATH}",
    f"{contract.METADATA_ASSET_PATH}",
)
"""Every file (relative to ``dynamisbench.adapters.opensim``) whose bytes are part of the
OpenSim adapter implementation identity. Explicit, so a new production file is a reviewed
addition."""

PACKAGED_ASSET_FILES: Final = (
    contract.MODEL_ASSET_PATH,
    contract.STATIC_TRC_ASSET_PATH,
    contract.IK_TRC_ASSET_PATH,
    contract.METADATA_ASSET_PATH,
)
"""Package assets removed from the protected runtime snapshot and supplied by the verified
materialized input view instead."""


class OpenSimAuthorityError(contract.OpenSimError):
    """A request or host is not the compiled OpenSim scaling/IK authority."""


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
        "f.opensim.ik-accuracy",
        "q.opensim.ik-accuracy",
        "1",
        "ik-accuracy",
        "IK solver accuracy",
        1e-6,
        1e-3,
        1e-5,
    ),
    FactorDomain(
        "f.opensim.hip-marker-weight",
        "q.opensim.hip-marker-weight",
        "1",
        "hip-marker-weight",
        "Hip marker weight",
        0.25,
        4.0,
        1.0,
    ),
)
"""Qualified configuration domain; angles are radians and weights dimensionless."""

# --- pinned semantic digests (regenerate with python/tools/opensim_authority.py) ----------

BENCHMARK_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="3a794b36cc866954179e21c9347cce13c4c63013faf7daa23edbece1db5b6fff"
)
SCENARIO_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="9581e216c0737b3e7988d45213402b13685bce297d1d2c5f12d28e1aa3c2ec75"
)
REALIZATION_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="301796fd8d250cc1c4f73b365a23fb88810f6adf624666888ef39674dbb06bc0"
)
SUT_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="8acd3a11a0e104c357a81d1e658b51f350c300325f600fa669fe10a8bc106c04"
)
ENVIRONMENT_SEMANTIC_DIGESTS: Final = {
    "windows-x86-64": SemanticDigest(
        hex="df15d7896618f53ac00322fe2f14a7658e8e7170633fa841d64a9bc695a2b6f1"
    ),
    "linux-x86-64": SemanticDigest(
        hex="1872cf362fba619a1e9cb77ba063aba4c173954b9bb7e74c7b2889b86ebb5145"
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
        "the OpenSim adapter is qualified on Windows x86-64 and Linux x86-64 only; "
        f"observed sys.platform={sys.platform!r}, machine={observed_machine!r}"
    )


def environment_id_for(platform_name: str) -> str:
    if platform_name not in ENVIRONMENT_SEMANTIC_DIGESTS:
        raise OpenSimAuthorityError(
            f"no OpenSim environment authority for platform {platform_name!r}"
        )
    return f"env.opensim.scaling-ik.{platform_name}"


def environment_semantic_digest_for(platform_name: str) -> SemanticDigest:
    try:
        return ENVIRONMENT_SEMANTIC_DIGESTS[platform_name]
    except KeyError as error:
        raise OpenSimAuthorityError(
            f"no OpenSim environment authority for platform {platform_name!r}"
        ) from error
