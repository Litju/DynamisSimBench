"""Worker-side verification of the materialized OpenSim inverse-dynamics input view.

The accepted ``protected_contracts.verify_view`` admits exactly one asset (the fixed
reference shape). The inverse-dynamics realization declares five content-addressed fixture
assets; this module verifies the same binding, manifest, five canonical definitions and
asset-byte bounds while admitting exactly those five declared assets and nothing else. The
supervisor's own pre/post verification remains authoritative.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, ConfigDict

from dynamisbench.adapters.mujoco import protected_contracts as pc
from dynamisbench.adapters.opensim.inverse_dynamics import contract, fixture, pins
from dynamisbench.domain.spec.benchmark import BenchmarkRelease
from dynamisbench.domain.spec.realizations import RealizationDefinition
from dynamisbench.domain.spec.scenarios import ScenarioDefinition
from dynamisbench.domain.spec.sut import SUTDefinition, SUTInterfaceKind
from dynamisbench.execution.contracts import WorkerRequest
from dynamisbench.materialization import MaterializationError, MaterializationRefusalCode

__all__ = ["VerifiedOpenSimInverseDynamicsView", "verify_view"]

_LOGICAL_TO_FILE: Final = {
    pins.MODEL_SOURCE_PATH: (fixture.MODEL_FILE, contract.MODEL_ASSET_PATH),
    pins.KINEMATICS_SOURCE_PATH: (fixture.KINEMATICS_FILE, contract.KINEMATICS_ASSET_PATH),
    pins.EXTERNAL_LOADS_SOURCE_PATH: (
        fixture.EXTERNAL_LOADS_FILE,
        contract.EXTERNAL_LOADS_ASSET_PATH,
    ),
    pins.EXTERNAL_LOADS_XML_SOURCE_PATH: (
        fixture.EXTERNAL_LOADS_XML_FILE,
        contract.EXTERNAL_LOADS_XML_ASSET_PATH,
    ),
    pins.METADATA_SOURCE_PATH: (fixture.METADATA_FILE, contract.METADATA_ASSET_PATH),
}


class VerifiedOpenSimInverseDynamicsView(BaseModel):
    """The exact five admitted assets and their verified digests."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    manifest_digest: str
    realization: RealizationDefinition
    assets: dict[str, bytes]
    asset_digests: dict[str, str]
    asset_paths: dict[str, str]
    observed_files: tuple[pc.ClosureEntry, ...]


def _safe_asset_path(root: Path, logical_path: str) -> Path:
    if not logical_path or logical_path.startswith("/") or "\\" in logical_path:
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_MANIFEST_MISMATCH,
            "an asset logical path is not a relative POSIX path",
        )
    path = root
    for segment in logical_path.split("/"):
        if segment in {"", ".", ".."}:
            raise MaterializationError(
                MaterializationRefusalCode.INPUT_MANIFEST_MISMATCH,
                "an asset logical path contains an invalid segment",
            )
        path = path / segment
    return path


def _definitions(
    inputs_root: Path, manifest: Any, observations: list[pc.ClosureEntry]
) -> tuple[Any, Any, RealizationDefinition, SUTDefinition]:
    definitions_dir = inputs_root / "definitions"
    expected_names = {f"{kind.value}.json" for kind in pc.DefinitionKind}
    observed_names = {entry.name for entry in definitions_dir.iterdir()}
    if observed_names != expected_names:
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_SET_UNEXPECTED,
            "the worker view definitions do not contain exactly the five resolved kinds",
        )
    records = {record.kind: record for record in manifest.definitions}
    if set(records) != set(pc.DefinitionKind):
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_SET_INCOMPLETE,
            "the worker view manifest does not declare exactly five definitions",
        )
    values = {
        kind: pc._verify_definition(definitions_dir, records[kind], observations)
        for kind in pc.DefinitionKind
    }
    benchmark = values[pc.DefinitionKind.BENCHMARK]
    scenario = values[pc.DefinitionKind.SCENARIO]
    realization = values[pc.DefinitionKind.REALIZATION]
    sut = values[pc.DefinitionKind.SYSTEM_UNDER_TEST]
    assert isinstance(benchmark, BenchmarkRelease)
    assert isinstance(scenario, ScenarioDefinition)
    assert isinstance(realization, RealizationDefinition)
    assert isinstance(sut, SUTDefinition)
    if (
        realization.benchmark.identifier != benchmark.benchmark_id
        or realization.benchmark.version != benchmark.version
        or not any(item == scenario for item in benchmark.scenarios)
    ):
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_DEFINITION_MISMATCH,
            "the worker view benchmark, scenario and realization disagree",
        )
    if sut.interface.kind is not SUTInterfaceKind.IN_PROCESS:
        raise MaterializationError(
            MaterializationRefusalCode.SUT_EXECUTABLE_CLOSURE_UNSUPPORTED,
            "the probe accepts only the fixed in-process OpenSim inverse-dynamics SUT",
        )
    return benchmark, scenario, realization, sut


