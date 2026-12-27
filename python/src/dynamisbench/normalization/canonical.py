"""One quantity's native-to-canonical mapping slice for RES-569.

This module owns the canonical table representation, exact time-grid checks, the versioned
identity transform and deterministic Parquet bytes. It is engine-free and does not decide
which quantity is published: :mod:`dynamisbench.pipeline.squat` selects the single declared
mapping from the accepted realization authority. Native bytes are never rewritten (ADR-005);
a canonical series is a separate derived artifact carrying its transform and source
provenance in every column's Parquet field metadata.
"""

from __future__ import annotations

import io
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from dynamisbench.transport.columnar import columnar_stack

__all__ = [
    "CANONICAL_SCHEMA",
    "GRID_TOLERANCE_S",
    "CanonicalColumn",
    "CanonicalMapping",
    "CanonicalSeries",
    "NativeTable",
    "NormalizationConstants",
    "NormalizationError",
    "canonical_parquet_bytes",
    "check_time_grid",
    "normalize_identity",
    "read_canonical_parquet",
    "read_native_columns",
]

CANONICAL_SCHEMA: Final = "dynamisbench.canonical-series/1"
GRID_TOLERANCE_S: Final = 1e-9
IDENTITY_TRANSFORM: Final = ("identity", "1.0.0")


class NormalizationError(ValueError):
    """The native bytes cannot be mapped to an admitted canonical series, or back."""


@dataclass(frozen=True, slots=True)
class NativeTable:
    """The bounded float columns read from one worker-written Parquet table."""

    columns: Mapping[str, tuple[float, ...]]
    rows: int

    @property
    def t(self) -> tuple[float, ...]:
        try:
            return self.columns["t"]
        except KeyError as error:
            raise NormalizationError("the native table has no time column") from error


@dataclass(frozen=True, slots=True)
class NormalizationConstants:
    """The run constants read from the native record that the time grid depends on."""

    sample_period_s: float
    duration_s: float


@dataclass(frozen=True, slots=True)
class CanonicalMapping:
    """The selected versioned realization mapping of one canonical scalar quantity."""

    quantity_id: str
    quantity_version: str
    source: str
    transform_name: str
    transform_version: str
    unit: str
    frame_id: str
    sign_convention: str
    sampling_kind: str
    time_basis: str


@dataclass(frozen=True, slots=True)
class CanonicalColumn:
    """One canonical column with the exact provenance needed to interpret it."""

    name: str
    quantity_id: str
    quantity_version: str
    unit: str
    frame_id: str
    sign_convention: str
    sampling_kind: str
    time_basis: str
    transform: str
    source: str
    values: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class CanonicalSeries:
    """The canonical time base and its canonical quantity columns."""

    t: tuple[float, ...]
    columns: tuple[CanonicalColumn, ...]

    def values(self, quantity_id: str) -> tuple[float, ...]:
        for column in self.columns:
            if column.quantity_id == quantity_id:
                return column.values
        raise NormalizationError(f"the canonical series has no {quantity_id!r} column")


