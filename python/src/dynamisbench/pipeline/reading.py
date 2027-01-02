"""Verify and read back the RES-569 derived evidence of one squat execution."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from dynamisbench.adapters.opensim.optimal_control import fixture as opensim_oc_fixture
from dynamisbench.adapters.opensim.optimal_control import pins as opensim_oc_pins
from dynamisbench.evidence import (
    DefectKind,
    RunOutcome,
    VerificationResult,
    parse_run_id,
    verify_sealed_bundle,
)
from dynamisbench.evidence.bundle import BundleNamingError
from dynamisbench.normalization.canonical import (
    CanonicalSeries,
    NormalizationError,
    check_time_grid,
    read_canonical_parquet,
)
from dynamisbench.pipeline.derivation import DERIVED_SUFFIX, derived_run_id
from dynamisbench.workspace import PersistenceClass, Workspace

__all__ = [
    "RunRead",
    "RunStatus",
    "execution_bytes",
    "list_run_ids",
    "read_run",
]

RunStatus = Literal["verified", "failed", "rejected", "incomplete"]
_RUN_NAME: Final = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")


@dataclass(slots=True)
class RunRead:
    """What re-verifying one run's seals and provenance established on this read."""

    run_id: str
    status: RunStatus
    reasons: list[str] = field(default_factory=list)
    execution: VerificationResult | None = None
    derived: VerificationResult | None = None
    run_record: dict[str, Any] = field(default_factory=dict)
    provenance: dict[str, Any] = field(default_factory=dict)
    verification: list[dict[str, Any]] = field(default_factory=list)
    assessment: dict[str, Any] = field(default_factory=dict)
    catalogue: dict[str, Any] = field(default_factory=dict)
    record: dict[str, Any] = field(default_factory=dict)
    model: dict[str, Any] = field(default_factory=dict)
    series: CanonicalSeries | None = None
    failure: str | None = None
    claim: str | None = None
    realization_id: str | None = None


def list_run_ids(workspace: Workspace) -> list[str]:
    """Sealed execution run ids in the workspace, excluding derived bundles."""
    root = workspace.location(PersistenceClass.SEALED_EVIDENCE).path
    if not root.is_dir():
        return []
    names: list[str] = []
    for entry in root.iterdir():
        if not entry.is_dir() or entry.name.endswith(DERIVED_SUFFIX):
            continue
        if not _RUN_NAME.fullmatch(entry.name):
            continue
        try:
            parse_run_id(entry.name)
        except BundleNamingError:
            continue
        names.append(entry.name)
    return sorted(names)


def _defects(result: VerificationResult) -> list[str]:
    return [str(defect)[:240] for defect in result.defects]


def _is_missing(result: VerificationResult) -> bool:
    return any(defect.kind is DefectKind.BUNDLE_MISSING for defect in result.defects)


def _read_verified(result: VerificationResult, relative: str) -> bytes:
    bundle = result.bundle
    if bundle is None:
        raise NormalizationError("a verified sealed bundle is required")
    entry = next((item for item in bundle.manifest.files if item.relative_path == relative), None)
    if entry is None:
        raise NormalizationError(f"the derived bundle has no {relative!r}")
    try:
        content = (bundle.path / relative).read_bytes()
    except OSError as error:
        raise NormalizationError(f"the derived bundle file {relative!r} is unreadable") from error
    if len(content) != entry.size_bytes or hashlib.sha256(content).hexdigest() != entry.sha256:
        raise NormalizationError(f"{relative!r} changed after seal verification")
    return content


def _read_json(result: VerificationResult, relative: str) -> dict[str, Any]:
    try:
        value = json.loads(_read_verified(result, relative))
    except (ValueError, UnicodeDecodeError) as error:
        raise NormalizationError(f"the derived bundle {relative!r} is not JSON") from error
    if not isinstance(value, dict):
        raise NormalizationError(f"the derived bundle {relative!r} is not a JSON object")
    return value


