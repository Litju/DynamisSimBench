"""Engine-facing OpenSim 4.6 musculoskeletal diagnostics module for RES-1009.

This is the only module in the musculoskeletal adapter that imports OpenSim. It is imported
only by the isolated worker (and by the offline fixture generator running in the same
isolated worker environment), never by the application runtime (ADR-001, ADR-018).

It validates the materialized muscle-actuated model, kinematics, ExternalLoads XML and
force/moment/CoP table; applies the configured reserve actuator optimal force; runs real
OpenSim StaticOptimization (muscle-force estimation), MuscleAnalysis (muscle activation and
Hill-type state analysis at the estimated activation with equilibrated compliant-tendon
fibers) and JointReaction (modeled joint reactions using the full-precision static-
optimization actuator force storage); verifies convergence, bounds, force consistency,
force/moment balance, muscle geometry, KKT recruitment optimality and Newton-Euler joint
reaction agreement against the independent pure-Python oracles; and returns the complete
native sample columns and summary residues. Nonconvergence or out-of-tolerance solution is
refused, never forced into an accepted result.
"""

from __future__ import annotations

import functools
import json
import math
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

# OpenSim's Linux package __init__ prepends its bundled folder to PATH and LD_LIBRARY_PATH;
# sanitized protected-worker environments omit PATH, so seed a bounded default first.
os.environ.setdefault(
    "PATH",
    r"C:\Windows\System32" if os.name == "nt" else "/usr/local/bin:/usr/bin:/bin",
)

import opensim as osim

from dynamisbench.adapters.opensim import contract as base_contract
from dynamisbench.adapters.opensim.musculoskeletal import (
    analytic,
    contract,
    fixture,
    model_subset,
    model_xml,
    motion,
    native_descriptors,
)

osim.Logger.setLevel(osim.Logger.Level_Off)
osim.IO.SetPrecision(20)

__all__ = [
    "EngineResult",
    "SUMMARY_FIELDS",
    "generate_assets",
    "opensim_version",
    "run_musculoskeletal",
]

_SUMMARY_FIELDS: Final = (
    "moment_balance_residual_max_nm",
    "kkt_optimality_residual_max",
    "muscle_force_consistency_residual_max_n",
    "muscle_geometry_residual_max_m",
    "net_moment_oracle_residual_max_nm",
    "joint_reaction_force_residual_max_n",
    "joint_reaction_moment_residual_max_nm",
    "control_bound_violation_max",
    "reserve_fraction_max",
    "synchronization_time_error_max_s",
    "moment_arm_rank",
    "moment_arm_condition_number_min",
    "moment_arm_condition_number_max",
    "peak_muscle_force_n",
    "peak_activation",
    "peak_reserve_generalized_force_nm",
    "peak_hip_reaction_force_n",
    "peak_knee_reaction_force_n",
    "peak_ankle_reaction_force_n",
    "peak_hip_reaction_moment_nm",
    "peak_knee_reaction_moment_nm",
    "peak_ankle_reaction_moment_nm",
    "peak_kinetic_energy_j",
)
SUMMARY_FIELDS: Final = _SUMMARY_FIELDS
_ANALYSIS_COLUMNS: Final = native_descriptors.OPENSIM_MS_SAMPLE_COLUMNS


@contextmanager
def _silent_native_stdout():
    """Send native C++ stdout to bounded stderr without opening a device path."""
    sys.stdout.flush()
    saved = os.dup(1)
    try:
        os.dup2(2, 1)
        yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)


