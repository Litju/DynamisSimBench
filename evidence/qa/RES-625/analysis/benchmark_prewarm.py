"""Run a bounded pytest command while sampling its process-tree working set on Windows.

The script records the peak aggregate process-tree RSS and process count, writes the raw
pytest output, and fails if the predeclared RSS cap is exceeded. It does not modify any
repository-default test scheduling; the caller supplies the opt-in environment explicitly.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
PYTHON_ROOT = REPOSITORY_ROOT / "python"
_TH32CS_SNAPPROCESS = 0x00000002
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PROCESS_VM_READ = 0x0010


if os.name == "nt":

    class _ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32),
            ("cntUsage", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_uint32),
            ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", ctypes.c_uint32),
            ("szExeFile", ctypes.c_char * 260),
        ]

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_uint32),
            ("PageFaultCount", ctypes.c_uint32),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]


def _windows_processes() -> dict[int, tuple[int, str]]:
    kernel32: Any = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    create_snapshot = kernel32.CreateToolhelp32Snapshot
    create_snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    create_snapshot.restype = ctypes.c_void_p
    process_first = kernel32.Process32First
    process_first.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry)]
    process_first.restype = ctypes.c_int
    process_next = kernel32.Process32Next
    process_next.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ProcessEntry)]
    process_next.restype = ctypes.c_int
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [ctypes.c_void_p]
    close_handle.restype = ctypes.c_int
    snapshot = create_snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snapshot:
        return {}
    processes: dict[int, tuple[int, str]] = {}
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        present = process_first(snapshot, ctypes.byref(entry))
        while present:
            processes[int(entry.th32ProcessID)] = (
                int(entry.th32ParentProcessID),
                entry.szExeFile.decode("ascii", errors="replace"),
            )
            present = process_next(snapshot, ctypes.byref(entry))
    finally:
        close_handle(snapshot)
    return processes


def _windows_rss(pid: int) -> int:
    kernel32: Any = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    open_process = kernel32.OpenProcess
    open_process.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    open_process.restype = ctypes.c_void_p
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [ctypes.c_void_p]
    close_handle.restype = ctypes.c_int
    psapi: Any = ctypes.WinDLL("psapi", use_last_error=True)  # type: ignore[attr-defined]
    get_memory = psapi.GetProcessMemoryInfo
    get_memory.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_ProcessMemoryCounters),
        ctypes.c_uint32,
    ]
    get_memory.restype = ctypes.c_int
    handle = open_process(_PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_VM_READ, 0, pid)
    if not handle:
        return 0
    try:
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if not get_memory(handle, ctypes.byref(counters), counters.cb):
            return 0
        return int(counters.WorkingSetSize)
    finally:
        close_handle(handle)


def _linux_processes() -> dict[int, tuple[int, str]]:
    processes: dict[int, tuple[int, str]] = {}
    proc = Path("/proc")
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="ascii", errors="replace")
            close = stat.rfind(")")
            fields = stat[close + 2 :].split()
            ppid = int(fields[1])
        except (OSError, IndexError, ValueError):
            continue
        processes[int(entry.name)] = (ppid, "")
    return processes


def _linux_rss(pid: int) -> int:
    try:
        for line in Path(f"/proc/{pid}/status").read_text(encoding="ascii").splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    except OSError:
        return 0
    return 0


def _sample_tree(root_pid: int) -> tuple[int, int]:
    processes = _windows_processes() if os.name == "nt" else _linux_processes()
    children: dict[int, list[int]] = {}
    for pid, (ppid, _name) in processes.items():
        children.setdefault(ppid, []).append(pid)
    tree: list[int] = []
    pending = [root_pid]
    while pending:
        current = pending.pop()
        if current in processes:
            tree.append(current)
            pending.extend(children.get(current, []))
    rss = sum((_windows_rss(pid) if os.name == "nt" else _linux_rss(pid)) for pid in tree)
    return rss, len(tree)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--prewarm", type=int, default=4)
    parser.add_argument("--interval", type=float, default=0.2)
    parser.add_argument("--cap-mib", type=float, default=2048.0)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--raw-log", type=Path, required=True)
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    pytest_args = list(options.pytest_args)
    if pytest_args and pytest_args[0] == "--":
        pytest_args = pytest_args[1:]
    if not pytest_args:
        parser.error("provide pytest arguments after --")
    if os.name != "nt":
        parser.error("process-tree benchmark receipt is implemented for Windows hosts")

    env = os.environ.copy()
    env["DYNAMISBENCH_REQUIRE_MUJOCO"] = "1"
    env["DYNAMISBENCH_QA_SQUAT_PARALLEL"] = str(options.prewarm)
    command = [sys.executable, "-m", "pytest", *pytest_args]
    receipt_path = options.receipt.resolve()
    raw_path = options.raw_log.resolve()
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    cap_bytes = int(options.cap_mib * 1024 * 1024)
    started_at = datetime.now(UTC).isoformat()
    started = time.perf_counter()
    peak_rss = 0
    peak_processes = 0
    samples = 0
    with raw_path.open("w", encoding="utf-8", newline="\n") as raw_handle:
        process = subprocess.Popen(
            command,
            cwd=PYTHON_ROOT,
            env=env,
            stdout=raw_handle,
            stderr=subprocess.STDOUT,
            text=True,
        )
        while process.poll() is None:
            rss, count = _sample_tree(process.pid)
            peak_rss = max(peak_rss, rss)
            peak_processes = max(peak_processes, count)
            samples += 1
            time.sleep(options.interval)
        process.wait()
    elapsed = time.perf_counter() - started
    raw_text = raw_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    raw_path.write_bytes(raw_text.encode("utf-8"))
    tail = "\n".join([line for line in raw_text.splitlines() if line.strip()][-3:])
    cap_exceeded = peak_rss > cap_bytes
    receipt = {
        "schema": "dynamisbench.qa.res625-prewarm-benchmark/1",
        "label": options.label,
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
        "command": [
            "<python>" if item == sys.executable else item.replace(str(REPOSITORY_ROOT), "<repo>")
            for item in command
        ],
        "cwd": "python",
        "environment": {
            "DYNAMISBENCH_REQUIRE_MUJOCO": env["DYNAMISBENCH_REQUIRE_MUJOCO"],
            "DYNAMISBENCH_QA_SQUAT_PARALLEL": env["DYNAMISBENCH_QA_SQUAT_PARALLEL"],
        },
        "pytest_args": pytest_args,
        "sample_interval_s": options.interval,
        "samples": samples,
        "peak_tree_rss_bytes": peak_rss,
        "peak_tree_rss_mib": round(peak_rss / (1024 * 1024), 2),
        "peak_tree_process_count": peak_processes,
        "rss_cap_bytes": cap_bytes,
        "rss_cap_mib": options.cap_mib,
        "rss_cap_exceeded": cap_exceeded,
        "elapsed_s": round(elapsed, 3),
        "exit_code": process.returncode,
        "raw_log": str(raw_path.relative_to(REPOSITORY_ROOT)).replace("\\", "/"),
        "raw_log_sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
        "summary_tail": tail,
    }
    receipt_path.write_bytes((json.dumps(receipt, indent=2) + "\n").encode("utf-8"))
    print(
        f"exit={process.returncode} elapsed={elapsed:.1f}s "
        f"peak_rss={receipt['peak_tree_rss_mib']}MiB cap={options.cap_mib}MiB "
        f"peak_processes={peak_processes} cap_exceeded={cap_exceeded}"
    )
    print(f"receipt: {receipt_path}")
    return 0 if process.returncode == 0 and not cap_exceeded else 1


if __name__ == "__main__":
    raise SystemExit(main())
