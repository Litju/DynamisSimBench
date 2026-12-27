"""Selecting the worker environment a run executes in.

The worker program is the interpreter of the isolated, locked MuJoCo environment
(``python/worker-mujoco``), found at its fixed location in the repository layout or at the
location the composition root is configured with. It is never found through ``PATH``. The
environment is asked for its implementation identity through the worker's ``--identity``
qualification interface, and the worker environment manifest preflight admits carries that
exact digest.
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
from dynamisbench.pipeline import squat
from dynamisbench.planning.authority import ResolvedEnvironmentRef

__all__ = ["EnvironmentSelection", "WorkerEnvironments", "default_worker_program"]


def default_worker_program() -> Path:
    """``python/worker-mujoco/.venv`` interpreter of this repository checkout."""
    python_root = Path(dynamisbench.__file__).resolve().parents[2]
    venv = python_root / "worker-mujoco" / ".venv"
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


@dataclass(frozen=True, slots=True)
class EnvironmentSelection:
    """A probed environment: the admitted manifest and the identity the worker reported."""

    manifest: WorkerEnvironmentManifest
    identity: dict[str, Any]


class WorkerEnvironments:
    """Probe and remember worker identities for one application session."""

    def __init__(self, program: Path | None = None) -> None:
        selected = program if program is not None else default_worker_program()
        self._program = Path(os.path.abspath(selected))
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, str, float], EnvironmentSelection] = {}

    @property
    def program(self) -> Path:
        return self._program

    def available(self) -> bool:
        return self._program.is_file()

    def select(
        self, environment: ResolvedEnvironmentRef, platform_tag: str
    ) -> EnvironmentSelection:
        """The admitted manifest for ``environment`` on ``platform_tag`` (probing if needed)."""
        try:
            stamp = self._program.stat().st_mtime
        except OSError:
            stamp = -1.0
        key = (squat.ADAPTER_ID, str(environment.semantic_digest.hex), stamp)
        with self._lock:
            cached = self._cache.get(key)
        if cached is not None:
            return cached
        identity = measure_squat_worker_identity(self._program)
        manifest = WorkerEnvironmentManifest(
            environment=environment,
            adapter=squat.adapter_identity(
                str(identity["implementation_digest"]),
                engine_version=str(identity["engine_version"]),
            ),
            command=WorkerCommand(program=str(self._program), arguments=squat.WORKER_ARGUMENTS),
            timeout_seconds=squat.TIMEOUT_SECONDS,
        )
        selection = EnvironmentSelection(manifest=manifest, identity=identity)
        with self._lock:
            self._cache[key] = selection
        return selection
