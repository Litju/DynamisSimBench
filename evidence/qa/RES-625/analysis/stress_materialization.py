"""Controlled concurrent-materialization stress with a JSON audit receipt.

Every round builds a fresh workspace and starts ``threads`` publishers behind a barrier.
Any unexpected exception is recorded with its traceback; a failed round is not retried.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PYTHON_ROOT = REPOSITORY_ROOT / "python"
sys.path.insert(0, str(PYTHON_ROOT))

from tests.materialization.conftest import build_reference_bundle  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--receipt", type=Path, required=True)
    options = parser.parse_args()

    started_at = datetime.now(UTC).isoformat()
    started = time.perf_counter()
    failures: list[dict[str, Any]] = []
    total_materializations = options.iterations * options.threads
    materializations_attempted = 0
    materializations_completed = 0
    rounds_completed = 0
    digests: set[str] = set()

    for iteration in range(1, options.iterations + 1):
        with tempfile.TemporaryDirectory(prefix="dynamisbench-res625-stress-") as root:
            bundle = build_reference_bundle(Path(root))
            barrier = threading.Barrier(options.threads)

            def materialize(index: int) -> tuple[str, str]:
                barrier.wait(timeout=30)
                try:
                    result = bundle.materialize()
                except BaseException as error:  # noqa: BLE001 - record every failure
                    failures.append(
                        {
                            "iteration": iteration,
                            "thread": index,
                            "error": repr(error),
                            "traceback": traceback.format_exc(),
                        }
                    )
                    return ("error", "")
                return ("ok", result.manifest_digest.hex)

            with ThreadPoolExecutor(max_workers=options.threads) as executor:
                outcomes = list(executor.map(materialize, range(options.threads)))
            rounds_completed = iteration
            for status, digest in outcomes:
                materializations_attempted += 1
                if status == "ok":
                    materializations_completed += 1
                    digests.add(digest)
            if iteration % 25 == 0:
                print(
                    f"completed {iteration}/{options.iterations} rounds, "
                    f"failures={len(failures)}",
                    flush=True,
                )
            if failures:
                break

    elapsed = time.perf_counter() - started
    passed = (
        not failures
        and rounds_completed == options.iterations
        and materializations_completed == total_materializations
        and len(digests) == 1
    )
    receipt = {
        "schema": "dynamisbench.qa.res625-materialization-stress/1",
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
        "iterations_requested": options.iterations,
        "rounds_completed": rounds_completed,
        "threads": options.threads,
        "total_materializations_requested": total_materializations,
        "materializations_attempted": materializations_attempted,
        "materializations_completed": materializations_completed,
        "failures": failures,
        "failure_count": len(failures),
        "distinct_manifest_digests": sorted(digests),
        "elapsed_s": round(elapsed, 3),
        "result": "PASS" if passed else "FAIL",
    }
    options.receipt.parent.mkdir(parents=True, exist_ok=True)
    options.receipt.write_bytes((json.dumps(receipt, indent=2) + "\n").encode("utf-8"))
    print(
        f"result={receipt['result']} rounds={rounds_completed}/{options.iterations} "
        f"threads={options.threads} completed={materializations_completed}/"
        f"{total_materializations} failures={len(failures)} distinct_digests={len(digests)} "
        f"elapsed={elapsed:.1f}s"
    )
    print(f"receipt: {options.receipt}")
    return 0 if receipt["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
