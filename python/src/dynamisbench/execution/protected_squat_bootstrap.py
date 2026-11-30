"""The protected bootstrap for the candidate squat native producer.

This is a separate pinned bootstrap, not a modification of the accepted reference bootstrap.
It reuses that file's verified helpers and adds only what a native producer needs: the
scratch/input-view environment facts and a config-selected worker module. The sandbox config
is still verified against the digest passed on the command line before any value is read, the
bootstrap verifies its own bytes, and the runtime source closure is measured before and after
the attempt.

The reference bootstrap and the squat bootstrap are distinct profile entries. A change to
this file changes the squat profile digest and requires a new qualification; the accepted
reference identity and its 13-file production pin are untouched.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from pathlib import Path
from typing import Any


def _load_reference_bootstrap() -> Any:
    """Load the accepted reference bootstrap helpers from the measured source tree."""
    path = Path(__file__).with_name("protected_bootstrap.py")
    spec = importlib.util.spec_from_file_location("_dynamisbench_protected_bootstrap", path)
    if spec is None or spec.loader is None:
        raise ValueError("the accepted protected bootstrap helpers are unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    # ``-I`` implies ``-E``, so the supervisor's PYTHONDONTWRITEBYTECODE is not read by
    # the interpreter. Loading the reference bootstrap helpers before the sandbox would
    # otherwise write a __pycache__ entry into the measured snapshot and trip the
    # post-exit bytecode refusal. Set the interpreter flag before any source-module load.
    sys.dont_write_bytecode = True
    base = _load_reference_bootstrap()
    arguments = sys.argv if argv is None else argv
    if not getattr(sys.flags, "no_site", 0) or not getattr(sys.flags, "isolated", 0):
        return base._fail("the protected bootstrap requires an isolated -I -S interpreter")
    if len(arguments) != 3:
        return base._fail("the protected bootstrap requires the config and bootstrap digests")
    config_sha256, bootstrap_sha256 = arguments[1], arguments[2]
    try:
        actual_bootstrap = base._sha256_file(
            Path(__file__).resolve(), limit=base.MAX_BOOTSTRAP_BYTES
        )
        if actual_bootstrap != bootstrap_sha256:
            raise ValueError("the protected squat bootstrap is not the pinned bytes")
        config = base._read_config(config_sha256)
        scratch = Path(config["scratch"])
        inputs = Path(config["inputs"])
        environment_keys = base._sanitize_environment(scratch)
        os.environ["DYNAMISBENCH_PROTECTED_CONFIG_SHA256"] = config_sha256
        os.environ["DYNAMISBENCH_PROTECTED_BOOTSTRAP_SHA256"] = bootstrap_sha256
        os.environ["DYNAMISBENCH_PROTECTED_PROFILE_SHA256"] = str(config["profile_sha256"])
        os.environ["DYNAMISBENCH_PROTECTED_SCRATCH"] = str(scratch)
        os.environ["DYNAMISBENCH_PROTECTED_INPUTS"] = str(inputs)
        abi, seccomp = base._apply_limits_and_sandbox(config)
        base._write_ready(
            scratch,
            config=config,
            abi=abi,
            seccomp=seccomp,
            environment_keys=environment_keys,
            config_sha256=config_sha256,
            bootstrap_sha256=bootstrap_sha256,
        )
        base._prepare_sys_path(config)
        sys.argv = [sys.argv[0]]
        worker_module_name = str(
            config.get("worker_module", "dynamisbench.adapters.mujoco.squat.protected_worker")
        )
        worker_module = importlib.import_module(worker_module_name)
        worker_main = getattr(worker_module, "main", None)
        if not callable(worker_main):
            raise ValueError("the pinned worker module has no entry point")
        result = worker_main()
        return result if isinstance(result, int) else 0
    except BaseException as error:  # noqa: BLE001 - never claim a response before the worker
        return base._fail(f"{type(error).__name__}: {error}")


if __name__ == "__main__":
    raise SystemExit(main())