def execution_bytes(read: RunRead, relative: str) -> bytes:
    """Re-read one sealed execution file after verifying its manifest digest and size."""
    if read.execution is None or read.execution.bundle is None:
        raise NormalizationError("a verified execution bundle is required")
    bundle = read.execution.bundle
    entry = next((item for item in bundle.manifest.files if item.relative_path == relative), None)
    if entry is None:
        raise NormalizationError(f"the execution bundle has no {relative!r}")
    try:
        content = (bundle.path / relative).read_bytes()
    except OSError as error:
        raise NormalizationError(f"the execution file {relative!r} is unreadable") from error
    if len(content) != entry.size_bytes or hashlib.sha256(content).hexdigest() != entry.sha256:
        raise NormalizationError(f"{relative!r} changed after seal verification")
    return content


def _execution_json(read: RunRead, relative: str) -> dict[str, Any]:
    try:
        value = json.loads(execution_bytes(read, relative))
    except (ValueError, UnicodeDecodeError) as error:
        raise NormalizationError(f"the execution file {relative!r} is not JSON") from error
    if not isinstance(value, dict):
        raise NormalizationError(f"the execution file {relative!r} is not a JSON object")
    return value


def _sealed_realization_id(read: RunRead) -> str | None:
    """Read the realization identifier from the verified sealed input manifest, if any."""
    try:
        manifest_bytes = execution_bytes(read, "inputs/manifest.json")
        from dynamisbench.materialization import parse_input_manifest

        manifest = parse_input_manifest(manifest_bytes)
    except Exception:  # noqa: BLE001 - optional sealed identity is left null when absent
        return None
    return str(manifest.execution_refs.realization.identifier)


def _execution_failure_reason(read: RunRead) -> str:
    try:
        diagnostic = json.loads(execution_bytes(read, "diagnostics.json"))
    except (NormalizationError, ValueError, UnicodeDecodeError):
        return "the sealed execution ended without a successful result"
    if not isinstance(diagnostic, Mapping):
        return "the sealed execution ended without a successful result"
    state = str(diagnostic.get("state", "failed"))
    refusals = diagnostic.get("refusals")
    codes = [
        str(item.get("code"))
        for item in (refusals if isinstance(refusals, list) else ())
        if isinstance(item, Mapping) and item.get("code")
    ]
    text = f"the sealed execution ended as {state}"
    if codes:
        text += ": " + ", ".join(codes)
    return text[:240]


