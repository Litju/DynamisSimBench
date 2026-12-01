"""Adapter-agnostic native evidence contract, validation, and supervisor record.

This module is the non-activating half of the proposed ADR-027. It defines *what* a
selected execution environment may hand to the supervisor, validates a supervisor-owned
copy of those bytes, and authors the supervisor's verification record. It does not launch
a worker, read worker scratch, write staging, seal a bundle, or expose a product route.

The mechanism is deliberately adapter-agnostic (ADR-029): a
:class:`NativeOutputDescriptor` declares the exact file set and, for each Parquet table, the
ordered columns, row count, and time column. The squat descriptor is the first conformance
instance; a second adapter adds a descriptor and tests, not a second core schema. No MuJoCo
or squat state name appears in the generic validator.

The wire protocol remains v1. Native output is a selected-environment side channel, not a
field in ``WorkerRequest`` or ``WorkerResponse``.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import stat
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any, Final, Literal, NoReturn, Self

from pydantic import AfterValidator, Field, model_validator
from pydantic import ValidationError as PydanticValidationError

from dynamisbench.domain.spec.base import DomainModel, ShortText, keyed_by
from dynamisbench.domain.spec.identifiers import Sha256Hex
from dynamisbench.evidence.bundle import RunId, is_link_or_reparse_point
from dynamisbench.execution.contracts import (
    MAX_WORKER_MESSAGE_BYTES,
    ExecutionError,
    Refusal,
    RefusalCode,
    WorkerAdapterIdentity,
    refusal,
)
from dynamisbench.identity import (
    CanonicalizationError,
    asset_sha256,
    asset_sha256_of_file,
    canonical_semantic_bytes,
    semantic_sha256,
)
from dynamisbench.planning.runspec import ExecutionFingerprint
from dynamisbench.transport.columnar import columnar_stack

__all__ = [
    "MAX_NATIVE_BATCH_BYTES",
    "MAX_NATIVE_COLUMNS",
    "MAX_NATIVE_COMPRESSION_RATIO",
    "MAX_NATIVE_DECODED_BYTES",
    "MAX_NATIVE_DIMENSION",
    "MAX_NATIVE_FILES",
    "MAX_NATIVE_FILE_BYTES",
    "MAX_NATIVE_JSON_BYTES",
    "MAX_NATIVE_METADATA_BYTES",
    "MAX_NATIVE_ROWS",
    "MAX_NATIVE_TOTAL_BYTES",
    "NATIVE_DIRECTORY",
    "NATIVE_INDEX_FILE",
    "NATIVE_VERIFICATION_FILE",
    "NATIVE_INDEX_SCHEMA",
    "NATIVE_POLICY_SCHEMA",
    "NATIVE_VALIDATOR_VERSION",
    "NATIVE_VERIFICATION_SCHEMA",
    "NativeCheck",
    "NativeEvidenceError",
    "NativeFileEntry",
    "NativeFileDescriptor",
    "native_file_entry",
    "NativeIndex",
    "NativeJsonDescriptor",
    "NativeOutputDescriptor",
    "NativeOutputPolicy",
    "NativeParquetDescriptor",
    "NativeValidatorIdentity",
    "NativeVerification",
    "validate_native_set",
]

NATIVE_DIRECTORY: Final = "native"
NATIVE_INDEX_FILE: Final = "index.json"
NATIVE_VERIFICATION_FILE: Final = "verification.json"
NATIVE_INDEX_SCHEMA: Final = "dynamisbench.native-index/1"
NATIVE_POLICY_SCHEMA: Final = "dynamisbench.native-output-policy/1"
NATIVE_VERIFICATION_SCHEMA: Final = "dynamisbench.native-verification/1"
NATIVE_VALIDATOR_VERSION: Final = "dynamisbench.native-validator/1"

MAX_NATIVE_FILES: Final = 64
MAX_NATIVE_FILE_BYTES: Final = 64 * 1024 * 1024
MAX_NATIVE_TOTAL_BYTES: Final = 64 * 1024 * 1024
MAX_NATIVE_JSON_BYTES: Final = 1 * 1024 * 1024
MAX_NATIVE_METADATA_BYTES: Final = 4 * 1024 * 1024
MAX_NATIVE_ROWS: Final = 851
MAX_NATIVE_COLUMNS: Final = 512
MAX_NATIVE_DIMENSION: Final = 64
MAX_NATIVE_DECODED_BYTES: Final = 16 * 1024 * 1024
MAX_NATIVE_BATCH_BYTES: Final = 8 * 1024 * 1024
MAX_NATIVE_COMPRESSION_RATIO: Final = 64
READ_CHUNK_BYTES: Final = 1024 * 1024

_NAME_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,62}\.(json|parquet)$"


def _portable_name(value: str) -> str:
    """Accept a lower-case, portable native payload name, never the index."""
    import re

    if not re.fullmatch(_NAME_PATTERN, value):
        raise ValueError(
            "a native file name is lower-case letters, digits, '_' or '-', with a .json or "
            ".parquet suffix, at most 63 characters before the suffix"
        )
    if value == NATIVE_INDEX_FILE:
        raise ValueError("the native index does not list itself")
    return value


NativeFileName = Annotated[str, AfterValidator(_portable_name)]


class NativeEvidenceError(ExecutionError):
    """A supervisor-owned native set cannot be admitted as verified evidence.

    The bounded message is safe for a refusal; it never contains an absolute path, a
    host path, a user path, or a process id. Call :meth:`as_refusal` to put it in the
    closed execution refusal vocabulary.
    """

    def as_refusal(self) -> Refusal:
        return refusal(RefusalCode.NATIVE_OUTPUT_REJECTED, str(self))


class NativeOutputPolicy(DomainModel):
    """What a selected environment permits its worker to hand to the supervisor.

    The policy is trusted operational configuration, selected outside the RunSpec. Its
    digest participates in the runtime-selection digest. It names exactly one descriptor;
    a policy for one descriptor cannot validate another. An environment without a policy
    harvests nothing.
    """

    schema_id: Literal["dynamisbench.native-output-policy/1"] = NATIVE_POLICY_SCHEMA
    descriptor_id: ShortText
    descriptor_version: ShortText
    max_files: Annotated[int, Field(ge=1, le=MAX_NATIVE_FILES)] = MAX_NATIVE_FILES
    max_file_bytes: Annotated[int, Field(ge=1, le=MAX_NATIVE_FILE_BYTES)] = MAX_NATIVE_FILE_BYTES
    max_total_bytes: Annotated[int, Field(ge=1, le=MAX_NATIVE_TOTAL_BYTES)] = MAX_NATIVE_TOTAL_BYTES
    max_json_bytes: Annotated[int, Field(ge=1, le=MAX_NATIVE_JSON_BYTES)] = MAX_NATIVE_JSON_BYTES
    max_metadata_bytes: Annotated[int, Field(ge=1, le=MAX_NATIVE_METADATA_BYTES)] = (
        MAX_NATIVE_METADATA_BYTES
    )
    max_rows: Annotated[int, Field(ge=1, le=MAX_NATIVE_ROWS)] = MAX_NATIVE_ROWS
    max_columns: Annotated[int, Field(ge=1, le=MAX_NATIVE_COLUMNS)] = MAX_NATIVE_COLUMNS
    max_dimension: Annotated[int, Field(ge=1, le=MAX_NATIVE_DIMENSION)] = MAX_NATIVE_DIMENSION
    max_decoded_bytes: Annotated[int, Field(ge=1, le=MAX_NATIVE_DECODED_BYTES)] = (
        MAX_NATIVE_DECODED_BYTES
    )
    max_batch_bytes: Annotated[int, Field(ge=1, le=MAX_NATIVE_BATCH_BYTES)] = MAX_NATIVE_BATCH_BYTES
    max_compression_ratio: Annotated[int, Field(ge=1, le=MAX_NATIVE_COMPRESSION_RATIO)] = (
        MAX_NATIVE_COMPRESSION_RATIO
    )
    allowed_codecs: Annotated[tuple[str, ...], Field(min_length=1)] = ("zstd", "none")

    @model_validator(mode="after")
    def _bounds_are_coherent(self) -> Self:
        if self.max_total_bytes < self.max_file_bytes:
            raise ValueError("the total native bound must admit at least one largest file")
        if self.max_batch_bytes > self.max_decoded_bytes:
            raise ValueError("the batch bound cannot exceed the decoded cumulative bound")
        if "zstd" not in self.allowed_codecs and "none" not in self.allowed_codecs:
            raise ValueError("the policy must allow the source writer's zstd or uncompressed data")
        return self


class NativeJsonDescriptor(DomainModel):
    """One JSON control file the descriptor admits.

    ``schema_id`` is optional because the source model descriptor is a bare object with no
    schema field. ``require_completed`` and ``require_failure_empty`` are used by the
    native record so a producer that reports an incomplete repetition cannot be verified.
    """

    name: NativeFileName
    kind: Literal["json"] = "json"
    schema_id: ShortText | None = None
    schema_field: ShortText = "schema"
    required_fields: tuple[ShortText, ...] = ()
    require_completed: bool = False
    require_failure_empty: bool = False
    role: ShortText


class NativeParquetDescriptor(DomainModel):
    """One Parquet table the descriptor admits, with its exact ordered columns."""

    name: NativeFileName
    kind: Literal["parquet"] = "parquet"
    columns: Annotated[tuple[ShortText, ...], Field(min_length=1, max_length=MAX_NATIVE_COLUMNS)]
    rows: Annotated[int, Field(ge=1, le=MAX_NATIVE_ROWS)]
    time_column: ShortText
    role: ShortText

    @model_validator(mode="after")
    def _time_column_is_declared(self) -> Self:
        if self.time_column not in self.columns:
            raise ValueError(f"time column {self.time_column!r} is not in the declared columns")
        if len(set(self.columns)) != len(self.columns):
            raise ValueError("the declared Parquet columns must be distinct")
        return self


NativeFileDescriptor = Annotated[
    NativeJsonDescriptor | NativeParquetDescriptor,
    Field(discriminator="kind"),
]
"""A file descriptor is a JSON control file or a Parquet table, never both."""


class NativeOutputDescriptor(DomainModel):
    """The adapter-owned declaration of one exact native output set.

    The descriptor is data, not code. It is the only place an adapter's file names,
    schemas, columns, row count, and time column are stated; the validator below contains
    no adapter-specific name. A second adapter is a second descriptor and its conformance
    tests, not a core rewrite.
    """

    schema_id: Literal["dynamisbench.native-output-descriptor/1"] = (
        "dynamisbench.native-output-descriptor/1"
    )
    descriptor_id: ShortText
    descriptor_version: ShortText
    adapter_id: ShortText
    adapter_version: ShortText
    files: Annotated[
        tuple[NativeFileDescriptor, ...],
        keyed_by("name"),
        Field(min_length=1, max_length=MAX_NATIVE_FILES),
    ]

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(file.name for file in self.files)

    @property
    def parquet_files(self) -> tuple[NativeParquetDescriptor, ...]:
        return tuple(file for file in self.files if file.kind == "parquet")

    @property
    def json_files(self) -> tuple[NativeJsonDescriptor, ...]:
        return tuple(file for file in self.files if file.kind == "json")


class NativeFileEntry(DomainModel):
    """One payload file as the worker index states it."""

    path: NativeFileName
    size_bytes: Annotated[int, Field(ge=0)]
    sha256: Sha256Hex


def native_file_entry(path: str, content: bytes) -> NativeFileEntry:
    """The index entry of one file a worker wrote."""
    return NativeFileEntry(
        path=path,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )


class NativeIndex(DomainModel):
    """The worker's account of its native output, bound to one run and adapter."""

    schema_id: Literal["dynamisbench.native-index/1"] = NATIVE_INDEX_SCHEMA
    run_id: RunId
    execution_fingerprint: ExecutionFingerprint
    adapter: WorkerAdapterIdentity
    files: Annotated[tuple[NativeFileEntry, ...], keyed_by("path"), Field(min_length=1)]


