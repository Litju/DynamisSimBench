"""Seal the RES-569 derived evidence bundle for one verified squat execution."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from importlib.resources import files
from typing import Any, Final

from dynamisbench.adapters.mujoco.squat import native as squat_native
from dynamisbench.adapters.mujoco.squat import pins as squat_pins
from dynamisbench.adapters.opensim import native_descriptors as opensim_native
from dynamisbench.adapters.opensim.inverse_dynamics import (
    native_descriptors as opensim_id_native,
)
from dynamisbench.adapters.opensim.inverse_dynamics import pins as opensim_id_pins
from dynamisbench.adapters.opensim.musculoskeletal import (
    native_descriptors as opensim_ms_native,
)
from dynamisbench.adapters.opensim.musculoskeletal import pins as opensim_ms_pins
from dynamisbench.adapters.opensim.optimal_control import (
    native_descriptors as opensim_oc_native,
)
from dynamisbench.adapters.opensim.optimal_control import pins as opensim_oc_pins
from dynamisbench.evaluation.records import (
    ASSESSMENT_SCHEMA,
    VERIFICATION_SCHEMA,
)
from dynamisbench.evidence import (
    RunOutcome,
    SealResult,
    create_staging_bundle,
    finalize_bundle,
    parse_run_id,
    verify_sealed_bundle,
)
from dynamisbench.evidence.bundle import BundleNamingError
from dynamisbench.evidence.sealed import VerificationResult
from dynamisbench.execution.native_contract import NativeVerification
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.materialization import canonical_input_manifest_bytes, parse_input_manifest
from dynamisbench.pipeline import (
    opensim,
    opensim_inverse_dynamics,
    opensim_musculoskeletal,
    opensim_optimal_control,
    squat,
)
from dynamisbench.workspace import Workspace

__all__ = [
    "DERIVED_SUFFIX",
    "PROVENANCE_SCHEMA",
    "RUN_RECORD_SCHEMA",
    "DerivationError",
    "derive_run",
    "derived_run_id",
    "implementation_digests",
]

DERIVED_SUFFIX: Final = "-derived"
RUN_RECORD_SCHEMA: Final = "dynamisbench.run-record/1"
PROVENANCE_SCHEMA: Final = "dynamisbench.provenance/1"

_DERIVATION_SOURCES: Final = (
    ("dynamisbench.normalization", "canonical.py"),
    ("dynamisbench.evaluation", "records.py"),
    ("dynamisbench.pipeline", "squat.py"),
    ("dynamisbench.pipeline", "opensim.py"),
    ("dynamisbench.pipeline", "opensim_inverse_dynamics.py"),
    ("dynamisbench.pipeline", "opensim_musculoskeletal.py"),
    ("dynamisbench.pipeline", "opensim_optimal_control.py"),
    ("dynamisbench.pipeline", "derivation.py"),
    ("dynamisbench.pipeline", "reading.py"),
    ("dynamisbench.adapters.opensim", "case.py"),
    ("dynamisbench.adapters.opensim", "native_descriptors.py"),
    ("dynamisbench.adapters.opensim.inverse_dynamics", "analytic.py"),
    ("dynamisbench.adapters.opensim.inverse_dynamics", "case.py"),
    ("dynamisbench.adapters.opensim.inverse_dynamics", "fixture.py"),
    ("dynamisbench.adapters.opensim.inverse_dynamics", "motion.py"),
    ("dynamisbench.adapters.opensim.inverse_dynamics", "native_descriptors.py"),
    ("dynamisbench.adapters.opensim.musculoskeletal", "analytic.py"),
    ("dynamisbench.adapters.opensim.musculoskeletal", "case.py"),
    ("dynamisbench.adapters.opensim.musculoskeletal", "fixture.py"),
    ("dynamisbench.adapters.opensim.musculoskeletal", "motion.py"),
    ("dynamisbench.adapters.opensim.musculoskeletal", "native_descriptors.py"),
    ("dynamisbench.adapters.opensim.optimal_control", "analytic.py"),
    ("dynamisbench.adapters.opensim.optimal_control", "case.py"),
    ("dynamisbench.adapters.opensim.optimal_control", "fixture.py"),
    ("dynamisbench.adapters.opensim.optimal_control", "native_descriptors.py"),
)


class DerivationError(ValueError):
    """The sealed native execution cannot be turned into the canonical derived slice."""


def derived_run_id(run_id: str) -> str:
    """Return the derived bundle's portable run id for one execution run id."""
    return f"{run_id}{DERIVED_SUFFIX}"