def read_native_columns(content: bytes, *, columns: Sequence[str]) -> NativeTable:
    """Read only the requested float64 columns of a verified native Parquet table.

    Every column must exist, be non-null float64 and finite, and every requested column must
    have the same row count. Batches are bounded and decoded through the locked columnar
    stack; missing or malformed data refuses instead of being filled.
    """
    required = tuple(columns)
    if not required or len(set(required)) != len(required):
        raise NormalizationError("the requested native columns must be non-empty and distinct")
    stack = columnar_stack()
    pa, pq = stack.pyarrow, stack.parquet
    try:
        parquet = pq.ParquetFile(io.BytesIO(content))
        names = tuple(parquet.schema_arrow.names)
        missing = [name for name in required if name not in names]
        if missing:
            raise NormalizationError(f"the native table has no column {missing[0]!r}")
        by_name = {name: [] for name in required}
        rows = 0
        for batch in parquet.iter_batches(batch_size=256, columns=list(required)):
            if batch.num_rows == 0:
                continue
            rows += batch.num_rows
            for name in required:
                array = batch.column(name)
                if not pa.types.is_float64(array.type):
                    raise NormalizationError(f"native column {name!r} is not float64")
                if array.null_count:
                    raise NormalizationError(f"native column {name!r} has missing values")
                values = array.to_pylist()
                if any(not math.isfinite(float(value)) for value in values):
                    raise NormalizationError(f"native column {name!r} has a non-finite value")
                by_name[name].extend(float(value) for value in values)
    except (pa.ArrowException, OSError) as error:
        raise NormalizationError("the native table is not readable Parquet") from error
    if rows <= 0:
        raise NormalizationError("the native table has no rows")
    if len({len(values) for values in by_name.values()}) != 1:
        raise NormalizationError("the native columns do not share one row count")
    return NativeTable(
        columns={name: tuple(values) for name, values in by_name.items()},
        rows=rows,
    )


def check_time_grid(t: Sequence[float], sample_period_s: float, duration_s: float) -> None:
    """Refuse a time column that is not t_k = k * sample_period_s through the duration."""
    if not (math.isfinite(sample_period_s) and sample_period_s > 0.0):
        raise NormalizationError("the sample period must be positive and finite")
    if not (math.isfinite(duration_s) and duration_s > 0.0):
        raise NormalizationError("the duration must be positive and finite")
    if not t:
        raise NormalizationError("the time column is empty")
    for index, value in enumerate(t):
        if not math.isfinite(value) or abs(value - index * sample_period_s) > GRID_TOLERANCE_S:
            raise NormalizationError(
                f"time {index} is {value!r}, off the {sample_period_s} s grid; "
                "snapshots are never re-gridded"
            )
    last = t[-1]
    if (
        last > duration_s + GRID_TOLERANCE_S
        or duration_s - last >= sample_period_s - GRID_TOLERANCE_S
    ):
        raise NormalizationError(
            "the time column does not run to the last sample instant of the recorded duration"
        )


def normalize_identity(
    native: NativeTable,
    *,
    mapping: CanonicalMapping,
    constants: NormalizationConstants,
) -> CanonicalSeries:
    """Apply the selected versioned identity mapping to one native scalar column."""
    expected = (mapping.transform_name, mapping.transform_version)
    if expected != IDENTITY_TRANSFORM:
        raise NormalizationError(
            f"transform {mapping.transform_name}@{mapping.transform_version} is not supported by "
            "this slice"
        )
    if mapping.source == "t" or mapping.source not in native.columns:
        raise NormalizationError(f"the native table has no source column {mapping.source!r}")
    check_time_grid(native.t, constants.sample_period_s, constants.duration_s)
    values = native.columns[mapping.source]
    if len(values) != native.rows or any(not math.isfinite(value) for value in values):
        raise NormalizationError("the native source column is incomplete or non-finite")
    column = CanonicalColumn(
        name=mapping.quantity_id,
        quantity_id=mapping.quantity_id,
        quantity_version=mapping.quantity_version,
        unit=mapping.unit,
        frame_id=mapping.frame_id,
        sign_convention=mapping.sign_convention,
        sampling_kind=mapping.sampling_kind,
        time_basis=mapping.time_basis,
        transform=f"{mapping.transform_name}@{mapping.transform_version}",
        source=mapping.source,
        values=values,
    )
    return CanonicalSeries(t=native.t, columns=(column,))


def _field_metadata(column: CanonicalColumn, schema: str) -> dict[bytes, bytes]:
    return {
        b"schema": schema.encode(),
        b"quantity_id": column.quantity_id.encode(),
        b"quantity_version": column.quantity_version.encode(),
        b"unit": column.unit.encode(),
        b"frame_id": column.frame_id.encode(),
        b"sign_convention": column.sign_convention.encode(),
        b"sampling_kind": column.sampling_kind.encode(),
        b"time_basis": column.time_basis.encode(),
        b"transform": column.transform.encode(),
        b"source": column.source.encode(),
    }


