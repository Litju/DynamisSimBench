"""Protected-execution profile for the RES-1009 OpenSim musculoskeletal producer.

It pins the musculoskeletal RunSpec authority, the exact model/kinematics/external-load
asset digests, the measured worker implementation identity, the native output policy and
descriptor and the bounded resource envelope. The profile is built for one measured worker
environment: the implementation digest comes from the isolated worker's own ``--identity``
observation, so a changed source file, engine, CPython patch or dependency closure produces
a different profile and must be qualified again.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final, Literal

from dynamisbench.adapters.opensim import dependencies
from dynamisbench.adapters.opensim.musculoskeletal import (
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
    "PROTECTED_MUSCULOSKELETAL_PROFILE_SCHEMA",
    "PROTECTED_MUSCULOSKELETAL_WORKER_RELATIVE_PATH",
    "PinnedOpenSimMusculoskeletalProfile",
    "build_protected_musculoskeletal_profile",
    "measure_musculoskeletal_worker_identity",
    "protected_native_bootstrap_path",
]

PROTECTED_MUSCULOSKELETAL_PROFILE_SCHEMA: Final = (
    "dynamisbench.protected-opensim-musculoskeletal-profile/1"
)
PROTECTED_MUSCULOSKELETAL_WORKER_RELATIVE_PATH: Final = (
    "dynamisbench/adapters/opensim/musculoskeletal/protected_worker.py"
)
PROTECTED_NATIVE_BOOTSTRAP_RELATIVE_PATH: Final = (
    "dynamisbench/execution/protected_native_bootstrap.py"
)

_EXPECTED_CHECK_IDS: Final = frozenset(
    {
        "opensim.ms.moment-balance-residual",
        "opensim.ms.muscle-force-consistency",
        "opensim.ms.kkt-optimality-residual",
        "opensim.ms.muscle-geometry-residual",
        "opensim.ms.net-moment-oracle-residual",
        "opensim.ms.joint-reaction-force-residual",
        "opensim.ms.joint-reaction-moment-residual",
        "opensim.ms.synchronization-time-error",
        "opensim.ms.control-bound-violation",
    }
)
_EXPECTED_ASSET_SHA256: Final = {
    "model": contract.MODEL_SHA256,
    "kinematics": contract.KINEMATICS_SHA256,
    "external_loads": contract.EXTERNAL_LOADS_SHA256,
    "external_loads_xml": contract.EXTERNAL_LOADS_XML_SHA256,
    "subject_metadata": contract.METADATA_SHA256,
}
_NOMINAL_VALUES: Final = {domain.factor_id: domain.nominal for domain in pins.FACTOR_DOMAINS}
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


def protected_native_bootstrap_path() -> Path:
    """The native-producer bootstrap shared with the accepted native profiles."""
    return protected_bootstrap_path().with_name("protected_native_bootstrap.py")


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def measure_musculoskeletal_worker_identity(worker_python: Path) -> dict[str, Any]:
    """Measure the isolated musculoskeletal worker's own implementation identity."""
    import json
    import os
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory(prefix="dynamisbench-opensim-ms-identity-") as scratch:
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
                "dynamisbench.adapters.opensim.musculoskeletal.worker",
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
            "the isolated musculoskeletal worker identity command failed: "
            f"{completed.stderr[-1000:].strip() or completed.returncode}"
        )
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ValueError(
            "the musculoskeletal worker identity command did not emit one JSON object"
        ) from error
    if not isinstance(payload, dict):
        raise ValueError("the musculoskeletal worker identity document is not an object")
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
        raise ValueError(f"the musculoskeletal worker identity document lacks {missing}")
    if payload["adapter_id"] != pins.ADAPTER_ID or payload["engine"] != contract.ENGINE:
        raise ValueError("the measured worker is not the OpenSim musculoskeletal adapter")
    if payload["engine_version"] != contract.ENGINE_VERSION:
        raise ValueError("the measured worker does not run the qualified OpenSim 4.6 release")
    if payload["model_sha256"] != contract.MODEL_SHA256:
        raise ValueError("the measured worker does not report the reviewed OpenSim model")
    if payload["asset_sha256"] != _EXPECTED_ASSET_SHA256:
        raise ValueError(
            "the measured worker does not report the reviewed musculoskeletal fixture assets"
        )
    return payload


