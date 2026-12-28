"""The native output descriptor and policy of the OpenSim inverse-dynamics adapter (RES-1007).

This is data, not a new core schema. The generic contract and validator live in
:mod:`dynamisbench.execution.native_contract`; this descriptor declares the three bounded
payload files of one inverse-dynamics run (model, record, synchronized samples).
"""

from __future__ import annotations

from typing import Final

from dynamisbench.adapters.opensim.inverse_dynamics import fixture, pins
from dynamisbench.execution.native_contract import (
    NativeJsonDescriptor,
    NativeOutputDescriptor,
    NativeOutputPolicy,
    NativeParquetDescriptor,
)

__all__ = [
    "OPENSIM_ID_MODEL_FIELDS",
    "OPENSIM_ID_POLICY",
    "OPENSIM_ID_RECORD_FIELDS",
    "OPENSIM_ID_SAMPLE_COLUMNS",
    "OPENSIM_ID_DESCRIPTOR",
    "MODEL_SCHEMA",
    "RECORD_SCHEMA",
]

RECORD_SCHEMA: Final = "dynamisbench.opensim.inverse-dynamics.native-record/1"
MODEL_SCHEMA: Final = "dynamisbench.opensim.inverse-dynamics.model/1"


def _sample_columns() -> tuple[str, ...]:
    columns: list[str] = ["t"]
    for name in fixture.COORDINATE_NAMES:
        columns.extend(
            (
                f"coordinate.{name}.angle",
                f"coordinate.{name}.speed",
                f"coordinate.{name}.acceleration",
                f"joint.{name}.moment",
                f"joint.{name}.analytic_moment",
                f"joint.{name}.moment_residual",
                f"joint.{name}.power",
            )
        )
    columns.append("joint.moment_residual.max")
    columns.extend(
        (
            "external_force.x",
            "external_force.y",
            "external_force.z",
            "external_cop.x",
            "external_cop.y",
            "external_cop.z",
            "external_moment.x",
            "external_moment.y",
            "external_moment.z",
            "kinetic.total",
        )
    )
    for body_name in fixture.BODY_NAMES:
        columns.extend(f"body.{body_name}.origin.{axis}" for axis in ("x", "y", "z"))
    for marker_name in fixture.MARKER_NAMES:
        columns.extend(f"marker.{marker_name}.model.{axis}" for axis in ("x", "y", "z"))
    return tuple(columns)


OPENSIM_ID_SAMPLE_COLUMNS: Final = _sample_columns()

OPENSIM_ID_RECORD_FIELDS: Final = (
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
    "kinematics",
    "external_loads",
    "differentiation",
    "calibration",
    "solver",
    "moment_residual_max_nm",
    "synchronization_time_error_max_s",
    "kinetic_energy_max_j",
    "checks",
    "claim",
    "metadata_sha256",
)

OPENSIM_ID_MODEL_FIELDS: Final = (
    "schema",
    "model_sha256",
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

OPENSIM_ID_DESCRIPTOR: Final = NativeOutputDescriptor(
    descriptor_id="dynamisbench.opensim.inverse-dynamics.native-output/1",
    descriptor_version="1.0.0",
    adapter_id=pins.ADAPTER_ID,
    adapter_version=pins.ADAPTER_VERSION,
    files=(
        NativeJsonDescriptor(
            name="model.json",
            required_fields=OPENSIM_ID_MODEL_FIELDS,
            role="compiled model descriptor",
        ),
        NativeJsonDescriptor(
            name="record.json",
            schema_id=RECORD_SCHEMA,
            required_fields=OPENSIM_ID_RECORD_FIELDS,
            require_completed=True,
            require_failure_empty=True,
            role="OpenSim inverse-dynamics run record",
        ),
        NativeParquetDescriptor(
            name="samples.parquet",
            columns=OPENSIM_ID_SAMPLE_COLUMNS,
            rows=fixture.ROWS,
            time_column="t",
            role="synchronized kinematics, net moments, external loads, residuals and geometry",
        ),
    ),
)
"""The inverse-dynamics descriptor: three payload files, 201 rows, 66 columns."""

OPENSIM_ID_POLICY: Final = NativeOutputPolicy(
    descriptor_id=OPENSIM_ID_DESCRIPTOR.descriptor_id,
    descriptor_version=OPENSIM_ID_DESCRIPTOR.descriptor_version,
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
"""The fixed inverse-dynamics policy, inside the same generic validator bounds."""
