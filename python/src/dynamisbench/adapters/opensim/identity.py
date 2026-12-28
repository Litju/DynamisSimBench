"""Reproducible implementation identity of the OpenSim scaling/IK adapter.

A SHA-256 over the RFC 8785 canonical bytes of one object listing every production file of
the adapter with its raw-byte SHA-256, the reviewed model and fixture asset digests, the
running engine and CPython versions, platform and verified installed dependency closure. The
object never contains its own digest. It is computed from the installed files by the process
that will execute, so the ``implementation_digest`` a request carries binds what actually
runs.

The protected route removes all packaged assets from the measured runtime snapshot and
supplies them through the verified materialized input view; the identity therefore accepts a
measured source root and verified asset digests and substitutes those entries instead of
reopening package assets outside the sandbox.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

from dynamisbench.adapters.opensim import contract, dependencies, pins
from dynamisbench.execution.contracts import WORKER_PROTOCOL_VERSION
from dynamisbench.identity import canonical_semantic_bytes

__all__ = [
    "OpenSimImplementationIdentity",
    "build_implementation_identity",
    "reconstructed_implementation_identity",
    "source_manifest",
]


@dataclass(frozen=True, slots=True)
class OpenSimImplementationIdentity:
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


def _pinned_asset_digests() -> dict[str, str]:
    return {
        contract.MODEL_ASSET_PATH: contract.MODEL_SHA256,
        contract.STATIC_TRC_ASSET_PATH: contract.STATIC_TRC_SHA256,
        contract.IK_TRC_ASSET_PATH: contract.IK_TRC_SHA256,
        contract.METADATA_ASSET_PATH: contract.METADATA_SHA256,
    }


def source_manifest(
    *,
    source_root: Path | None = None,
    asset_digests: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    """Every production file of the adapter with its raw-byte SHA-256, in sorted order.

    ``source_root`` selects a measured execution snapshot instead of the installed package.
    ``asset_digests`` substitutes the packaged fixture assets: the protected snapshot does not
    retain them, and the verified input-view digests are the authority for those bytes.
    """
    if source_root is None:
        root: Any = files("dynamisbench.adapters.opensim")
        substitute = asset_digests or {}
    else:
        root = source_root / "dynamisbench" / "adapters" / "opensim"
        substitute = asset_digests or _pinned_asset_digests()
    manifest: list[dict[str, str]] = []
    for relative in sorted(pins.ADAPTER_SOURCE_FILES):
        if relative in pins.PACKAGED_ASSET_FILES and raw_asset_override(relative, substitute):
            digest = substitute[relative]
        else:
            digest = hashlib.sha256(_read_file(root, relative)).hexdigest()
        manifest.append({"path": relative, "sha256": digest})
    return manifest


def raw_asset_override(relative: str, substitute: dict[str, str]) -> bool:
    """Whether ``relative`` is a packaged asset with a substituted verified digest."""
    return relative in substitute


def _identity_payload(
    *,
    engine_version: str,
    python_version: str,
    platform_tag: str,
    model_sha256: str,
    asset_digests: dict[str, str],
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
        "asset_sha256": {
            "model": asset_digests[contract.MODEL_ASSET_PATH],
            "static_markers": asset_digests[contract.STATIC_TRC_ASSET_PATH],
            "ik_markers": asset_digests[contract.IK_TRC_ASSET_PATH],
            "subject_metadata": asset_digests[contract.METADATA_ASSET_PATH],
        },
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
    asset_digests: dict[str, str] | None = None,
    verify_package_asset: bool = True,
    dependency_closure: dict[str, object] | None = None,
) -> OpenSimImplementationIdentity:
    """Compute the identity of the adapter in the running or measured source root.

    ``verify_package_asset`` is the unprotected worker's package check. A protected worker
    sets it false and passes the verified input-view digests, so removed package assets cannot
    be mistaken for a missing identity.
    """
    if verify_package_asset:
        contract.verify_package_assets()
    resolved_assets = dict(asset_digests or _pinned_asset_digests())
    if set(resolved_assets) != set(pins.PACKAGED_ASSET_FILES):
        raise contract.OpenSimModelError(
            "the implementation identity requires exactly the four reviewed fixture assets"
        )
    actual_model = resolved_assets[contract.MODEL_ASSET_PATH]
    if model_sha256 is not None and model_sha256 != actual_model:
        raise contract.OpenSimModelError(
            "the supplied model digest is not the admitted fixture model digest"
        )
    if dependency_closure is None:
        closure: dict[str, object] = dependencies.installed_closure().as_json_object()
    else:
        closure = dependency_closure
    payload = _identity_payload(
        engine_version=engine_version,
        python_version=python_version,
        platform_tag=platform_tag,
        model_sha256=actual_model,
        asset_digests=resolved_assets,
        manifest=source_manifest(source_root=source_root, asset_digests=resolved_assets),
        closure=closure,
    )
    digest = hashlib.sha256(canonical_semantic_bytes(payload)).hexdigest()
    return OpenSimImplementationIdentity(payload=payload, digest=digest)


def reconstructed_implementation_identity(
    *,
    source_root: Path,
    model_sha256: str,
    engine_version: str,
    python_version: str,
    platform_tag: str,
    dependency_closure: dict[str, object] | None = None,
) -> OpenSimImplementationIdentity:
    """Recompute the identity from a measured source snapshot and the reviewed closure."""
    asset_digests = _pinned_asset_digests()
    asset_digests[contract.MODEL_ASSET_PATH] = model_sha256
    return build_implementation_identity(
        engine_version=engine_version,
        python_version=python_version,
        platform_tag=platform_tag,
        source_root=source_root,
        model_sha256=model_sha256,
        asset_digests=asset_digests,
        verify_package_asset=False,
        dependency_closure=dependency_closure,
    )