class PinnedOpenSimMusculoskeletalProfile(PinnedReferenceProfile):
    """One measured musculoskeletal authority and its protected resource envelope."""

    profile_family: Literal["opensim-musculoskeletal"] = "opensim-musculoskeletal"
    native_descriptor_id: str
    native_descriptor_version: str
    native_policy_sha256: Sha256Hex
    native_record_schema: str
    factors: tuple[tuple[str, float], ...] = ()

    def _factor_map(self) -> dict[str, float]:
        if self.factors:
            return dict(self.factors)
        return dict(_NOMINAL_VALUES)

    def _configuration(self) -> case.OpenSimMusculoskeletalConfiguration:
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
        own = tuple(
            f"dynamisbench/adapters/opensim/musculoskeletal/{relative}"
            for relative in pins.PACKAGED_ASSET_FILES
        )
        shared_model = "dynamisbench/adapters/opensim/assets/planar_leg.osim"
        return (*own, shared_model)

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
        """Reconstruct the executed musculoskeletal identity from the measured snapshot."""
        from dynamisbench.adapters.opensim.musculoskeletal.identity import (
            reconstructed_implementation_identity,
        )

        identity = reconstructed_implementation_identity(
            source_root=source_root,
            model_sha256=self.model_sha256,
            engine_version=self.engine_version,
            python_version=self.python_version,
            platform_tag=self.platform,
            dependency_closure=dependencies.DependencyClosure(
                packages=dependencies.APPROVED_DEPENDENCIES
            ).as_json_object(),
        )
        if identity.digest != self.adapter_implementation_digest:
            raise ValueError(
                "the measured OpenSim musculoskeletal production source is not the qualified "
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
        check("engine", record.get("engine"), self.engine)
        check("engine version", record.get("engine_version"), self.engine_version)
        check("python version", record.get("python_version"), self.python_version)
        check("metadata digest", record.get("metadata_sha256"), contract.METADATA_SHA256)
        check("source assets", record.get("source_asset_sha256"), _EXPECTED_ASSET_SHA256)
        config = self._configuration()
        check("configuration", record.get("configuration"), config.as_json_object())
        check("completed", record.get("completed"), True)
        check("failure", record.get("failure"), "")
        check("rows", record.get("rows"), fixture.ROWS)
        check("sample period", record.get("sample_period_s"), fixture.SAMPLE_PERIOD_S)
        duration = record.get("duration_s")
        if (
            not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or abs(float(duration) - fixture.DURATION_S) > 1e-9
        ):
            refusals.append("duration")
        kinematics = record.get("kinematics")
        if not isinstance(kinematics, dict):
            refusals.append("kinematics")
        else:
            check("kinematics format", kinematics.get("format"), "opensim-mot")
            check(
                "kinematics sample rate",
                kinematics.get("sample_rate_hz"),
                fixture.SAMPLE_RATE_HZ,
            )
            check("kinematics rows", kinematics.get("rows"), fixture.ROWS)
            check("kinematics angle unit", kinematics.get("native_angle_unit"), "rad")
            check("kinematics stored unit", kinematics.get("stored_angle_unit"), "rad")
            check(
                "kinematics converted",
                kinematics.get("angles_converted_to_radians"),
                False,
            )
            check(
                "kinematics coordinates",
                kinematics.get("coordinates"),
                list(fixture.COORDINATE_NAMES),
            )
        loads = record.get("external_loads")
        if not isinstance(loads, dict):
            refusals.append("external loads")
        else:
            check(
                "external loads format",
                loads.get("format"),
                "opensim-externalloads-xml-and-mot-storage",
            )
            check("external loads xml", loads.get("xml_file"), fixture.EXTERNAL_LOADS_XML_FILE)
            check("external loads data", loads.get("data_file"), fixture.EXTERNAL_LOADS_FILE)
            check("external loads name", loads.get("name"), fixture.ACTIVE_EXTERNAL_FORCE_NAME)
            check(
                "external loads body",
                loads.get("applied_to_body"),
                fixture.EXTERNAL_LOAD_APPLIED_BODY,
            )
            check(
                "external loads force frame",
                loads.get("force_expressed_in_body"),
                fixture.EXTERNAL_LOAD_FORCE_EXPRESSED_IN,
            )
            check(
                "external loads point frame",
                loads.get("point_expressed_in_body"),
                fixture.EXTERNAL_LOAD_POINT_EXPRESSED_IN,
            )
            check(
                "external loads force identifier",
                loads.get("force_identifier"),
                fixture.EXTERNAL_LOAD_FORCE_IDENTIFIER,
            )
            check(
                "external loads point identifier",
                loads.get("point_identifier"),
                fixture.EXTERNAL_LOAD_POINT_IDENTIFIER,
            )
            check(
                "external loads torque identifier",
                loads.get("torque_identifier"),
                fixture.EXTERNAL_LOAD_TORQUE_IDENTIFIER,
            )
            check(
                "external loads columns",
                loads.get("columns"),
                list(fixture.EXTERNAL_FORCE_COLUMNS),
            )
            check(
                "external loads units",
                loads.get("units"),
                dict(fixture.EXTERNAL_LOAD_UNITS),
            )
            check(
                "external loads applied cop offset x",
                loads.get("applied_cop_offset_x_m"),
                0.0,
            )
        differentiation = record.get("differentiation")
        if not isinstance(differentiation, dict):
            refusals.append("differentiation")
        else:
            check(
                "differentiation method",
                differentiation.get("method"),
                fixture.DIFFERENTIATION_METHOD,
            )
            check(
                "differentiation version",
                differentiation.get("method_version"),
                fixture.DIFFERENTIATION_METHOD_VERSION,
            )
            check(
                "differentiation filter",
                differentiation.get("filter_policy"),
                fixture.FILTER_POLICY,
            )
            check(
                "differentiation sample period",
                differentiation.get("sample_period_s"),
                fixture.SAMPLE_PERIOD_S,
            )
        calibration = record.get("calibration")
        if not isinstance(calibration, dict):
            refusals.append("calibration")
        else:
            check("calibration method", calibration.get("method"), fixture.CALIBRATION_METHOD)
            check(
                "calibration version",
                calibration.get("method_version"),
                fixture.CALIBRATION_METHOD_VERSION,
            )
            check("calibration transform", calibration.get("transform"), "identity")
        methods = record.get("methods")
        if not isinstance(methods, dict):
            refusals.append("methods")
        else:
            for key in (
                "muscle_force_estimation",
                "muscle_activation_analysis",
                "joint_reaction_analysis",
            ):
                method = methods.get(key)
                expected = fixture.METHODS[key]
                if not isinstance(method, dict):
                    refusals.append(f"method {key}")
                    continue
                check(f"{key} method id", method.get("method_id"), expected["method_id"])
                check(
                    f"{key} method version",
                    method.get("method_version"),
                    expected["method_version"],
                )
        recruitment = record.get("recruitment")
        if not isinstance(recruitment, dict):
            refusals.append("recruitment")
        else:
            check(
                "recruitment activation exponent",
                recruitment.get("activation_exponent"),
                config.activation_exponent,
            )
            check(
                "recruitment reserve optimal force",
                recruitment.get("reserve_optimal_force_nm"),
                config.reserve_optimal_force_nm,
            )
            check(
                "recruitment convergence criterion",
                recruitment.get("convergence_criterion"),
                fixture.ACCEPTANCE_CRITERION,
            )
            check(
                "recruitment max iterations",
                recruitment.get("max_iterations"),
                fixture.MAXIMUM_ITERATIONS,
            )
            check(
                "recruitment muscle count",
                recruitment.get("muscle_count"),
                len(fixture.MUSCLE_SPECS),
            )
            check("recruitment joint constraints", recruitment.get("joint_moment_constraints"), 3)
            rank = recruitment.get("moment_arm_rank")
            nullspace = recruitment.get("nullspace_dimension")
            if not isinstance(rank, int) or isinstance(rank, bool) or rank != 3:
                refusals.append("recruitment moment-arm rank")
            if not isinstance(nullspace, int) or isinstance(nullspace, bool) or nullspace != 5:
                refusals.append("recruitment nullspace dimension")
        summary = record.get("summary")
        if not isinstance(summary, dict):
            refusals.append("summary")
        else:
            for label in _SUMMARY_FIELDS:
                value = summary.get(label)
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not (float(value) == float(value) and abs(float(value)) != float("inf"))
                ):
                    refusals.append(f"summary {label}")
        checks = record.get("checks")
        if (
            not isinstance(checks, list)
            or {item.get("criterion_id") for item in checks if isinstance(item, dict)}
            != _EXPECTED_CHECK_IDS
        ):
            refusals.append("checks")
        elif any(
            not isinstance(item, dict)
            or item.get("status") not in {"pass", "fail"}
            or isinstance(item.get("value"), bool)
            or not isinstance(item.get("value"), (int, float))
            for item in checks
        ):
            refusals.append("checks")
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


