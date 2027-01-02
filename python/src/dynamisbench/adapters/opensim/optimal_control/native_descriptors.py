"""The native output descriptor and policy of the OpenSim optimal-control adapter.

This is data, not a new core schema. The generic contract and validator live in
:mod:`dynamisbench.execution.native_contract`; this descriptor declares the three bounded
payload files of one optimal-control run (model, record, synchronized finest trajectory).

The finest-mesh Hermite-Simpson trajectory has ``2 * N + 1`` uniform output samples for a
finest mesh interval count ``N`` (N in {20, 40}), so the descriptor is parameterized by the
run's declared finest mesh interval count while keeping one descriptor identity and one
policy.
"""

from __future__ import annotations

from typing import Final

from dynamisbench.adapters.opensim.optimal_control import fixture, pins
from dynamisbench.execution.native_contract import (
    NativeJsonDescriptor,
    NativeOutputDescriptor,
    NativeOutputPolicy,
    NativeParquetDescriptor,
)

__all__ = [
    "MODEL_FIELDS",
    "MODEL_SCHEMA",
    "OPENSIM_OC_DESCRIPTOR",
    "OPENSIM_OC_MODEL_FIELDS",
    "OPENSIM_OC_POLICY",
    "OPENSIM_OC_RECORD_FIELDS",
    "OPENSIM_OC_SAMPLE_COLUMNS",
    "RECORD_FIELDS",
    "RECORD_SCHEMA",
    "descriptor_for",
    "rows_for",
]

RECORD_SCHEMA: Final = "dynamisbench.opensim.optimal-control.native-record/1"
MODEL_SCHEMA: Final = "dynamisbench.opensim.optimal-control.model/1"
DESCRIPTOR_ID: Final = "dynamisbench.opensim.optimal-control.native-output/1"
DESCRIPTOR_VERSION: Final = "1.0.0"


def rows_for(mesh_intervals: int) -> int:
    """The number of uniform Hermite-Simpson output samples for finest mesh N."""
    mesh = int(mesh_intervals)
    if mesh < 1:
        raise ValueError("the mesh interval count must be positive")
    return 2 * mesh + 1


def _sample_columns() -> tuple[str, ...]:
    columns: list[str] = ["t"]
    for name in ("hip_angle", "knee_angle", "hip_speed", "knee_speed"):
        columns.append(f"state.{name}")
    for name in ("tau_hip", "tau_knee"):
        columns.append(f"control.{name}")
    for name in ("tau_hip", "tau_knee"):
        columns.append(f"torque.{name}_nm")
    for name in ("hip_angle", "knee_angle"):
        columns.append(f"reference.{name}")
    for name in ("hip_angle", "knee_angle", "hip_speed", "knee_speed"):
        columns.append(f"oracle.{name}")
    for name in ("tau_hip", "tau_knee"):
        columns.append(f"oracle.control.{name}")
    for name in ("hip_angle", "knee_angle", "hip_speed", "knee_speed"):
        columns.append(f"state_error.{name}")
    for name in ("tau_hip", "tau_knee"):
        columns.append(f"control_error.{name}")
    columns.extend(("objective.effort_rate", "objective.tracking_rate"))
    columns.extend(("dynamics_defect.value_max", "dynamics_defect.speed_max"))
    for body in ("thigh", "shank"):
        for suffix in ("origin", "com"):
            columns.extend(f"body.{body}.{suffix}.{axis}" for axis in ("x", "y", "z"))
    for joint in ("hip", "knee"):
        columns.extend(f"joint.{joint}.position.{axis}" for axis in ("x", "y", "z"))
    return tuple(columns)


OPENSIM_OC_SAMPLE_COLUMNS: Final = _sample_columns()

RECORD_FIELDS: Final = (
    "schema",
    "run_id",
    "execution_fingerprint",
    "implementation_digest",
    "engine",
    "engine_version",
    "python_version",
    "model_sha256",
    "reference_sha256",
    "problem_sha256",
    "source_asset_sha256",
    "configuration",
    "task",
    "task_statement",
    "duration_s",
    "rows",
    "finest_mesh_intervals",
    "sample_spacing_s",
    "completed",
    "failure",
    "trajectory_sha256",
    "levels",
    "oracle",
    "control_comparison",
    "progress_mode",
    "gates",
    "methods",
    "solver",
    "initial_guess",
    "assumptions",
    "limitations",
    "claim",
    "summary",
)

MODEL_FIELDS: Final = (
    "schema",
    "model_sha256",
    "reference_sha256",
    "problem_sha256",
    "engine",
    "engine_version",
    "model_name",
    "units",
    "frames",
    "bodies",
    "coordinates",
    "actuators",
    "methods",
    "claims",
    "limitations",
    "claim",
)

OPENSIM_OC_RECORD_FIELDS = RECORD_FIELDS
OPENSIM_OC_MODEL_FIELDS = MODEL_FIELDS


def descriptor_for(mesh_intervals: int) -> NativeOutputDescriptor:
    """Return the fixed descriptor for one run's finest mesh interval count."""
    return NativeOutputDescriptor(
        descriptor_id=DESCRIPTOR_ID,
        descriptor_version=DESCRIPTOR_VERSION,
        adapter_id=pins.ADAPTER_ID,
        adapter_version=pins.ADAPTER_VERSION,
        files=(
            NativeJsonDescriptor(
                name="model.json",
                required_fields=MODEL_FIELDS,
                role="declared swing-leg optimal-control model and problem descriptor",
            ),
            NativeJsonDescriptor(
                name="record.json",
                schema_id=RECORD_SCHEMA,
                required_fields=RECORD_FIELDS,
                require_completed=True,
                require_failure_empty=True,
                role="OpenSim Moco optimal-control run record",
            ),
            NativeParquetDescriptor(
                name="samples.parquet",
                columns=OPENSIM_OC_SAMPLE_COLUMNS,
                rows=rows_for(mesh_intervals),
                time_column="t",
                role=(
                    "finest-mesh states, controls, generalized torques, tracking "
                    "reference, independent oracle states/controls, dynamics defect and "
                    "body/joint positions"
                ),
            ),
        ),
    )


OPENSIM_OC_DESCRIPTOR: Final = descriptor_for(fixture.MESH_INTERVALS_NOMINAL)
"""The nominal-finest-mesh descriptor; ``descriptor_for(N)`` covers the N=20 choice."""

OPENSIM_OC_POLICY: Final = NativeOutputPolicy(
    descriptor_id=OPENSIM_OC_DESCRIPTOR.descriptor_id,
    descriptor_version=OPENSIM_OC_DESCRIPTOR.descriptor_version,
    max_files=3,
    max_file_bytes=16 * 1024 * 1024,
    max_total_bytes=32 * 1024 * 1024,
    max_json_bytes=1024 * 1024,
    max_metadata_bytes=4 * 1024 * 1024,
    max_rows=201,
    max_columns=128,
    max_dimension=64,
    max_decoded_bytes=16 * 1024 * 1024,
    max_batch_bytes=8 * 1024 * 1024,
    max_compression_ratio=64,
    allowed_codecs=("zstd", "none"),
)
"""The fixed optimal-control policy, inside the same generic validator bounds."""