def _silence_native_stdout(function: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with _silent_native_stdout():
            return function(*args, **kwargs)

    return wrapper


def opensim_version() -> str:
    """Return the normalized major.minor.patch release of the running native library."""
    text = str(osim.GetVersionAndDate())
    if "4.6" not in text:
        raise contract.OpenSimEngineError("the OpenSim library is not release 4.6")
    return "4.6.0"


@dataclass(frozen=True, slots=True)
class EngineResult:
    """The bounded native result of one declared musculoskeletal execution."""

    columns: Mapping[str, tuple[float, ...]]
    rows: int
    kinematics_in_degrees: bool
    kinematics_converted_to_radians: bool
    applied_activation_exponent: float
    applied_reserve_optimal_force_nm: float
    max_synchronization_time_error_s: float
    summary: Mapping[str, float]


def _external_columns_for_fixture() -> dict[str, tuple[float, ...]]:
    frames = [fixture.external_load(time_s) for time_s in fixture.TIMES_S]
    return {
        "ground_force_vx": tuple(frame["force_x"] for frame in frames),
        "ground_force_vy": tuple(frame["force_y"] for frame in frames),
        "ground_force_vz": tuple(frame["force_z"] for frame in frames),
        "ground_force_px": tuple(frame["cop_x"] for frame in frames),
        "ground_force_py": tuple(frame["cop_y"] for frame in frames),
        "ground_force_pz": tuple(frame["cop_z"] for frame in frames),
        "ground_torque_x": tuple(frame["torque_x"] for frame in frames),
        "ground_torque_y": tuple(frame["torque_y"] for frame in frames),
        "ground_torque_z": tuple(frame["torque_z"] for frame in frames),
    }


def generate_assets(scratch: Path) -> dict[str, bytes]:
    """Generate the deterministic five-asset RES-1009 fixture."""
    scratch.mkdir(parents=True, exist_ok=True)
    from dynamisbench.identity import canonical_semantic_bytes

    coordinates = {
        name: tuple(fixture.true_coordinates(time_s)[name] for time_s in fixture.TIMES_S)
        for name in fixture.COORDINATE_NAMES
    }
    return {
        fixture.MODEL_FILE: model_xml.muscle_model_bytes(base_contract.model_bytes()),
        fixture.KINEMATICS_FILE: motion.write_kinematics_mot_bytes(
            filename=fixture.KINEMATICS_FILE,
            times=fixture.TIMES_S,
            coordinates=coordinates,
            in_degrees=False,
        ),
        fixture.EXTERNAL_LOADS_FILE: motion.write_external_loads_mot_bytes(
            filename=fixture.EXTERNAL_LOADS_FILE,
            times=fixture.TIMES_S,
            columns=_external_columns_for_fixture(),
        ),
        fixture.EXTERNAL_LOADS_XML_FILE: motion.write_external_loads_xml_bytes(
            datafile=fixture.EXTERNAL_LOADS_FILE
        ),
        fixture.METADATA_FILE: canonical_semantic_bytes(fixture.metadata_object()),
    }


def _parse_sto(path: Path, *, label: str) -> tuple[list[str], list[list[float]]]:
    """Parse one OpenSim Storage .sto file written at full output precision."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise contract.OpenSimEngineError(f"{label} file is unreadable") from error
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    header_index = next(
        (index for index, line in enumerate(lines) if line.startswith("time")), None
    )
    if header_index is None:
        raise contract.OpenSimEngineError(f"{label} file has no column header")
    header = lines[header_index].split()
    if header[0] != "time":
        raise contract.OpenSimEngineError(f"{label} file does not start its header with time")
    rows: list[list[float]] = []
    for line in lines[header_index + 1 :]:
        tokens = line.split()
        if len(tokens) != len(header):
            raise contract.OpenSimEngineError(
                f"{label} file has a row whose width is not the header width"
            )
        try:
            values = [float(token) for token in tokens]
        except ValueError as error:
            raise contract.OpenSimEngineError(f"{label} file has a non-numeric value") from error
        if any(not math.isfinite(value) for value in values):
            raise contract.OpenSimEngineError(f"{label} file has a non-finite value")
        rows.append(values)
    if not rows:
        raise contract.OpenSimEngineError(f"{label} file has no sample rows")
    return header, rows


def _column_map(header: list[str], rows: list[list[float]]) -> dict[str, tuple[float, ...]]:
    return {
        name: tuple(row[index] for row in rows) for index, name in enumerate(header) if index > 0
    }


_DECLARED_ASSETS: Final = frozenset(
    {
        fixture.MODEL_FILE,
        fixture.KINEMATICS_FILE,
        fixture.EXTERNAL_LOADS_FILE,
        fixture.EXTERNAL_LOADS_XML_FILE,
        fixture.METADATA_FILE,
    }
)


def _basis_files(
    scratch: Path, assets: Mapping[str, bytes]
) -> tuple[bytes, bytes, motion.ExternalLoadSpec, motion.ExternalLoadsData, motion.MotionData]:
    if set(assets) != _DECLARED_ASSETS:
        raise contract.OpenSimEngineError(
            "the musculoskeletal input asset set is not the declared five-asset fixture"
        )
    try:
        metadata = json.loads(assets[fixture.METADATA_FILE])
    except (ValueError, UnicodeDecodeError) as error:
        raise contract.OpenSimEngineError("the metadata asset is not JSON") from error
    from dynamisbench.identity import canonical_semantic_bytes

    if (
        metadata != fixture.metadata_object()
        or canonical_semantic_bytes(fixture.metadata_object()) != assets[fixture.METADATA_FILE]
    ):
        raise contract.OpenSimEngineError(
            "the subject metadata is not the declared fixture metadata"
        )
    try:
        kinematics = motion.parse_kinematics_mot(assets[fixture.KINEMATICS_FILE])
        external_xml = motion.parse_external_loads_xml(assets[fixture.EXTERNAL_LOADS_XML_FILE])
        external_data = motion.parse_external_loads_mot(
            assets[fixture.EXTERNAL_LOADS_FILE], expected_datafile=external_xml.datafile
        )
    except motion.MotionError as error:
        raise contract.OpenSimEngineError(
            f"the musculoskeletal input is refused: {error}"
        ) from error
    if len(kinematics.times) != len(external_data.times):
        raise contract.OpenSimEngineError(
            "the kinematics and external-load recordings have different row counts"
        )
    return (
        assets[fixture.MODEL_FILE],
        assets[fixture.KINEMATICS_FILE],
        external_xml,
        external_data,
        kinematics,
    )


def _write_states_storage(
    path: Path,
    times: tuple[float, ...],
    coordinates: Mapping[str, tuple[float, ...]],
    speeds: Mapping[str, tuple[float, ...]],
) -> None:
    columns: list[tuple[str, tuple[float, ...]]] = []
    for name in fixture.COORDINATE_NAMES:
        columns.append((f"{name}/value", coordinates[name]))
        columns.append((f"{name}/speed", speeds[name]))
    lines = [
        "version=1",
        f"nRows={len(times)}",
        f"nColumns={1 + len(columns)}",
        "InDegrees=no",
        "endheader",
        "\t".join(["time", *(name for name, _ in columns)]),
    ]
    for index, time_s in enumerate(times):
        lines.append(
            "\t".join([f"{time_s:.17g}"] + [f"{values[index]:.17g}" for _, values in columns])
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _write_forces_storage(
    path: Path,
    times: tuple[float, ...],
    actuator_names: tuple[str, ...],
    actuator_forces: Mapping[str, tuple[float, ...]],
) -> None:
    lines = [
        f"Musculoskeletal actuator forces {path.name}",
        "version=1",
        f"nRows={len(times)}",
        f"nColumns={1 + len(actuator_names)}",
        "endheader",
        "\t".join(["time", *actuator_names]),
    ]
    for index, time_s in enumerate(times):
        lines.append(
            "\t".join(
                [f"{time_s:.17g}"]
                + [f"{actuator_forces[name][index]:.17g}" for name in actuator_names]
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _load_model(
    model_path: Path,
    external_xml: motion.ExternalLoadSpec,
    loads_storage_path: Path,
    reserve_optimal_force_nm: float,
) -> tuple[Any, Any, Any, Any]:
    model = osim.Model(str(model_path))
    for reserve in fixture.RESERVE_SPECS:
        force = model.getForceSet().get(reserve.name)
        actuator = osim.CoordinateActuator.safeDownCast(force)
        if actuator is None:
            raise contract.OpenSimEngineError(
                f"reserve {reserve.name!r} is not a CoordinateActuator"
            )
        actuator.setOptimalForce(float(reserve_optimal_force_nm))
    storage = osim.Storage(str(loads_storage_path))
    external_force = osim.ExternalForce()
    external_force.setName(external_xml.name)
    external_force.setAppliedToBodyName(external_xml.applied_to_body)
    external_force.setForceExpressedInBodyName(external_xml.force_expressed_in_body)
    external_force.setPointExpressedInBodyName(external_xml.point_expressed_in_body)
    external_force.setForceIdentifier(external_xml.force_identifier)
    external_force.setPointIdentifier(external_xml.point_identifier)
    external_force.setTorqueIdentifier(external_xml.torque_identifier)
    external_force.setDataSource(storage)
    model.addForce(external_force)
    try:
        model.finalizeFromProperties()
        model.finalizeConnections()
        state = model.initSystem()
    except Exception as error:  # noqa: BLE001 - engine failure is a bounded refusal
        raise contract.OpenSimEngineError(
            f"OpenSim musculoskeletal model setup failed: {type(error).__name__}"
        ) from error
    return model, state, storage, external_force


def _set_coordinate_state(
    model: Any,
    state: Any,
    time_s: float,
    q: Sequence[float],
    qd: Sequence[float],
) -> None:
    state.setTime(float(time_s))
    for index, name in enumerate(fixture.COORDINATE_NAMES):
        coordinate = model.getCoordinateSet().get(name)
        coordinate.setValue(state, q[index])
        coordinate.setSpeedValue(state, qd[index])


def _check_times(observed: list[float], *, label: str) -> None:
    if len(observed) != fixture.ROWS:
        raise contract.OpenSimEngineError(
            f"{label} produced {len(observed)} samples, not the declared {fixture.ROWS}"
        )
    worst = max(abs(observed[index] - fixture.TIMES_S[index]) for index in range(fixture.ROWS))
    if worst > 1e-9:
        raise contract.OpenSimEngineError(
            f"{label} sample times are off the declared 100 Hz grid by {worst:.3e} s"
        )


@_silence_native_stdout
def run_musculoskeletal(
    *,
    model_bytes: bytes,
    assets: Mapping[str, bytes],
    activation_exponent: float,
    reserve_optimal_force_nm: float,
    scratch: Path,
) -> EngineResult:
    """Run real OpenSim musculoskeletal analyses on the admitted fixture."""
    if bytes(model_bytes) != bytes(assets[fixture.MODEL_FILE]):
        raise contract.OpenSimEngineError(
            "the supplied model bytes are not the materialized fixture model"
        )
    model_subset.validate_model_xml(model_bytes)
    if not math.isfinite(activation_exponent) or not (1.75 <= activation_exponent <= 3.0):
        raise contract.OpenSimEngineError(
            "the recruitment activation exponent is outside its qualified range"
        )
    if not math.isfinite(reserve_optimal_force_nm) or not (5.0 <= reserve_optimal_force_nm <= 35.0):
        raise contract.OpenSimEngineError(
            "the reserve optimal force is outside its qualified range"
        )
    _model_bytes_checked, _kinematics_raw, external_xml, external_data, kinematics = _basis_files(
        scratch, assets
    )
    speeds, accelerations = analytic.differentiate_coordinates(
        kinematics.times, kinematics.coordinates
    )
    # Independent pure-Python reference for every frame.
    loads = motion.load_frames(external_data, cop_offset_x_m=0.0)
    frames: list[analytic.FrameAnalysis] = []
    for index in range(fixture.ROWS):
        q = tuple(kinematics.coordinates[name][index] for name in fixture.COORDINATE_NAMES)
        qd = tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES)
        qdd = tuple(accelerations[name][index] for name in fixture.COORDINATE_NAMES)
        frames.append(
            analytic.analyze_frame(
                q,
                qd,
                qdd,
                loads[index],
                reserve_optimal_force_nm=reserve_optimal_force_nm,
            )
        )

    work = scratch / "musculoskeletal-work"
    if work.exists():
        raise contract.OpenSimEngineError("the OpenSim working directory already exists")
    work.mkdir(parents=True)
    model_path = work / fixture.MODEL_FILE
    model_path.write_bytes(model_bytes)
    loads_path = work / fixture.EXTERNAL_LOADS_FILE
    loads_path.write_bytes(assets[fixture.EXTERNAL_LOADS_FILE])
    states_path = work / "states.sto"
    _write_states_storage(
        states_path,
        kinematics.times,
        kinematics.coordinates,
        {
            name: tuple(speeds[name][index] for index in range(fixture.ROWS))
            for name in fixture.COORDINATE_NAMES
        },
    )
    previous = Path.cwd()
    os.chdir(work)
    try:
        # ------------------------------------------------- OpenSim net generalized moments (ID)
        model_id, state_id, _storage_id, _force_id = _load_model(
            model_path, external_xml, loads_path, reserve_optimal_force_nm
        )
        for force_index in range(model_id.getForceSet().getSize()):
            force = model_id.getForceSet().get(force_index)
            if force.getName() != external_xml.name:
                force.setAppliesForce(state_id, False)
        try:
            id_solver = osim.InverseDynamicsSolver(model_id)
        except Exception as error:  # noqa: BLE001
            raise contract.OpenSimEngineError(
                f"OpenSim inverse-dynamics setup failed: {type(error).__name__}"
            ) from error
        opensim_moments: list[tuple[float, float, float]] = []
        for index in range(fixture.ROWS):
            _set_coordinate_state(
                model_id,
                state_id,
                kinematics.times[index],
                tuple(kinematics.coordinates[name][index] for name in fixture.COORDINATE_NAMES),
                tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES),
            )
            try:
                model_id.realizePosition(state_id)
            except Exception as error:  # noqa: BLE001
                raise contract.OpenSimEngineError(
                    f"OpenSim position realization failed: {type(error).__name__}"
                ) from error
            udot = osim.Vector(3, 0.0)
            for coordinate_index, name in enumerate(fixture.COORDINATE_NAMES):
                udot.set(coordinate_index, accelerations[name][index])
            try:
                generated = id_solver.solve(state_id, udot)
            except Exception as error:  # noqa: BLE001
                raise contract.OpenSimEngineError(
                    f"OpenSim inverse dynamics failed: {type(error).__name__}"
                ) from error
            opensim_moments.append(
                (float(generated.get(0)), float(generated.get(1)), float(generated.get(2)))
            )
        net_moment_oracle_residual = 0.0
        for index, frame in enumerate(frames):
            for coordinate_index in range(3):
                net_moment_oracle_residual = max(
                    net_moment_oracle_residual,
                    abs(
                        opensim_moments[index][coordinate_index]
                        - frame.net_moments_nm[coordinate_index]
                    ),
                )
        criteria = fixture.fit_criteria()
        if net_moment_oracle_residual > criteria["net_moment_oracle_residual_max_nm"]:
            raise contract.OpenSimEngineError(
                "OpenSim net generalized moments do not agree with the independent multibody "
                f"oracle: {net_moment_oracle_residual:.3e} N*m"
            )

        # ------------------------------------------------------------------ StaticOptimization
        model_so, state_so, _storage_so, _force_so = _load_model(
            model_path, external_xml, loads_path, reserve_optimal_force_nm
        )
        states = osim.Storage(str(states_path))
        optimizer = osim.StaticOptimization()
        optimizer.setName("StaticOptimization")
        optimizer.setModel(model_so)
        optimizer.setStatesStore(states)
        optimizer.setUseModelForceSet(True)
        optimizer.setUseMusclePhysiology(True)
        optimizer.setActivationExponent(float(activation_exponent))
        optimizer.setConvergenceCriterion(fixture.ACCEPTANCE_CRITERION)
        optimizer.setMaxIterations(fixture.MAXIMUM_ITERATIONS)
        optimizer.setStepInterval(1)
        optimizer.setStartTime(0.0)
        optimizer.setEndTime(fixture.DURATION_S)
        optimizer.setPrintResultFiles(False)
        _set_coordinate_state(
            model_so,
            state_so,
            kinematics.times[0],
            tuple(kinematics.coordinates[name][0] for name in fixture.COORDINATE_NAMES),
            tuple(speeds[name][0] for name in fixture.COORDINATE_NAMES),
        )
        try:
            optimizer.begin(state_so)
            for index in range(fixture.ROWS):
                _set_coordinate_state(
                    model_so,
                    state_so,
                    kinematics.times[index],
                    tuple(kinematics.coordinates[name][index] for name in fixture.COORDINATE_NAMES),
                    tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES),
                )
                optimizer.step(state_so, index)
            optimizer.end(state_so)
        except Exception as error:  # noqa: BLE001
            raise contract.OpenSimEngineError(
                f"OpenSim static optimization failed: {type(error).__name__}: {str(error)[:160]}"
            ) from error
        force_path = work / "so_force.sto"
        activation_path = work / "so_activation.sto"
        osim.Storage.printResult(
            optimizer.getForceStorage(), "so_force", str(work), fixture.SAMPLE_PERIOD_S, ".sto"
        )
        osim.Storage.printResult(
            optimizer.getActivationStorage(),
            "so_activation",
            str(work),
            fixture.SAMPLE_PERIOD_S,
            ".sto",
        )
        force_header, force_rows = _parse_sto(force_path, label="static-optimization force")
        activation_header, activation_rows = _parse_sto(
            activation_path, label="static-optimization activation"
        )
        expected_actives = ["time", *fixture.MUSCLE_NAMES, *fixture.RESERVE_NAMES]
        if (
            force_header[: len(expected_actives)] != expected_actives
            or len(force_header) != len(expected_actives) + 9
            or any(
                not name.startswith("foot_ground_force_")
                for name in force_header[len(expected_actives) :]
            )
        ):
            raise contract.OpenSimEngineError(
                "the static-optimization force columns are not the declared actuators and "
                "external force"
            )
        if activation_header != expected_actives:
            raise contract.OpenSimEngineError(
                "the static-optimization activation columns are not the declared actuators"
            )
        _check_times([row[0] for row in force_rows], label="static-optimization force")
        _check_times([row[0] for row in activation_rows], label="static-optimization activation")
        force = _column_map(
            force_header[: len(expected_actives)],
            [row[: len(expected_actives)] for row in force_rows],
        )
        activation = _column_map(activation_header, activation_rows)

        # Convergence, bounds, force consistency, moment balance and KKT optimality checks.
        lower = (
            *[spec.min_control for spec in fixture.MUSCLE_SPECS],
            *[reserve.min_control for reserve in fixture.RESERVE_SPECS],
        )
        upper = (
            *[spec.max_control for spec in fixture.MUSCLE_SPECS],
            *[reserve.max_control for reserve in fixture.RESERVE_SPECS],
        )
        controls: list[tuple[float, ...]] = []
        oracle_forces: list[dict[str, float]] = []
        muscle_force_consistency = 0.0
        reserve_force_consistency = 0.0
        bound_violation = 0.0
        moment_residual_max = 0.0
        kkt_residual_max = 0.0
        for index in range(fixture.ROWS):
            control_tuple = tuple(
                float(activation[name][index])
                for name in (*fixture.MUSCLE_NAMES, *fixture.RESERVE_NAMES)
            )
            if any(not math.isfinite(value) for value in control_tuple):
                raise contract.OpenSimEngineError(
                    "the static-optimization control output is not finite"
                )
            controls.append(control_tuple)
            for column, value in enumerate(control_tuple):
                bound_violation = max(
                    bound_violation,
                    max(0.0, lower[column] - value),
                    max(0.0, value - upper[column]),
                )
            frame = frames[index]
            oracle_force_row: dict[str, float] = {}
            for muscle_index, muscle_name in enumerate(fixture.MUSCLE_NAMES):
                expected = control_tuple[muscle_index] * frame.fopts_n[muscle_index]
                oracle_force_row[muscle_name] = expected
                observed = float(force[muscle_name][index])
                muscle_force_consistency = max(muscle_force_consistency, abs(observed - expected))
            for reserve_index, reserve_name in enumerate(fixture.RESERVE_NAMES):
                expected = (
                    control_tuple[len(fixture.MUSCLE_NAMES) + reserve_index]
                    * reserve_optimal_force_nm
                )
                observed = float(force[reserve_name][index])
                reserve_force_consistency = max(reserve_force_consistency, abs(observed - expected))
            oracle_forces.append(oracle_force_row)
            moment_residual = analytic.moment_balance_residual(
                control_tuple, frame.columns, frame.net_moments_nm
            )
            moment_residual_max = max(moment_residual_max, moment_residual)
            kkt_residual = analytic.kkt_residual(
                control_tuple,
                frame.columns,
                lower,
                upper,
                activation_exponent=float(activation_exponent),
            )
            kkt_residual_max = max(kkt_residual_max, kkt_residual)
        criteria = fixture.fit_criteria()
        if bound_violation > criteria["control_bound_violation_max"]:
            raise contract.OpenSimEngineError(
                f"static optimization violated control bounds by {bound_violation:.3e}"
            )
        if muscle_force_consistency > criteria["muscle_force_consistency_residual_max_n"]:
            raise contract.OpenSimEngineError(
                "static optimization force output is inconsistent with the declared muscle "
                f"force model by {muscle_force_consistency:.3e} N"
            )
        if reserve_force_consistency > criteria["moment_balance_residual_max_nm"]:
            raise contract.OpenSimEngineError(
                "static optimization reserve generalized-force output is inconsistent with the "
                f"configured reserve optimal force by {reserve_force_consistency:.3e} N*m"
            )
        if moment_residual_max > criteria["moment_balance_residual_max_nm"]:
            raise contract.OpenSimEngineError(
                "static optimization did not converge: moment balance residual "
                f"{moment_residual_max:.3e} N*m exceeds the declared bound"
            )
        if kkt_residual_max > criteria["kkt_optimality_residual_max"]:
            raise contract.OpenSimEngineError(
                "static optimization did not converge: KKT optimality residual "
                f"{kkt_residual_max:.3e} exceeds the declared bound"
            )
        if any(
            not math.isfinite(float(force[name][index]))
            for name in force
            for index in range(fixture.ROWS)
        ):
            raise contract.OpenSimEngineError("a static-optimization force is not finite")

        # Force file for JointReaction (all actuators, full precision).
        forces_path = work / "joint_reaction_forces.sto"
        actuator_names = (*fixture.MUSCLE_NAMES, *fixture.RESERVE_NAMES)
        _write_forces_storage(
            forces_path,
            kinematics.times,
            actuator_names,
            {name: force[name] for name in actuator_names},
        )

        # ------------------------------------------------------------------ MuscleAnalysis
        model_ma, state_ma, _storage_ma, _force_ma = _load_model(
            model_path, external_xml, loads_path, reserve_optimal_force_nm
        )
        muscle_analysis = osim.MuscleAnalysis()
        muscle_analysis.setName("MuscleAnalysis")
        muscle_analysis.setModel(model_ma)
        muscle_analysis.setComputeMoments(True)
        muscles_array = osim.ArrayStr()
        for name in fixture.MUSCLE_NAMES:
            muscles_array.append(name)
        muscle_analysis.setMuscles(muscles_array)
        coordinates_array = osim.ArrayStr()
        for name in fixture.COORDINATE_NAMES:
            coordinates_array.append(name)
        muscle_analysis.setCoordinates(coordinates_array)
        muscle_analysis.setStepInterval(1)
        muscle_analysis.setStartTime(0.0)
        muscle_analysis.setEndTime(fixture.DURATION_S)
        muscle_analysis.setPrintResultFiles(False)

        def set_muscle_state(index: int) -> None:
            q = tuple(kinematics.coordinates[name][index] for name in fixture.COORDINATE_NAMES)
            qd = tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES)
            _set_coordinate_state(model_ma, state_ma, kinematics.times[index], q, qd)
            for muscle_index, muscle_name in enumerate(fixture.MUSCLE_NAMES):
                muscle = model_ma.getMuscles().get(muscle_name)
                muscle.setActivation(state_ma, controls[index][muscle_index])
            try:
                model_ma.equilibrateMuscles(state_ma)
            except Exception as error:  # noqa: BLE001
                raise contract.OpenSimEngineError(
                    f"muscle fiber equilibrium failed at frame {index}: {type(error).__name__}"
                ) from error

        try:
            set_muscle_state(0)
            muscle_analysis.begin(state_ma)
            for index in range(fixture.ROWS):
                if index != 0:
                    set_muscle_state(index)
                muscle_analysis.step(state_ma, index)
            muscle_analysis.end(state_ma)
        except contract.OpenSimError:
            raise
        except Exception as error:  # noqa: BLE001
            raise contract.OpenSimEngineError(
                f"OpenSim muscle analysis failed: {type(error).__name__}"
            ) from error
        storage_list = muscle_analysis.getStorageList()
        expected_storage_names = [
            *(f"MomentArm_{name}" for name in fixture.COORDINATE_NAMES),
            *(f"Moment_{name}" for name in fixture.COORDINATE_NAMES),
            "PennationAngle",
            "Length",
            "FiberLength",
            "NormalizedFiberLength",
            "TendonLength",
            "FiberVelocity",
            "NormFiberVelocity",
            "PennationAngularVelocity",
            "TendonForce",
            "FiberForce",
            "ActiveFiberForce",
            "PassiveFiberForce",
            "ActiveFiberForceAlongTendon",
            "PassiveFiberForceAlongTendon",
            "FiberActivePower",
            "FiberPassivePower",
            "TendonPower",
            "MuscleActuatorPower",
        ]
        if storage_list.getSize() != len(expected_storage_names):
            raise contract.OpenSimEngineError(
                "MuscleAnalysis did not produce the declared storage set"
            )
        analysis_columns: dict[str, tuple[float, ...]] = {}
        for storage_index, storage_name in enumerate(expected_storage_names):
            storage = storage_list.get(storage_index)
            if storage.getName() != storage_name:
                raise contract.OpenSimEngineError(
                    "MuscleAnalysis storage order is not the declared order"
                )
            base_name = f"muscle_analysis_{storage_index}"
            osim.Storage.printResult(storage, base_name, str(work), fixture.SAMPLE_PERIOD_S, ".sto")
            header, rows = _parse_sto(
                work / f"{base_name}.sto", label=f"MuscleAnalysis {storage_name}"
            )
            if header != ["time", *fixture.MUSCLE_NAMES]:
                raise contract.OpenSimEngineError(
                    f"MuscleAnalysis storage {storage_name!r} has another column set"
                )
            _check_times([row[0] for row in rows], label=f"MuscleAnalysis {storage_name}")
            mapping = _column_map(header, rows)
            for muscle_name in fixture.MUSCLE_NAMES:
                analysis_columns[f"{storage_name}|{muscle_name}"] = mapping[muscle_name]
        # Remove the intermediate analysis .sto files; only native Parquet is retained.
        for storage_index in range(len(expected_storage_names)):
            (work / f"muscle_analysis_{storage_index}.sto").unlink(missing_ok=True)

        # ------------------------------------------------------------------ JointReaction
        model_jr, state_jr, _storage_jr, _force_jr = _load_model(
            model_path, external_xml, loads_path, reserve_optimal_force_nm
        )
        joint_reaction = osim.JointReaction()
        joint_reaction.setName("JointReaction")
        joints_array = osim.ArrayStr()
        for joint_name, _ in native_descriptors.JOINT_NAMES:
            joints_array.append(joint_name)
        joint_reaction.setJointNames(joints_array)
        bodies_array = osim.ArrayStr()
        for _ in native_descriptors.JOINT_NAMES:
            bodies_array.append("child")
        joint_reaction.setOnBody(bodies_array)
        frames_array = osim.ArrayStr()
        for _ in native_descriptors.JOINT_NAMES:
            frames_array.append("ground")
        joint_reaction.setInFrame(frames_array)
        joint_reaction.setForcesFileName(str(forces_path))
        joint_reaction.setStepInterval(1)
        joint_reaction.setStartTime(0.0)
        joint_reaction.setEndTime(fixture.DURATION_S)
        joint_reaction.setPrintResultFiles(False)
        joint_reaction.setModel(model_jr)

        def set_joint_state(index: int) -> None:
            q = tuple(kinematics.coordinates[name][index] for name in fixture.COORDINATE_NAMES)
            qd = tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES)
            _set_coordinate_state(model_jr, state_jr, kinematics.times[index], q, qd)

        try:
            set_joint_state(0)
            joint_reaction.begin(state_jr)
            for index in range(fixture.ROWS):
                if index != 0:
                    set_joint_state(index)
                joint_reaction.step(state_jr, index)
            joint_reaction.end(state_jr)
        except Exception as error:  # noqa: BLE001
            raise contract.OpenSimEngineError(
                f"OpenSim joint reaction analysis failed: {type(error).__name__}"
            ) from error
        joint_reaction.printResults("musculoskeletal", str(work), fixture.SAMPLE_PERIOD_S, ".sto")
        jr_path = work / "musculoskeletal_JointReaction_ReactionLoads.sto"
        jr_header, jr_rows = _parse_sto(jr_path, label="JointReaction")
        body_by_joint = {
            "thigh_joint": "thigh",
            "shank_joint": "shank",
            "foot_joint": "foot",
        }
        expected_jr_header = ["time"]
        for joint_name, _ in native_descriptors.JOINT_NAMES:
            root = f"{joint_name}_on_{body_by_joint[joint_name]}_in_ground"
            expected_jr_header.extend(
                f"{root}_{suffix}"
                for suffix in ("fx", "fy", "fz", "mx", "my", "mz", "px", "py", "pz")
            )
        if jr_header != expected_jr_header:
            raise contract.OpenSimEngineError(
                "JointReaction columns are not the declared child-in-ground wrench set"
            )
        _check_times([row[0] for row in jr_rows], label="JointReaction")
        jr_columns = _column_map(jr_header, jr_rows)

        # ------------------------------------------------------------------ Assemble native columns
        columns: dict[str, tuple[float, ...]] = {"t": kinematics.times}
        for name in fixture.COORDINATE_NAMES:
            columns[f"coordinate.{name}.angle"] = kinematics.coordinates[name]
            columns[f"coordinate.{name}.speed"] = tuple(speeds[name])
            columns[f"coordinate.{name}.acceleration"] = tuple(accelerations[name])
            coordinate_index = fixture.COORDINATE_NAMES.index(name)
            columns[f"joint.{name}.net_moment"] = tuple(
                opensim_moments[index][coordinate_index] for index in range(fixture.ROWS)
            )
            columns[f"joint.{name}.analytic_net_moment"] = tuple(
                frames[index].net_moments_nm[coordinate_index] for index in range(fixture.ROWS)
            )
        columns["kinetic.total"] = tuple(frame.kinetic_energy_j for frame in frames)
        columns["external_force.x"] = tuple(frame.force_x for frame in loads)
        columns["external_force.y"] = tuple(frame.force_y for frame in loads)
        columns["external_force.z"] = tuple(frame.force_z for frame in loads)
        columns["external_cop.x"] = tuple(frame.cop_x for frame in loads)
        columns["external_cop.y"] = tuple(frame.cop_y for frame in loads)
        columns["external_cop.z"] = tuple(frame.cop_z for frame in loads)
        columns["external_moment.x"] = tuple(frame.torque_x for frame in loads)
        columns["external_moment.y"] = tuple(frame.torque_y for frame in loads)
        columns["external_moment.z"] = tuple(frame.torque_z for frame in loads)

        # Body origins, markers and muscle path-point positions from a fresh OpenSim state.
        model_vis, state_vis, _storage_vis, _force_vis = _load_model(
            model_path, external_xml, loads_path, reserve_optimal_force_nm
        )
        body_positions: dict[str, dict[str, list[float]]] = {
            body: {"x": [], "y": [], "z": []} for body in fixture.BODY_NAMES
        }
        marker_positions: dict[str, dict[str, list[float]]] = {
            marker: {"x": [], "y": [], "z": []} for marker in fixture.MARKER_NAMES
        }
        path_positions: dict[str, dict[str, dict[str, list[float]]]] = {
            muscle: {point: {"x": [], "y": [], "z": []} for point in ("p1", "p2")}
            for muscle in fixture.MUSCLE_NAMES
        }
        for index in range(fixture.ROWS):
            q = tuple(kinematics.coordinates[name][index] for name in fixture.COORDINATE_NAMES)
            qd = tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES)
            _set_coordinate_state(model_vis, state_vis, kinematics.times[index], q, qd)
            try:
                model_vis.realizePosition(state_vis)
            except Exception as error:  # noqa: BLE001
                raise contract.OpenSimEngineError(
                    f"OpenSim position realization failed: {type(error).__name__}"
                ) from error
            for body_name in fixture.BODY_NAMES:
                point = model_vis.getBodySet().get(body_name).getPositionInGround(state_vis)
                for axis, value in zip(
                    ("x", "y", "z"), (point.get(0), point.get(1), point.get(2)), strict=True
                ):
                    body_positions[body_name][axis].append(float(value))
            for marker_name in fixture.MARKER_NAMES:
                marker = model_vis.getMarkerSet().get(marker_name)
                point = marker.getLocationInGround(state_vis)
                for axis, value in zip(
                    ("x", "y", "z"), (point.get(0), point.get(1), point.get(2)), strict=True
                ):
                    marker_positions[marker_name][axis].append(float(value))
            for muscle_name in fixture.MUSCLE_NAMES:
                muscle = model_vis.getMuscles().get(muscle_name)
                points = muscle.getGeometryPath().getPathPointSet()
                for point_name, point_index in (("p1", 0), ("p2", 1)):
                    location = points.get(point_index).getLocationInGround(state_vis)
                    for axis, value in zip(
                        ("x", "y", "z"),
                        (location.get(0), location.get(1), location.get(2)),
                        strict=True,
                    ):
                        path_positions[muscle_name][point_name][axis].append(float(value))
        for body_name in fixture.BODY_NAMES:
            for axis in ("x", "y", "z"):
                columns[f"body.{body_name}.origin.{axis}"] = tuple(body_positions[body_name][axis])
        for marker_name in fixture.MARKER_NAMES:
            for axis in ("x", "y", "z"):
                columns[f"marker.{marker_name}.model.{axis}"] = tuple(
                    marker_positions[marker_name][axis]
                )

        muscle_geometry_residual = 0.0
        joint_reaction_force_residual = 0.0
        joint_reaction_moment_residual = 0.0
        joint_balance_residuals: dict[str, list[float]] = {
            name: [] for name in fixture.COORDINATE_NAMES
        }
        diagnostics: dict[str, list[float]] = {
            "diagnostics.moment_balance_residual": [],
            "diagnostics.kkt_residual": [],
            "diagnostics.muscle_force_consistency_residual": [],
            "diagnostics.muscle_geometry_residual": [],
            "diagnostics.joint_reaction_force_residual": [],
            "diagnostics.joint_reaction_moment_residual": [],
            "diagnostics.control_bound_violation": [],
            "diagnostics.moment_arm_rank": [],
            "diagnostics.moment_arm_condition_number": [],
            "diagnostics.reserve_fraction_max": [],
        }
        local_joint_residuals: list[dict[str, float]] = []
        local_joint_oracle: list[dict[str, dict[str, float]]] = []
        for index in range(fixture.ROWS):
            frame = frames[index]
            control_tuple = controls[index]
            forces_row = oracle_forces[index]
            geometry = frame.geometry
            frame_geometry_residual = 0.0
            frame_force_residual = 0.0
            frame_balance = 0.0
            for spec in fixture.MUSCLE_SPECS:
                geom = geometry[spec.name]
                oracle_len = geom.length_m
                observed_len = analysis_columns[f"Length|{spec.name}"][index]
                frame_geometry_residual = max(
                    frame_geometry_residual,
                    abs(observed_len - oracle_len),
                    abs(
                        analysis_columns[f"MomentArm_hip_flexion|{spec.name}"][index]
                        - geom.moment_arms_m[0]
                    ),
                    abs(
                        analysis_columns[f"MomentArm_knee_flexion|{spec.name}"][index]
                        - geom.moment_arms_m[1]
                    ),
                    abs(
                        analysis_columns[f"MomentArm_ankle_dorsiflexion|{spec.name}"][index]
                        - geom.moment_arms_m[2]
                    ),
                )
                observed_force = float(force[spec.name][index])
                oracle_force = float(forces_row[spec.name])
                frame_force_residual = max(frame_force_residual, abs(observed_force - oracle_force))
                # Independent path point positions against OpenSim positions.
                for point_name, oracle_point in (
                    ("p1", geom.origin_m),
                    ("p2", geom.insertion_m),
                ):
                    for axis_index, axis in enumerate(("x", "y", "z")):
                        oracle_value = (
                            oracle_point[0]
                            if axis_index == 0
                            else oracle_point[1]
                            if axis_index == 1
                            else 0.0
                        )
                        frame_geometry_residual = max(
                            frame_geometry_residual,
                            abs(path_positions[spec.name][point_name][axis][index] - oracle_value),
                        )
            # Also verify openSim muscle geometry against independent moment arms for all
            # eight muscles and three coordinates (already accumulated above). The residual
            # is the largest of length, moment arm and path point differences.
            muscle_geometry_residual = max(muscle_geometry_residual, frame_geometry_residual)
            # Moment balance residual per coordinate against the OpenSim net moments.
            product = [
                sum(
                    frame.columns[coordinate][column] * control_tuple[column]
                    for column in range(len(control_tuple))
                )
                for coordinate in range(3)
            ]
            coordinate_residuals = []
            for coordinate_index, name in enumerate(fixture.COORDINATE_NAMES):
                difference = abs(
                    product[coordinate_index] - opensim_moments[index][coordinate_index]
                )
                joint_balance_residuals[name].append(difference)
                coordinate_residuals.append(difference)
            frame_balance = max(coordinate_residuals)
            moment_balance_residual_value = frame_balance
            kkt_value = analytic.kkt_residual(
                control_tuple,
                frame.columns,
                lower,
                upper,
                activation_exponent=float(activation_exponent),
            )
            frame_bound = 0.0
            for column, value in enumerate(control_tuple):
                frame_bound = max(
                    frame_bound,
                    max(0.0, lower[column] - value),
                    max(0.0, value - upper[column]),
                )
            reserve_fraction = max(
                abs(control_tuple[len(fixture.MUSCLE_NAMES) + reserve_index])
                for reserve_index in range(len(fixture.RESERVE_NAMES))
            )
            # Independent joint reactions and residual against OpenSim JointReaction.
            reactions = analytic.joint_reactions(
                tuple(kinematics.coordinates[name][index] for name in fixture.COORDINATE_NAMES),
                tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES),
                tuple(accelerations[name][index] for name in fixture.COORDINATE_NAMES),
                forces_row,
                loads[index],
            )
            frame_jr_force = 0.0
            frame_jr_moment = 0.0
            frame_oracle_entry: dict[str, dict[str, float]] = {}
            frame_residual_entry: dict[str, float] = {}
            for joint_name, _ in native_descriptors.JOINT_NAMES:
                root = f"{joint_name}_on_{body_by_joint[joint_name]}_in_ground"
                oracle = reactions[joint_name]
                observed_fx = jr_columns[f"{root}_fx"][index]
                observed_fy = jr_columns[f"{root}_fy"][index]
                observed_mz = jr_columns[f"{root}_mz"][index]
                residual_fx = abs(observed_fx - oracle.force_n[0])
                residual_fy = abs(observed_fy - oracle.force_n[1])
                residual_mz = abs(observed_mz - oracle.moment_z_nm)
                frame_jr_force = max(frame_jr_force, residual_fx, residual_fy)
                frame_jr_moment = max(frame_jr_moment, residual_mz)
                frame_oracle_entry[joint_name] = {
                    "fx": oracle.force_n[0],
                    "fy": oracle.force_n[1],
                    "mz": oracle.moment_z_nm,
                }
                frame_residual_entry[f"{joint_name}_fx"] = residual_fx
                frame_residual_entry[f"{joint_name}_fy"] = residual_fy
                frame_residual_entry[f"{joint_name}_mz"] = residual_mz
            joint_reaction_force_residual = max(joint_reaction_force_residual, frame_jr_force)
            joint_reaction_moment_residual = max(joint_reaction_moment_residual, frame_jr_moment)
            local_joint_residuals.append(frame_residual_entry)
            local_joint_oracle.append(frame_oracle_entry)
            # Moment-arm matrix rank / condition number for identifiability diagnostics.
            muscle_moment_arms = [
                [geometry[spec.name].moment_arms_m[coordinate] for spec in fixture.MUSCLE_SPECS]
                for coordinate in range(3)
            ]
            rank, condition = analytic.rank_and_condition(muscle_moment_arms)
            diagnostics["diagnostics.moment_balance_residual"].append(moment_balance_residual_value)
            diagnostics["diagnostics.kkt_residual"].append(kkt_value)
            diagnostics["diagnostics.muscle_force_consistency_residual"].append(
                frame_force_residual
            )
            diagnostics["diagnostics.muscle_geometry_residual"].append(frame_geometry_residual)
            diagnostics["diagnostics.joint_reaction_force_residual"].append(frame_jr_force)
            diagnostics["diagnostics.joint_reaction_moment_residual"].append(frame_jr_moment)
            diagnostics["diagnostics.control_bound_violation"].append(frame_bound)
            diagnostics["diagnostics.moment_arm_rank"].append(float(rank))
            diagnostics["diagnostics.moment_arm_condition_number"].append(condition)
            diagnostics["diagnostics.reserve_fraction_max"].append(reserve_fraction)

        # Validate geometry and joint-reaction tolerances after the full pass.
        if muscle_geometry_residual > criteria["muscle_geometry_residual_max_m"]:
            raise contract.OpenSimEngineError(
                "OpenSim muscle geometry does not agree with the independent geometry oracle: "
                f"{muscle_geometry_residual:.3e} m"
            )
        if joint_reaction_force_residual > criteria["joint_reaction_force_residual_max_n"]:
            raise contract.OpenSimEngineError(
                "modeled joint reaction force does not agree with the independent Newton-Euler "
                f"oracle: {joint_reaction_force_residual:.3e} N"
            )
        if joint_reaction_moment_residual > criteria["joint_reaction_moment_residual_max_nm"]:
            raise contract.OpenSimEngineError(
                "modeled joint reaction moment does not agree with the independent Newton-Euler "
                f"oracle: {joint_reaction_moment_residual:.3e} N*m"
            )

        # Moment balance columns and joint-reaction oracle/residual columns.
        for name in fixture.COORDINATE_NAMES:
            columns[f"joint.{name}.moment_balance_residual"] = tuple(joint_balance_residuals[name])
        for joint_name, _ in native_descriptors.JOINT_NAMES:
            root = f"{joint_name}_on_{body_by_joint[joint_name]}_in_ground"
            for suffix in ("fx", "fy", "fz", "mx", "my", "mz", "px", "py", "pz"):
                columns[f"joint.{joint_name}.reaction.{suffix}"] = jr_columns[f"{root}_{suffix}"]
            for suffix in ("fx", "fy"):
                columns[f"joint.{joint_name}.reaction_oracle.{suffix}"] = tuple(
                    local_joint_oracle[index][joint_name][suffix] for index in range(fixture.ROWS)
                )
                columns[f"joint.{joint_name}.reaction_residual.{suffix}"] = tuple(
                    local_joint_residuals[index][f"{joint_name}_{suffix}"]
                    for index in range(fixture.ROWS)
                )
            columns[f"joint.{joint_name}.reaction_oracle.mz"] = tuple(
                local_joint_oracle[index][joint_name]["mz"] for index in range(fixture.ROWS)
            )
            columns[f"joint.{joint_name}.reaction_residual.mz"] = tuple(
                local_joint_residuals[index][f"{joint_name}_mz"] for index in range(fixture.ROWS)
            )

        # Muscle columns.
        for spec in fixture.MUSCLE_SPECS:
            name = spec.name
            geometry = [frames[index].geometry[name] for index in range(fixture.ROWS)]
            columns[f"muscle.{name}.activation"] = activation[name]
            columns[f"muscle.{name}.force"] = force[name]
            columns[f"muscle.{name}.force_oracle"] = tuple(
                float(oracle_forces[index][name]) for index in range(fixture.ROWS)
            )
            columns[f"muscle.{name}.force_model_residual"] = tuple(
                abs(float(force[name][index]) - float(oracle_forces[index][name]))
                for index in range(fixture.ROWS)
            )
            columns[f"muscle.{name}.length"] = analysis_columns[f"Length|{name}"]
            columns[f"muscle.{name}.length_oracle"] = tuple(
                geometry[index].length_m for index in range(fixture.ROWS)
            )
            columns[f"muscle.{name}.fiber_length"] = analysis_columns[f"FiberLength|{name}"]
            columns[f"muscle.{name}.normalized_fiber_length"] = analysis_columns[
                f"NormalizedFiberLength|{name}"
            ]
            columns[f"muscle.{name}.fiber_velocity"] = analysis_columns[f"FiberVelocity|{name}"]
            columns[f"muscle.{name}.pennation_angle"] = analysis_columns[f"PennationAngle|{name}"]
            columns[f"muscle.{name}.fiber_force"] = analysis_columns[f"FiberForce|{name}"]
            columns[f"muscle.{name}.active_fiber_force"] = analysis_columns[
                f"ActiveFiberForce|{name}"
            ]
            columns[f"muscle.{name}.passive_fiber_force"] = analysis_columns[
                f"PassiveFiberForce|{name}"
            ]
            for coordinate in fixture.COORDINATE_NAMES:
                columns[f"muscle.{name}.moment_arm.{coordinate}"] = analysis_columns[
                    f"MomentArm_{coordinate}|{name}"
                ]
            for point_name in ("p1", "p2"):
                for axis in ("x", "y", "z"):
                    columns[f"muscle.{name}.path.{point_name}.{axis}"] = tuple(
                        path_positions[name][point_name][axis]
                    )
        # Reserve columns.
        for reserve_name in fixture.RESERVE_NAMES:
            columns[f"reserve.{reserve_name}.control"] = activation[reserve_name]
            columns[f"reserve.{reserve_name}.generalized_force"] = force[reserve_name]
            columns[f"reserve.{reserve_name}.fraction"] = tuple(
                abs(float(activation[reserve_name][index])) for index in range(fixture.ROWS)
            )
        # Diagnostics.
        for key, values in diagnostics.items():
            columns[key] = tuple(values)

        # All declared columns present and finite.
        if set(columns) != set(_ANALYSIS_COLUMNS):
            missing = sorted(set(_ANALYSIS_COLUMNS) - set(columns))
            extra = sorted(set(columns) - set(_ANALYSIS_COLUMNS))
            raise contract.OpenSimEngineError(
                f"native columns differ from the declared schema (missing {missing[:4]}, "
                f"extra {extra[:4]})"
            )
        if any(not math.isfinite(value) for column in columns.values() for value in column):
            raise contract.OpenSimEngineError("a native output value is not finite")

        def peak(values: tuple[float, ...] | list[float]) -> float:
            return max(abs(float(value)) for value in values)

        summary: dict[str, float] = {
            "moment_balance_residual_max_nm": max(
                diagnostics["diagnostics.moment_balance_residual"]
            ),
            "kkt_optimality_residual_max": max(diagnostics["diagnostics.kkt_residual"]),
            "muscle_force_consistency_residual_max_n": max(
                diagnostics["diagnostics.muscle_force_consistency_residual"]
            ),
            "muscle_geometry_residual_max_m": muscle_geometry_residual,
            "net_moment_oracle_residual_max_nm": net_moment_oracle_residual,
            "joint_reaction_force_residual_max_n": joint_reaction_force_residual,
            "joint_reaction_moment_residual_max_nm": joint_reaction_moment_residual,
            "control_bound_violation_max": max(diagnostics["diagnostics.control_bound_violation"]),
            "reserve_fraction_max": max(diagnostics["diagnostics.reserve_fraction_max"]),
            "synchronization_time_error_max_s": max(
                abs(left - right)
                for left, right in zip(kinematics.times, external_data.times, strict=True)
            ),
            "moment_arm_rank": max(diagnostics["diagnostics.moment_arm_rank"]),
            "moment_arm_condition_number_min": min(
                diagnostics["diagnostics.moment_arm_condition_number"]
            ),
            "moment_arm_condition_number_max": max(
                diagnostics["diagnostics.moment_arm_condition_number"]
            ),
            "peak_muscle_force_n": max(
                max(columns[f"muscle.{name}.force"]) for name in fixture.MUSCLE_NAMES
            ),
            "peak_activation": max(
                max(columns[f"muscle.{name}.activation"]) for name in fixture.MUSCLE_NAMES
            ),
            "peak_reserve_generalized_force_nm": max(
                peak(columns[f"reserve.{name}.generalized_force"]) for name in fixture.RESERVE_NAMES
            ),
            "peak_hip_reaction_force_n": max(
                math.hypot(
                    columns["joint.thigh_joint.reaction.fx"][index],
                    columns["joint.thigh_joint.reaction.fy"][index],
                )
                for index in range(fixture.ROWS)
            ),
            "peak_knee_reaction_force_n": max(
                math.hypot(
                    columns["joint.shank_joint.reaction.fx"][index],
                    columns["joint.shank_joint.reaction.fy"][index],
                )
                for index in range(fixture.ROWS)
            ),
            "peak_ankle_reaction_force_n": max(
                math.hypot(
                    columns["joint.foot_joint.reaction.fx"][index],
                    columns["joint.foot_joint.reaction.fy"][index],
                )
                for index in range(fixture.ROWS)
            ),
            "peak_hip_reaction_moment_nm": peak(columns["joint.thigh_joint.reaction.mz"]),
            "peak_knee_reaction_moment_nm": peak(columns["joint.shank_joint.reaction.mz"]),
            "peak_ankle_reaction_moment_nm": peak(columns["joint.foot_joint.reaction.mz"]),
            "peak_kinetic_energy_j": max(columns["kinetic.total"]),
        }
        ordered_columns = {name: tuple(columns[name]) for name in _ANALYSIS_COLUMNS}
        return EngineResult(
            columns=ordered_columns,
            rows=fixture.ROWS,
            kinematics_in_degrees=kinematics.native_angle_unit == "deg",
            kinematics_converted_to_radians=kinematics.angles_converted_to_radians,
            applied_activation_exponent=float(activation_exponent),
            applied_reserve_optimal_force_nm=float(reserve_optimal_force_nm),
            max_synchronization_time_error_s=summary["synchronization_time_error_max_s"],
            summary=summary,
        )
    finally:
        os.chdir(previous)
