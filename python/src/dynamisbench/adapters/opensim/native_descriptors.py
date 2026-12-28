"""The second approved native output descriptor: the OpenSim scaling/IK adapter.

This is data, not a second core schema. The generic contract and validator live in
:mod:`dynamisbench.execution.native_contract`; this descriptor declares the three bounded
payload files of one OpenSim scaling/IK run (model, record, synchronized samples).
"""

from __future__ import annotations

from typing import Final

from dynamisbench.adapters.opensim import fixture, pins
from dynamisbench.execution.native_contract import (
    NativeJsonDescriptor,
    NativeOutputDescriptor,
    NativeOutputPolicy,
    NativeParquetDescriptor,
)

__all__ = [
    "OPENSIM_MODEL_FIELDS",
    "OPENSIM_POLICY",
    "OPENSIM_RECORD_FIELDS",
    "OPENSIM_SAMPLE_COLUMNS",
    "OPENSIM_DESCRIPTOR",
    "RECORD_SCHEMA",
]

RECORD_SCHEMA: Final = "dynamisbench.opensim.scaling-ik.native-record/1"
MODEL_SCHEMA: Final = "dynamisbench.opensim.scaling-ik.model/1"


def _sample_columns() -> tuple[str, ...]:
    columns: list[str] = ["t"]
    columns.extend(f"coordinate.{name}.angle" for name in fixture.COORDINATE_NAMES)
    columns.extend(("marker.error.rms", "marker.error.max"))
    columns.extend(f"marker.{name}.error" for name in fixture.MARKER_NAMES)
    for body_name in fixture.BODY_NAMES:
        columns.extend(f"body.{body_name}.origin.{axis}" for axis in ("x", "y", "z"))
    for marker_name in fixture.MARKER_NAMES:
        columns.extend(f"marker.{marker_name}.model.{axis}" for axis in ("x", "y", "z"))
    for marker_name in fixture.MARKER_NAMES:
        columns.extend(f"marker.{marker_name}.measured.{axis}" for axis in ("x", "y", "z"))
    return tuple(columns)


OPENSIM_SAMPLE_COLUMNS: Final = _sample_columns()

OPENSIM_RECORD_FIELDS: Final = (
    "schema",
    "run_id",
    "execution_fingerprint",
    "implementation_digest",
    "engine",
    "engine_version",
    "python_version",
    "model_sha256",
    "source_asset_sha256",
    "configuration",
    "sample_period_s",
    "duration_s",
    "rows",
    "completed",
    "failure",
    "trajectory_sha256",
    "scale_factors",
    "scaling",
    "ik",
    "checks",
    "claim",
    "native_mot_angle_unit",
    "stored_angle_unit",
    "angles_converted_to_radians",
    "metadata_sha256",
)

OPENSIM_MODEL_FIELDS: Final = (
    "schema",
    "model_sha256",
    "scaled_model_sha256",
    "engine",
    "engine_version",
    "model_name",
    "units",
    "frames",
    "bodies",
    "coordinates",
    "markers",
    "metadata_sha256",
    "claim",
)

OPENSIM_DESCRIPTOR: Final = NativeOutputDescriptor(
    descriptor_id="dynamisbench.opensim.scaling-ik.native-output/1",
    descriptor_version="1.0.0",
    adapter_id=pins.ADAPTER_ID,
    adapter_version=pins.ADAPTER_VERSION,
    files=(
        NativeJsonDescriptor(
            name="model.json",
            required_fields=OPENSIM_MODEL_FIELDS,
            role="compiled model descriptor",
        ),
        NativeJsonDescriptor(
            name="record.json",
            schema_id=RECORD_SCHEMA,
            required_fields=OPENSIM_RECORD_FIELDS,
            require_completed=True,
            require_failure_empty=True,
            role="OpenSim scaling/IK run record",
        ),
        NativeParquetDescriptor(
            name="samples.parquet",
            columns=OPENSIM_SAMPLE_COLUMNS,
            rows=fixture.ROWS,
            time_column="t",
            role="synchronized native coordinates, residuals and segment/marker geometry",
        ),
    ),
)
"""The OpenSim descriptor: three payload files, 201 rows, 71 columns."""

OPENSIM_POLICY: Final = NativeOutputPolicy(
    descriptor_id=OPENSIM_DESCRIPTOR.descriptor_id,
    descriptor_version=OPENSIM_DESCRIPTOR.descriptor_version,
    max_files=3,
    max_file_bytes=64 * 1024 * 1024,
    max_total_bytes=64 * 1024 * 1024,
    max_json_bytes=1024 * 1024,
    max_metadata_bytes=4 * 1024 * 1024,
    max_rows=851,
    max_columns=512,
    max_dimension=64,
    max_decoded_bytes=16 * 1024 * 1024,
    max_batch_bytes=8 * 1024 * 1024,
    max_compression_ratio=64,
    allowed_codecs=("zstd", "none"),
)
"""The fixed OpenSim scaling/IK policy, inside the same generic validator bounds."""
