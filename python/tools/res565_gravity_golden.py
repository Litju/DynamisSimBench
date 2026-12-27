"""Reproduce the RES-565 corrected gravity metadata golden vector, or check it.

The canonical definitions in :mod:`dynamisbench.adapters.mujoco.reference_case` are the
authority source. This tool recomputes the gravity quantity metadata, canonical JSON bytes,
semantic digests, version pins and unchanged physical constants so the committed golden
vector can be reproduced outside the test suite.

Run from ``python/``:

    uv run python tools/res565_gravity_golden.py
    uv run python tools/res565_gravity_golden.py --check <golden-json>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Final

from dynamisbench.adapters.mujoco import reference_case

__all__ = ["main"]

SCHEMA: Final = "dynamisbench.res565.gravity-metadata-golden/1"


def build_document() -> dict[str, Any]:
    """Return the reproducibly generated RES-565 golden vector."""
    document = reference_case.gravity_metadata_golden_vector()
    if document.get("schema") != SCHEMA:
        raise RuntimeError("the RES-565 gravity golden vector has an unexpected schema")
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--check", type=Path, default=None)
    arguments = parser.parse_args(argv)
    document = build_document()
    encoded = json.dumps(document, indent=2, sort_keys=True) + "\n"
    if arguments.check is not None:
        committed = json.loads(arguments.check.read_text(encoding="utf-8"))
        if committed != document:
            sys.stderr.write(
                "the committed RES-565 gravity golden vector does not reproduce from the "
                "canonical definitions\n"
            )
            return 1
        return 0
    if arguments.output is not None:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(encoded, encoding="utf-8")
    else:
        sys.stdout.write(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