def build_protected_musculoskeletal_profile(
    platform_tag: str,
    *,
    adapter_implementation_digest: str,
    engine_version: str,
    python_version: str,
    factors: Mapping[str, float] | None = None,
    bootstrap_path: Path | None = None,
) -> PinnedOpenSimMusculoskeletalProfile:
    """Build the profile for one measured musculoskeletal worker environment and platform."""
    if platform_tag not in pins.ENVIRONMENT_SEMANTIC_DIGESTS:
        raise ValueError(
            f"no OpenSim musculoskeletal protected profile for platform {platform_tag!r}"
        )
    values = dict(_NOMINAL_VALUES if factors is None else factors)
    case.configuration_from_values(values)
    bootstrap = (bootstrap_path or protected_native_bootstrap_path()).resolve()
    if not bootstrap.is_file():
        raise ValueError("the protected native bootstrap source file is absent")
    environment_id = pins.environment_id_for(platform_tag)
    criteria = fixture.fit_criteria()
    return PinnedOpenSimMusculoskeletalProfile(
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
            {"schema": "dynamisbench.protected-opensim-musculoskeletal.no-receipt/1"}
        ).hex,
        expected_final_angle_rad=0.0,
        expected_final_angular_velocity_rad_s=0.0,
        expected_energy_initial_j=0.0,
        expected_energy_final_j=0.0,
        gravity_m_s2=fixture.GRAVITY_M_S2,
        duration_s=fixture.DURATION_S,
        timestep_s=fixture.SAMPLE_PERIOD_S,
        steps=1,
        gravity_factor_id="",
        gravity_quantity="",
        gravity_unit="",
        integrator="OpenSim/StaticOptimization+MuscleAnalysis+JointReaction",
        solver="OpenSim/StaticOptimization+MuscleAnalysis+JointReaction",
        tolerance=float(criteria["moment_balance_residual_max_nm"]),
        bootstrap_relative_path=PROTECTED_NATIVE_BOOTSTRAP_RELATIVE_PATH,
        bootstrap_sha256=_sha256_file(bootstrap),
        worker_relative_path=PROTECTED_MUSCULOSKELETAL_WORKER_RELATIVE_PATH,
        receipt_schema=PROTECTED_RECEIPT_SCHEMA,
        supervisor_record_schema=PROTECTED_SUPERVISOR_RECORD_SCHEMA,
        supervisor_record_name=PROTECTED_SUPERVISOR_RECORD_NAME,
        native_descriptor_id=native_descriptors.OPENSIM_MS_DESCRIPTOR.descriptor_id,
        native_descriptor_version=native_descriptors.OPENSIM_MS_DESCRIPTOR.descriptor_version,
        native_policy_sha256=semantic_sha256(native_descriptors.OPENSIM_MS_POLICY).hex,
        native_record_schema=native_descriptors.RECORD_SCHEMA,
        factors=tuple(sorted((str(key), float(value)) for key, value in values.items())),
        max_scratch_bytes=64 * 1024 * 1024,
        max_scratch_entries=512,
        max_memory_bytes=4 * 1024 * 1024 * 1024,
        max_cpu_seconds=180,
        max_wall_seconds=300.0,
        max_stdout_bytes=1024 * 1024,
        max_stderr_bytes=256 * 1024,
        max_processes=8 if platform_tag == "windows-x86-64" else 64,
        require_dedicated_scratch_linux=True,
        require_non_elevated_windows=True,
    )
