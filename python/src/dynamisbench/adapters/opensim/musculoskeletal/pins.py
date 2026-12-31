"""Pinned identities of the OpenSim musculoskeletal realization (RES-1009).

Pure Python; no engine import. The definitions those semantic digests are taken over live
in :mod:`.case`; ``python/tools/opensim_ms_authority.py`` regenerates workspace documents
and these pins, and the qualification suite recomputes every digest against the pin.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.mujoco.platform_identity import host_machine
from dynamisbench.adapters.opensim.musculoskeletal import contract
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

ADAPTER_ID: Final = "dynamisbench.opensim.musculoskeletal"
ADAPTER_VERSION: Final = "0.1.0"
CAPABILITIES: Final = (Capability.ANALYSIS,)

BENCHMARK_ID: Final = "db.opensim.planar-leg-musculoskeletal"
BENCHMARK_VERSION: Final = "1.0.0"
SCENARIO_ID: Final = "sc.opensim.musculoskeletal"
SCENARIO_VERSION: Final = "1.0.0"
REALIZATION_ID: Final = "rl.opensim.planar-leg-musculoskeletal"
REALIZATION_VERSION: Final = "1.0.0"
SUT_ID: Final = "sut.opensim.planar-leg-musculoskeletal"
SUT_VERSION: Final = "1.0.0"
ENVIRONMENT_VERSION: Final = "1.0.0"
STUDY_ID: Final = "st.opensim.musculoskeletal"
STUDY_VERSION: Final = "1.0.0"
OUTCOME: Final = "musculoskeletal-diagnostics-record"
SEED: Final = 0
PYTHON_SERIES: Final = ("3.12.0", "3.13.0")

MODEL_SOURCE_PATH: Final = "models/opensim/planar_leg_muscles.osim"
KINEMATICS_SOURCE_PATH: Final = "data/opensim/ms_kinematics.mot"
EXTERNAL_LOADS_SOURCE_PATH: Final = "data/opensim/ms_external_loads.mot"
EXTERNAL_LOADS_XML_SOURCE_PATH: Final = "data/opensim/ms_external_loads.xml"
METADATA_SOURCE_PATH: Final = "data/opensim/ms_subject_metadata.json"
IMPLEMENTATION_IDENTITY_SCHEMA: Final = (
    "dynamisbench.opensim.musculoskeletal.implementation-identity/1"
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
    "model_subset.py",
    "model_xml.py",
    "motion.py",
    "native_descriptors.py",
    "pins.py",
    "protected_profile.py",
    "protected_view.py",
    "protected_worker.py",
    "worker.py",
    *PACKAGED_ASSET_FILES,
)
"""Every file (relative to ``dynamisbench.adapters.opensim.musculoskeletal``) whose bytes
are part of the musculoskeletal implementation identity."""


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
        "f.opensim.ms-activation-exponent",
        "q.opensim.ms-activation-exponent",
        "1",
        "activation-exponent",
        "Recruitment activation exponent",
        1.75,
        3.0,
        2.0,
    ),
    FactorDomain(
        "f.opensim.ms-reserve-optimal-force",
        "q.opensim.ms-reserve-optimal-force",
        "N*m",
        "reserve-optimal-force",
        "Reserve actuator optimal force",
        5.0,
        35.0,
        20.0,
    ),
)
"""Qualified configuration domains: recruitment objective exponent and reserve capacity."""

# --- pinned semantic digests (regenerate with python/tools/opensim_ms_authority.py) ------

BENCHMARK_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="7a41c2a6cb79d8b2a529871ae16655891d7222c9e2c90bc299ee3f171d34bec8"
)
SCENARIO_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="51dd6b195f2f9654859bdae13da092cf4852d651b2b560598ae392ffbc0b1b61"
)
REALIZATION_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="9167d25a5a14666201cfe94e7053ab4a44f4f4069226f1b08187904f503a25b8"
)
SUT_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="8b4e07f62a74f4ecceee7a23ddb5692d6054b057e1b461c732588819c88c39a6"
)
ENVIRONMENT_SEMANTIC_DIGESTS: Final = {
    "windows-x86-64": SemanticDigest(
        hex="3654e7971625ca3d2b717fc275fcf31510de976762731a28e232015a5eb0d604"
    ),
    "linux-x86-64": SemanticDigest(
        hex="6ed765dd3e153918c2b7ebdc8e1f30ea657ab28eabfe319983f589becc041328"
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
        "the OpenSim musculoskeletal adapter is qualified on Windows x86-64 and Linux "
        f"x86-64 only; observed sys.platform={sys.platform!r}, machine={observed_machine!r}"
    )


def environment_id_for(platform_name: str) -> str:
    if platform_name not in ENVIRONMENT_SEMANTIC_DIGESTS:
        raise OpenSimAuthorityError(
            f"no OpenSim musculoskeletal environment authority for platform {platform_name!r}"
        )
    return f"env.opensim.musculoskeletal.{platform_name}"


def environment_semantic_digest_for(platform_name: str) -> SemanticDigest:
    try:
        return ENVIRONMENT_SEMANTIC_DIGESTS[platform_name]
    except KeyError as error:
        raise OpenSimAuthorityError(
            f"no OpenSim musculoskeletal environment authority for platform {platform_name!r}"
        ) from error
