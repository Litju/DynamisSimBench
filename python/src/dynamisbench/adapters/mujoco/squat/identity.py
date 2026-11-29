"""Reproducible implementation identity of the squat adapter.

The same construction as the reference adapter's identity: a SHA-256 over the RFC 8785
canonical bytes of one object that lists every production file of the adapter with its
raw-byte SHA-256, the reviewed model digest, the running engine and CPython versions, the
platform and the verified installed dependency closure. The object never contains its own
digest. It is computed from the installed files by the process that will execute, so the
``implementation_digest`` a request carries binds what actually runs.

The protected route removes the packaged model from the measured runtime snapshot: the
worker compiles the materialized input-view bytes instead. The identity therefore accepts a
measured source root and the verified model digest, and substitutes the model entry rather
than reopening a package asset that is not part of the sandbox. The unprotected diagnostic
worker keeps the package path.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

from dynamisbench.adapters.mujoco import dependencies
from dynamisbench.adapters.mujoco.squat import contract, pins
from dynamisbench.execution.contracts import WORKER_PROTOCOL_VERSION
from dynamisbench.identity import canonical_semantic_bytes

__all__ = [
    "SquatImplementationIdentity",
    "build_implementation_identity",
    "reconstructed_implementation_identity",
    "source_manifest",
]

_MODEL_SOURCE_FILE = f"squat/{contract.MODEL_ASSET_PATH}"


@dataclass(frozen=True, slots=True)
class SquatImplementationIdentity:
    """One computed adapter identity and the canonical payload it hashes."""

    payload: dict[str, Any]
    digest: str

    def as_json_object(self) -> dict[str, Any]:
        """The qualification-interface object, including the computed digest."""
        return {**self.payload, "implementation_digest": self.digest}


def _read_file(root: Any, relative: str) -> bytes:
    """Read one adapter file from the installed package or a measured source root."""
    if isinstance(root, Path):
        return (root / relative).read_bytes()
    return root.joinpath(relative).read_bytes()


def source_manifest(
    *,
    source_root: Path | None = None,
    model_sha256: str | None = None,
) -> list[dict[str, str]]:
    """Every production file of the adapter with its raw-byte SHA-256, in sorted order.

    ``source_root`` selects a measured execution snapshot instead of the installed package.
    ``model_sha256`` substitutes the model entry: the protected snapshot does not retain the
    packaged asset, and the verified input-view digest is the authority for those bytes.
    """
    if source_root is None:
        root: Any = files("dynamisbench.adapters.mujoco")
    else:
        root = source_root / "dynamisbench" / "adapters" / "mujoco"
    manifest: list[dict[str, str]] = []
    for relative in sorted(pins.ADAPTER_SOURCE_FILES):
        if relative == _MODEL_SOURCE_FILE and model_sha256 is not None:
            digest = model_sha256
        else:
            digest = hashlib.sha256(_read_file(root, relative)).hexdigest()
        manifest.append({"path": relative, "sha256": digest})
    return manifest


def _identity_payload(
    *,
    engine_version: str,
    python_version: str,
    platform_tag: str,
    model_sha256: str,
    manifest: list[dict[str, str]],
    closure: dict[str, object],
) -> dict[str, Any]:
    return {
        "schema": pins.IMPLEMENTATION_IDENTITY_SCHEMA,
        "adapter_id": pins.ADAPTER_ID,
        "adapter_version": pins.ADAPTER_VERSION,
        "engine": contract.ENGINE,
        "engine_version": engine_version,
        "protocol_version": WORKER_PROTOCOL_VERSION,
        "capabilities": sorted(capability.value for capability in pins.CAPABILITIES),
        "platform": platform_tag,
        "python_version": python_version,
        "model_sha256": model_sha256,
        "source_manifest": manifest,
        "dependency_closure": closure,
    }


def build_implementation_identity(
    *,
    engine_version: str,
    python_version: str,
    platform_tag: str,
    source_root: Path | None = None,
    model_sha256: str | None = None,
    verify_package_asset: bool = True,
    dependency_closure: dict[str, object] | None = None,
) -> SquatImplementationIdentity:
    """Compute the identity of the adapter in the running or measured source root.

    ``verify_package_asset`` is the unprotected worker's package check. A protected worker
    sets it false and passes the verified input-view model digest, so a removed package asset
    cannot be mistaken for a missing identity.
    """
    if verify_package_asset:
        contract.model_bytes()  # the reviewed package model, verified before identification
    actual_model = model_sha256 or contract.MODEL_SHA256
    if dependency_closure is None:
        closure: dict[str, object] = dependencies.installed_closure().as_json_object()
    else:
        closure = dependency_closure
    payload = _identity_payload(
        engine_version=engine_version,
        python_version=python_version,
        platform_tag=platform_tag,
        model_sha256=actual_model,
        manifest=source_manifest(source_root=source_root, model_sha256=model_sha256),
        closure=closure,
    )
    digest = hashlib.sha256(canonical_semantic_bytes(payload)).hexdigest()
    return SquatImplementationIdentity(payload=payload, digest=digest)


def reconstructed_implementation_identity(
    *,
    source_root: Path,
    model_sha256: str,
    engine_version: str,
    python_version: str,
    platform_tag: str,
    dependency_closure: dict[str, object] | None = None,
) -> SquatImplementationIdentity:
    """Recompute the identity from a measured source snapshot and the reviewed closure.

    The supervisor uses this to bind the request's implementation digest to the bytes that
    will execute, without importing the installed adapter from a mutable source root.
    """
    return build_implementation_identity(
        engine_version=engine_version,
        python_version=python_version,
        platform_tag=platform_tag,
        source_root=source_root,
        model_sha256=model_sha256,
        verify_package_asset=False,
        dependency_closure=dependency_closure,
    )