def read_run(workspace: Workspace, run_id: str, *, with_series: bool = True) -> RunRead:
    """Verify both seals and their provenance link; refuse to present anything else as data."""
    try:
        parse_run_id(run_id)
        parse_run_id(derived_run_id(run_id))
    except BundleNamingError:
        return RunRead(run_id=run_id, status="rejected", reasons=["not a run id"])

    read = RunRead(run_id=run_id, status="rejected")
    execution = verify_sealed_bundle(workspace, parse_run_id(run_id))
    read.execution = execution
    if not execution.is_valid:
        read.reasons = ["execution bundle: " + reason for reason in _defects(execution)]
        return read
    assert execution.bundle is not None
    read.realization_id = _sealed_realization_id(read)
    if execution.bundle.manifest.outcome is not RunOutcome.SUCCEEDED:
        read.status = "failed"
        reason = _execution_failure_reason(read)
        read.failure = reason
        read.reasons = [reason]
        return read
    derived = verify_sealed_bundle(workspace, parse_run_id(derived_run_id(run_id)))
    read.derived = derived
    if not derived.is_valid:
        if _is_missing(derived):
            read.status = "incomplete"
            read.reasons = ["the execution is sealed but was never normalized and verified"]
        else:
            read.reasons = ["derived bundle: " + reason for reason in _defects(derived)]
        return read
    assert execution.bundle is not None and derived.bundle is not None

    try:
        provenance = _read_json(derived, "provenance.json")
        run_record = _read_json(derived, "run.json")
        read.provenance = provenance
        read.run_record = run_record
        source = provenance.get("execution")
        if not isinstance(source, dict):
            raise NormalizationError("the derived provenance has no execution link")
        problems: list[str] = []
        if source.get("run_id") != run_id or run_record.get("run_id") != run_id:
            problems.append("the derived records name another run")
        if source.get("evidence_digest") != execution.bundle.evidence_digest.hex:
            problems.append("the derived provenance names another execution evidence digest")
        sealed_native = {
            entry.relative_path: entry.sha256
            for entry in execution.bundle.manifest.files
            if entry.relative_path.startswith("native/")
        }
        if source.get("native") != sealed_native:
            problems.append("the derived provenance does not list the sealed native files")
        canonical_expected = {
            entry.relative_path: entry.sha256
            for entry in derived.bundle.manifest.files
            if entry.relative_path.startswith("canonical/series")
        }
        if provenance.get("canonical") != canonical_expected:
            problems.append("the provenance does not record the sealed canonical digests")
        has_canonical = bool(canonical_expected)
        succeeded = derived.bundle.manifest.outcome is RunOutcome.SUCCEEDED
        if has_canonical != succeeded or bool(run_record.get("canonical")) != has_canonical:
            problems.append("the derived outcome disagrees with whether a canonical series exists")
        if problems:
            read.reasons = problems
            return read
        if not succeeded:
            read.status = "failed"
            failure = _read_json(derived, "failure.json")
            read.failure = str(failure.get("reason", "the run failed"))
            read.reasons = [read.failure]
            read.claim = (
                run_record.get("claim") if isinstance(run_record.get("claim"), str) else None
            )
            if any(
                entry.relative_path == "verification.json"
                for entry in derived.bundle.manifest.files
            ):
                verification_document = _read_json(derived, "verification.json")
                checks = verification_document.get("checks")
                if not isinstance(checks, list):
                    raise NormalizationError("verification.json has no checks list")
                read.verification = [item for item in checks if isinstance(item, dict)]
            return read

        verification_document = _read_json(derived, "verification.json")
        checks = verification_document.get("checks")
        if not isinstance(checks, list):
            raise NormalizationError("verification.json has no checks list")
        read.verification = [item for item in checks if isinstance(item, dict)]
        adapter_link = provenance.get("adapter")
        adapter_id = adapter_link.get("adapter_id") if isinstance(adapter_link, Mapping) else None
        if adapter_id == opensim_oc_pins.ADAPTER_ID:
            expected_ids = frozenset(opensim_oc_fixture.VERIFICATION_CHECK_IDS)
            if not all(isinstance(item, dict) for item in checks):
                read.status = "rejected"
                read.reasons = ["the derived verification has non-object checks"]
                return read
            check_ids = [str(item.get("check_id", "")) for item in read.verification]
            if len(check_ids) != len(expected_ids) or set(check_ids) != set(expected_ids):
                read.status = "rejected"
                read.reasons = [
                    "the derived verification check ids do not match the declared check set"
                ]
                return read
            non_pass = [
                str(item.get("check_id", "unknown"))
                for item in read.verification
                if item.get("status") != "pass"
            ]
            if non_pass:
                read.status = "rejected"
                read.reasons = [
                    "the derived verification has non-pass checks: " + ", ".join(non_pass)
                ]
                return read
        read.assessment = _read_json(derived, "assessment.json")
        read.catalogue = _read_json(derived, "canonical/catalogue.json")
        read.record = _execution_json(read, "native/record.json")
        read.model = _execution_json(read, "native/model.json")
        claim = read.assessment.get("claim") or run_record.get("claim")
        read.claim = claim if isinstance(claim, str) else None
        if with_series:
            series = read_canonical_parquet(_read_verified(derived, "canonical/series.parquet"))
            columns = read.catalogue.get("columns")
            if not isinstance(columns, list) or not all(isinstance(item, dict) for item in columns):
                raise NormalizationError("the canonical catalogue has no columns list")
            names = [str(item.get("name", "")) for item in columns]
            if [column.name for column in series.columns] != names:
                raise NormalizationError("the canonical series is not its catalogue")
            if len(series.t) != read.catalogue.get("rows"):
                raise NormalizationError("the canonical series has another row count")
            period_value = read.catalogue.get("sample_period_s")
            duration_value = read.catalogue.get("duration_s")
            if (
                isinstance(period_value, bool)
                or not isinstance(period_value, (int, float))
                or isinstance(duration_value, bool)
                or not isinstance(duration_value, (int, float))
            ):
                raise NormalizationError("the canonical catalogue lacks its time grid")
            try:
                check_time_grid(series.t, float(period_value), float(duration_value))
            except ValueError as error:
                raise NormalizationError("the canonical catalogue lacks its time grid") from error
            read.series = series
    except (NormalizationError, ValueError, KeyError, TypeError, OSError) as error:
        read.status = "rejected"
        read.reasons = [f"the run's records could not be read: {str(error)[:240]}"]
        read.series = None
        return read
    read.status = "verified"
    return read