class NativeCheck(DomainModel):
    """One bounded structural check in the supervisor's verification record."""

    id: ShortText
    status: Literal["passed"] = "passed"
    detail: ShortText | None = None


class NativeValidatorIdentity(DomainModel):
    """Which validator implementation and runtime produced the verification."""

    implementation_digest: Sha256Hex
    runtime_digest: Sha256Hex
    version: ShortText


class NativeVerification(DomainModel):
    """The supervisor-authored record that authorizes a native set's eligibility.

    It is not ``diagnostics.json``, not an assessment, and not canonical evidence. It says
    that the copied bytes are complete, bound, and intact under the declared descriptor.
    It never promotes a worker-authored value to supervisor authority.
    """

    schema_id: Literal["dynamisbench.native-verification/1"] = NATIVE_VERIFICATION_SCHEMA
    admission_binding_digest: Sha256Hex
    policy_digest: Sha256Hex
    index_digest: Sha256Hex
    payload: Annotated[tuple[NativeFileEntry, ...], keyed_by("path"), Field(min_length=1)]
    declared_schema_id: ShortText
    validator: NativeValidatorIdentity
    input_view_digest: Sha256Hex
    runtime_closure_digest: Sha256Hex
    process_tree_empty: bool
    stdin_delivered: bool
    producer_completed: bool
    outcome: Literal["verified"] = "verified"
    checks: Annotated[tuple[NativeCheck, ...], Field(max_length=MAX_NATIVE_FILES + 1)] = ()
    created_by: Literal["supervisor"] = "supervisor"


