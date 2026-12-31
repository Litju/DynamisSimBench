"""Deterministic offline asset generator for the RES-1009 musculoskeletal fixture.

Run only in the isolated OpenSim worker environment:

    python -I -m dynamisbench.adapters.opensim.musculoskeletal.generate <directory>

Writes the muscle-actuated planar-leg model, synchronized kinematics, external-load table,
ExternalLoads XML and subject metadata into ``<directory>`` and prints their raw-byte SHA-256
digests as one JSON object. This module imports ``engine`` (which imports OpenSim), never the
engine itself.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from dynamisbench.adapters.opensim.musculoskeletal import engine

__all__ = ["main"]


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        sys.stderr.write(
            "usage: python -I -m dynamisbench.adapters.opensim.musculoskeletal.generate <dir>\n"
        )
        return 2
    directory = Path(arguments[0])
    directory.mkdir(parents=True, exist_ok=True)
    assets = engine.generate_assets(directory)
    digests = {}
    for name, content in sorted(assets.items()):
        (directory / name).write_bytes(content)
        digests[name] = hashlib.sha256(content).hexdigest()
    sys.stdout.write(json.dumps({"assets": digests}, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
