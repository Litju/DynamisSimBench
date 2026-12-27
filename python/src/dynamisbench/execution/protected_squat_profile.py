"""Candidate protected-execution profile for the authenticated RES-595 squat producer.

This is a separate profile, not a reuse of the pinned pendulum identity. It pins the squat
RunSpec authority, the exact model digest, the measured worker implementation identity, the
native output policy/descriptor and the bounded resource envelope. It is an engineering
candidate for the owner's D3/D4/D5/ADR-027 decision; nothing in the API, CLI, desktop shell or
workbench selects it, and creating it does not activate native evidence.

The profile is built for one measured worker environment: the implementation digest comes
from the isolated worker's own ``--identity`` observation, so a changed source file, engine,
CPython patch or dependency closure produces a different profile and must be qualified again.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import Field

from dynamisbench.adapters.mujoco import dependencies
from dynamisbench.adapters.mujoco.squat import (
    anthropometry as anth,
)
from dynamisbench.adapters.mujoco.squat import (
    case,
    contract,
    mjcf,
    movement,
    native,
    pins,
)
from dynamisbench.domain.spec.identifiers import Sha256Hex
from dynamisbench.domain.spec.quantities import CanonicalUnit
from dynamisbench.execution.contracts import WORKER_PROTOCOL_VERSION, WorkerRequest
from dynamisbench.execution.native_descriptors import SQUAT_DESCRIPTOR, SQUAT_POLICY
from dynamisbench.execution.protected_profile import (
    PROTECTED_RECEIPT_SCHEMA,
    PROTECTED_SUPERVISOR_RECORD_NAME,
    PROTECTED_SUPERVISOR_RECORD_SCHEMA,
    PinnedReferenceProfile,
    protected_bootstrap_path,
)
from dynamisbench.identity import semantic_sha256

__all__ = [
    "PROTECTED_SQUAT_PROFILE_SCHEMA",
    "PROTECTED_SQUAT_WORKER_RELATIVE_PATH",
    "PinnedSquatProfile",
    "build_protected_squat_profile",
    "measure_squat_worker_identity",
]

PROTECTED_SQUAT_PROFILE_SCHEMA: Final = "dynamisbench.protected-squat-profile/1"
PROTECTED_SQUAT_WORKER_RELATIVE_PATH: Final = (
    "dynamisbench/adapters/mujoco/squat/protected_worker.py"
)
PROTECTED_SQUAT_BOOTSTRAP_RELATIVE_PATH: Final = (
    "dynamisbench/execution/protected_squat_bootstrap.py"
)


def protected_squat_bootstrap_path() -> Path:
    """The squat-only protected bootstrap, separate from the accepted reference bytes."""
    return protected_bootstrap_path().with_name("protected_squat_bootstrap.py")


_FACTORS: Final = {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}
_SAMPLE_PERIOD_S: Final = case.SAMPLE_PERIOD_S
_DURATION_S: Final = (
    movement.REPETITION.standing_s
    + _FACTORS["f.squat.descent-duration"].nominal
    + movement.REPETITION.bottom_pause_s
    + _FACTORS["f.squat.ascent-duration"].nominal
    + movement.REPETITION.return_s
)
_STEPS: Final = round(_DURATION_S / _FACTORS["f.squat.integration-timestep"].nominal)


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def measure_squat_worker_identity(worker_python: Path) -> dict[str, Any]:
    """Measure the isolated worker's own implementation identity before a route exists.

    This is a provisioning observation, not a scientific run and not an authorization. The
    resulting digest becomes the profile's pinned implementation identity for this route;
    a changed source file, engine, CPython patch or dependency closure produces a different
    value and requires a new qualification.
    """
    import json
    import os
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory(prefix="dynamisbench-squat-identity-") as scratch:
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
        # The desktop sidecar owns stdin for shutdown. Inheriting its pending pipe read
        # can block a Windows interpreter at startup, even for a no-input identity probe.
        completed = subprocess.run(
            [
                str(worker_python),
                "-I",
                "-m",
                "dynamisbench.adapters.mujoco.squat.worker",
                "--identity",
            ],
            cwd=scratch,
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    if completed.returncode != 0:
        raise ValueError(
            "the isolated squat worker identity command failed: "
            f"{completed.stderr[-1000:].strip() or completed.returncode}"
        )
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ValueError(
            "the squat worker identity command did not emit one JSON object"
        ) from error
    if not isinstance(payload, dict):
        raise ValueError("the squat worker identity document is not an object")
    required = {
        "adapter_id",
        "adapter_version",
        "engine",
        "engine_version",
        "python_version",
        "platform",
        "model_sha256",
        "implementation_digest",
    }
    missing = sorted(required - set(payload))
    if missing:
        raise ValueError(f"the squat worker identity document lacks {missing}")
    if payload["adapter_id"] != pins.ADAPTER_ID or payload["engine"] != contract.ENGINE:
        raise ValueError("the measured worker is not the squat adapter")
    if payload["model_sha256"] != contract.MODEL_SHA256:
        raise ValueError("the measured worker does not report the reviewed squat model")
    return payload


class PinnedSquatProfile(PinnedReferenceProfile):
    """One measured squat authority and its protected resource envelope."""

    profile_family: Literal["squat"] = "squat"
    native_descriptor_id: str
    native_descriptor_version: str
    native_policy_sha256: Sha256Hex
    native_record_schema: str
    gravity_factor_id: str = ""
    gravity_quantity: str = ""
    gravity_unit: str = ""
    integrator: str = mjcf.INTEGRATOR
    solver: str = "Newton"
    tolerance: float = Field(default=mjcf.SOLVER_TOLERANCE, gt=0, allow_inf_nan=False)

    @property
    def evidence_mode(self) -> Literal["receipt", "native"]:
        """The squat producer's native set is its evidence; no consumption receipt exists."""
        return "native"

    @property
    def model_asset_relative(self) -> str:
        return f"squat/{contract.MODEL_ASSET_PATH}"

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
        """Reconstruct the executed squat identity from the measured source snapshot.

        The packaged model is absent from the snapshot; the pinned model digest substitutes
        its source-manifest entry. The dependency closure is the reviewed lock closure, not
        the supervisor's own environment.
        """
        from dynamisbench.adapters.mujoco.squat.identity import (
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
                "the measured squat production source is not the qualified implementation identity"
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
        check("completed", record.get("completed"), True)
        check("failure", record.get("failure"), "")
        check("steps", record.get("steps"), self.steps)
        check("timestep", record.get("timestep_s"), self.timestep_s)
        check("sample period", record.get("sample_period_s"), _SAMPLE_PERIOD_S)
        duration = record.get("duration_s")
        if not isinstance(duration, (int, float)) or abs(float(duration) - self.duration_s) > 1e-9:
            refusals.append("duration")
        return tuple(refusals)

    def _factor_value(self, factor_id: str) -> float:
        return _FACTORS[factor_id].nominal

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
        check("required capabilities", tuple(request.required_capabilities), self.capabilities)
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


class ExperimentSquatProfile(PinnedSquatProfile):
    """A fixed-model configuration. The exact assignments enter the supervisor digest."""

    factors: tuple[tuple[str, float], ...]

    def _factor_value(self, factor_id: str) -> float:
        return dict(self.factors)[factor_id]

    def native_record_refusals(
        self, record: dict[str, Any], request: WorkerRequest
    ) -> tuple[str, ...]:
        errors = super().native_record_refusals(record, request)
        config = case.configuration_from_values(dict(self.factors))
        if record.get("configuration") != config.as_json_object():
            return (*errors, "configuration")
        return errors


def experiment_clock(config: case.SquatConfiguration) -> tuple[int, float]:
    """Predict exact step count for on-schedule transitions on the worker's clock.

    PhaseMachine uses a 1e-12 boundary allowance. The engine's final return check
    uses elapsed >= return_s without that allowance. Accumulate the binary64 clock
    step by step, never infer the budget from a worker result. A delayed transition
    that changes the end step remains outside this profile.
    """
    dt = config.timestep_s
    plan = movement.REPETITION
    durations = (
        plan.standing_s,
        config.descent_s,
        plan.bottom_pause_s,
        config.ascent_s,
        plan.return_s,
    )
    steps = 0
    current = 0.0
    for i, duration in enumerate(durations):
        start = current
        threshold = duration if i == len(durations) - 1 else duration - 1e-12
        while current - start < threshold:
            steps += 1
            current += dt
    if steps // round(_SAMPLE_PERIOD_S / dt) + 1 != 551:
        raise ValueError("Changed duration requires a different native output descriptor.")
    return steps, current


def pin_experiment_configuration(
    profile: PinnedSquatProfile, values: dict[str, float]
) -> PinnedSquatProfile:
    """Keep the ADR-027 descriptor, 551 rows, adapter, assets and budgets unchanged."""
    config = case.configuration_from_values(values)
    if values == {key: domain.nominal for key, domain in _FACTORS.items()}:
        return profile
    steps, duration = experiment_clock(config)
    return ExperimentSquatProfile.model_validate(
        {
            **profile.model_dump(),
            "factors": tuple(sorted(values.items())),
            "timestep_s": config.timestep_s,
            "steps": steps,
            "duration_s": duration,
        }
    )


def build_protected_squat_profile(
    platform_tag: str,
    *,
    adapter_implementation_digest: str,
    engine_version: str,
    python_version: str,
    bootstrap_path: Path | None = None,
) -> PinnedSquatProfile:
    """Build the candidate profile for one measured worker environment and platform."""
    if platform_tag not in pins.ENVIRONMENT_SEMANTIC_DIGESTS:
        raise ValueError(f"no squat protected profile for platform {platform_tag!r}")
    bootstrap = (bootstrap_path or protected_squat_bootstrap_path()).resolve()
    if not bootstrap.is_file():
        raise ValueError("the protected bootstrap source file is absent")
    environment_id = pins.environment_id_for(platform_tag)
    return PinnedSquatProfile(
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
        # The inherited receipt fields are not consumed by the native path. They are set to
        # an explicit "no receipt trajectory" marker rather than a false scientific value.
        reference_trajectory_sha256=semantic_sha256(
            {"schema": "dynamisbench.protected-squat.no-receipt-trajectory/1"}
        ).hex,
        expected_final_angle_rad=0.0,
        expected_final_angular_velocity_rad_s=0.0,
        expected_energy_initial_j=0.0,
        expected_energy_final_j=0.0,
        gravity_m_s2=anth.GRAVITY_M_S2,
        duration_s=_DURATION_S,
        timestep_s=_FACTORS["f.squat.integration-timestep"].nominal,
        steps=_STEPS,
        bootstrap_relative_path=PROTECTED_SQUAT_BOOTSTRAP_RELATIVE_PATH,
        bootstrap_sha256=_sha256_file(bootstrap),
        worker_relative_path=PROTECTED_SQUAT_WORKER_RELATIVE_PATH,
        receipt_schema=PROTECTED_RECEIPT_SCHEMA,
        supervisor_record_schema=PROTECTED_SUPERVISOR_RECORD_SCHEMA,
        supervisor_record_name=PROTECTED_SUPERVISOR_RECORD_NAME,
        native_descriptor_id=SQUAT_DESCRIPTOR.descriptor_id,
        native_descriptor_version=SQUAT_DESCRIPTOR.descriptor_version,
        native_policy_sha256=semantic_sha256(SQUAT_POLICY).hex,
        native_record_schema=native.RECORD_SCHEMA,
        max_scratch_bytes=64 * 1024 * 1024,
        max_scratch_entries=256,
        max_memory_bytes=2 * 1024 * 1024 * 1024,
        max_cpu_seconds=120,
        max_wall_seconds=180.0,
        max_stdout_bytes=1024 * 1024,
        max_stderr_bytes=256 * 1024,
        max_processes=8 if platform_tag == "windows-x86-64" else 64,
        require_dedicated_scratch_linux=True,
        require_non_elevated_windows=True,
    )