def implementation_digests() -> dict[str, str]:
    """Raw-byte SHA-256 of every module that normalizes, verifies and assesses the slice."""
    return {
        f"{package}/{name}": hashlib.sha256(files(package).joinpath(name).read_bytes()).hexdigest()
        for package, name in _DERIVATION_SOURCES
    }


def _json_bytes(value: Any) -> bytes:
    return canonical_semantic_bytes(value)


def _verified_bytes(result: VerificationResult, relative: str) -> bytes:
    bundle = result.bundle
    if bundle is None:
        raise DerivationError("a valid sealed bundle is required")
    entry = next(
        (item for item in bundle.manifest.files if item.relative_path == relative),
        None,
    )
    if entry is None:
        raise DerivationError(f"the sealed execution bundle has no {relative!r}")
    try:
        content = (bundle.path / relative).read_bytes()
    except OSError as error:
        raise DerivationError(f"the sealed execution file {relative!r} is unreadable") from error
    if len(content) != entry.size_bytes or hashlib.sha256(content).hexdigest() != entry.sha256:
        raise DerivationError(f"the sealed execution file {relative!r} changed after verification")
    return content


def _manifest_entries(result: VerificationResult) -> dict[str, Any]:
    bundle = result.bundle
    if bundle is None:
        raise DerivationError("a valid sealed bundle is required")
    return {entry.relative_path: entry for entry in bundle.manifest.files}


def _input_payload(
    execution: VerificationResult,
) -> tuple[dict[str, bytes], dict[str, Any], dict[str, Any]]:
    entries = _manifest_entries(execution)
    manifest_bytes = _verified_bytes(execution, "inputs/manifest.json")
    binding_bytes = _verified_bytes(execution, "inputs/binding.json")
    try:
        manifest = parse_input_manifest(manifest_bytes)
    except Exception as error:  # noqa: BLE001 - malformed manifest is a derivation refusal
        raise DerivationError(f"the sealed input manifest is invalid: {error}") from error
    if manifest_bytes != canonical_input_manifest_bytes(manifest):
        raise DerivationError("the sealed input manifest is not canonical bytes")
    manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
    try:
        binding = json.loads(binding_bytes)
    except (ValueError, UnicodeDecodeError) as error:
        raise DerivationError("the sealed input binding is not JSON") from error
    if not isinstance(binding, Mapping):
        raise DerivationError("the sealed input binding is not a JSON object")
    if binding.get("schema") != "dynamisbench.worker-input-binding/1":
        raise DerivationError("the sealed input binding declares another schema")
    if binding.get("input_manifest_sha256") != manifest_sha256:
        raise DerivationError("the sealed input binding does not bind this input manifest")

    expected = {"inputs/manifest.json", "inputs/binding.json"}
    for item in manifest.definitions:
        expected.add(f"inputs/definitions/{item.kind.value}.json")
    for asset in manifest.assets:
        expected.add(f"inputs/assets/{asset.logical_path}")
    actual = {path for path in entries if path.startswith("inputs/")}
    if actual != expected:
        raise DerivationError(
            "the sealed input view file set is incomplete or has unexpected files"
        )

    payload: dict[str, bytes] = {
        "inputs/manifest.json": manifest_bytes,
        "inputs/binding.json": binding_bytes,
    }
    definitions: dict[str, Any] = {}
    source_documents: dict[str, str] = {}
    for item in manifest.definitions:
        relative = f"inputs/definitions/{item.kind.value}.json"
        content = _verified_bytes(execution, relative)
        if (
            hashlib.sha256(content).hexdigest() != item.semantic_digest.hex
            or len(content) != item.size_bytes
        ):
            raise DerivationError(
                f"the sealed {item.kind.value} definition does not match the manifest"
            )
        payload[relative] = content
        source_documents[f"{item.kind.value}:{item.identifier}@{item.version}"] = relative
        definitions[item.kind.value] = {
            "identifier": item.identifier,
            "version": str(item.version),
            "semantic_digest": {"algorithm": "sha256", "hex": item.semantic_digest.hex},
        }
    for asset in manifest.assets:
        relative = f"inputs/assets/{asset.logical_path}"
        content = _verified_bytes(execution, relative)
        if (
            hashlib.sha256(content).hexdigest() != asset.observed_sha256
            or len(content) != asset.size_bytes
        ):
            raise DerivationError(f"the sealed input asset {asset.logical_path!r} does not match")
        payload[relative] = content

    binding_view = {
        "input_manifest_digest": manifest_sha256,
        "preflight_request_digest": str(binding.get("request_sha256", "")),
        "adapter_implementation_digest": str(binding.get("adapter_implementation_sha256", "")),
        "definitions": definitions,
        "source_documents": source_documents,
    }
    if len(binding_view["preflight_request_digest"]) != 64:
        raise DerivationError("the sealed input binding has no request digest")
    return payload, binding_view, {"manifest": manifest, "binding": binding}


