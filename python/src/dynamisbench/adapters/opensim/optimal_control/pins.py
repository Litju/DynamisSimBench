"""Pinned identities of the OpenSim optimal-control realization (RES-1010).

Pure Python; no engine import. The definitions those semantic digests are taken over
live in :mod:`.case`; ``python/tools/opensim_oc_authority.py`` regenerates workspace
documents and these pins, and the qualification suite recomputes every digest against
the pin.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.mujoco.platform_identity import host_machine
from dynamisbench.adapters.opensim.optimal_control import contract, fixture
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
    "IPOPT_VERSION",
    "MUMPS_VERSION",
    "MODEL_SOURCE_PATH",
    "PROBLEM_SOURCE_PATH",
    "REFERENCE_SOURCE_PATH",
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

ADAPTER_ID: Final = "dynamisbench.opensim.optimal-control"
ADAPTER_VERSION: Final = "0.1.0"
CAPABILITIES: Final = (Capability.TRAJECTORY_OPTIMIZATION,)

BENCHMARK_ID: Final = "db.opensim.swing-leg-optimal-control"
BENCHMARK_VERSION: Final = "1.0.0"
SCENARIO_ID: Final = "sc.opensim.optimal-control"
SCENARIO_VERSION: Final = "1.0.0"
REALIZATION_ID: Final = "rl.opensim.swing-leg-optimal-control"
REALIZATION_VERSION: Final = "1.0.0"
SUT_ID: Final = "sut.opensim.swing-leg-optimal-control"
SUT_VERSION: Final = "1.0.0"
ENVIRONMENT_VERSION: Final = "1.0.0"
STUDY_ID: Final = "st.opensim.optimal-control"
STUDY_VERSION: Final = "1.0.0"
OUTCOME: Final = "optimal-control-trajectory-record"
SEED: Final = 0
PYTHON_SERIES: Final = ("3.12.0", "3.13.0")
IPOPT_VERSION: Final = fixture.IPOPT_VERSION
MUMPS_VERSION: Final = fixture.MUMPS_VERSION

MODEL_SOURCE_PATH: Final = "models/opensim/swing_leg.osim"
REFERENCE_SOURCE_PATH: Final = "data/opensim/oc_reference.sto"
PROBLEM_SOURCE_PATH: Final = "data/opensim/oc_problem.json"
IMPLEMENTATION_IDENTITY_SCHEMA: Final = (
    "dynamisbench.opensim.optimal-control.implementation-identity/1"
)

PACKAGED_ASSET_FILES: Final = (
    contract.MODEL_ASSET_PATH,
    contract.REFERENCE_ASSET_PATH,
    contract.PROBLEM_ASSET_PATH,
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
    "model_subset.py",
    "model_xml.py",
    "native_descriptors.py",
    "pins.py",
    "protected_profile.py",
    "protected_view.py",
    "protected_worker.py",
    "worker.py",
    *PACKAGED_ASSET_FILES,
)
"""Every file (relative to ``dynamisbench.adapters.opensim.optimal_control``) whose bytes
are part of the optimal-control implementation identity."""


@dataclass(frozen=True, slots=True)
class FactorDomain:
    """One configurable parameter: factor, canonical quantity, unit and admitted range."""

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
        "f.opensim.oc-task",
        "q.opensim.oc-task",
        "1",
        "task",
        "Optimal-control task choice (0 prediction, 1 tracking)",
        0.0,
        1.0,
        0.0,
    ),
    FactorDomain(
        "f.opensim.oc-control-bound",
        "q.opensim.oc-control-bound",
        "1",
        "control-bound",
        "Normalized control magnitude bound",
        0.05,
        1.0,
        1.0,
    ),
    FactorDomain(
        "f.opensim.oc-mesh-intervals",
        "q.opensim.oc-mesh-intervals",
        "1",
        "mesh-intervals",
        "Finest mesh interval count",
        20.0,
        40.0,
        40.0,
    ),
    FactorDomain(
        "f.opensim.oc-max-iterations",
        "q.opensim.oc-max-iterations",
        "1",
        "max-iterations",
        "Maximum IPOPT iterations per solve",
        3.0,
        1000.0,
        1000.0,
    ),
)
"""Admitted configuration domains: task choice, control bound, mesh choice and iteration cap.

The control-bound range is admitted, not a guarantee of solver success: low bounds may
legitimately end unsuccessfully (for example 0.2 at N=20 fails mesh convergence).
"""

# --- pinned semantic digests (regenerate with python/tools/opensim_oc_authority.py) -----

BENCHMARK_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="16044a5412a5990e0ac5e7123645bcf86e650776deb51ba1dc5244f8769ac785"
)
SCENARIO_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="a51947506f6132b7881532a06afc3f4afb12bd1362868a022f451c1d2dd045db"
)
REALIZATION_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="e3b0587677dd6dbb39d53aacae06ab11b418463eb1f68b445f22bac6ac0ee5ec"
)
SUT_SEMANTIC_DIGEST: Final = SemanticDigest(
    hex="d6666e81da1d74802049514a898b686bd8f38333172da2e5cdd2fdc582d4bcc4"
)
ENVIRONMENT_SEMANTIC_DIGESTS: Final = {
    "windows-x86-64": SemanticDigest(
        hex="1dc0c1b7f2bae7d5715e8a1a4c7e3d30f805f84175455d4b9ade3f9119e8e90a"
    ),
    "linux-x86-64": SemanticDigest(
        hex="9ec71bbdf458312696a0b129e05b13f38e51786fe296f9f96678e2e48da2a698"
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
        "the OpenSim optimal-control adapter is qualified on Windows x86-64 and Linux "
        f"x86-64 only; observed sys.platform={sys.platform!r}, machine={observed_machine!r}"
    )


def environment_id_for(platform_name: str) -> str:
    if platform_name not in ENVIRONMENT_SEMANTIC_DIGESTS:
        raise OpenSimAuthorityError(
            f"no OpenSim optimal-control environment authority for platform {platform_name!r}"
        )
    return f"env.opensim.optimal-control.{platform_name}"


def environment_semantic_digest_for(platform_name: str) -> SemanticDigest:
    try:
        return ENVIRONMENT_SEMANTIC_DIGESTS[platform_name]
    except KeyError as error:
        raise OpenSimAuthorityError(
            f"no OpenSim optimal-control environment authority for platform {platform_name!r}"
        ) from error
