"""Unit and hostile-fixture checks for the adapter-agnostic native contract.

These tests do not launch a worker, read worker scratch, write staging or seal evidence.
They validate a supervisor-owned copy, exactly as the C2 integration will call it.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Final

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import dynamisbench.execution.native_contract as native_contract
from dynamisbench.evidence.bundle import RunId
from dynamisbench.execution.contracts import WorkerAdapterIdentity
from dynamisbench.execution.native_contract import (
    NativeEvidenceError,
    NativeFileEntry,
    NativeIndex,
    NativeJsonDescriptor,
    NativeOutputDescriptor,
    NativeOutputPolicy,
    NativeParquetDescriptor,
    validate_native_set,
)
from dynamisbench.execution.native_descriptors import (
    SQUAT_DESCRIPTOR,
    SQUAT_POLICY,
    SQUAT_SAMPLE_COLUMNS,
    SQUAT_STATE_COLUMNS,
)
from dynamisbench.identity import asset_sha256, canonical_semantic_bytes, semantic_sha256
from dynamisbench.planning.runspec import ExecutionFingerprint

RUN_ID: Final[RunId] = "run-1"
FINGERPRINT: Final = ExecutionFingerprint(hex="a" * 64)
ADAPTER: Final = WorkerAdapterIdentity(
    adapter_id="test.adapter",
    adapter_version="1.0.0",
    engine="test",
    engine_version="1.0.0",
)
ADMISSION = "b" * 64
INPUT_VIEW = "c" * 64
RUNTIME = "d" * 64


def _test_descriptor() -> NativeOutputDescriptor:
    return NativeOutputDescriptor(
        descriptor_id="test.native/1",
        descriptor_version="1.0.0",
        adapter_id=ADAPTER.adapter_id,
        adapter_version=ADAPTER.adapter_version,
        files=(
            NativeJsonDescriptor(
                name="record.json",
                schema_id="test.record/1",
                required_fields=("schema", "completed", "failure", "value"),
                require_completed=True,
                require_failure_empty=True,
                role="record",
            ),
            NativeParquetDescriptor(
                name="samples.parquet",
                columns=("t", "x"),
                rows=3,
                time_column="t",
                role="samples",
            ),
        ),
    )


def _test_policy() -> NativeOutputPolicy:
    return NativeOutputPolicy(
        descriptor_id="test.native/1",
        descriptor_version="1.0.0",
        max_files=2,
        max_file_bytes=1024 * 1024,
        max_total_bytes=1024 * 1024,
        max_json_bytes=1024 * 1024,
        max_metadata_bytes=1024 * 1024,
        max_rows=3,
        max_columns=2,
        max_dimension=64,
        max_decoded_bytes=1024 * 1024,
        max_batch_bytes=1024 * 1024,
        max_compression_ratio=64,
        allowed_codecs=("zstd", "none"),
    )


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_bytes(canonical_semantic_bytes(value))


def _write_parquet(
    path: Path,
    columns: tuple[str, ...],
    rows: int,
    *,
    times: np.ndarray | None = None,
    compression: str = "zstd",
    seed: int = 0,
) -> None:
    rng = np.random.default_rng(seed)
    data = rng.normal(size=(rows, len(columns)))
    time_index = columns.index("t") if "t" in columns else 0
    if times is None:
        times = np.arange(rows, dtype=np.float64) * 0.01
    data[:, time_index] = times
    arrays = [pa.array(data[:, index], type=pa.float64()) for index in range(len(columns))]
    schema = pa.schema([pa.field(name, pa.float64(), nullable=False) for name in columns])
    table = pa.Table.from_arrays(arrays, schema=schema)
    pq.write_table(table, path, compression=compression, row_group_size=rows)


def _record_payload(
    descriptor: NativeJsonDescriptor, *, completed: bool = True, failure: str = ""
) -> dict[str, Any]:
    payload: dict[str, Any] = {field: 0.0 for field in descriptor.required_fields}
    payload["completed"] = completed
    payload["failure"] = failure
    if descriptor.schema_id is not None:
        payload[descriptor.schema_field] = descriptor.schema_id
    if "value" in payload:
        payload["value"] = 1.0
    return payload


def _write_set(
    root: Path,
    descriptor: NativeOutputDescriptor,
    *,
    run_id: RunId = RUN_ID,
    fingerprint: ExecutionFingerprint = FINGERPRINT,
    adapter: WorkerAdapterIdentity = ADAPTER,
    completed: bool = True,
    failure: str = "",
    samples_columns: tuple[str, ...] | None = None,
    state_columns: tuple[str, ...] | None = None,
    samples_times: np.ndarray | None = None,
    samples_compression: str = "zstd",
) -> dict[str, Path]:
    root.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    for file in descriptor.files:
        path = root / file.name
        if file.kind == "json":
            _write_json(path, _record_payload(file, completed=completed, failure=failure))
        else:
            columns = file.columns
            rows = file.rows
            if file.name == "samples.parquet" and samples_columns is not None:
                columns = samples_columns
            if file.name == "state.parquet" and state_columns is not None:
                columns = state_columns
            times = samples_times if file.name == "samples.parquet" else None
            _write_parquet(
                path,
                columns,
                rows,
                times=times,
                compression=samples_compression if file.name == "samples.parquet" else "zstd",
            )
        written[file.name] = path
    _rebuild_index(
        root, descriptor, written, run_id=run_id, fingerprint=fingerprint, adapter=adapter
    )
    return written


def _rebuild_index(
    root: Path,
    descriptor: NativeOutputDescriptor,
    written: dict[str, Path],
    *,
    run_id: RunId = RUN_ID,
    fingerprint: ExecutionFingerprint = FINGERPRINT,
    adapter: WorkerAdapterIdentity = ADAPTER,
) -> None:
    entries = tuple(
        NativeFileEntry(
            path=name,
            size_bytes=path.stat().st_size,
            sha256=asset_sha256(path.read_bytes()).hex,
        )
        for name, path in sorted(written.items())
    )
    index = NativeIndex(
        run_id=run_id,
        execution_fingerprint=fingerprint,
        adapter=adapter,
        files=entries,
    )
    (root / "index.json").write_bytes(canonical_semantic_bytes(index))


def _validate(
    root: Path,
    *,
    policy: NativeOutputPolicy | None = None,
    descriptor: NativeOutputDescriptor | None = None,
    run_id: RunId = RUN_ID,
    fingerprint: ExecutionFingerprint = FINGERPRINT,
    adapter: WorkerAdapterIdentity = ADAPTER,
):
    return validate_native_set(
        root,
        policy=policy or _test_policy(),
        descriptor=descriptor or _test_descriptor(),
        run_id=run_id,
        execution_fingerprint=fingerprint,
        adapter=adapter,
        admission_binding_digest=ADMISSION,
        input_view_digest=INPUT_VIEW,
        runtime_closure_digest=RUNTIME,
        process_tree_empty=True,
        stdin_delivered=True,
    )


@pytest.fixture
def native_set(tmp_path: Path) -> tuple[Path, NativeOutputDescriptor, NativeOutputPolicy]:
    descriptor = _test_descriptor()
    policy = _test_policy()
    root = tmp_path / "native"
    _write_set(root, descriptor)
    return root, descriptor, policy


def test_a_complete_native_set_is_verified(native_set) -> None:
    root, descriptor, policy = native_set
    verification = _validate(root, policy=policy, descriptor=descriptor)
    assert verification.outcome == "verified"
    assert verification.created_by == "supervisor"
    assert verification.producer_completed is True
    assert {entry.path for entry in verification.payload} == {"record.json", "samples.parquet"}
    assert len(verification.checks) == 3


def test_a_missing_file_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    (root / "samples.parquet").unlink()
    with pytest.raises(NativeEvidenceError, match="file set is not exact"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_an_extra_file_is_refused(native_set) -> None:
    root, descriptor, _policy = native_set
    (root / "extra.json").write_bytes(b"{}")
    policy = _test_policy().model_copy(update={"max_files": 3})
    with pytest.raises(NativeEvidenceError, match="file set is not exact"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_a_wrong_run_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    _rebuild_index(
        root, descriptor, {name: root / name for name in descriptor.names}, run_id="run-2"
    )
    with pytest.raises(NativeEvidenceError, match="another run"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_a_wrong_adapter_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    other = WorkerAdapterIdentity(
        adapter_id="other.adapter",
        adapter_version="1.0.0",
        engine="test",
        engine_version="1.0.0",
    )
    _rebuild_index(
        root, descriptor, {name: root / name for name in descriptor.names}, adapter=other
    )
    with pytest.raises(NativeEvidenceError, match="another adapter"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_a_hash_mismatch_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    payload = _record_payload(descriptor.json_files[0])
    payload["value"] = 2.0
    _write_json(root / "record.json", payload)
    with pytest.raises(NativeEvidenceError, match="hash"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_noncanonical_json_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    payload = _record_payload(descriptor.json_files[0])
    (root / "record.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _rebuild_index(root, descriptor, {name: root / name for name in descriptor.names})
    with pytest.raises(NativeEvidenceError, match="canonical"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_an_incomplete_record_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    _write_set(root, descriptor, completed=False)
    with pytest.raises(NativeEvidenceError, match="completed"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_a_failed_record_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    _write_set(root, descriptor, failure="the repetition did not finish")
    with pytest.raises(NativeEvidenceError, match="failure"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_wrong_parquet_columns_are_refused(native_set) -> None:
    root, descriptor, policy = native_set
    _write_set(root, descriptor, samples_columns=("t", "y"))
    with pytest.raises(NativeEvidenceError, match="columns"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_nonmonotonic_time_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    _write_set(root, descriptor, samples_times=np.array([0.0, 0.02, 0.01]))
    with pytest.raises(NativeEvidenceError, match="strictly increasing"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_an_unsupported_codec_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    _write_set(root, descriptor, samples_compression="snappy")
    with pytest.raises(NativeEvidenceError, match="compression"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_a_policy_for_another_descriptor_is_refused(native_set) -> None:
    root, descriptor, _policy = native_set
    with pytest.raises(NativeEvidenceError, match="policy"):
        _validate(root, policy=_test_policy(), descriptor=SQUAT_DESCRIPTOR)


def test_a_symlink_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    target = root / "record.json"
    link = root / "samples.parquet"
    link.unlink()
    try:
        link.symlink_to(target)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("host symlink privilege is unavailable")
        raise
    with pytest.raises(NativeEvidenceError, match="link"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_a_hardlink_is_refused(native_set) -> None:
    root, descriptor, policy = native_set
    original = root / "record.json"
    alias = root / "samples.parquet"
    alias.unlink()
    os.link(original, alias)
    with pytest.raises(NativeEvidenceError, match="link"):
        _validate(root, policy=policy, descriptor=descriptor)


def test_a_second_descriptor_is_supported_without_core_changes(tmp_path: Path) -> None:
    descriptor = NativeOutputDescriptor(
        descriptor_id="test.second/1",
        descriptor_version="2.0.0",
        adapter_id=ADAPTER.adapter_id,
        adapter_version=ADAPTER.adapter_version,
        files=(
            NativeJsonDescriptor(
                name="meta.json",
                schema_id="test.second.meta/1",
                required_fields=("schema",),
                role="metadata",
            ),
            NativeParquetDescriptor(
                name="telemetry.parquet",
                columns=("time", "value"),
                rows=2,
                time_column="time",
                role="telemetry",
            ),
        ),
    )
    policy = NativeOutputPolicy(
        descriptor_id="test.second/1",
        descriptor_version="2.0.0",
        max_files=2,
        max_rows=2,
        max_columns=2,
        max_file_bytes=1024 * 1024,
        max_total_bytes=1024 * 1024,
        max_json_bytes=1024 * 1024,
        max_metadata_bytes=1024 * 1024,
        max_decoded_bytes=1024 * 1024,
        max_batch_bytes=1024 * 1024,
        max_compression_ratio=64,
    )
    root = tmp_path / "native-second"
    _write_set(root, descriptor)
    verification = _validate(root, policy=policy, descriptor=descriptor)
    assert verification.outcome == "verified"
    assert {entry.path for entry in verification.payload} == {"meta.json", "telemetry.parquet"}


def test_the_real_squat_descriptor_is_exactly_304_and_114_columns() -> None:
    assert len(SQUAT_SAMPLE_COLUMNS) == 304
    assert len(SQUAT_STATE_COLUMNS) == 114
    assert SQUAT_DESCRIPTOR.names == (
        "model.json",
        "record.json",
        "samples.parquet",
        "state.parquet",
    )
    assert SQUAT_POLICY.max_files == 4
    assert SQUAT_POLICY.max_rows == 851


def test_the_real_squat_fixture_validates(tmp_path: Path) -> None:
    squat_adapter = WorkerAdapterIdentity(
        adapter_id="dynamisbench.mujoco.squat",
        adapter_version="0.1.0",
        engine="mujoco",
        engine_version="3.17.0",
    )
    record = _record_payload(SQUAT_DESCRIPTOR.json_files[1])
    model = _record_payload(SQUAT_DESCRIPTOR.json_files[0])
    root = tmp_path / "native-squat"
    root.mkdir()
    _write_json(root / "record.json", record)
    _write_json(root / "model.json", model)
    _write_parquet(root / "samples.parquet", SQUAT_SAMPLE_COLUMNS, 851, seed=1)
    _write_parquet(root / "state.parquet", SQUAT_STATE_COLUMNS, 851, seed=2)
    _rebuild_index(
        root,
        SQUAT_DESCRIPTOR,
        {name: root / name for name in SQUAT_DESCRIPTOR.names},
        adapter=squat_adapter,
    )
    verification = _validate(
        root,
        policy=SQUAT_POLICY,
        descriptor=SQUAT_DESCRIPTOR,
        adapter=squat_adapter,
    )
    assert verification.outcome == "verified"
    assert len(verification.payload) == 4
    assert len(verification.checks) == 5


def test_the_generic_validator_imports_no_simulator() -> None:
    source = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "dynamisbench"
        / "execution"
        / "native_contract.py"
    )
    text = source.read_text(encoding="utf-8")
    assert "import mujoco" not in text
    assert "from dynamisbench.adapters" not in text
    assert "qpos" not in text


def test_validator_identity_binds_the_actual_source_closure(native_set) -> None:
    """E1: the verification identifies validator code, not a fixed label."""
    root, descriptor, policy = native_set
    verification = _validate(root, policy=policy, descriptor=descriptor)
    source_root = Path(native_contract.__file__).resolve().parent
    closure = {
        name: hashlib.sha256((source_root / name).read_bytes()).hexdigest()
        for name in ("native_contract.py", "native_descriptors.py", "native_harvest.py")
    }
    assert verification.validator.implementation_digest == semantic_sha256(closure).hex