def safe_native_detail(error: BaseException) -> str:
    """A bounded, path-free description of an internal failure.

    Raw ``OSError`` strings include the pathname that failed, which can disclose an
    absolute worker or host path through a refusal. The errno and exception type are
    enough to classify the failure without carrying that path.
    """
    if isinstance(error, OSError) and error.errno is not None:
        return f"{type(error).__name__}(errno={error.errno})"
    return type(error).__name__


def _reject(message: str) -> NoReturn:
    raise NativeEvidenceError(message)


def _read_bounded(path: Path, limit: int) -> bytes:
    """Read one regular, singly-linked file without following a link, or reject."""
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        _reject(f"a native file could not be opened ({safe_native_detail(error)})")
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            _reject("a native entry is not one regular, singly-linked file")
        if info.st_size > limit:
            _reject(f"a native file is larger than the {limit}-byte bound")
        chunks: list[bytes] = []
        remaining = limit + 1
        while remaining > 0:
            chunk = os.read(descriptor, min(READ_CHUNK_BYTES, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        content = b"".join(chunks)
        if len(content) > limit:
            _reject(f"a native file is larger than the {limit}-byte bound")
        return content
    finally:
        os.close(descriptor)


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _reject_json_constant(value: str) -> NoReturn:
    raise ValueError(f"non-finite JSON constant {value!r}")


def _canonical_json(raw: bytes, name: str, limit: int) -> dict[str, Any]:
    """Parse canonical JSON control bytes, or reject."""
    if len(raw) > limit:
        _reject(f"{name} is larger than the {limit}-byte JSON bound")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        _reject(f"{name} is not valid UTF-8 ({safe_native_detail(error)})")
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except ValueError as error:
        _reject(f"{name} is not valid canonical JSON ({safe_native_detail(error)})")
    if not isinstance(parsed, dict):
        _reject(f"{name} is not a JSON object")
    try:
        canonical = canonical_semantic_bytes(parsed)
    except CanonicalizationError as error:
        _reject(f"{name} has no canonical form ({safe_native_detail(error)})")
    if canonical != raw:
        _reject(f"{name} is not in canonical RFC 8785 byte form")
    return parsed


def _enumerate_native(
    root: Path,
    policy: NativeOutputPolicy,
    expected: set[str],
    *,
    ignore: frozenset[str] = frozenset(),
) -> dict[str, Path]:
    """Enumerate the supervisor-owned native copy without following links.

    ``ignore`` admits the supervisor-authored verification record in a published set. It is
    never ignored while validating the private pre-publication copy.
    """
    try:
        info = root.lstat()
    except OSError as error:
        _reject(f"the native directory could not be read ({safe_native_detail(error)})")
    if is_link_or_reparse_point(root) or not stat.S_ISDIR(info.st_mode):
        _reject("the native output is not a plain directory")
    try:
        entries = sorted(
            (entry for entry in os.scandir(root) if entry.name not in ignore),
            key=lambda entry: entry.name,
        )
    except OSError as error:
        _reject(f"the native directory could not be listed ({safe_native_detail(error)})")
    if len(entries) > policy.max_files + 1:
        _reject(
            f"the native output has {len(entries)} entries, more than the "
            f"{policy.max_files} files plus index the policy admits"
        )
    paths: dict[str, Path] = {}
    for entry in entries:
        path = Path(entry.path)
        try:
            entry_info = path.lstat()
        except OSError as error:
            _reject(
                f"a native entry disappeared while it was inspected ({safe_native_detail(error)})"
            )
        if (
            is_link_or_reparse_point(path)
            or not stat.S_ISREG(entry_info.st_mode)
            or entry_info.st_nlink != 1
        ):
            _reject("the native output contains a link, hardlink, or non-regular file")
        name = entry.name
        if name != NATIVE_INDEX_FILE:
            try:
                _portable_name(name)
            except ValueError as error:
                _reject(f"a native file name is not portable: {error}")
        if name in paths:
            _reject("the native output contains a duplicate name")
        paths[name] = path
    if set(paths) != expected:
        missing = sorted(expected - set(paths))
        extra = sorted(set(paths) - expected)
        _reject(f"the native file set is not exact (missing {missing}, extra {extra})")
    return paths


def _validate_json_file(
    path: Path,
    descriptor: NativeJsonDescriptor,
    policy: NativeOutputPolicy,
) -> dict[str, Any]:
    raw = _read_bounded(path, policy.max_json_bytes)
    parsed = _canonical_json(raw, descriptor.name, policy.max_json_bytes)
    if descriptor.schema_id is not None:
        actual = parsed.get(descriptor.schema_field)
        if actual != descriptor.schema_id:
            _reject(f"{descriptor.name} declares schema {actual!r}, not {descriptor.schema_id!r}")
    missing = [field for field in descriptor.required_fields if field not in parsed]
    if missing:
        _reject(f"{descriptor.name} is missing required fields {missing}")
    if descriptor.require_completed and parsed.get("completed") is not True:
        _reject(f"{descriptor.name} does not report a completed repetition")
    if descriptor.require_failure_empty and parsed.get("failure") != "":
        _reject(f"{descriptor.name} reports a non-empty failure")
    return parsed


def _validate_parquet_file(
    path: Path,
    descriptor: NativeParquetDescriptor,
    policy: NativeOutputPolicy,
) -> None:
    """Validate metadata before decode, then stream batches; never read_table/to_pandas."""
    stack = columnar_stack()
    np: Any = stack.numpy
    pa: Any = stack.pyarrow
    pq: Any = stack.parquet

    if len(descriptor.columns) > policy.max_columns:
        _reject(f"{descriptor.name} declares more than {policy.max_columns} columns")
    try:
        parquet = pq.ParquetFile(path)
        metadata = parquet.metadata
    except (OSError, ValueError, pa.ArrowException) as error:
        _reject(f"{descriptor.name} is not a readable Parquet file ({safe_native_detail(error)})")
    if metadata is None:
        _reject(f"{descriptor.name} has no Parquet metadata")
    if metadata.num_rows != descriptor.rows:
        _reject(
            f"{descriptor.name} has {metadata.num_rows} rows, not the declared {descriptor.rows}"
        )
    if metadata.num_row_groups != 1:
        _reject(f"{descriptor.name} has {metadata.num_row_groups} row groups, not exactly one")
    if metadata.num_columns != len(descriptor.columns):
        _reject(
            f"{descriptor.name} has {metadata.num_columns} columns, not the declared "
            f"{len(descriptor.columns)}"
        )
    schema = parquet.schema_arrow
    fields = tuple(schema)
    if tuple(field.name for field in fields) != descriptor.columns:
        _reject(f"{descriptor.name} columns are not the declared names and order")
    for field in fields:
        if field.type != pa.float64() or field.nullable is not False:
            _reject(f"{descriptor.name} column {field.name!r} is not non-null float64")

    row_group = metadata.row_group(0)
    codecs: set[str] = set()
    uncompressed = 0
    compressed = 0
    for index in range(row_group.num_columns):
        column = row_group.column(index)
        codec = str(column.compression).lower()
        if codec == "uncompressed":
            codec = "none"
        codecs.add(codec)
        uncompressed += int(column.total_uncompressed_size)
        compressed += int(column.total_compressed_size)
    if not codecs.issubset(set(policy.allowed_codecs)):
        _reject(f"{descriptor.name} uses unsupported compression {sorted(codecs)}")
    encoded = path.stat().st_size
    if encoded <= 0:
        _reject(f"{descriptor.name} is empty")
    if encoded > policy.max_file_bytes:
        _reject(f"{descriptor.name} is larger than the {policy.max_file_bytes}-byte file bound")
    if uncompressed > policy.max_decoded_bytes:
        _reject(
            f"{descriptor.name} declares more than the "
            f"{policy.max_decoded_bytes}-byte decoded bound"
        )
    ratio = uncompressed / max(encoded, 1)
    if ratio > policy.max_compression_ratio:
        _reject(
            f"{descriptor.name} declares a {ratio:.1f}:1 expansion, above the "
            f"{policy.max_compression_ratio}:1 bound"
        )
    if metadata.metadata is not None:
        metadata_bytes = sum(
            len(key) + len(value)
            for key, value in metadata.metadata.items()
            if isinstance(key, bytes)
        )
        if metadata_bytes > policy.max_metadata_bytes:
            _reject(
                f"{descriptor.name} metadata is larger than the "
                f"{policy.max_metadata_bytes}-byte bound"
            )
    del compressed

    time_index = descriptor.columns.index(descriptor.time_column)
    rows = 0
    cumulative = 0
    last_time: float | None = None
    try:
        batches = parquet.iter_batches(batch_size=min(descriptor.rows, 256))
        for batch in batches:
            if batch.num_rows == 0:
                continue
            if batch.nbytes > policy.max_batch_bytes:
                _reject(f"{descriptor.name} a decoded batch exceeds the batch bound")
            cumulative += batch.nbytes
            if cumulative > policy.max_decoded_bytes:
                _reject(f"{descriptor.name} decoded data exceeds the cumulative bound")
            rows += batch.num_rows
            for index, name in enumerate(descriptor.columns):
                array = batch.column(index)
                if array.null_count != 0:
                    _reject(f"{descriptor.name} column {name!r} contains a null")
                values = array.to_numpy(zero_copy_only=False)
                if not bool(np.isfinite(values).all()):
                    _reject(f"{descriptor.name} column {name!r} contains a non-finite value")
            times = batch.column(time_index).to_numpy(zero_copy_only=False)
            if last_time is not None and float(times[0]) <= last_time:
                _reject(f"{descriptor.name} time is not strictly increasing")
            if bool(np.any(np.diff(times) <= 0)):
                _reject(f"{descriptor.name} time is not strictly increasing")
            last_time = float(times[-1])
    except (OSError, ValueError, pa.ArrowException) as error:
        _reject(
            f"{descriptor.name} could not be decoded within its bounds "
            f"({safe_native_detail(error)})"
        )
    if rows != descriptor.rows:
        _reject(f"{descriptor.name} decoded {rows} rows, not the declared {descriptor.rows}")


def _implementation_closure_digest() -> str:
    """Digest the actual validator/harvest source closure, not a version label.

    The verification record identifies the code that produced it. A fixed version string
    has no source identity; these three modules are the validator's executable closure in
    this package. Any change to their bytes changes the digest.
    """
    root = Path(__file__).resolve().parent
    closure: dict[str, str] = {}
    for name in ("native_contract.py", "native_descriptors.py", "native_harvest.py"):
        try:
            content = (root / name).read_bytes()
        except OSError as error:
            raise NativeEvidenceError(
                f"the validator source closure could not be read ({safe_native_detail(error)})"
            ) from error
        closure[name] = hashlib.sha256(content).hexdigest()
    return semantic_sha256(closure).hex


def _validator_identity() -> NativeValidatorIdentity:
    try:
        pyarrow_version = version("pyarrow")
    except Exception:  # pragma: no cover - the locked runtime always provides pyarrow
        pyarrow_version = "unavailable"
    return NativeValidatorIdentity(
        implementation_digest=_implementation_closure_digest(),
        runtime_digest=semantic_sha256(
            {"python": platform.python_version(), "pyarrow": pyarrow_version}
        ).hex,
        version=NATIVE_VALIDATOR_VERSION,
    )


def validate_native_set(
    root: Path,
    *,
    policy: NativeOutputPolicy,
    descriptor: NativeOutputDescriptor,
    run_id: RunId,
    execution_fingerprint: ExecutionFingerprint,
    adapter: WorkerAdapterIdentity,
    admission_binding_digest: str,
    input_view_digest: str,
    runtime_closure_digest: str,
    process_tree_empty: bool,
    stdin_delivered: bool,
    allow_verification_file: bool = False,
) -> NativeVerification:
    """Validate a supervisor-owned native copy and return its verification record.

    ``root`` must be the supervisor's private copy, not the worker's mutable scratch
    directory. The function never writes, launches, or seals. It raises
    :class:`NativeEvidenceError` on any refusal, so a caller cannot mistake a refused set
    for a verified one.

    The function is adapter-agnostic: every file name, schema, column, row count, and time
    column comes from ``descriptor``. The squat descriptor is the first conformance case.
    """
    if not process_tree_empty:
        _reject("the worker process tree was not proven empty before harvest")
    if not stdin_delivered:
        _reject("the worker request was not fully delivered before harvest")
    if policy.descriptor_id != descriptor.descriptor_id:
        _reject("the native policy does not admit this output descriptor")
    if policy.descriptor_version != descriptor.descriptor_version:
        _reject("the native policy does not admit this descriptor version")
    if len(descriptor.files) > policy.max_files:
        _reject("the descriptor declares more payload files than the policy admits")
    if adapter.adapter_id != descriptor.adapter_id:
        _reject("the native adapter identity does not match the output descriptor")
    if adapter.adapter_version != descriptor.adapter_version:
        _reject("the native adapter version does not match the output descriptor")

    expected = {NATIVE_INDEX_FILE, *descriptor.names}
    if allow_verification_file:
        verification_path = root / NATIVE_VERIFICATION_FILE
        try:
            verification_info = verification_path.lstat()
        except OSError as error:
            _reject(
                f"the published native verification record is absent ({safe_native_detail(error)})"
            )
        if (
            is_link_or_reparse_point(verification_path)
            or not stat.S_ISREG(verification_info.st_mode)
            or verification_info.st_nlink != 1
        ):
            _reject("the published native verification record is not one regular file")
        paths = _enumerate_native(
            root, policy, expected, ignore=frozenset({NATIVE_VERIFICATION_FILE})
        )
    else:
        paths = _enumerate_native(root, policy, expected)
    index_raw = _read_bounded(
        paths[NATIVE_INDEX_FILE], min(policy.max_json_bytes, MAX_WORKER_MESSAGE_BYTES)
    )
    index_parsed = _canonical_json(index_raw, NATIVE_INDEX_FILE, policy.max_json_bytes)
    try:
        index = NativeIndex.model_validate(index_parsed)
    except PydanticValidationError as error:
        _reject(
            "the native index is not a valid dynamisbench.native-index/1 document "
            f"({safe_native_detail(error)})"
        )
    if index.run_id != run_id:
        _reject("the native index names another run")
    if index.execution_fingerprint != execution_fingerprint:
        _reject("the native index names another execution fingerprint")
    if index.adapter != adapter:
        _reject("the native index names another adapter")
    listed = {entry.path: entry for entry in index.files}
    if set(listed) != set(descriptor.names):
        _reject("the native index does not list exactly the descriptor's files")

    total = len(index_raw)
    payload: list[NativeFileEntry] = []
    checks: list[NativeCheck] = [NativeCheck(id="index", detail="canonical index bound to run")]
    for file_descriptor in descriptor.files:
        path = paths[file_descriptor.name]
        entry = listed[file_descriptor.name]
        observed_size = path.stat().st_size
        if observed_size != entry.size_bytes:
            _reject(f"{file_descriptor.name} is not the size its index states")
        if observed_size > policy.max_file_bytes:
            _reject(f"{file_descriptor.name} exceeds the per-file bound")
        total += observed_size
        if total > policy.max_total_bytes:
            _reject("the native output exceeds the total byte bound")
        if file_descriptor.kind == "json":
            _validate_json_file(path, file_descriptor, policy)
        else:
            _validate_parquet_file(path, file_descriptor, policy)
        digest = asset_sha256_of_file(path)
        if digest.hex != entry.sha256:
            _reject(f"{file_descriptor.name} does not hash to its index digest")
        payload.append(entry)
        checks.append(
            NativeCheck(
                id=f"file:{file_descriptor.name}",
                detail=f"{file_descriptor.role} verified as {file_descriptor.kind}",
            )
        )

    return NativeVerification(
        admission_binding_digest=admission_binding_digest,
        policy_digest=semantic_sha256(policy).hex,
        index_digest=asset_sha256(index_raw).hex,
        payload=tuple(payload),
        declared_schema_id=descriptor.descriptor_id,
        validator=_validator_identity(),
        input_view_digest=input_view_digest,
        runtime_closure_digest=runtime_closure_digest,
        process_tree_empty=True,
        stdin_delivered=True,
        producer_completed=True,
        checks=tuple(checks),
    )
