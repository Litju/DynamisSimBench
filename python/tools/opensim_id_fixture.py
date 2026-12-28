"""Generate or check the packaged RES-1007 OpenSim inverse-dynamics fixture assets.

Run from ``python/`` with the isolated OpenSim worker environment provisioned:

    uv run python tools/opensim_id_fixture.py --check
    uv run python tools/opensim_id_fixture.py --write

``--check`` fails (exit 1) when a packaged asset is not exactly the deterministic output of
the declared inverse-dynamics fixture renderer in the isolated worker environment, or when
its SHA-256 is not the reviewed pin in
``adapters/opensim/inverse_dynamics/contract.py``. ``--write`` rewrites the five assets and
prints their digests; updating the pins is a reviewed change made by hand, never by this
tool. The application runtime never imports OpenSim: generation runs in the worker
interpreter.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Final

from dynamisbench.adapters.opensim.inverse_dynamics import contract, fixture

__all__ = ["main"]

PYTHON_DIRECTORY: Final = Path(__file__).resolve().parents[1]
ASSET_DIRECTORY: Final = (
    PYTHON_DIRECTORY
    / "src"
    / "dynamisbench"
    / "adapters"
    / "opensim"
    / "inverse_dynamics"
    / "assets"
)
_EXPECTED_FILES: Final = {
    fixture.MODEL_FILE: contract.MODEL_ASSET_PATH,
    fixture.KINEMATICS_FILE: contract.KINEMATICS_ASSET_PATH,
    fixture.EXTERNAL_LOADS_FILE: contract.EXTERNAL_LOADS_ASSET_PATH,
    fixture.EXTERNAL_LOADS_XML_FILE: contract.EXTERNAL_LOADS_XML_ASSET_PATH,
    fixture.METADATA_FILE: contract.METADATA_ASSET_PATH,
}


class OpenSimInverseDynamicsFixtureToolError(RuntimeError):
    """The inverse-dynamics fixture assets could not be generated or checked."""


def worker_python() -> Path:
    configured = os.environ.get("DYNAMISBENCH_OPENSIM_PYTHON")
    candidate = (
        Path(configured)
        if configured
        else PYTHON_DIRECTORY
        / "worker-opensim"
        / ".venv"
        / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    if not candidate.is_file():
        raise OpenSimInverseDynamicsFixtureToolError(
            f"the isolated OpenSim worker environment is not provisioned at {candidate}; "
            "run `uv sync --frozen --project worker-opensim` in python/"
        )
    return candidate


def worker_environment(scratch: Path) -> dict[str, str]:
    environment = {"PYTHONHASHSEED": "0", "TMP": str(scratch), "TEMP": str(scratch)}
    for name in ("SYSTEMROOT", "WINDIR", "PATH", "HOME", "USERPROFILE", "LANG"):
        if name in os.environ:
            environment[name] = os.environ[name]
    return environment


def generate() -> dict[str, bytes]:
    """Run the worker's deterministic generator and return the five generated assets."""
    with tempfile.TemporaryDirectory(prefix="dynamisbench-opensim-id-fixture-") as scratch_text:
        scratch = Path(scratch_text)
        completed = subprocess.run(
            [
                str(worker_python()),
                "-I",
                "-m",
                "dynamisbench.adapters.opensim.inverse_dynamics.generate",
                str(scratch),
            ],
            cwd=scratch,
            env=worker_environment(scratch),
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        if completed.returncode != 0:
            raise OpenSimInverseDynamicsFixtureToolError(
                f"the OpenSim inverse-dynamics fixture generator failed: {completed.stderr[-2000:]}"
            )
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError as error:
            raise OpenSimInverseDynamicsFixtureToolError(
                "the OpenSim inverse-dynamics fixture generator did not emit one JSON object"
            ) from error
        listed = payload.get("assets")
        if not isinstance(listed, dict) or set(listed) != set(_EXPECTED_FILES):
            raise OpenSimInverseDynamicsFixtureToolError(
                "the generator did not report exactly five assets"
            )
        assets: dict[str, bytes] = {}
        for name in sorted(_EXPECTED_FILES):
            data = (scratch / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != listed[name]:
                raise OpenSimInverseDynamicsFixtureToolError(
                    f"the generated asset {name!r} changed after hashing"
                )
            assets[name] = data
    return assets


def check() -> list[str]:
    problems: list[str] = []
    fresh = generate()
    for name, package_path in _EXPECTED_FILES.items():
        path = ASSET_DIRECTORY / name
        if not path.is_file():
            problems.append(f"the packaged asset {name} is absent")
            continue
        packaged = path.read_bytes()
        digest = hashlib.sha256(packaged).hexdigest()
        if digest != contract.ASSET_SHA256[package_path]:
            problems.append(
                f"the packaged {name} digest {digest} is not the pinned "
                f"{contract.ASSET_SHA256[package_path]}"
            )
        if packaged != fresh[name]:
            problems.append(f"the packaged {name} is not the deterministic generator output")
    return problems


def write() -> dict[str, str]:
    fresh = generate()
    ASSET_DIRECTORY.mkdir(parents=True, exist_ok=True)
    digests: dict[str, str] = {}
    for name in sorted(_EXPECTED_FILES):
        path = ASSET_DIRECTORY / name
        path.write_bytes(fresh[name])
        digests[name] = hashlib.sha256(fresh[name]).hexdigest()
    return digests


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="verify the packaged assets")
    group.add_argument("--write", action="store_true", help="regenerate the packaged assets")
    arguments = parser.parse_args(argv)
    try:
        if arguments.write:
            digests = write()
            sys.stdout.write(json.dumps({"assets": digests}, indent=2, sort_keys=True) + "\n")
            stale = sorted(
                name
                for name, digest in digests.items()
                if digest != contract.ASSET_SHA256[_EXPECTED_FILES[name]]
            )
            if stale:
                sys.stderr.write(
                    "inverse-dynamics fixture assets changed: review them and pin the digests in "
                    "adapters/opensim/inverse_dynamics/contract.py\n"
                )
            return 0
        problems = check()
    except (OpenSimInverseDynamicsFixtureToolError, OSError, ValueError, KeyError) as error:
        sys.stderr.write(f"opensim_id_fixture: {error}\n")
        return 1
    sys.stdout.write(
        json.dumps({"asset_directory": str(ASSET_DIRECTORY), "problems": problems}, indent=2) + "\n"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
