"""Protected-execution profile for the RES-1010 OpenSim optimal-control producer.

It pins the optimal-control RunSpec authority, the exact model/reference/problem asset
digests, the measured worker implementation identity, the native output policy and
descriptor and the bounded resource envelope. The profile is built for one measured
worker environment: the implementation digest comes from the isolated worker's own
``--identity`` observation, so a changed source file, engine, CPython patch or dependency
closure produces a different profile and must be qualified again.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final, Literal

from dynamisbench.adapters.opensim import dependencies
from dynamisbench.adapters.opensim.optimal_control import (
    case,
    contract,
    fixture,
    native_descriptors,
    pins,
)
from dynamisbench.domain.spec.identifiers import Sha256Hex
from dynamisbench.domain.spec.quantities import CanonicalUnit
from dynamisbench.execution.contracts import WORKER_PROTOCOL_VERSION, WorkerRequest
from dynamisbench.execution.protected_profile import (
    PROTECTED_RECEIPT_SCHEMA,
    PROTECTED_SUPERVISOR_RECORD_NAME,
    PROTECTED_SUPERVISOR_RECORD_SCHEMA,
    PinnedReferenceProfile,
    protected_bootstrap_path,
)
from dynamisbench.identity import semantic_sha256

__all__ = [
    "PROTECTED_OPTIMAL_CONTROL_PROFILE_SCHEMA",
    "PROTECTED_OPTIMAL_CONTROL_WORKER_RELATIVE_PATH",
    "PinnedOpenSimOptimalControlProfile",
    "build_protected_optimal_control_profile",
    "measure_optimal_control_worker_identity",
    "protected_native_bootstrap_path",
]

PROTECTED_OPTIMAL_CONTROL_PROFILE_SCHEMA: Final = (
    "dynamisbench.protected-opensim-optimal-control-profile/1"
)
PROTECTED_OPTIMAL_CONTROL_WORKER_RELATIVE_PATH: Final = (
    "dynamisbench/adapters/opensim/optimal_control/protected_worker.py"
)
PROTECTED_NATIVE_BOOTSTRAP_RELATIVE_PATH: Final = (
    "dynamisbench/execution/protected_native_bootstrap.py"
)

_EXPECTED_CHECK_IDS: Final = frozenset(fixture.GATE_CRITERION_IDS)
_EXPECTED_ASSET_SHA256: Final = {
    "model": contract.MODEL_SHA256,
    "reference": contract.REFERENCE_SHA256,
    "problem": contract.PROBLEM_SHA256,
}
_NOMINAL_VALUES: Final = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}


def protected_native_bootstrap_path() -> Path:
    """The native-producer bootstrap shared with the accepted native profiles."""
    return protected_bootstrap_path().with_name("protected_native_bootstrap.py")


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _finite_value(value: object) -> float | None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or float(value) != float(value)
        or abs(float(value)) == float("inf")
    ):
        return None
    return float(value)


def _finite_number(value: object) -> bool:
    return _finite_value(value) is not None


def _nonnegative_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def measure_optimal_control_worker_identity(worker_python: Path) -> dict[str, Any]:
    """Measure the isolated optimal-control worker's own implementation identity."""
    import json
    import os
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory(prefix="dynamisbench-opensim-oc-identity-") as scratch:
        environment = {
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONNOUSERSITE": "1",
            "PYTHONUTF8": "1",
            "TZ": "UTC",
            "HOME": scratch,
            "TEMP": scratch,
            "TMP": scratch,
        }
        if os.name == "nt":
            for name in ("SYSTEMROOT", "WINDIR", "PROCESSOR_ARCHITECTURE"):
                if name in os.environ:
                    environment[name] = os.environ[name]
        else:
            environment["LANG"] = "C.UTF-8"
            environment["LC_ALL"] = "C.UTF-8"
            environment["TMPDIR"] = scratch
        completed = subprocess.run(
            [
                str(worker_python),
                "-I",
                "-m",
                "dynamisbench.adapters.opensim.optimal_control.worker",
                "--identity",
            ],
            cwd=scratch,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    if completed.returncode != 0:
        raise ValueError(
            "the isolated optimal-control worker identity command failed: "
            f"{completed.stderr[-1000:].strip() or completed.returncode}"
        )
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ValueError(
            "the optimal-control worker identity command did not emit one JSON object"
        ) from error
    if not isinstance(payload, dict):
        raise ValueError("the optimal-control worker identity document is not an object")
    required = {
        "adapter_id",
        "adapter_version",
        "engine",
        "engine_version",
        "python_version",
        "platform",
        "model_sha256",
        "asset_sha256",
        "implementation_digest",
    }
    missing = sorted(required - set(payload))
    if missing:
        raise ValueError(f"the optimal-control worker identity document lacks {missing}")
    if payload["adapter_id"] != pins.ADAPTER_ID or payload["engine"] != contract.ENGINE:
        raise ValueError("the measured worker is not the OpenSim optimal-control adapter")
    if payload["engine_version"] != contract.ENGINE_VERSION:
        raise ValueError("the measured worker does not run the qualified OpenSim 4.6 release")
    if payload["model_sha256"] != contract.MODEL_SHA256:
        raise ValueError("the measured worker does not report the reviewed swing-leg model")
    if payload["asset_sha256"] != _EXPECTED_ASSET_SHA256:
        raise ValueError(
            "the measured worker does not report the reviewed optimal-control fixture assets"
        )
    return payload


class PinnedOpenSimOptimalControlProfile(PinnedReferenceProfile):
    """One measured optimal-control authority and its protected resource envelope."""

    profile_family: Literal["opensim-optimal-control"] = "opensim-optimal-control"
    native_descriptor_id: str
    native_descriptor_version: str
    native_policy_sha256: Sha256Hex
    native_record_schema: str
    factors: tuple[tuple[str, float], ...] = ()

    def _factor_map(self) -> dict[str, float]:
        if self.factors:
            return dict(self.factors)
        return dict(_NOMINAL_VALUES)

    def _configuration(self) -> case.OpenSimOptimalControlConfiguration:
        return case.configuration_from_values(self._factor_map())

    def _factor_value(self, factor_id: str) -> float:
        return self._factor_map()[factor_id]

    @property
    def evidence_mode(self) -> Literal["receipt", "native"]:
        return "native"

    @property
    def model_asset_relative(self) -> str:
        return contract.MODEL_ASSET_PATH

    @property
    def packaged_source_relatives(self) -> tuple[str, ...]:
        """Every package fixture asset removed from the measured runtime snapshot."""
        return tuple(
            f"dynamisbench/adapters/opensim/optimal_control/{relative}"
            for relative in pins.PACKAGED_ASSET_FILES
        )

    @property
    def packaged_asset_digests(self) -> tuple[str, ...]:
        """Every removed fixture asset digest re-scanned after exit."""
        return tuple(contract.ASSET_SHA256.values())

    @property
    def dependency_probe_module(self) -> str:
        return "dynamisbench.adapters.opensim.dependencies"

    def admits_native_output(self, native: Any) -> bool:
        """Admit exactly the policy and descriptor this profile pins."""
        policy = native.policy
        descriptor = native.descriptor
        return (
            semantic_sha256(policy).hex == self.native_policy_sha256
            and policy.descriptor_id == self.native_descriptor_id
            and policy.descriptor_version == self.native_descriptor_version
            and descriptor.descriptor_id == self.native_descriptor_id
            and descriptor.descriptor_version == self.native_descriptor_version
            and descriptor.adapter_id == self.adapter_id
            and descriptor.adapter_version == self.adapter_version
        )

    def verify_production_identity(self, source_root: Path) -> str:
        """Reconstruct the executed optimal-control identity from the measured snapshot."""
        from dynamisbench.adapters.opensim.optimal_control.identity import (
            reconstructed_implementation_identity,
        )

        identity = reconstructed_implementation_identity(
            source_root=source_root,
            model_sha256=self.model_sha256,
            asset_digests=dict(contract.ASSET_SHA256),
            engine_version=self.engine_version,
            python_version=self.python_version,
            platform_tag=self.platform,
            dependency_closure=dependencies.DependencyClosure(
                packages=dependencies.APPROVED_DEPENDENCIES
            ).as_json_object(),
        )
        if identity.digest != self.adapter_implementation_digest:
            raise ValueError(
                "the measured OpenSim optimal-control production source is not the qualified "
                "implementation identity"
            )
        return identity.digest

    def native_record_refusals(
        self, record: dict[str, Any], request: WorkerRequest
    ) -> tuple[str, ...]:
        """The producer-record fields that disagree with this profile's authority."""
        refusals: list[str] = []

        def check(label: str, observed: object, expected: object) -> None:
            if observed != expected:
                refusals.append(label)

        config = self._configuration()
        check("schema", record.get("schema"), self.native_record_schema)
        check("run id", record.get("run_id"), str(request.run_id))
        check(
            "execution fingerprint",
            record.get("execution_fingerprint"),
            request.execution_fingerprint.hex,
        )
        check(
            "implementation digest",
            record.get("implementation_digest"),
            request.adapter.implementation_digest,
        )
        check("model digest", record.get("model_sha256"), self.model_sha256)
        check("reference digest", record.get("reference_sha256"), contract.REFERENCE_SHA256)
        check("problem digest", record.get("problem_sha256"), contract.PROBLEM_SHA256)
        check("engine", record.get("engine"), self.engine)
        check("engine version", record.get("engine_version"), self.engine_version)
        check("python version", record.get("python_version"), self.python_version)
        check("source assets", record.get("source_asset_sha256"), _EXPECTED_ASSET_SHA256)
        check("configuration", record.get("configuration"), config.as_json_object())
        check("task", record.get("task"), config.task_name)
        check("task statement", record.get("task_statement"), config.task_statement)
        check("completed", record.get("completed"), True)
        check("failure", record.get("failure"), "")
        check("rows", record.get("rows"), config.rows)
        check("finest mesh intervals", record.get("finest_mesh_intervals"), config.mesh_intervals)
        duration_value = _finite_value(record.get("duration_s"))
        if duration_value is None or abs(duration_value - fixture.DURATION_S) > 1e-9:
            refusals.append("duration")
        spacing_value = _finite_value(record.get("sample_spacing_s"))
        expected_spacing = fixture.DURATION_S / (2 * config.mesh_intervals)
        if spacing_value is None or abs(spacing_value - expected_spacing) > 1e-9:
            refusals.append("sample spacing")
        trajectory = record.get("trajectory_sha256")
        if (
            not isinstance(trajectory, str)
            or len(trajectory) != 64
            or any(character not in "0123456789abcdef" for character in trajectory)
        ):
            refusals.append("trajectory digest")
        levels = record.get("levels")
        expected_meshes = [config.mesh_intervals // divisor for divisor in fixture.LEVEL_DIVISORS]
        if not isinstance(levels, list) or len(levels) != 3:
            refusals.append("levels")
        else:
            for index, level in enumerate(levels, start=1):
                if not isinstance(level, dict):
                    refusals.append(f"level {index}")
                    continue
                check(f"level {index} ordinal", level.get("level"), index)
                check(
                    f"level {index} mesh",
                    level.get("mesh_intervals"),
                    expected_meshes[index - 1],
                )
                check(f"level {index} status", level.get("status"), "Solve_Succeeded")
                iterations = level.get("iterations")
                if (
                    isinstance(iterations, bool)
                    or not isinstance(iterations, int)
                    or not (0 <= iterations <= config.max_iterations)
                ):
                    refusals.append(f"level {index} iterations")
                if not _finite_number(level.get("objective")):
                    refusals.append(f"level {index} objective")
                if not isinstance(level.get("objective_terms"), dict):
                    refusals.append(f"level {index} objective terms")
                if not isinstance(level.get("final_infeasibilities"), dict):
                    refusals.append(f"level {index} final infeasibilities")
                wall_value = _finite_value(level.get("wall_time_s"))
                if wall_value is None or wall_value < 0.0:
                    refusals.append(f"level {index} wall time")
        oracle = record.get("oracle")
        if not isinstance(oracle, dict):
            refusals.append("oracle")
        else:
            for key in (
                "objective",
                "coarse_objective",
                "discretization_error",
                "step_halving_relative_change",
                "shooting_residual_max",
                "control_bound",
                "tracking_weight",
            ):
                if not _finite_number(oracle.get(key)):
                    refusals.append(f"oracle {key}")
            for key in ("segments", "steps_per_segment", "coarse_steps_per_segment", "iterations"):
                value = oracle.get(key)
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    refusals.append(f"oracle {key}")
        comparison = record.get("control_comparison")
        if not isinstance(comparison, list) or len(comparison) != 2:
            refusals.append("control comparison")
        else:
            names = set()
            for item in comparison:
                if not isinstance(item, dict):
                    refusals.append("control comparison")
                    continue
                names.add(item.get("actuator"))
                total = _nonnegative_int(item.get("total"))
                compared = _nonnegative_int(item.get("compared"))
                excluded = _nonnegative_int(item.get("excluded"))
                if total is None or compared is None or excluded is None:
                    refusals.append("control comparison counts")
                    continue
                if compared + excluded != total or total != config.rows:
                    refusals.append("control comparison total")
                fraction_value = _finite_value(item.get("compared_fraction"))
                if fraction_value is None or fraction_value < 0.8:
                    refusals.append("control comparison fraction")
                if not _finite_number(item.get("max_abs_error")):
                    refusals.append("control comparison error")
            if names != set(fixture.ACTUATOR_NAMES):
                refusals.append("control comparison actuators")
        if record.get("progress_mode") not in {"live-subinterpreter", "post-solve-fallback"}:
            refusals.append("progress mode")
        gates = record.get("gates")
        if (
            not isinstance(gates, list)
            or len(gates) != len(_EXPECTED_CHECK_IDS)
            or {item.get("criterion_id") for item in gates if isinstance(item, dict)}
            != _EXPECTED_CHECK_IDS
        ):
            refusals.append("gates")
        elif any(
            not isinstance(item, dict)
            or item.get("status") != "pass"
            or not _finite_number(item.get("value"))
            for item in gates
        ):
            refusals.append("gates")
        expected_solver = {
            "solver_class": "MocoCasADiSolver",
            "optimizer": f"IPOPT {fixture.IPOPT_VERSION} + MUMPS {fixture.MUMPS_VERSION}",
            "ipopt_version": fixture.IPOPT_VERSION,
            "mumps_version": fixture.MUMPS_VERSION,
            "transcription_scheme": fixture.TRANSCRIPTION_SCHEME,
            "optim_convergence_tolerance": fixture.OPTIM_CONVERGENCE_TOLERANCE,
            "optim_constraint_tolerance": fixture.OPTIM_CONSTRAINT_TOLERANCE,
            "optim_hessian_approximation": fixture.HESSIAN_APPROXIMATION,
            "multibody_dynamics_mode": fixture.DYNAMICS_MODE,
            "parallel": 0,
            "max_iterations": config.max_iterations,
        }
        solver = record.get("solver")
        if not isinstance(solver, dict) or any(
            solver.get(key) != expected for key, expected in expected_solver.items()
        ):
            refusals.append("solver")
        summary = record.get("summary")
        if not isinstance(summary, dict):
            refusals.append("summary")
        else:
            for label in fixture.SUMMARY_FIELDS:
                if not _finite_number(summary.get(label)):
                    refusals.append(f"summary {label}")
        for key in ("methods", "initial_guess"):
            if not isinstance(record.get(key), dict) or not record.get(key):
                refusals.append(key)
        for key in ("assumptions", "limitations"):
            value = record.get(key)
            if (
                not isinstance(value, list)
                or not value
                or not all(isinstance(item, str) for item in value)
            ):
                refusals.append(key)
        check("claim", record.get("claim"), contract.EXECUTION_CLAIM)
        return tuple(refusals)

    def authority_refusals(self, request: WorkerRequest) -> tuple[str, ...]:
        """The request fields that differ from the exact protected profile."""
        refusals: list[str] = []

        def check(label: str, observed: object, expected: object) -> None:
            if observed != expected:
                refusals.append(label)

        adapter = request.adapter
        check("adapter id", adapter.adapter_id, self.adapter_id)
        check("adapter version", adapter.adapter_version, self.adapter_version)
        check("engine", adapter.engine, self.engine)
        check("engine version", adapter.engine_version, self.engine_version)
        check("protocol version", adapter.protocol_version, self.protocol_version)
        check("capabilities", tuple(adapter.capabilities), self.capabilities)
        check(
            "required capabilities",
            tuple(request.required_capabilities),
            self.capabilities,
        )
        check(
            "adapter implementation digest",
            adapter.implementation_digest,
            self.adapter_implementation_digest,
        )
        check("request protocol version", request.protocol_version, WORKER_PROTOCOL_VERSION)
        spec = request.run_spec
        check("benchmark", str(spec.benchmark.identifier), self.benchmark_identifier)
        check("benchmark version", spec.benchmark.version, self.benchmark_version)
        check(
            "benchmark semantic digest",
            spec.benchmark.semantic_digest,
            self.benchmark_semantic_digest,
        )
        check("scenario", str(spec.scenario.identifier), self.scenario_identifier)
        check("scenario version", spec.scenario.version, self.scenario_version)
        check(
            "scenario semantic digest",
            spec.scenario.semantic_digest,
            self.scenario_semantic_digest,
        )
        check("realization", str(spec.realization.identifier), self.realization_identifier)
        check("realization version", spec.realization.version, self.realization_version)
        check(
            "realization semantic digest",
            spec.realization.semantic_digest,
            self.realization_semantic_digest,
        )
        check(
            "system under test",
            str(spec.system_under_test.identifier),
            self.system_under_test_identifier,
        )
        check(
            "system under test version",
            spec.system_under_test.version,
            self.system_under_test_version,
        )
        check(
            "system under test semantic digest",
            spec.system_under_test.semantic_digest,
            self.system_under_test_semantic_digest,
        )
        check("environment", str(spec.environment.identifier), self.environment_identifier)
        check("environment version", spec.environment.version, self.environment_version)
        check(
            "environment semantic digest",
            spec.environment.semantic_digest,
            self.environment_semantic_digest,
        )
        check("environment identity", request.environment, spec.environment)
        check("seed", spec.seed, self.seed)
        check("outcomes", tuple(str(item) for item in spec.outcomes), self.outcomes)
        expected = {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}
        observed: dict[str, Any] = {}
        duplicates = False
        for assignment in spec.factors:
            factor_id = str(assignment.factor_id)
            if factor_id in observed:
                duplicates = True
            observed[factor_id] = assignment
        if duplicates:
            refusals.append("duplicate factor")
        if set(observed) != set(expected):
            refusals.append("factor set")
            return tuple(refusals)
        for factor_id, domain in expected.items():
            assignment = observed[factor_id]
            check(f"{factor_id} quantity", str(assignment.quantity), domain.quantity_id)
            check(
                f"{factor_id} unit",
                assignment.unit.expression,
                CanonicalUnit(expression=domain.unit).expression,
            )
            check(f"{factor_id} target kind", assignment.target.kind.value, "realization")
            check(
                f"{factor_id} target",
                str(assignment.target.identifier),
                pins.REALIZATION_ID,
            )
            check(f"{factor_id} parameter", assignment.target.parameter, domain.parameter)
            check(f"{factor_id} value", assignment.value, self._factor_value(factor_id))
        return tuple(refusals)


def build_protected_optimal_control_profile(
    platform_tag: str,
    *,
    adapter_implementation_digest: str,
    engine_version: str,
    python_version: str,
    factors: Mapping[str, float] | None = None,
    bootstrap_path: Path | None = None,
) -> PinnedOpenSimOptimalControlProfile:
    """Build the profile for one measured optimal-control worker environment and platform."""
    if platform_tag not in pins.ENVIRONMENT_SEMANTIC_DIGESTS:
        raise ValueError(
            f"no OpenSim optimal-control protected profile for platform {platform_tag!r}"
        )
    values = dict(_NOMINAL_VALUES if factors is None else factors)
    case.configuration_from_values(values)
    bootstrap = (bootstrap_path or protected_native_bootstrap_path()).resolve()
    if not bootstrap.is_file():
        raise ValueError("the protected native bootstrap source file is absent")
    environment_id = pins.environment_id_for(platform_tag)
    return PinnedOpenSimOptimalControlProfile(
        platform=platform_tag,  # type: ignore[arg-type]
        adapter_id=pins.ADAPTER_ID,
        adapter_version=pins.ADAPTER_VERSION,
        engine=contract.ENGINE,
        engine_version=engine_version,
        python_version=python_version,
        protocol_version=WORKER_PROTOCOL_VERSION,
        capabilities=pins.CAPABILITIES,
        adapter_implementation_digest=adapter_implementation_digest,
        production_implementation_digest=adapter_implementation_digest,
        model_source_path=pins.MODEL_SOURCE_PATH,
        model_sha256=contract.MODEL_SHA256,
        benchmark_identifier=pins.BENCHMARK_ID,
        benchmark_version=pins.BENCHMARK_VERSION,
        benchmark_semantic_digest=pins.BENCHMARK_SEMANTIC_DIGEST,
        scenario_identifier=pins.SCENARIO_ID,
        scenario_version=pins.SCENARIO_VERSION,
        scenario_semantic_digest=pins.SCENARIO_SEMANTIC_DIGEST,
        realization_identifier=pins.REALIZATION_ID,
        realization_version=pins.REALIZATION_VERSION,
        realization_semantic_digest=pins.REALIZATION_SEMANTIC_DIGEST,
        system_under_test_identifier=pins.SUT_ID,
        system_under_test_version=pins.SUT_VERSION,
        system_under_test_semantic_digest=pins.SUT_SEMANTIC_DIGEST,
        environment_identifier=environment_id,
        environment_version=pins.ENVIRONMENT_VERSION,
        environment_semantic_digest=pins.environment_semantic_digest_for(platform_tag),
        seed=pins.SEED,
        outcomes=(pins.OUTCOME,),
        reference_trajectory_sha256=semantic_sha256(
            {"schema": "dynamisbench.protected-opensim-optimal-control.no-receipt/1"}
        ).hex,
        expected_final_angle_rad=0.0,
        expected_final_angular_velocity_rad_s=0.0,
        expected_energy_initial_j=0.0,
        expected_energy_final_j=0.0,
        gravity_m_s2=fixture.GRAVITY_M_S2,
        duration_s=fixture.DURATION_S,
        timestep_s=fixture.REFERENCE_SAMPLE_PERIOD_S,
        steps=1,
        gravity_factor_id="",
        gravity_quantity="",
        gravity_unit="",
        integrator="OpenSim-MocoCasADiSolver-HermiteSimpson-IPOPT",
        solver="MocoCasADiSolver/IPOPT",
        tolerance=float(fixture.GATES["objective_error_relative_max"]),
        bootstrap_relative_path=PROTECTED_NATIVE_BOOTSTRAP_RELATIVE_PATH,
        bootstrap_sha256=_sha256_file(bootstrap),
        worker_relative_path=PROTECTED_OPTIMAL_CONTROL_WORKER_RELATIVE_PATH,
        receipt_schema=PROTECTED_RECEIPT_SCHEMA,
        supervisor_record_schema=PROTECTED_SUPERVISOR_RECORD_SCHEMA,
        supervisor_record_name=PROTECTED_SUPERVISOR_RECORD_NAME,
        native_descriptor_id=native_descriptors.OPENSIM_OC_DESCRIPTOR.descriptor_id,
        native_descriptor_version=native_descriptors.OPENSIM_OC_DESCRIPTOR.descriptor_version,
        native_policy_sha256=semantic_sha256(native_descriptors.OPENSIM_OC_POLICY).hex,
        native_record_schema=native_descriptors.RECORD_SCHEMA,
        factors=tuple(sorted((str(key), float(value)) for key, value in values.items())),
        max_scratch_bytes=64 * 1024 * 1024,
        max_scratch_entries=512,
        max_memory_bytes=fixture.MEMORY_BYTES,
        max_cpu_seconds=fixture.CPU_SECONDS,
        max_wall_seconds=fixture.WALL_SECONDS,
        max_stdout_bytes=1024 * 1024,
        max_stderr_bytes=256 * 1024,
        max_processes=8 if platform_tag == "windows-x86-64" else 64,
        require_dedicated_scratch_linux=True,
        require_non_elevated_windows=True,
    )
