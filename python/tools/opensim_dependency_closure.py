"""Check or regenerate the reviewed dependency closure of the OpenSim worker environment.

    uv run python tools/opensim_dependency_closure.py --check
    uv run python tools/opensim_dependency_closure.py --write

The closure is read from ``python/worker-opensim/uv.lock`` (the locked installation the
worker environment is synced from), never from an ad-hoc list. ``--write`` rewrites
``LOCKFILE_SHA256`` and ``APPROVED_DEPENDENCIES`` in
:mod:`dynamisbench.adapters.opensim.dependencies`; a changed lock is a reviewed environment
change.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tomllib
from pathlib import Path
from typing import Final

from dynamisbench.adapters.opensim import dependencies

PYTHON_DIRECTORY: Final = Path(__file__).resolve().parents[1]
LOCKFILE: Final = PYTHON_DIRECTORY / "worker-opensim" / "uv.lock"
DEPENDENCIES_PATH: Final = (
    PYTHON_DIRECTORY / "src" / "dynamisbench" / "adapters" / "opensim" / "dependencies.py"
)
_VIRTUAL_PROJECTS: Final = frozenset({"dynamisbench-opensim-environment"})


def lock_closure() -> tuple[str, tuple[tuple[str, str], ...]]:
    raw = LOCKFILE.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    parsed = tomllib.loads(raw.decode("utf-8"))
    packages = sorted(
        (entry["name"], entry["version"])
        for entry in parsed["package"]
        if entry["name"] not in _VIRTUAL_PROJECTS
    )
    return digest, tuple(packages)


def check() -> list[str]:
    digest, packages = lock_closure()
    problems: list[str] = []
    if digest != dependencies.LOCKFILE_SHA256:
        problems.append(
            f"LOCKFILE_SHA256 {dependencies.LOCKFILE_SHA256} is not the lockfile digest {digest}"
        )
    if packages != dependencies.APPROVED_DEPENDENCIES:
        problems.append("APPROVED_DEPENDENCIES is not the lockfile package closure")
    return problems


def write() -> dict[str, object]:
    digest, packages = lock_closure()
    text = DEPENDENCIES_PATH.read_text(encoding="utf-8")
    text = re.sub(
        r'(LOCKFILE_SHA256: Final = ")[0-9a-f]{64}(")',
        rf"\g<1>{digest}\g<2>",
        text,
    )
    lines = "\n".join(f'    ("{name}", "{version}"),' for name, version in packages)
    text = re.sub(
        r"(APPROVED_DEPENDENCIES: Final\[tuple\[tuple\[str, str\], \.\.\.\]\] = \(\n).*?(\n\))",
        rf"\g<1>{lines}\g<2>",
        text,
        flags=re.DOTALL,
    )
    DEPENDENCIES_PATH.write_text(text, encoding="utf-8", newline="\n")
    return {"lockfile_sha256": digest, "packages": [list(item) for item in packages]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--write", action="store_true")
    arguments = parser.parse_args(argv)
    if arguments.write:
        print(json.dumps(write(), indent=2, sort_keys=True))
        return 0
    problems = check()
    print(json.dumps({"problems": problems}, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
