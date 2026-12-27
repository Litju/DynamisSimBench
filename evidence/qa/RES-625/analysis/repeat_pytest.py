"""Repeat one focused pytest command and retain raw logs plus a JSON audit receipt.

Each attempt is executed unchanged; failures are reported, never retried away.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
import xml.etree.ElementTree as ElementTree
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PYTHON_ROOT = REPOSITORY_ROOT / "python"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _junit_counts(path: Path) -> dict[str, int]:
    root = ElementTree.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    totals = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for suite in suites:
        for key in totals:
            totals[key] += int(suite.attrib.get(key, "0"))
    totals["passed"] = totals["tests"] - totals["failures"] - totals["errors"] - totals["skipped"]
    return totals


def _summary_tail(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join(lines[-3:])


def _redacted_command(command: list[str]) -> list[str]:
    redacted: list[str] = []
    for item in command:
        if item == sys.executable:
            redacted.append("<python>")
        else:
            redacted.append(item.replace(str(REPOSITORY_ROOT), "<repo>"))
    return redacted


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--outdir", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    pytest_args = list(options.pytest_args)
    if pytest_args and pytest_args[0] == "--":
        pytest_args = pytest_args[1:]
    if not pytest_args:
        parser.error("provide pytest arguments after --")

    outdir = options.outdir.resolve()
    rawdir = outdir / "raw"
    xmldir = outdir / "xml"
    rawdir.mkdir(parents=True, exist_ok=True)
    xmldir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.setdefault("DYNAMISBENCH_REQUIRE_MUJOCO", "1")
    started_at = datetime.now(UTC).isoformat()
    attempts: list[dict[str, Any]] = []
    totals = {"tests": 0, "passed": 0, "failures": 0, "errors": 0, "skipped": 0}
    for attempt in range(1, options.runs + 1):
        xml_path = xmldir / f"{options.label}-r{attempt}.xml"
        log_path = rawdir / f"{options.label}-r{attempt}.txt"
        command = [
            sys.executable,
            "-m",
            "pytest",
            *pytest_args,
            f"--junitxml={xml_path}",
        ]
        started = time.perf_counter()
        timed_out = False
        try:
            completed = subprocess.run(
                command,
                cwd=PYTHON_ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=options.timeout,
                check=False,
            )
            combined = completed.stdout + completed.stderr
            exit_code = completed.returncode
        except subprocess.TimeoutExpired as error:
            timed_out = True
            exit_code = 124
            stdout = error.stdout.decode() if isinstance(error.stdout, bytes) else (error.stdout or "")
            stderr = error.stderr.decode() if isinstance(error.stderr, bytes) else (error.stderr or "")
            combined = stdout + stderr + "\nTIMEOUT\n"
        elapsed = time.perf_counter() - started
        log_bytes = combined.replace("\r\n", "\n").encode("utf-8")
        log_path.write_bytes(log_bytes)
        counts: dict[str, int] | None = None
        if xml_path.is_file():
            xml_text = xml_path.read_text(encoding="utf-8")
            xml_path.write_bytes(
                xml_text.replace(str(REPOSITORY_ROOT), "<repo>")
                .replace("\r\n", "\n")
                .encode("utf-8")
            )
            counts = _junit_counts(xml_path)
            for key in totals:
                totals[key] += counts[key]
        record = {
            "attempt": attempt,
            "command": _redacted_command(command),
            "exit_code": exit_code,
            "timed_out": timed_out,
            "elapsed_s": round(elapsed, 3),
            "counts": counts,
            "raw_log": str(log_path.relative_to(REPOSITORY_ROOT)).replace("\\", "/"),
            "raw_log_sha256": hashlib.sha256(log_bytes).hexdigest(),
            "xml": str(xml_path.relative_to(REPOSITORY_ROOT)).replace("\\", "/"),
            "summary_tail": _summary_tail(combined),
        }
        attempts.append(record)
        print(
            f"[{attempt}/{options.runs}] exit={exit_code} elapsed={elapsed:.1f}s "
            f"counts={counts}",
            flush=True,
        )
    failed_attempts = [
        item
        for item in attempts
        if item["exit_code"] != 0 or item["timed_out"] or (item["counts"] or {}).get("failures")
    ]
    receipt = {
        "schema": "dynamisbench.qa.res625-pytest-stress/1",
        "label": options.label,
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "cwd": "python",
        "environment": {
            name: env[name]
            for name in (
                "DYNAMISBENCH_REQUIRE_MUJOCO",
                "DYNAMISBENCH_QA_SQUAT_PARALLEL",
                "PYTEST_XDIST_WORKER_COUNT",
            )
            if name in env
        },
        "pytest_args": pytest_args,
        "runs_requested": options.runs,
        "runs_completed": len(attempts),
        "runs_passed": options.runs - len(failed_attempts),
        "runs_failed": len(failed_attempts),
        "totals": totals,
        "attempts": attempts,
    }
    receipt_path = outdir / f"{options.label}.receipt.json"
    receipt_path.write_bytes((json.dumps(receipt, indent=2) + "\n").encode("utf-8"))
    print(f"receipt: {receipt_path}")
    print(
        f"runs: {receipt['runs_passed']}/{options.runs} passed; totals: {totals}"
    )
    return 0 if not failed_attempts else 1


if __name__ == "__main__":
    raise SystemExit(main())
