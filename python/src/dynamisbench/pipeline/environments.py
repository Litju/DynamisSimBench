"""Selecting the worker environment a run executes in.

Worker programs are the interpreters of the isolated, locked scientific environments
(``python/worker-mujoco`` and ``python/worker-opensim``), found at their fixed locations in
the repository layout or at the locations the composition root is configured with. They are
never found through ``PATH``. Each environment is asked for its implementation identity
through its worker's ``--identity`` qualification interface, and the worker environment
manifest preflight admits carries that exact digest.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import dynamisbench
from dynamisbench.execution.environment import WorkerCommand, WorkerEnvironmentManifest
from dynamisbench.execution.protected_squat_profile import measure_squat_worker_identity
from dynamisbench.pipeline import (
    opensim,
    opensim_inverse_dynamics,
    opensim_musculoskeletal,
    opensim_optimal_control,
    squat,
)
from dynamisbench.planning.authority import ResolvedEnvironmentRef

__all__ = [
    "EnvironmentSelection",
    "WorkerEnvironments",
    "default_opensim_inverse_dynamics_worker_program",
    "default_opensim_musculoskeletal_worker_program",
    "default_opensim_optimal_control_worker_program",
    "default_opensim_worker_program",
    "default_worker_program",
]


def _python_root() -> Path:
    return Path(dynamisbench.__file__).resolve().parents[2]


def default_worker_program() -> Path:
    """``python/worker-mujoco/.venv`` interpreter of this repository checkout."""
    venv = _python_root() / "worker-mujoco" / ".venv"
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def default_opensim_worker_program() -> Path:
    """``python/worker-opensim/.venv`` interpreter of this repository checkout."""
    venv = _python_root() / "worker-opensim" / ".venv"
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def default_opensim_inverse_dynamics_worker_program() -> Path:
    """The inverse-dynamics realization uses the same isolated worker-opensim environment."""
    return default_opensim_worker_program()


def default_opensim_musculoskeletal_worker_program() -> Path:
    """The musculoskeletal realization uses the same isolated worker-opensim environment."""
    return default_opensim_worker_program()


def default_opensim_optimal_control_worker_program() -> Path:
    """The optimal-control realization uses the same isolated worker-opensim environment."""
    return default_opensim_worker_program()


@dataclass(frozen=True, slots=True)
class EnvironmentSelection:
    """A probed environment: the admitted manifest and the identity the worker reported."""

    manifest: WorkerEnvironmentManifest
    identity: dict[str, Any]


class WorkerEnvironments:
    """Probe and remember worker identities for one application session."""

    def __init__(self, program: Path | None = None, opensim_program: Path | None = None) -> None:
        selected = program if program is not None else default_worker_program()
        selected_opensim = (
            opensim_program if opensim_program is not None else default_opensim_worker_program()
        )
        self._programs: dict[str, Path] = {
            squat.ADAPTER_ID: Path(os.path.abspath(selected)),
            opensim.ADAPTER_ID: Path(os.path.abspath(selected_opensim)),
            opensim_inverse_dynamics.ADAPTER_ID: Path(os.path.abspath(selected_opensim)),
            opensim_musculoskeletal.ADAPTER_ID: Path(os.path.abspath(selected_opensim)),
            opensim_optimal_control.ADAPTER_ID: Path(os.path.abspath(selected_opensim)),
        }
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, str, float], EnvironmentSelection] = {}

    @property
    def program(self) -> Path:
        """The isolated MuJoCo worker interpreter (kept for existing callers)."""
        return self._programs[squat.ADAPTER_ID]

    @property
    def opensim_program(self) -> Path:
        """The isolated OpenSim worker interpreter."""
        return self._programs[opensim.ADAPTER_ID]

    @property
    def opensim_inverse_dynamics_program(self) -> Path:
        """The isolated OpenSim worker interpreter for the inverse-dynamics realization."""
        return self._programs[opensim_inverse_dynamics.ADAPTER_ID]

    @property
    def opensim_musculoskeletal_program(self) -> Path:
        """The isolated OpenSim worker interpreter for the musculoskeletal realization."""
        return self._programs[opensim_musculoskeletal.ADAPTER_ID]

    @property
    def opensim_optimal_control_program(self) -> Path:
        """The isolated OpenSim worker interpreter for the optimal-control realization."""
        return self._programs[opensim_optimal_control.ADAPTER_ID]

    def program_for(self, adapter_id: str) -> Path:
        try:
            return self._programs[adapter_id]
        except KeyError as error:
            raise ValueError(
                f"no isolated worker environment for adapter {adapter_id!r}"
            ) from error

    def available(self, adapter_id: str = squat.ADAPTER_ID) -> bool:
        try:
            return self.program_for(adapter_id).is_file()
        except ValueError:
            return False

    def select(
        self,
        environment: ResolvedEnvironmentRef,
        platform_tag: str,
        adapter_id: str = squat.ADAPTER_ID,
    ) -> EnvironmentSelection:
        """The admitted manifest for ``environment`` on ``platform_tag`` (probing if needed)."""
        del platform_tag
        program = self.program_for(adapter_id)
        try:
            stamp = program.stat().st_mtime
        except OSError:
            stamp = -1.0
        key = (adapter_id, str(environment.semantic_digest.hex), stamp)
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None:
            return cached
        if adapter_id == squat.ADAPTER_ID:
            identity = measure_squat_worker_identity(program)
            manifest = WorkerEnvironmentManifest(
                environment=environment,
                adapter=squat.adapter_identity(
                    str(identity["implementation_digest"]),
                    engine_version=str(identity["engine_version"]),
                ),
                command=WorkerCommand(program=str(program), arguments=squat.WORKER_ARGUMENTS),
                timeout_seconds=squat.TIMEOUT_SECONDS,
            )
        elif adapter_id == opensim.ADAPTER_ID:
            from dynamisbench.adapters.opensim.protected_profile import (
                measure_opensim_worker_identity,
            )

            identity = measure_opensim_worker_identity(program)
            manifest = WorkerEnvironmentManifest(
                environment=environment,
                adapter=opensim.adapter_identity(
                    str(identity["implementation_digest"]),
                    engine_version=str(identity["engine_version"]),
                ),
                command=WorkerCommand(program=str(program), arguments=opensim.WORKER_ARGUMENTS),
                timeout_seconds=opensim.TIMEOUT_SECONDS,
            )
        elif adapter_id == opensim_inverse_dynamics.ADAPTER_ID:
            from dynamisbench.adapters.opensim.inverse_dynamics.protected_profile import (
                measure_inverse_dynamics_worker_identity,
            )

            identity = measure_inverse_dynamics_worker_identity(program)
            manifest = WorkerEnvironmentManifest(
                environment=environment,
                adapter=opensim_inverse_dynamics.adapter_identity(
                    str(identity["implementation_digest"]),
                    engine_version=str(identity["engine_version"]),
                ),
                command=WorkerCommand(
                    program=str(program),
                    arguments=opensim_inverse_dynamics.WORKER_ARGUMENTS,
                ),
                timeout_seconds=opensim_inverse_dynamics.TIMEOUT_SECONDS,
            )
        elif adapter_id == opensim_musculoskeletal.ADAPTER_ID:
            from dynamisbench.adapters.opensim.musculoskeletal.protected_profile import (
                measure_musculoskeletal_worker_identity,
            )

            identity = measure_musculoskeletal_worker_identity(program)
            manifest = WorkerEnvironmentManifest(
                environment=environment,
                adapter=opensim_musculoskeletal.adapter_identity(
                    str(identity["implementation_digest"]),
                    engine_version=str(identity["engine_version"]),
                ),
                command=WorkerCommand(
                    program=str(program),
                    arguments=opensim_musculoskeletal.WORKER_ARGUMENTS,
                ),
                timeout_seconds=opensim_musculoskeletal.TIMEOUT_SECONDS,
            )
        elif adapter_id == opensim_optimal_control.ADAPTER_ID:
            from dynamisbench.adapters.opensim.optimal_control.protected_profile import (
                measure_optimal_control_worker_identity,
            )

            identity = measure_optimal_control_worker_identity(program)
            manifest = WorkerEnvironmentManifest(
                environment=environment,
                adapter=opensim_optimal_control.adapter_identity(
                    str(identity["implementation_digest"]),
                    engine_version=str(identity["engine_version"]),
                ),
                command=WorkerCommand(
                    program=str(program),
                    arguments=opensim_optimal_control.WORKER_ARGUMENTS,
                ),
                timeout_seconds=opensim_optimal_control.TIMEOUT_SECONDS,
            )
        else:
            raise ValueError(f"no identity probe for adapter {adapter_id!r}")
        selection = EnvironmentSelection(manifest=manifest, identity=identity)
        with self._lock:
            self._cache[key] = selection
        return selection