def verify_view(inputs_root: Path, request: WorkerRequest) -> VerifiedOpenSimInverseDynamicsView:
    """Verify the exact supervisor-composed view and return the five admitted assets."""
    observations: list[pc.ClosureEntry] = []
    binding_bytes = pc.read_bounded_regular(
        inputs_root / "binding.json", limit=pc.MAX_BINDING_BYTES
    )
    binding = pc.WorkerInputBinding.model_validate_json(binding_bytes)
    if pc.canonical_semantic_bytes(binding) != binding_bytes:
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_MANIFEST_MISMATCH,
            "the worker view binding is not canonical",
        )
    request_sha256 = pc.sha256_bytes(pc.canonical_worker_request_bytes(request))
    if (
        binding.request_sha256 != request_sha256
        or binding.run_id != request.run_id
        or binding.execution_fingerprint != request.execution_fingerprint.hex
        or binding.environment_sha256 != request.environment.semantic_digest.hex
        or binding.adapter_implementation_sha256 != request.adapter.implementation_digest
    ):
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_MANIFEST_MISMATCH,
            "the worker view binding does not describe the request it was launched for",
        )
    manifest_bytes = pc.read_bounded_regular(
        inputs_root / "manifest.json", limit=pc.MAX_VIEW_FILE_BYTES
    )
    manifest_digest = pc.sha256_bytes(manifest_bytes)
    if manifest_digest != binding.input_manifest_sha256:
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_MANIFEST_MISMATCH,
            "the worker view manifest bytes do not match the binding",
        )
    manifest = pc.parse_input_manifest(manifest_bytes)
    if manifest.execution_refs != pc._input_refs(request):
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_MANIFEST_MISMATCH,
            "the worker view manifest references do not match the request",
        )
    observations.append(
        pc.ClosureEntry(
            path="manifest.json", size_bytes=len(manifest_bytes), sha256=manifest_digest
        )
    )
    _, _, realization, _ = _definitions(inputs_root, manifest, observations)
    expected_pairs = {
        (asset_id, logical_path, contract.ASSET_SHA256[package_path])
        for asset_id, logical_path, package_path in (
            ("opensim-id-model", pins.MODEL_SOURCE_PATH, contract.MODEL_ASSET_PATH),
            (
                "opensim-id-kinematics",
                pins.KINEMATICS_SOURCE_PATH,
                contract.KINEMATICS_ASSET_PATH,
            ),
            (
                "opensim-id-external-loads",
                pins.EXTERNAL_LOADS_SOURCE_PATH,
                contract.EXTERNAL_LOADS_ASSET_PATH,
            ),
            (
                "opensim-id-external-loads-xml",
                pins.EXTERNAL_LOADS_XML_SOURCE_PATH,
                contract.EXTERNAL_LOADS_XML_ASSET_PATH,
            ),
            (
                "opensim-id-subject-metadata",
                pins.METADATA_SOURCE_PATH,
                contract.METADATA_ASSET_PATH,
            ),
        )
    }
    declared = {(asset.asset_id, asset.path, asset.sha256) for asset in realization.assets}
    listed = {
        (asset.asset_id, asset.logical_path, asset.observed_sha256) for asset in manifest.assets
    }
    if declared != expected_pairs or listed != expected_pairs or len(manifest.assets) != 5:
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_MANIFEST_MISMATCH,
            "the worker view must contain exactly the five declared inverse-dynamics assets",
        )
    assets: dict[str, bytes] = {}
    asset_digests: dict[str, str] = {}
    asset_paths: dict[str, str] = {}
    assets_root = inputs_root / "assets"
    for asset in manifest.assets:
        file_name, package_path = _LOGICAL_TO_FILE[asset.logical_path]
        path = _safe_asset_path(assets_root, asset.logical_path)
        data = pc.read_bounded_regular(path, limit=pc.MAX_VIEW_FILE_BYTES)
        observed = pc.sha256_bytes(data)
        if len(data) != asset.size_bytes or observed != asset.observed_sha256:
            raise MaterializationError(
                MaterializationRefusalCode.INPUT_OBJECT_CORRUPT,
                "the worker view asset bytes do not match the manifest",
            )
        if observed != contract.ASSET_SHA256[package_path]:
            raise MaterializationError(
                MaterializationRefusalCode.INPUT_OBJECT_CORRUPT,
                "a materialized inverse-dynamics asset is not the reviewed fixture asset",
            )
        assets[file_name] = data
        asset_digests[package_path] = observed
        asset_paths[file_name] = asset.logical_path
        observations.append(
            pc.ClosureEntry(
                path=f"assets/{asset.logical_path}",
                size_bytes=len(data),
                sha256=observed,
            )
        )
    if set(assets) != {
        fixture.MODEL_FILE,
        fixture.KINEMATICS_FILE,
        fixture.EXTERNAL_LOADS_FILE,
        fixture.EXTERNAL_LOADS_XML_FILE,
        fixture.METADATA_FILE,
    }:
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_SET_INCOMPLETE,
            "the worker view assets are incomplete",
        )
    expected_dirs = {"definitions", "assets"}
    extra = {entry.name for entry in inputs_root.iterdir()} - {
        "binding.json",
        "manifest.json",
        *expected_dirs,
    }
    if extra:
        raise MaterializationError(
            MaterializationRefusalCode.INPUT_SET_UNEXPECTED,
            "the worker view contains an unexpected top-level entry",
        )
    return VerifiedOpenSimInverseDynamicsView(
        manifest_digest=manifest_digest,
        realization=realization,
        assets=assets,
        asset_digests=asset_digests,
        asset_paths=asset_paths,
        observed_files=tuple(sorted(observations, key=lambda entry: entry.path)),
    )
