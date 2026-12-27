"""Reproducible implementation identity of the squat adapter.

The same construction as the reference adapter's identity: a SHA-256 over the RFC 8785
canonical bytes of one object that lists every production file of the adapter with its
raw-byte SHA-256, the reviewed model digest, the running engine and CPython versions, the
platform and the verified installed dependency closure. The object never contains its own
digest. It is computed from the installed files by the process that will execute, so the
``implementation_digest`` a request carries binds what actually runs.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

from dynamisbench.adapters.mujoco.dependencies import installed_closure
from dynamisbench.adapters.mujoco.squat import contract, pins
from dynamisbench.execution.contracts import WORKER_PROTOCOL_VERSION
from dynamisbench.identity import canonical_semantic_bytes

__all__ = ["SquatImplementationIdentity", "build_implementation_identity", "source_manifest"]


@dataclass(frozen=True, slots=True)
class SquatImplementationIdentity:
    """One computed adapter identity and the canonical payload it hashes."""

    payload: dict[str, Any]
    digest: str

    def as_json_object(self) -> dict[str, Any]:
        """The qualification-interface object, including the computed digest."""
        return {**self.payload, "implementation_digest": self.digest}


def source_manifest() -> list[dict[str, str]]:
    """Every production file of the adapter with its raw-byte SHA-256, in sorted order."""
    root = files("dynamisbench.adapters.mujoco")
    manifest: list[dict[str, str]] = []
    for relative in sorted(pins.ADAPTER_SOURCE_FILES):
        content = root.joinpath(relative).read_bytes()
        manifest.append({"path": relative, "sha256": hashlib.sha256(content).hexdigest()})
    return manifest


def build_implementation_identity(
    *, engine_version: str, python_version: str, platform_tag: str
) -> SquatImplementationIdentity:
    """Compute the identity of the installed adapter in the running environment."""
    contract.model_bytes()  # the reviewed model, verified before the adapter is identified
    closure = installed_closure()
    payload: dict[str, Any] = {
        "schema": pins.IMPLEMENTATION_IDENTITY_SCHEMA,
        "adapter_id": pins.ADAPTER_ID,
        "adapter_version": pins.ADAPTER_VERSION,
        "engine": contract.ENGINE,
        "engine_version": engine_version,
        "protocol_version": WORKER_PROTOCOL_VERSION,
        "capabilities": sorted(capability.value for capability in pins.CAPABILITIES),
        "platform": platform_tag,
        "python_version": python_version,
        "model_sha256": contract.MODEL_SHA256,
        "source_manifest": source_manifest(),
        "dependency_closure": closure.as_json_object(),
    }
    digest = hashlib.sha256(canonical_semantic_bytes(payload)).hexdigest()
    return SquatImplementationIdentity(payload=payload, digest=digest)
