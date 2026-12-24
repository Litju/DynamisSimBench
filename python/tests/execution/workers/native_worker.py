#!/usr/bin/env python
"""Test-only worker that hands the supervisor a prepared native set.

The set is prepared by the test outside worker scratch, copied into ``native/`` exactly as
a real adapter would write it, and then the control worker returns one valid protocol
response. This exercises the supervisor caller and seal gate, not a scientific engine.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 2:
        sys.stderr.write("native worker: no prepared native set\n")
        return 2
    source = Path(sys.argv[1])
    if not source.is_dir():
        sys.stderr.write("native worker: prepared native set is missing\n")
        return 2
    shutil.copytree(source, Path.cwd() / "native")
    if len(sys.argv) > 2 and sys.argv[2] == "fail":
        return 1
    from control_worker import main as control_main

    return control_main()


if __name__ == "__main__":
    raise SystemExit(main())