def derive_run(
    workspace: Workspace,
    run_id: str,
    *,
    case_id: str = "sealed-execution",
    study: Mapping[str, str] | None = None,
    experiment: Mapping[str, Any] | None = None,
) -> SealResult:
    """Normalize and seal the derived evidence of one successful sealed squat execution."""
    try:
        parse_run_id(run_id)
    except BundleNamingError as error:
        raise DerivationError("the requested run id is not a valid bundle run id") from error
    execution = verify_sealed_bundle(workspace, run_id)
    if not execution.is_valid:
        raise DerivationError(
            "the execution bundle does not verify: "
            + "; ".join(str(defect)[:160] for defect in execution.defects[:4])
        )
    assert execution.bundle is not None
    if execution.bundle.manifest.outcome is not RunOutcome.SUCCEEDED:
        raise DerivationError(
            "only a successful sealed execution carries native output to normalize"
        )

    record_bytes = _verified_bytes(execution, "native/record.json")
    samples_bytes = _verified_bytes(execution, "native/samples.parquet")
    model_bytes = _verified_bytes(execution, "native/model.json")
    state_entry = _manifest_entries(execution).get("native/state.parquet")
    state_bytes = (
        _verified_bytes(execution, "native/state.parquet") if state_entry is not None else None
    )
    try:
        record = json.loads(record_bytes)
    except (ValueError, UnicodeDecodeError) as error:
        raise DerivationError("the sealed native record is not JSON") from error
    if not isinstance(record, Mapping):
        raise DerivationError("the sealed native record is not a JSON object")
    if str(record.get("run_id")) != str(execution.bundle.run_id):
        raise DerivationError("the sealed native record names another run")
    if not isinstance(json.loads(model_bytes), Mapping):
        raise DerivationError("the sealed compiled model descriptor is not a JSON object")
    verification_bytes = _verified_bytes(execution, "native/verification.json")
    try:
        native_verification = NativeVerification.model_validate_json(verification_bytes)
    except Exception as error:  # noqa: BLE001 - malformed verification refuses derivation
        raise DerivationError("the sealed native verification record is invalid") from error
    if (
        native_verification.outcome != "verified"
        or not native_verification.producer_completed
        or not native_verification.process_tree_empty
        or not native_verification.stdin_delivered
    ):
        raise DerivationError("the sealed native verification is not a verified completed set")

    input_files, binding_view, parsed_inputs = _input_payload(execution)
    if binding_view["adapter_implementation_digest"] != str(record.get("implementation_digest")):
        raise DerivationError("the native record implementation digest is not the sealed binding")
    if (
        binding_view["input_manifest_digest"]
        and native_verification.admission_binding_digest
        != hashlib.sha256(input_files["inputs/binding.json"]).hexdigest()
    ):
        raise DerivationError("the native verification does not bind the sealed input binding")
    if str(parsed_inputs["binding"].get("execution_fingerprint")) != str(
        record.get("execution_fingerprint")
    ):
        raise DerivationError("the native record fingerprint is not the sealed input binding")

    record_schema = record.get("schema")
    if record_schema == squat_native.RECORD_SCHEMA:
        adapter: Any = squat
    elif record_schema == opensim_native.RECORD_SCHEMA:
        adapter = opensim
    elif record_schema == opensim_id_native.RECORD_SCHEMA:
        adapter = opensim_inverse_dynamics
    elif record_schema == opensim_ms_native.RECORD_SCHEMA:
        adapter = opensim_musculoskeletal
    elif record_schema == opensim_oc_native.RECORD_SCHEMA:
        adapter = opensim_optimal_control
    else:
        raise DerivationError(
            "the sealed native record declares an adapter schema this derivation does not know"
        )
    if adapter is opensim_musculoskeletal:
        sealed_assets = {
            asset.logical_path: asset.observed_sha256 for asset in parsed_inputs["manifest"].assets
        }
        asset_paths = {
            "model": opensim_ms_pins.MODEL_SOURCE_PATH,
            "kinematics": opensim_ms_pins.KINEMATICS_SOURCE_PATH,
            "external_loads": opensim_ms_pins.EXTERNAL_LOADS_SOURCE_PATH,
            "external_loads_xml": opensim_ms_pins.EXTERNAL_LOADS_XML_SOURCE_PATH,
            "subject_metadata": opensim_ms_pins.METADATA_SOURCE_PATH,
        }
        expected_assets = {key: sealed_assets.get(path) for key, path in asset_paths.items()}
        if (
            any(value is None for value in expected_assets.values())
            or record.get("source_asset_sha256") != expected_assets
            or str(record.get("model_sha256")) != expected_assets["model"]
            or str(record.get("metadata_sha256")) != expected_assets["subject_metadata"]
        ):
            raise DerivationError(
                "the musculoskeletal native record does not bind the sealed input assets"
            )
    if adapter is opensim_optimal_control:
        sealed_assets = {
            asset.logical_path: asset.observed_sha256 for asset in parsed_inputs["manifest"].assets
        }
        asset_paths = {
            "model": opensim_oc_pins.MODEL_SOURCE_PATH,
            "reference": opensim_oc_pins.REFERENCE_SOURCE_PATH,
            "problem": opensim_oc_pins.PROBLEM_SOURCE_PATH,
        }
        expected_assets = {key: sealed_assets.get(path) for key, path in asset_paths.items()}
        if (
            any(value is None for value in expected_assets.values())
            or record.get("source_asset_sha256") != expected_assets
            or str(record.get("model_sha256")) != expected_assets["model"]
            or str(record.get("reference_sha256")) != expected_assets["reference"]
            or str(record.get("problem_sha256")) != expected_assets["problem"]
        ):
            raise DerivationError(
                "the optimal-control native record does not bind the sealed input assets"
            )
    if adapter is opensim_inverse_dynamics:
        sealed_assets = {
            asset.logical_path: asset.observed_sha256 for asset in parsed_inputs["manifest"].assets
        }
        asset_paths = {
            "model": opensim_id_pins.MODEL_SOURCE_PATH,
            "kinematics": opensim_id_pins.KINEMATICS_SOURCE_PATH,
            "external_loads": opensim_id_pins.EXTERNAL_LOADS_SOURCE_PATH,
            "external_loads_xml": opensim_id_pins.EXTERNAL_LOADS_XML_SOURCE_PATH,
            "subject_metadata": opensim_id_pins.METADATA_SOURCE_PATH,
        }
        expected_assets = {key: sealed_assets.get(path) for key, path in asset_paths.items()}
        if (
            any(value is None for value in expected_assets.values())
            or record.get("source_asset_sha256") != expected_assets
            or str(record.get("model_sha256")) != expected_assets["model"]
            or str(record.get("metadata_sha256")) != expected_assets["subject_metadata"]
        ):
            raise DerivationError(
                "the inverse-dynamics native record does not bind the sealed input assets"
            )
    try:
        series, canonical_bytes, checks = adapter.normalize_and_verify(
            record, samples_bytes, state_bytes
        )
        metrics = adapter.metric_results(series)
        checks_view = [check.model_dump(mode="json") for check in checks]
        metrics_view = [metric.model_dump(mode="json") for metric in metrics]
        producer_checks = list(adapter.adapter_checks(record))
        catalogue = adapter.canonical_catalogue(
            series,
            record,
            samples_sha256=hashlib.sha256(samples_bytes).hexdigest(),
        )
        factor_values = adapter.factor_case_values(record)
    except Exception as error:  # noqa: BLE001 - any normalization refusal is a derivation refusal
        raise DerivationError(
            f"the sealed native output could not be normalized: {error}"
        ) from error

    entries = _manifest_entries(execution)
    native = {
        path: str(entry.sha256)
        for path, entry in sorted(entries.items())
        if path.startswith("native/")
    }
    if adapter is opensim:
        adapter_id = opensim.ADAPTER_ID
        adapter_version = opensim.ADAPTER_VERSION
        realization_identifier = opensim.REALIZATION_ID
        realization_version = opensim.REALIZATION_VERSION
        environment = str(opensim.environment_id_for(opensim.platform_tag()))
    elif adapter is opensim_inverse_dynamics:
        adapter_id = opensim_inverse_dynamics.ADAPTER_ID
        adapter_version = opensim_inverse_dynamics.ADAPTER_VERSION
        realization_identifier = opensim_inverse_dynamics.REALIZATION_ID
        realization_version = opensim_inverse_dynamics.REALIZATION_VERSION
        environment = str(
            opensim_inverse_dynamics.environment_id_for(opensim_inverse_dynamics.platform_tag())
        )
    elif adapter is opensim_musculoskeletal:
        adapter_id = opensim_musculoskeletal.ADAPTER_ID
        adapter_version = opensim_musculoskeletal.ADAPTER_VERSION
        realization_identifier = opensim_musculoskeletal.REALIZATION_ID
        realization_version = opensim_musculoskeletal.REALIZATION_VERSION
        environment = str(
            opensim_musculoskeletal.environment_id_for(opensim_musculoskeletal.platform_tag())
        )
    elif adapter is opensim_optimal_control:
        adapter_id = opensim_optimal_control.ADAPTER_ID
        adapter_version = opensim_optimal_control.ADAPTER_VERSION
        realization_identifier = opensim_optimal_control.REALIZATION_ID
        realization_version = opensim_optimal_control.REALIZATION_VERSION
        environment = str(
            opensim_optimal_control.environment_id_for(opensim_optimal_control.platform_tag())
        )
    else:
        adapter_id = squat_pins.ADAPTER_ID
        adapter_version = squat_pins.ADAPTER_VERSION
        realization_identifier = squat_pins.REALIZATION_ID
        realization_version = squat_pins.REALIZATION_VERSION
        environment = str(squat_pins.environment_id_for(squat_pins.platform_tag()))
    derived_id = derived_run_id(str(execution.bundle.run_id))
    if adapter is opensim_optimal_control:
        failed_checks = [check.check_id for check in checks if check.status != "pass"]
        if failed_checks:
            reason = "independent verification checks did not pass: " + ", ".join(failed_checks)
            staging = create_staging_bundle(workspace, parse_run_id(derived_id))
            for path, content in input_files.items():
                staging.write_payload(path, content)
            staging.write_payload(
                "verification.json",
                _json_bytes(
                    {
                        "schema": VERIFICATION_SCHEMA,
                        "checks": checks_view,
                        "claim": adapter.CANONICAL_SLICE_CLAIM,
                        "limitations": list(adapter.LIMITATIONS),
                    }
                ),
            )
            staging.write_payload(
                "failure.json",
                _json_bytes(
                    {
                        "schema": "dynamisbench.derived-failure/1",
                        "reason": reason,
                        "failed_checks": failed_checks,
                    }
                ),
            )
            staging.write_payload(
                "run.json",
                _json_bytes(
                    {
                        "schema": RUN_RECORD_SCHEMA,
                        "run_id": str(execution.bundle.run_id),
                        "derived_run_id": derived_id,
                        "execution_outcome": "succeeded",
                        "canonical": False,
                        "failure": reason,
                        "completed": False,
                        "timestep_s": float(
                            record.get(
                                "timestep_s",
                                record.get("sample_period_s", record.get("sample_spacing_s")),
                            )
                        ),
                        "duration_s": float(record["duration_s"]),
                        "sample_period_s": float(
                            record.get("sample_period_s", record.get("sample_spacing_s"))
                        ),
                        "frame_count": len(series.t),
                        "factor_case": {
                            "case_id": case_id,
                            "values": factor_values,
                        },
                        "environment": environment,
                        "realization": {
                            "identifier": realization_identifier,
                            "version": realization_version,
                        },
                        **({"study": dict(study)} if study is not None else {}),
                        **({"experiment": dict(experiment)} if experiment is not None else {}),
                        "claim": adapter.CANONICAL_SLICE_CLAIM,
                    }
                ),
            )
            staging.write_payload(
                "provenance.json",
                _json_bytes(
                    {
                        "schema": PROVENANCE_SCHEMA,
                        "run_id": str(execution.bundle.run_id),
                        "execution": {
                            "run_id": str(execution.bundle.run_id),
                            "evidence_digest": execution.bundle.evidence_digest.hex,
                            "outcome": execution.bundle.manifest.outcome.value,
                            "native": native,
                        },
                        "source_documents": binding_view["source_documents"],
                        "definitions": binding_view["definitions"],
                        "execution_fingerprint": str(record.get("execution_fingerprint")),
                        "input_manifest_digest": binding_view["input_manifest_digest"],
                        "preflight_request_digest": binding_view["preflight_request_digest"],
                        "adapter": {
                            "adapter_id": adapter_id,
                            "adapter_version": adapter_version,
                            "engine": str(record.get("engine")),
                            "engine_version": str(record.get("engine_version")),
                            "implementation_digest": str(record.get("implementation_digest")),
                        },
                        "trajectory_sha256": str(record.get("trajectory_sha256")),
                        "canonical": {},
                        "derivation_implementation": implementation_digests(),
                        "claim": adapter.CANONICAL_SLICE_CLAIM,
                        "limitations": list(adapter.LIMITATIONS),
                    }
                ),
            )
            return finalize_bundle(staging, RunOutcome.FAILED)

    staging = create_staging_bundle(workspace, parse_run_id(derived_id))
    for path, content in input_files.items():
        staging.write_payload(path, content)
    staging.write_payload("canonical/series.parquet", canonical_bytes)
    staging.write_payload("canonical/catalogue.json", _json_bytes(catalogue))
    staging.write_payload(
        "verification.json",
        _json_bytes(
            {
                "schema": VERIFICATION_SCHEMA,
                "checks": checks_view,
                "claim": adapter.CANONICAL_SLICE_CLAIM,
                "limitations": list(adapter.LIMITATIONS),
            }
        ),
    )
    staging.write_payload(
        "assessment.json",
        _json_bytes(
            {
                "schema": ASSESSMENT_SCHEMA,
                "metrics": metrics_view,
                "adapter_checks": producer_checks,
                "claim": adapter.CANONICAL_SLICE_CLAIM,
                "limitations": list(adapter.LIMITATIONS),
            }
        ),
    )
    staging.write_payload(
        "run.json",
        _json_bytes(
            {
                "schema": RUN_RECORD_SCHEMA,
                "run_id": str(execution.bundle.run_id),
                "derived_run_id": derived_id,
                "execution_outcome": "succeeded",
                "canonical": True,
                "failure": None,
                "completed": True,
                "timestep_s": float(
                    record.get(
                        "timestep_s",
                        record.get("sample_period_s", record.get("sample_spacing_s")),
                    )
                ),
                "duration_s": float(record["duration_s"]),
                "sample_period_s": float(
                    record.get("sample_period_s", record.get("sample_spacing_s"))
                ),
                "frame_count": len(series.t),
                "factor_case": {
                    "case_id": case_id,
                    "values": factor_values,
                },
                "environment": environment,
                "realization": {
                    "identifier": realization_identifier,
                    "version": realization_version,
                },
                **({"study": dict(study)} if study is not None else {}),
                **({"experiment": dict(experiment)} if experiment is not None else {}),
                "claim": adapter.CANONICAL_SLICE_CLAIM,
            }
        ),
    )
    staging.write_payload(
        "provenance.json",
        _json_bytes(
            {
                "schema": PROVENANCE_SCHEMA,
                "run_id": str(execution.bundle.run_id),
                "execution": {
                    "run_id": str(execution.bundle.run_id),
                    "evidence_digest": execution.bundle.evidence_digest.hex,
                    "outcome": execution.bundle.manifest.outcome.value,
                    "native": native,
                },
                "source_documents": binding_view["source_documents"],
                "definitions": binding_view["definitions"],
                "execution_fingerprint": str(record.get("execution_fingerprint")),
                "input_manifest_digest": binding_view["input_manifest_digest"],
                "preflight_request_digest": binding_view["preflight_request_digest"],
                "adapter": {
                    "adapter_id": adapter_id,
                    "adapter_version": adapter_version,
                    "engine": str(record.get("engine")),
                    "engine_version": str(record.get("engine_version")),
                    "implementation_digest": str(record.get("implementation_digest")),
                },
                "trajectory_sha256": str(record.get("trajectory_sha256")),
                "canonical": {
                    "canonical/series.parquet": hashlib.sha256(canonical_bytes).hexdigest()
                },
                "derivation_implementation": implementation_digests(),
                "claim": adapter.CANONICAL_SLICE_CLAIM,
                "limitations": list(adapter.LIMITATIONS),
            }
        ),
    )
    return finalize_bundle(staging, RunOutcome.SUCCEEDED)
