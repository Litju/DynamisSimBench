"""The native output descriptor and policy of the OpenSim musculoskeletal adapter (RES-1009).

This is data, not a new core schema. The generic contract and validator live in
:mod:`dynamisbench.execution.native_contract`; this descriptor declares the three bounded
payload files of one musculoskeletal run (model, record, synchronized samples).
"""

from __future__ import annotations

from typing import Final

from dynamisbench.adapters.opensim.musculoskeletal import fixture, pins
from dynamisbench.execution.native_contract import (
    NativeJsonDescriptor,
    NativeOutputDescriptor,
    NativeOutputPolicy,
    NativeParquetDescriptor,
)

__all__ = [
    "JOINT_NAMES",
    "OPENSIM_MS_MODEL_FIELDS",
    "OPENSIM_MS_POLICY",
    "OPENSIM_MS_RECORD_FIELDS",
    "OPENSIM_MS_SAMPLE_COLUMNS",
    "OPENSIM_MS_DESCRIPTOR",
    "MODEL_SCHEMA",
    "RECORD_SCHEMA",
]

RECORD_SCHEMA: Final = "dynamisbench.opensim.musculoskeletal.native-record/1"
MODEL_SCHEMA: Final = "dynamisbench.opensim.musculoskeletal.model/1"

JOINT_NAMES: Final = (
    ("thigh_joint", "hip_flexion"),
    ("shank_joint", "knee_flexion"),
    ("foot_joint", "ankle_dorsiflexion"),
)


def _sample_columns() -> tuple[str, ...]:
    columns: list[str] = ["t"]
    for name in fixture.COORDINATE_NAMES:
        columns.extend(
            (
                f"coordinate.{name}.angle",
                f"coordinate.{name}.speed",
                f"coordinate.{name}.acceleration",
                f"joint.{name}.net_moment",
                f"joint.{name}.analytic_net_moment",
                f"joint.{name}.moment_balance_residual",
            )
        )
    columns.append("kinetic.total")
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
        )
    )
    for body_name in fixture.BODY_NAMES:
        columns.extend(f"body.{body_name}.origin.{axis}" for axis in ("x", "y", "z"))
    for marker_name in fixture.MARKER_NAMES:
        columns.extend(f"marker.{marker_name}.model.{axis}" for axis in ("x", "y", "z"))
    for muscle_name in fixture.MUSCLE_NAMES:
        columns.extend(
            (
                f"muscle.{muscle_name}.activation",
                f"muscle.{muscle_name}.force",
                f"muscle.{muscle_name}.force_oracle",
                f"muscle.{muscle_name}.force_model_residual",
                f"muscle.{muscle_name}.length",
                f"muscle.{muscle_name}.length_oracle",
                f"muscle.{muscle_name}.fiber_length",
                f"muscle.{muscle_name}.normalized_fiber_length",
                f"muscle.{muscle_name}.fiber_velocity",
                f"muscle.{muscle_name}.pennation_angle",
                f"muscle.{muscle_name}.fiber_force",
                f"muscle.{muscle_name}.active_fiber_force",
                f"muscle.{muscle_name}.passive_fiber_force",
            )
        )
        for coordinate in fixture.COORDINATE_NAMES:
            columns.append(f"muscle.{muscle_name}.moment_arm.{coordinate}")
        for point in ("p1", "p2"):
            columns.extend(f"muscle.{muscle_name}.path.{point}.{axis}" for axis in ("x", "y", "z"))
    for reserve_name in fixture.RESERVE_NAMES:
        columns.extend(
            (
                f"reserve.{reserve_name}.control",
                f"reserve.{reserve_name}.generalized_force",
                f"reserve.{reserve_name}.fraction",
            )
        )
    for joint_name, _coordinate in JOINT_NAMES:
        columns.extend(
            (
                f"joint.{joint_name}.reaction.fx",
                f"joint.{joint_name}.reaction.fy",
                f"joint.{joint_name}.reaction.fz",
                f"joint.{joint_name}.reaction.mx",
                f"joint.{joint_name}.reaction.my",
                f"joint.{joint_name}.reaction.mz",
                f"joint.{joint_name}.reaction.px",
                f"joint.{joint_name}.reaction.py",
                f"joint.{joint_name}.reaction.pz",
                f"joint.{joint_name}.reaction_oracle.fx",
                f"joint.{joint_name}.reaction_oracle.fy",
                f"joint.{joint_name}.reaction_oracle.mz",
                f"joint.{joint_name}.reaction_residual.fx",
                f"joint.{joint_name}.reaction_residual.fy",
                f"joint.{joint_name}.reaction_residual.mz",
            )
        )
    columns.extend(
        (
            "diagnostics.moment_balance_residual",
            "diagnostics.kkt_residual",
            "diagnostics.muscle_force_consistency_residual",
            "diagnostics.muscle_geometry_residual",
            "diagnostics.joint_reaction_force_residual",
            "diagnostics.joint_reaction_moment_residual",
            "diagnostics.control_bound_violation",
            "diagnostics.moment_arm_rank",
            "diagnostics.moment_arm_condition_number",
            "diagnostics.reserve_fraction_max",
        )
    )
    return tuple(columns)


OPENSIM_MS_SAMPLE_COLUMNS: Final = _sample_columns()

OPENSIM_MS_RECORD_FIELDS: Final = (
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
    "methods",
    "recruitment",
    "summary",
    "checks",
    "claim",
    "metadata_sha256",
)

OPENSIM_MS_MODEL_FIELDS: Final = (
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
    "muscles",
    "reserves",
    "methods",
    "claims",
    "metadata_sha256",
    "claim",
)

OPENSIM_MS_DESCRIPTOR: Final = NativeOutputDescriptor(
    descriptor_id="dynamisbench.opensim.musculoskeletal.native-output/1",
    descriptor_version="1.0.0",
    adapter_id=pins.ADAPTER_ID,
    adapter_version=pins.ADAPTER_VERSION,
    files=(
        NativeJsonDescriptor(
            name="model.json",
            required_fields=OPENSIM_MS_MODEL_FIELDS,
            role="declared muscle-actuated model descriptor",
        ),
        NativeJsonDescriptor(
            name="record.json",
            schema_id=RECORD_SCHEMA,
            required_fields=OPENSIM_MS_RECORD_FIELDS,
            require_completed=True,
            require_failure_empty=True,
            role="OpenSim musculoskeletal run record",
        ),
        NativeParquetDescriptor(
            name="samples.parquet",
            columns=OPENSIM_MS_SAMPLE_COLUMNS,
            rows=fixture.ROWS,
            time_column="t",
            role=(
                "synchronized kinematics, estimated muscle forces/activations, muscle analysis, "
                "modeled joint reactions, reserve use and residuals"
            ),
        ),
    ),
)
"""The musculoskeletal descriptor: three payload files, 201 rows, bounded numeric columns."""

OPENSIM_MS_POLICY: Final = NativeOutputPolicy(
    descriptor_id=OPENSIM_MS_DESCRIPTOR.descriptor_id,
    descriptor_version=OPENSIM_MS_DESCRIPTOR.descriptor_version,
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
"""The fixed musculoskeletal policy, inside the same generic validator bounds."""
