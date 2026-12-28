"""The reviewed dependency closure of the isolated OpenSim worker environment.

The adapter implementation digest binds source files, model/asset bytes, native engine
release, Python release and platform. This module binds the *installed third-party
distribution closure* that executes the run, folding it into the same implementation digest
without adding a worker-protocol field.

Three facts are kept apart deliberately:

* **The reviewed lock identity** -- :data:`LOCKFILE_SHA256` is the raw-byte SHA-256 of
  ``python/worker-opensim/uv.lock``. ``python/tools/opensim_dependency_closure.py`` and the
  qualification suite reconstruct the closure and compare both values.
* **The approved closure** -- :data:`APPROVED_DEPENDENCIES` is the exact normalised
  ``(name, version)`` set a qualified worker may import, generated from the lockfile.
* **The observed closure** -- :func:`installed_closure` reads the distributions actually
  installed in the running interpreter with :mod:`importlib.metadata` and refuses a missing,
  extra or differently versioned distribution.

Runtime verification does not authenticate wheel bytes or the interpreter binary; those are
attested by the frozen locked installation and the qualification receipt. This module never
claims more than it checks.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from importlib import metadata
from typing import Final

from dynamisbench.adapters.opensim import contract
from dynamisbench.identity import JsonValue, canonical_semantic_bytes

__all__ = [
    "APPROVED_DEPENDENCIES",
    "DEPENDENCY_CLOSURE_SCHEMA",
    "LOCKFILE_SHA256",
    "DependencyClosure",
    "DependencyClosureError",
    "closure_digest",
    "dependency_closure_payload",
    "installed_closure",
    "normalise_distribution_name",
    "verify_installed_closure",
]

DEPENDENCY_CLOSURE_SCHEMA: Final = "dynamisbench.opensim.dependency-closure/1"

LOCKFILE_SHA256: Final = "bc7bb11b3afe6fcca380cb721437fba73e77bb1f741d5e7a0ade0502bfa2d822"
"""Raw-byte SHA-256 of the reviewed ``python/worker-opensim/uv.lock``."""

APPROVED_DEPENDENCIES: Final[tuple[tuple[str, str], ...]] = (
    ("annotated-doc", "0.0.7"),
    ("annotated-types", "0.8.0"),
    ("anyio", "4.16.0"),
    ("click", "8.5.1"),
    ("dynamisbench", "0.0.0"),
    ("fastapi", "0.169.1"),
    ("h11", "0.16.0"),
    ("idna", "3.22"),
    ("numpy", "2.5.5"),
    ("opensim", "4.6"),
    ("opentelemetry-api", "1.46.2"),
    ("pyarrow", "27.0.0"),
    ("pydantic", "2.14.4"),
    ("pydantic-core", "2.50.5"),
    ("pyyaml", "6.0.5"),
    ("rfc8785", "0.1.4"),
    ("starlette", "1.11.2"),
    ("typing-extensions", "4.16.0"),
    ("typing-inspection", "0.4.5"),
    ("uvicorn", "0.58.0"),
)
"""The exact registry closure of the worker lockfile plus the editable ``dynamisbench``.

The virtual ``dynamisbench-opensim-environment`` project is not an installed distribution
and is deliberately absent. Names are normalised with :pep:`503` rules.
"""


class DependencyClosureError(contract.OpenSimError):
    """The running interpreter does not contain the approved dependency closure."""


_DISTRIBUTION_NAME = re.compile(r"[-_.]+")


def normalise_distribution_name(name: str) -> str:
    """Return the :pep:`503` normalised distribution name."""
    return _DISTRIBUTION_NAME.sub("-", name).lower()


def _approved_map() -> dict[str, str]:
    return {normalise_distribution_name(name): version for name, version in APPROVED_DEPENDENCIES}


def dependency_closure_payload(
    packages: tuple[tuple[str, str], ...],
) -> dict[str, JsonValue]:
    """The canonical payload whose SHA-256 names one installed closure."""
    return {
        "schema": DEPENDENCY_CLOSURE_SCHEMA,
        "lockfile_sha256": LOCKFILE_SHA256,
        "packages": [[name, version] for name, version in packages],
    }


def closure_digest(packages: tuple[tuple[str, str], ...]) -> str:
    """The SHA-256 of the reviewed lock identity and the exact package versions."""
    return hashlib.sha256(
        canonical_semantic_bytes(dependency_closure_payload(packages))
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class DependencyClosure:
    """One verified closure and the canonical payload that identifies it."""

    packages: tuple[tuple[str, str], ...]

    @property
    def digest(self) -> str:
        return closure_digest(self.packages)

    def as_json_object(self) -> dict[str, object]:
        return {
            **dependency_closure_payload(self.packages),
            "digest": self.digest,
        }


def _observed_versions() -> dict[str, str]:
    """Every installed distribution in the running interpreter, normalised and bounded."""
    observed: dict[str, str] = {}
    for distribution in metadata.distributions():
        name = distribution.metadata.get("Name")
        if not name:
            raise DependencyClosureError(
                "an installed distribution has no Name metadata, so the dependency closure "
                "cannot be established"
            )
        normalised = normalise_distribution_name(name)
        previous = observed.get(normalised)
        if previous is not None and previous != distribution.version:
            raise DependencyClosureError(
                f"two installed distributions normalise to {normalised!r} with different "
                "versions; the dependency closure is ambiguous"
            )
        observed[normalised] = distribution.version
    return observed


def verify_installed_closure(
    versions: dict[str, str] | None = None,
) -> DependencyClosure:
    """Verify that the installed distributions are exactly the approved closure."""
    observed = (
        _observed_versions()
        if versions is None
        else {normalise_distribution_name(name): version for name, version in versions.items()}
    )
    approved = _approved_map()
    missing = sorted(set(approved) - set(observed))
    extra = sorted(set(observed) - set(approved))
    mismatched = sorted(
        name for name in set(approved) & set(observed) if approved[name] != observed[name]
    )
    if missing or extra or mismatched:
        details = []
        if missing:
            details.append(f"missing {missing}")
        if extra:
            details.append(f"unapproved {extra}")
        if mismatched:
            details.append(
                "version mismatch "
                + ", ".join(
                    f"{name}=={observed[name]} (approved {approved[name]})" for name in mismatched
                )
            )
        raise DependencyClosureError(
            "the installed dependency closure is not the qualified worker environment: "
            + "; ".join(details)
        )
    return DependencyClosure(packages=APPROVED_DEPENDENCIES)


def installed_closure() -> DependencyClosure:
    """Return the verified installed closure, or refuse."""
    return verify_installed_closure()