def canonical_parquet_bytes(series: CanonicalSeries) -> bytes:
    """Deterministic Parquet bytes of a canonical series, with per-field provenance metadata."""
    stack = columnar_stack()
    pa, pq = stack.pyarrow, stack.parquet
    fields = [
        pa.field("t", pa.float64(), nullable=False, metadata={b"unit": b"s"}),
        *(
            pa.field(
                column.name,
                pa.float64(),
                nullable=False,
                metadata=_field_metadata(column, CANONICAL_SCHEMA),
            )
            for column in series.columns
        ),
    ]
    schema = pa.schema(fields, metadata={b"schema": CANONICAL_SCHEMA.encode()})
    arrays: list[Any] = [pa.array(series.t, type=pa.float64())] + [
        pa.array(column.values, type=pa.float64()) for column in series.columns
    ]
    table = pa.Table.from_arrays(arrays, schema=schema)
    sink = pa.BufferOutputStream()
    pq.write_table(
        table,
        sink,
        compression="zstd",
        compression_level=3,
        use_dictionary=False,
        write_statistics=False,
        store_schema=True,
    )
    return sink.getvalue().to_pybytes()


def read_canonical_parquet(content: bytes) -> CanonicalSeries:
    """Read canonical Parquet back, refusing a table outside this exact schema and metadata."""
    stack = columnar_stack()
    pa, pq = stack.pyarrow, stack.parquet
    try:
        table = pq.read_table(io.BytesIO(content))
    except (pa.ArrowException, OSError) as error:
        raise NormalizationError("the canonical table is not readable Parquet") from error
    metadata = table.schema.metadata or {}
    if metadata.get(b"schema") != CANONICAL_SCHEMA.encode():
        raise NormalizationError("the canonical table does not declare the canonical schema")
    if not table.schema.names or table.schema.names[0] != "t":
        raise NormalizationError("the canonical table has no leading time column")
    t: tuple[float, ...] = ()
    columns: list[CanonicalColumn] = []
    for field in table.schema:
        array = table.column(field.name)
        if not pa.types.is_float64(field.type) or array.null_count:
            raise NormalizationError(f"canonical column {field.name!r} is not complete float64")
        values = tuple(float(value) for value in array.to_pylist())
        if any(not math.isfinite(value) for value in values):
            raise NormalizationError(f"canonical column {field.name!r} has a non-finite value")
        if field.name == "t":
            t = values
            continue
        column_metadata = dict(field.metadata or {})
        try:
            quantity_id = column_metadata[b"quantity_id"].decode()
            column = CanonicalColumn(
                name=field.name,
                quantity_id=quantity_id,
                quantity_version=column_metadata[b"quantity_version"].decode(),
                unit=column_metadata[b"unit"].decode(),
                frame_id=column_metadata[b"frame_id"].decode(),
                sign_convention=column_metadata[b"sign_convention"].decode(),
                sampling_kind=column_metadata[b"sampling_kind"].decode(),
                time_basis=column_metadata[b"time_basis"].decode(),
                transform=column_metadata[b"transform"].decode(),
                source=column_metadata[b"source"].decode(),
                values=values,
            )
        except KeyError as error:
            raise NormalizationError(f"canonical column {field.name!r} lacks provenance") from error
        if column.quantity_id != field.name:
            raise NormalizationError(f"canonical column {field.name!r} does not match its metadata")
        columns.append(column)
    if not t:
        raise NormalizationError("the canonical table has no rows")
    if any(len(column.values) != len(t) for column in columns):
        raise NormalizationError("the canonical columns do not share one row count")
    return CanonicalSeries(t=t, columns=tuple(columns))
