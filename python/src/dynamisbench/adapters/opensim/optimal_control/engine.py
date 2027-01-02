"""Engine-facing OpenSim 4.6 Moco optimal-control module for RES-1010.

This is the only module in the optimal-control adapter that imports OpenSim. It is
imported only by the isolated worker (and by the offline fixture generator running in the
same isolated worker environment), never by the application runtime (ADR-001, ADR-018).

It validates the materialized swing-leg model XML, tracking reference table and problem
statement; solves the declared N/4, N/2, N Hermite-Simpson mesh ladder with real
MocoStudy/MocoCasADiSolver/IPOPT using a fresh cold start at every level; redirects the
native stdout fd during solves and parses IPOPT progress; maps unsuccessful IPOPT
outcomes to the closed vocabulary; evaluates the predeclared gates against the
independent pure-Python multiple-shooting Pontryagin oracle, independent RK4
re-integration and independent objective quadrature; and returns the complete native
trajectory only after every gate passes.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import math
import os
import re
import shutil
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

# OpenSim's Linux package __init__ prepends its bundled folder to PATH and LD_LIBRARY_PATH;
# sanitized protected-worker environments omit PATH, so seed a bounded default first.
os.environ.setdefault(
    "PATH",
    r"C:\Windows\System32" if os.name == "nt" else "/usr/local/bin:/usr/bin:/bin",
)
# Pin numeric-library thread pools before NumPy/OpenSim load; the protected Linux route
# bounds processes/threads and OpenBLAS/MKL otherwise size pools from host CPUs.
for _thread_variable in (
    "OMP_NUM_THREADS",
    "OMP_THREAD_LIMIT",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "BLIS_NUM_THREADS",
):
    os.environ.setdefault(_thread_variable, "1")
del _thread_variable

_PLUGIN_HINT: Final = "casadi_nlpsol_ipopt"


def _opensim_package_directory() -> Path:
    """Locate the installed opensim package directory without importing it."""
    try:
        spec = importlib.util.find_spec("opensim")
    except (ImportError, ValueError) as error:
        raise RuntimeError("the opensim package cannot be located") from error
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError("the opensim package is not installed")
    return Path(next(iter(spec.submodule_search_locations))).resolve()


_PACKAGE_DIRECTORY = _opensim_package_directory()
# Linux manylinux wheels may place bundled shared libraries in a sibling `opensim.libs`
# directory; include both directories in native loader search paths before importing.
_LIBRARY_DIRECTORIES = tuple(
    directory
    for directory in (_PACKAGE_DIRECTORY, _PACKAGE_DIRECTORY.parent / "opensim.libs")
    if directory.is_dir()
)
_LOADER_DIRECTORIES = os.pathsep.join(str(directory) for directory in _LIBRARY_DIRECTORIES)
os.environ["PATH"] = _LOADER_DIRECTORIES + os.pathsep + os.environ.get("PATH", "")
if os.name != "nt":
    existing_library_path = os.environ.get("LD_LIBRARY_PATH", "")
    os.environ["LD_LIBRARY_PATH"] = _LOADER_DIRECTORIES + (
        os.pathsep + existing_library_path if existing_library_path else ""
    )
    # CasADi resolves its plugin libraries from CASADIPATH on Linux; include the wheel's
    # bundled library directories ahead of any inherited value without changing the protocol.
    existing_casadi_path = os.environ.get("CASADIPATH", "")
    os.environ["CASADIPATH"] = _LOADER_DIRECTORIES + (
        os.pathsep + existing_casadi_path if existing_casadi_path else ""
    )

import opensim as osim  # noqa: E402

from dynamisbench.adapters.opensim.optimal_control import (  # noqa: E402
    analytic,
    contract,
    fixture,
    model_subset,
    model_xml,
    motion,
    native_descriptors,
)
from dynamisbench.identity import canonical_semantic_bytes  # noqa: E402

osim.Logger.setLevel(osim.Logger.Level_Off)

__all__ = [
    "EngineResult",
    "SolverFailure",
    "generate_assets",
    "opensim_version",
    "run_optimal_control",
]

_IPOPT_ROW: Final = re.compile(r"^\s*(\d+)r?\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s")
_SOLVER_BANNER: Final = re.compile(
    r"^This is Ipopt version ([^\s,]+), running with linear solver MUMPS ([^\s]+)\.$"
)
_MAX_CAPTURE_LINES: Final = 20000
_MAX_CAPTURE_BYTES: Final = 4 * 1024 * 1024
_PROGRESS_KEYS: Final = (
    "inf_du",
    "inf_pr",
    "iteration",
    "level",
    "levels",
    "max_iterations",
    "mesh_intervals",
    "objective",
)


@dataclass(frozen=True, slots=True)
class EngineResult:
    """The bounded native result of one successful optimal-control execution."""

    columns: Mapping[str, tuple[float, ...]]
    rows: int
    task: int
    task_name: str
    task_statement: str
    control_bound: float
    mesh_intervals: int
    max_iterations: int
    levels: tuple[dict[str, Any], ...]
    gates: tuple[dict[str, Any], ...]
    summary: Mapping[str, float]
    oracle: Mapping[str, Any]
    control_comparison: tuple[dict[str, Any], ...]
    methods: Mapping[str, Any]
    solver: Mapping[str, Any]
    initial_guess: Mapping[str, Any]
    model_sha256: str
    reference_sha256: str
    problem_sha256: str
    sample_spacing_s: float
    progress_mode: str


class SolverFailure(contract.OpenSimEngineError):
    """A typed unsuccessful optimal-control outcome with its rejected-iterate facts."""

    def __init__(
        self,
        *,
        outcome: str,
        level: int,
        levels: int,
        mesh_intervals: int,
        max_iterations: int,
        solver_status: str,
        iterations: int,
        rejected_objective: float | None,
        constraint_violation: float | None,
        reason: str,
    ) -> None:
        super().__init__(reason[:240])
        self.outcome = outcome
        self.level = int(level)
        self.levels = int(levels)
        self.mesh_intervals = int(mesh_intervals)
        self.max_iterations = int(max_iterations)
        self.solver_status = str(solver_status)[:128]
        self.iterations = int(iterations)
        self.rejected_objective = rejected_objective
        self.constraint_violation = constraint_violation
        self.reason = reason[:240]

    def as_protocol_object(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "solver_status": self.solver_status,
            "level": self.level,
            "levels": self.levels,
            "mesh_intervals": self.mesh_intervals,
            "max_iterations": self.max_iterations,
            "iterations": self.iterations,
            "constraint_violation": self.constraint_violation,
            "rejected_objective": self.rejected_objective,
            "reason": self.reason,
        }


def opensim_version() -> str:
    """Return the normalized major.minor.patch release of the running native library."""
    text = str(osim.GetVersionAndDate())
    if "4.6" not in text:
        raise contract.OpenSimEngineError("the OpenSim library is not release 4.6")
    return "4.6.0"


def _require_casadi_ipopt() -> None:
    """Prove the wheel's CasADi/IPOPT plugin is loadable, or refuse with a typed error."""
    plugin_present = any(
        _PLUGIN_HINT in entry.name.lower()
        for directory in _LIBRARY_DIRECTORIES
        for entry in directory.iterdir()
    )
    if not plugin_present:
        raise contract.OpenSimEngineError(
            "the OpenSim wheel does not contain the CasADi IPOPT plugin in its bundled "
            "library directories"
        )
    available = getattr(osim.MocoCasADiSolver, "isAvailable", None)
    if available is None or not bool(available()):
        raise contract.OpenSimEngineError(
            "MocoCasADiSolver is not available in this OpenSim installation"
        )


def generate_assets(scratch: Path) -> dict[str, bytes]:
    """Generate the deterministic three-asset RES-1010 fixture."""
    del scratch
    return {
        fixture.MODEL_FILE: model_xml.swing_leg_model_bytes(),
        fixture.REFERENCE_FILE: motion.write_reference_sto_bytes(),
        fixture.PROBLEM_FILE: canonical_semantic_bytes(fixture.problem_object()),
    }


def _finite_float(value: Any, label: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise contract.OpenSimEngineError(f"{label} is not finite")
    return number


def _matrix_rows(matrix: Any, label: str) -> list[list[float]]:
    if hasattr(matrix, "tolist"):
        raw = matrix.tolist()
    else:  # pragma: no cover - defensive for a SimTK matrix variant
        rows = int(matrix.numRows())
        columns = int(matrix.numCols())
        raw = [[matrix.get(row, column) for column in range(columns)] for row in range(rows)]
    if not isinstance(raw, list) or any(not isinstance(row, list) for row in raw):
        raise contract.OpenSimEngineError(f"the {label} trajectory matrix is malformed")
    result: list[list[float]] = []
    for row in raw:
        result.append([_finite_float(value, f"{label} trajectory value") for value in row])
    return result


def _solution_names(names: Any, label: str) -> list[str]:
    raw = names.tolist() if hasattr(names, "tolist") else list(names)
    if not isinstance(raw, list):
        raise contract.OpenSimEngineError(f"the Moco solution {label} names are malformed")
    return [str(item) for item in raw]


def _last_number(line: str) -> float | None:
    for token in reversed(line.replace(":", " ").split()):
        try:
            value = float(token)
        except ValueError:
            continue
        if math.isfinite(value):
            return value
    return None


def _summary_float(summary: Mapping[str, float | str | None], key: str) -> float | None:
    value = summary.get(key)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if math.isfinite(number):
            return number
    return None


@dataclass
class _CaptureResult:
    iterations: list[dict[str, Any]]
    summary: dict[str, float | str | None]
    lines: list[str]
    ipopt_version: str | None = None
    mumps_version: str | None = None


def _flush_c_stdout() -> None:
    """Flush the C runtime stdout buffers while fd 1 is still redirected."""
    try:
        import ctypes

        if os.name == "nt":
            ctypes.CDLL("ucrtbase").fflush(None)
        else:
            ctypes.CDLL(None).fflush(None)
    except (OSError, AttributeError, ValueError, TypeError):
        return


def _make_c_stdout_unbuffered() -> None:
    """Make C-level stdout unbuffered so IPOPT lines reach a live reader promptly."""
    try:
        import ctypes

        if os.name == "nt":
            crt = ctypes.CDLL("ucrtbase")
            iob = crt.__acrt_iob_func
            iob.argtypes = [ctypes.c_uint]
            iob.restype = ctypes.c_void_p
            stream = iob(1)
            setvbuf = crt.setvbuf
            setvbuf.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_size_t,
            ]
            setvbuf.restype = ctypes.c_int
            setvbuf(stream, None, 4, 0)
        else:
            libc = ctypes.CDLL(None)
            setvbuf = libc.setvbuf
            setvbuf.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_size_t,
            ]
            setvbuf.restype = ctypes.c_int
            stream = ctypes.c_void_p.in_dll(libc, "stdout").value
            if stream is None:
                return
            setvbuf(stream, None, 2, 0)
    except (OSError, AttributeError, ValueError, TypeError):
        return


class _NativeStdoutCapture:
    """Redirect C-level fd 1 to a bounded scratch file and parse IPOPT output.

    The OpenSim/CasADi SWIG call holds the Python GIL for the duration of ``solve()``,
    so a Python reader thread cannot drain an anonymous pipe on Windows without
    deadlocking the solver. Redirecting fd 1 to a scratch file avoids that deadlock and
    keeps the worker protocol stdout channel clean; the iteration table and final
    infeasibility summary are parsed as soon as the solve returns.
    """

    def __init__(
        self,
        *,
        capture_path: Path,
        level: int,
        levels: int,
        mesh_intervals: int,
        max_iterations: int,
        on_progress: Callable[[dict[str, Any], bool], None] | None,
    ) -> None:
        self.capture_path = capture_path
        self.level = level
        self.levels = levels
        self.mesh_intervals = mesh_intervals
        self.max_iterations = max_iterations
        self.on_progress = on_progress
        self.result = _CaptureResult(iterations=[], summary={}, lines=[])
        self._file_fd: int | None = None
        self._saved_fd: int | None = None
        self._in_table = False

    def _emit_progress(self, row: dict[str, Any], *, force: bool) -> None:
        self.result.iterations.append(row)
        if self.on_progress is not None:
            self.on_progress(
                {
                    "inf_du": row["inf_du"],
                    "inf_pr": row["inf_pr"],
                    "iteration": row["iteration"],
                    "level": self.level,
                    "levels": self.levels,
                    "max_iterations": self.max_iterations,
                    "mesh_intervals": self.mesh_intervals,
                    "objective": row["objective"],
                },
                force,
            )

    def _consume_line(self, line: str) -> None:
        stripped = line.strip()
        if len(self.result.lines) < _MAX_CAPTURE_LINES:
            self.result.lines.append(line)
        if not stripped:
            return
        if stripped.startswith("iter") and "objective" in stripped and "inf_pr" in stripped:
            self._in_table = True
            return
        if self._in_table:
            match = _IPOPT_ROW.match(line)
            if match is not None:
                try:
                    row = {
                        "iteration": int(match.group(1)),
                        "objective": float(match.group(2)),
                        "inf_pr": float(match.group(3)),
                        "inf_du": float(match.group(4)),
                    }
                except ValueError:
                    return
                if (
                    all(
                        math.isfinite(row[key]) and (row[key] >= 0.0 or key == "objective")
                        for key in ("objective", "inf_pr", "inf_du")
                    )
                    and 0 <= row["iteration"] <= self.max_iterations
                ):
                    self._emit_progress(row, force=False)
                return
            if stripped.startswith("Number of Iterations"):
                self._in_table = False
        banner = _SOLVER_BANNER.match(stripped)
        if banner is not None:
            self.result.ipopt_version = banner.group(1)
            self.result.mumps_version = banner.group(2)
        elif stripped.startswith("Objective..."):
            self.result.summary["objective"] = _last_number(stripped)
        elif stripped.startswith("Dual infeasibility"):
            self.result.summary["dual_infeasibility"] = _last_number(stripped)
        elif stripped.startswith("Constraint violation"):
            self.result.summary["constraint_violation"] = _last_number(stripped)
        elif stripped.startswith("Variable bound violation"):
            self.result.summary["variable_bound_violation"] = _last_number(stripped)
        elif stripped.startswith("Complementarity"):
            self.result.summary["complementarity"] = _last_number(stripped)
        elif stripped.startswith("Overall NLP error"):
            self.result.summary["overall_nlp_error"] = _last_number(stripped)
        elif stripped.startswith("Number of Iterations"):
            value = _last_number(stripped)
            if value is not None:
                self.result.summary["number_of_iterations"] = value
        elif stripped.startswith("Total seconds in IPOPT"):
            self.result.summary["ipopt_seconds"] = _last_number(stripped)
        elif stripped.startswith("EXIT:"):
            self.result.summary["exit"] = stripped

    def _parse_file(self) -> None:
        try:
            raw = self.capture_path.read_bytes()
        except OSError:
            return
        raw = raw[:_MAX_CAPTURE_BYTES]
        text = raw.decode("utf-8", errors="replace")
        for line in text.splitlines():
            self._consume_line(line)
        self._in_table = False

    def __enter__(self) -> _NativeStdoutCapture:
        flags = os.O_RDWR | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
        self._file_fd = os.open(self.capture_path, flags, 0o600)
        self._saved_fd = os.dup(1)
        os.dup2(self._file_fd, 1)
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        del exc_type, exc, traceback
        _flush_c_stdout()
        try:
            if self._saved_fd is not None:
                os.dup2(self._saved_fd, 1)
                os.close(self._saved_fd)
                self._saved_fd = None
        finally:
            if self._file_fd is not None:
                os.close(self._file_fd)
                self._file_fd = None
        self._parse_file()


_LIVE_PROGRESS_CODE: Final = r"""
import json, os, re, time
read_fd = __READ_FD__
ready_fd = __READY_FD__
capture_path = __CAPTURE_PATH__
level = __LEVEL__
levels = __LEVELS__
mesh = __MESH__
max_iter = __MAX_ITER__
max_lines = __MAX_LINES__
capture_limit = __CAPTURE_LIMIT__
capture_fd = os.open(
    capture_path,
    os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0),
    0o600,
)
row_re = re.compile(r"^\s*(\d+)r?\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s")
times = []
emitted = 0
last_row = None
last_emitted = None
in_table = [False]

def write_line(obj):
    global emitted, last_emitted
    text = json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    data = ("dynamisbench-solver-progress/1 " + text + "\n").encode("ascii")
    if len(data) > 512:
        return False
    os.write(2, data)
    emitted += 1
    last_emitted = obj["iteration"]
    return True

def row_obj(iteration, objective, inf_pr, inf_du):
    return {
        "inf_du": inf_du,
        "inf_pr": inf_pr,
        "iteration": iteration,
        "level": level,
        "levels": levels,
        "max_iterations": max_iter,
        "mesh_intervals": mesh,
        "objective": objective,
    }

def emit(obj, force):
    now = time.monotonic()
    while times and now - times[0] >= 1.0:
        times.pop(0)
    if not force:
        if emitted >= max_lines - 1 or len(times) >= 4:
            return
    else:
        if emitted >= max_lines:
            return
        if len(times) >= 4:
            delay = 1.0 - (now - times[0]) + 0.002
            if delay > 0:
                time.sleep(delay)
            now = time.monotonic()
            while times and now - times[0] >= 1.0:
                times.pop(0)
    if write_line(obj):
        times.append(now)

def consume(line):
    global last_row
    stripped = line.strip()
    if not stripped:
        return
    if stripped.startswith("iter") and "objective" in stripped and "inf_pr" in stripped:
        in_table[0] = True
        return
    if in_table[0]:
        m = row_re.match(line)
        if m is not None:
            try:
                it = int(m.group(1))
                objective = float(m.group(2))
                inf_pr = float(m.group(3))
                inf_du = float(m.group(4))
            except ValueError:
                return
            if it <= 0 or it > max_iter:
                return
            if not (
                objective == objective
                and abs(objective) != float("inf")
                and inf_pr == inf_pr
                and inf_du == inf_du
                and 0.0 <= inf_pr != float("inf")
                and 0.0 <= inf_du != float("inf")
            ):
                return
            row = row_obj(it, objective, inf_pr, inf_du)
            last_row = row
            emit(row, False)
            return
        if stripped.startswith("Number of Iterations"):
            in_table[0] = False

raw_written = 0
buf = b""
ready_sent = False

def drain_remaining():
    global raw_written, buf
    while True:
        try:
            chunk = os.read(read_fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        if raw_written < capture_limit:
            piece = chunk[: capture_limit - raw_written]
            if piece:
                raw_written += len(piece)
                try:
                    os.write(capture_fd, piece)
                except OSError:
                    pass
        buf += chunk

try:
    emit(row_obj(0, None, None, None), True)
    os.write(ready_fd, b"1")
    ready_sent = True
    while True:
        try:
            chunk = os.read(read_fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        if raw_written < capture_limit:
            piece = chunk[: capture_limit - raw_written]
            if piece:
                raw_written += len(piece)
                try:
                    os.write(capture_fd, piece)
                except OSError:
                    pass
        buf += chunk
        while b"\n" in buf:
            raw_line, buf = buf.split(b"\n", 1)
            try:
                consume(raw_line.decode("utf-8", errors="replace"))
            except BaseException:
                pass
    if buf:
        try:
            consume(buf.decode("utf-8", errors="replace"))
        except BaseException:
            pass
    if last_row is not None and last_emitted != last_row["iteration"]:
        try:
            emit(last_row, True)
        except BaseException:
            pass
except BaseException:
    if ready_sent:
        drain_remaining()
        if buf:
            try:
                consume(buf.decode("utf-8", errors="replace"))
            except BaseException:
                pass
    raise
finally:
    try:
        os.close(capture_fd)
    except OSError:
        pass
"""


class _LiveProgressPipe:
    """Redirect fd 1 to a pipe read live by a Python 3.12 subinterpreter.

    The subinterpreter has its own GIL, so it keeps reading and emitting protocol
    progress lines while the main interpreter is blocked inside the OpenSim/CasADi
    solve. If the interpreter cannot be created or does not become ready, the caller
    falls back to post-solve progress parsing from a scratch capture file.
    """

    def __init__(
        self,
        *,
        capture_path: Path,
        level: int,
        levels: int,
        mesh_intervals: int,
        max_iterations: int,
    ) -> None:
        self.capture_path = capture_path
        self.level = level
        self.levels = levels
        self.mesh_intervals = mesh_intervals
        self.max_iterations = max_iterations
        self.live = False
        self._interpreter: Any = None
        self._thread: threading.Thread | None = None
        self._read_fd: int | None = None
        self._write_fd: int | None = None
        self._saved_fd: int | None = None
        self._errors: list[str] = []
        self._ready_lock = threading.Lock()
        self._ready_resolved = threading.Event()
        self._ready_signaled = False
        self._ready_write_owned = False

    def _drain_remaining_pipe(self, read_fd: int, capture_path: Path) -> None:
        """Drain stdout after a reader death so the solver can never block or get EPIPE."""
        written = 0
        try:
            written = capture_path.stat().st_size
        except OSError:
            pass
        capture_fd: int | None = None
        try:
            capture_fd = os.open(
                capture_path,
                os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0),
                0o600,
            )
        except OSError:
            capture_fd = None
        try:
            while True:
                try:
                    chunk = os.read(read_fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                if capture_fd is not None and written < _MAX_CAPTURE_BYTES:
                    piece = chunk[: _MAX_CAPTURE_BYTES - written]
                    if piece:
                        written += len(piece)
                        try:
                            os.write(capture_fd, piece)
                        except OSError:
                            pass
        finally:
            if capture_fd is not None:
                try:
                    os.close(capture_fd)
                except OSError:
                    pass

    def start(self) -> bool:
        try:
            subinterpreters: Any = importlib.import_module("_xxsubinterpreters")
        except ImportError:
            return False
        interpreter: Any = None
        read_fd: int | None = None
        write_fd: int | None = None
        ready_read: int | None = None
        ready_write: int | None = None
        thread: threading.Thread | None = None
        thread_started = False
        try:
            interpreter = subinterpreters.create()
            read_fd, write_fd = os.pipe()
            ready_read, ready_write = os.pipe()
            ready_write_fd = ready_write
            runner_read_fd = read_fd
            capture_path = self.capture_path
            self._ready_lock = threading.Lock()
            self._ready_resolved = threading.Event()
            self._ready_signaled = False
            self._ready_write_owned = True
            code = (
                _LIVE_PROGRESS_CODE.replace("__READ_FD__", str(runner_read_fd))
                .replace("__READY_FD__", str(ready_write))
                .replace("__CAPTURE_PATH__", repr(str(capture_path)))
                .replace("__LEVEL__", str(self.level))
                .replace("__LEVELS__", str(self.levels))
                .replace("__MESH__", str(self.mesh_intervals))
                .replace("__MAX_ITER__", str(self.max_iterations))
                .replace("__MAX_LINES__", "132")
                .replace("__CAPTURE_LIMIT__", str(_MAX_CAPTURE_BYTES))
            )
            errors = self._errors

            def runner() -> None:
                try:
                    subinterpreters.run_string(interpreter, code)
                except BaseException as error:  # noqa: BLE001 - reader must not kill worker
                    errors.append(type(error).__name__)
                    with self._ready_lock:
                        should_write = not self._ready_signaled and self._ready_write_owned
                        if should_write:
                            try:
                                os.write(ready_write_fd, b"0")
                            except OSError:
                                pass
                    self._ready_resolved.wait(timeout=2.0)
                    if self._ready_signaled:
                        self._drain_remaining_pipe(runner_read_fd, capture_path)

            thread = threading.Thread(
                target=runner, name="dynamisbench-oc-progress-reader", daemon=True
            )
            thread.start()
            thread_started = True
            ready = os.read(ready_read, 1)
            with self._ready_lock:
                self._ready_signaled = ready == b"1"
                try:
                    os.close(ready_write)
                except OSError:
                    pass
                ready_write = None
                self._ready_write_owned = False
            try:
                os.close(ready_read)
            except OSError:
                pass
            ready_read = None
            self._ready_resolved.set()
            if ready != b"1":
                thread.join(timeout=2.0)
                for fd in (read_fd, write_fd):
                    if fd is not None:
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                read_fd = None
                write_fd = None
                if interpreter is not None:
                    try:
                        subinterpreters.destroy(interpreter)
                    except Exception:  # noqa: BLE001
                        pass
                return False
            saved_fd = os.dup(1)
            try:
                os.dup2(write_fd, 1)
            except BaseException:
                try:
                    os.close(saved_fd)
                except OSError:
                    pass
                raise
            self._interpreter = interpreter
            self._thread = thread
            self._read_fd = read_fd
            self._write_fd = write_fd
            self._saved_fd = saved_fd
            read_fd = None
            write_fd = None
            interpreter = None
            self.live = True
            return True
        except Exception:  # noqa: BLE001 - any setup failure falls back cleanly
            self._ready_resolved.set()
            for fd in (ready_read, ready_write, read_fd, write_fd):
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            if thread is not None and thread_started:
                thread.join(timeout=2.0)
            if interpreter is not None:
                try:
                    subinterpreters.destroy(interpreter)
                except Exception:  # noqa: BLE001
                    pass
            return False

    def finish(self) -> None:
        if not self.live:
            return
        _flush_c_stdout()
        try:
            if self._saved_fd is not None:
                os.dup2(self._saved_fd, 1)
                os.close(self._saved_fd)
                self._saved_fd = None
        finally:
            if self._write_fd is not None:
                os.close(self._write_fd)
                self._write_fd = None
        thread = self._thread
        if thread is not None:
            thread.join(timeout=15.0)
            self._thread = None
        if self._read_fd is not None:
            try:
                os.close(self._read_fd)
            except OSError:
                pass
            self._read_fd = None
        if self._interpreter is not None:
            try:
                subinterpreters: Any = importlib.import_module("_xxsubinterpreters")
                subinterpreters.destroy(self._interpreter)
            except Exception:  # noqa: BLE001
                pass
            self._interpreter = None
        self.live = False

    @property
    def errors(self) -> tuple[str, ...]:
        return tuple(self._errors)


def _validate_configuration(
    *,
    task: int,
    control_bound: float,
    mesh_intervals: int,
    max_iterations: int,
) -> None:
    if task not in (0, 1):
        raise contract.OpenSimEngineError("the task choice is not 0 or 1")
    if not (math.isfinite(control_bound) and 0.05 <= control_bound <= 1.0):
        raise contract.OpenSimEngineError(
            "the normalized control bound is outside its admitted range [0.05, 1.0]"
        )
    if mesh_intervals not in fixture.MESH_CHOICES:
        raise contract.OpenSimEngineError("the finest mesh interval count is not 20 or 40")
    if (
        isinstance(max_iterations, bool)
        or not isinstance(max_iterations, int)
        or not (3 <= max_iterations <= 1000)
    ):
        raise contract.OpenSimEngineError("the iteration cap is not an integer in [3, 1000]")


def _validate_assets(model_bytes: bytes, reference_bytes: bytes, problem_bytes: bytes) -> None:
    if bytes(model_bytes) != model_xml.swing_leg_model_bytes():
        raise contract.OpenSimEngineError(
            "the supplied model bytes are not the reviewed deterministic swing-leg model"
        )
    model_subset.validate_model_xml(model_bytes)
    if bytes(reference_bytes) != motion.write_reference_sto_bytes():
        raise contract.OpenSimEngineError(
            "the supplied tracking reference bytes are not the reviewed reference"
        )
    try:
        motion.parse_reference_sto(reference_bytes)
    except motion.ReferenceError as error:
        raise contract.OpenSimEngineError(f"the tracking reference is refused: {error}") from error
    expected_problem = canonical_semantic_bytes(fixture.problem_object())
    if bytes(problem_bytes) != expected_problem:
        raise contract.OpenSimEngineError(
            "the supplied problem statement bytes are not the reviewed problem"
        )
    try:
        parsed = json.loads(problem_bytes)
    except (ValueError, UnicodeDecodeError) as error:
        raise contract.OpenSimEngineError("the problem statement is not JSON") from error
    if parsed != fixture.problem_object():
        raise contract.OpenSimEngineError(
            "the problem statement is not the declared fixture problem"
        )


def _build_study(
    model_path: Path,
    reference_path: Path,
    *,
    configuration: Mapping[str, Any],
    level_mesh: int,
) -> Any:
    task = int(configuration["task"])
    control_bound = float(configuration["control_bound"])
    max_iterations = int(configuration["max_iterations"])
    study = osim.MocoStudy()
    problem = study.updProblem()
    model = osim.Model(str(model_path))
    model.finalizeConnections()
    problem.setModelAsCopy(model)
    problem.setTimeBounds(0.0, fixture.DURATION_S)
    for joint, coordinate, initial, terminal in (
        ("hip", "hip_angle", fixture.INITIAL_STATE[0], fixture.TERMINAL_STATE[0]),
        ("knee", "knee_angle", fixture.INITIAL_STATE[1], fixture.TERMINAL_STATE[1]),
    ):
        value_low, value_high = fixture.STATE_BOUNDS[f"{coordinate}_value"]
        speed_low, speed_high = fixture.STATE_BOUNDS[f"{coordinate}_speed"]
        problem.setStateInfo(
            f"/jointset/{joint}/{coordinate}/value",
            [value_low, value_high],
            float(initial),
            float(terminal),
        )
        problem.setStateInfo(
            f"/jointset/{joint}/{coordinate}/speed",
            [speed_low, speed_high],
            0.0,
            0.0,
        )
    for actuator in fixture.ACTUATOR_NAMES:
        problem.setControlInfo(f"/forceset/{actuator}", [-control_bound, control_bound])
    term_names = fixture.objective_term_names(task)
    effort = osim.MocoControlGoal(term_names[0], 1.0)
    problem.addGoal(effort)
    if task == 1:
        tracking = osim.MocoStateTrackingGoal(term_names[1])
        tracking.setWeight(float(fixture.TRACKING_WEIGHT))
        tracking.setReference(osim.TableProcessor(str(reference_path)))
        for coordinate in fixture.COORDINATE_NAMES:
            joint = "hip" if coordinate == "hip_angle" else "knee"
            tracking.setWeightForState(f"/jointset/{joint}/{coordinate}/value", 1.0)
            tracking.setWeightForState(f"/jointset/{joint}/{coordinate}/speed", 0.0)
        problem.addGoal(tracking)
    solver = study.initCasADiSolver()
    solver.set_num_mesh_intervals(int(level_mesh))
    solver.set_transcription_scheme(fixture.TRANSCRIPTION_SCHEME)
    solver.set_optim_convergence_tolerance(fixture.OPTIM_CONVERGENCE_TOLERANCE)
    solver.set_optim_constraint_tolerance(fixture.OPTIM_CONSTRAINT_TOLERANCE)
    solver.set_optim_max_iterations(max_iterations)
    solver.set_parallel(0)
    solver.set_optim_hessian_approximation(fixture.HESSIAN_APPROXIMATION)
    solver.set_multibody_dynamics_mode(fixture.DYNAMICS_MODE)
    return study


def _state_indices(names: Sequence[str]) -> tuple[int, int, int, int]:
    mapping = {name: index for index, name in enumerate(names)}
    required = (
        "/jointset/hip/hip_angle/value",
        "/jointset/knee/knee_angle/value",
        "/jointset/hip/hip_angle/speed",
        "/jointset/knee/knee_angle/speed",
    )
    if set(mapping) != set(required):
        raise contract.OpenSimEngineError(
            f"the Moco solution state names are not the declared four states: {names}"
        )
    return tuple(mapping[name] for name in required)  # type: ignore[return-value]


def _control_indices(names: Sequence[str]) -> tuple[int, int]:
    mapping = {name: index for index, name in enumerate(names)}
    required = ("/forceset/tau_hip", "/forceset/tau_knee")
    if set(mapping) != set(required):
        raise contract.OpenSimEngineError(
            f"the Moco solution control names are not the declared two actuators: {names}"
        )
    return (mapping[required[0]], mapping[required[1]])


def _extract_trajectory(
    solution: Any,
) -> tuple[
    tuple[float, ...],
    tuple[tuple[float, float, float, float], ...],
    tuple[tuple[float, float], ...],
]:
    times = [float(solution.getTime()[index]) for index in range(int(solution.getNumTimes()))]
    if not times or any(not math.isfinite(value) for value in times):
        raise contract.OpenSimEngineError("the Moco solution time trajectory is malformed")
    state_rows = _matrix_rows(solution.getStatesTrajectoryMat(), "Moco states")
    control_rows = _matrix_rows(solution.getControlsTrajectoryMat(), "Moco controls")
    if len(state_rows) != len(times) or len(control_rows) != len(times):
        raise contract.OpenSimEngineError(
            "the Moco trajectory state/control/time row counts disagree"
        )
    state_order = _state_indices(_solution_names(solution.getStateNames(), "state"))
    control_order = _control_indices(_solution_names(solution.getControlNames(), "control"))
    states: list[tuple[float, float, float, float]] = []
    controls: list[tuple[float, float]] = []
    for index in range(len(times)):
        row = state_rows[index]
        if len(row) != 4:
            raise contract.OpenSimEngineError("a Moco state row does not have four values")
        state = tuple(row[position] for position in state_order)
        control_row = control_rows[index]
        if len(control_row) != 2:
            raise contract.OpenSimEngineError("a Moco control row does not have two values")
        control = tuple(control_row[position] for position in control_order)
        states.append((state[0], state[1], state[2], state[3]))
        controls.append((control[0], control[1]))
    return tuple(times), tuple(states), tuple(controls)


def _objective_terms(solution: Any) -> dict[str, float]:
    names = _solution_names(solution.getObjectiveTermNames(), "objective term")
    values: dict[str, float] = {}
    for index, name in enumerate(names):
        values[str(name)] = _finite_float(
            solution.getObjectiveTermByIndex(index), f"objective term {name}"
        )
    return values


def _solve_level(
    *,
    model_path: Path,
    reference_path: Path,
    configuration: Mapping[str, Any],
    level: int,
    levels: int,
    level_mesh: int,
    work_directory: Path,
    on_progress: Callable[[dict[str, Any], bool], None] | None,
) -> tuple[dict[str, Any], tuple[Any, ...], str, tuple[str, str]]:
    max_iterations = int(configuration["max_iterations"])
    study = _build_study(
        model_path,
        reference_path,
        configuration=configuration,
        level_mesh=level_mesh,
    )
    capture_path = work_directory / f"ipopt-level-{level}.log"
    live = _LiveProgressPipe(
        capture_path=capture_path,
        level=level,
        levels=levels,
        mesh_intervals=level_mesh,
        max_iterations=max_iterations,
    )
    started = time.perf_counter()
    solve_error: Exception | None = None
    solution: Any = None
    capture: _NativeStdoutCapture
    live_mode = live.start()
    if live_mode:
        try:
            try:
                solution = study.solve()
            except Exception as error:  # noqa: BLE001 - solver failure is a typed outcome
                solve_error = error
        finally:
            live.finish()
        parser = _NativeStdoutCapture(
            capture_path=capture_path,
            level=level,
            levels=levels,
            mesh_intervals=level_mesh,
            max_iterations=max_iterations,
            on_progress=None,
        )
        parser._parse_file()
        capture = parser
        progress_mode = "live-subinterpreter"
    else:
        progress_mode = "post-solve-fallback"
        if on_progress is not None:
            on_progress(
                {
                    "inf_du": None,
                    "inf_pr": None,
                    "iteration": 0,
                    "level": level,
                    "levels": levels,
                    "max_iterations": max_iterations,
                    "mesh_intervals": level_mesh,
                    "objective": None,
                },
                True,
            )
        with _NativeStdoutCapture(
            capture_path=capture_path,
            level=level,
            levels=levels,
            mesh_intervals=level_mesh,
            max_iterations=max_iterations,
            on_progress=on_progress,
        ) as capture:
            try:
                solution = study.solve()
            except Exception as error:  # noqa: BLE001 - solver failure is a typed outcome
                solve_error = error
    elapsed = time.perf_counter() - started
    for leftover in work_directory.glob("delete_this_to_stop_optimization__*"):
        try:
            leftover.unlink()
        except OSError:
            pass
    if solve_error is not None:
        if not live_mode and capture.result.iterations and on_progress is not None:
            on_progress(
                {
                    **capture.result.iterations[-1],
                    "level": level,
                    "levels": levels,
                    "max_iterations": max_iterations,
                    "mesh_intervals": level_mesh,
                },
                True,
            )
        raise SolverFailure(
            outcome="not_converged",
            level=level,
            levels=levels,
            mesh_intervals=level_mesh,
            max_iterations=max_iterations,
            solver_status="Solver_Exception",
            iterations=int(capture.result.summary.get("number_of_iterations") or 0),
            rejected_objective=None,
            constraint_violation=None,
            reason=f"OpenSim Moco solve failed: {type(solve_error).__name__}",
        ) from solve_error
    if solution is None:
        raise SolverFailure(
            outcome="not_converged",
            level=level,
            levels=levels,
            mesh_intervals=level_mesh,
            max_iterations=max_iterations,
            solver_status="No_Solution",
            iterations=0,
            rejected_objective=None,
            constraint_violation=None,
            reason="OpenSim Moco returned no solution",
        )
    solver_versions = _validated_solver_versions(
        capture.result.ipopt_version, capture.result.mumps_version
    )
    success = False
    try:
        success = bool(solution.success())
    except Exception:  # noqa: BLE001
        success = False
    if not success:
        try:
            solution.unseal()
        except Exception:  # noqa: BLE001 - unsealing is best-effort for diagnostics
            pass
    status = "Unknown"
    for getter in ("getStatus",):
        try:
            status = str(getattr(solution, getter)())
            break
        except Exception:  # noqa: BLE001
            pass
    objective: float | None = None
    try:
        objective = _finite_float(solution.getObjective(), "rejected objective")
    except Exception:  # noqa: BLE001
        objective = None
    iterations = 0
    try:
        iterations = int(solution.getNumIterations())
    except Exception:  # noqa: BLE001
        raw_iterations = capture.result.summary.get("number_of_iterations")
        if isinstance(raw_iterations, (int, float)):
            iterations = int(raw_iterations)
        elif capture.result.iterations:
            iterations = int(capture.result.iterations[-1]["iteration"])
    iterations = max(0, iterations)
    summary = capture.result.summary
    raw_violation = summary.get("constraint_violation")
    if isinstance(raw_violation, (int, float)) and math.isfinite(float(raw_violation)):
        constraint_violation: float | None = float(raw_violation)
    elif capture.result.iterations:
        constraint_violation = float(capture.result.iterations[-1]["inf_pr"])
    else:
        constraint_violation = None
    if not success or status != fixture.GATES["solver_status"]:
        if status == "Infeasible_Problem_Detected":
            outcome = "infeasible"
        elif status == "Maximum_Iterations_Exceeded":
            outcome = "iteration_limit"
        else:
            outcome = "not_converged"
        iterations = min(iterations, max_iterations)
        if capture.result.iterations and on_progress is not None and not live_mode:
            on_progress(
                {
                    **capture.result.iterations[-1],
                    "level": level,
                    "levels": levels,
                    "max_iterations": max_iterations,
                    "mesh_intervals": level_mesh,
                },
                True,
            )
        if status == "Infeasible_Problem_Detected":
            reason = (
                f"level {level} mesh {level_mesh} IPOPT Infeasible_Problem_Detected: "
                "local infeasibility of the transcription (not a proof that the "
                "continuous problem is infeasible); rejected iterate is not a result"
            )
        else:
            reason = (
                f"level {level} mesh {level_mesh} IPOPT status {status} after {iterations} "
                "iterations; rejected iterate is not a result"
            )
        raise SolverFailure(
            outcome=outcome,
            level=level,
            levels=levels,
            mesh_intervals=level_mesh,
            max_iterations=max_iterations,
            solver_status=status,
            iterations=iterations,
            rejected_objective=objective,
            constraint_violation=constraint_violation,
            reason=reason,
        )
    if capture.result.iterations and on_progress is not None and not live_mode:
        on_progress(
            {
                **capture.result.iterations[-1],
                "level": level,
                "levels": levels,
                "max_iterations": max_iterations,
                "mesh_intervals": level_mesh,
            },
            True,
        )
    objective_terms = _objective_terms(solution)
    final_infeasibilities: dict[str, float | None] = {
        "inf_pr_last": (
            float(capture.result.iterations[-1]["inf_pr"]) if capture.result.iterations else None
        ),
        "inf_du_last": (
            float(capture.result.iterations[-1]["inf_du"]) if capture.result.iterations else None
        ),
        "dual_infeasibility": _summary_float(summary, "dual_infeasibility"),
        "constraint_violation": _summary_float(summary, "constraint_violation"),
        "variable_bound_violation": _summary_float(summary, "variable_bound_violation"),
        "complementarity": _summary_float(summary, "complementarity"),
        "overall_nlp_error": _summary_float(summary, "overall_nlp_error"),
    }
    level_record = {
        "level": level,
        "mesh_intervals": level_mesh,
        "status": status,
        "iterations": int(iterations),
        "objective": float(objective if objective is not None else float("nan")),
        "objective_terms": objective_terms,
        "final_infeasibilities": final_infeasibilities,
        "wall_time_s": float(elapsed),
    }
    if not math.isfinite(level_record["objective"]):
        raise contract.OpenSimEngineError("a successful Moco level objective is not finite")
    trajectory = _extract_trajectory(solution)
    return level_record, trajectory, progress_mode, solver_versions


def _gate(
    criterion_id: str,
    value: float,
    passed: bool,
    *,
    detail: str = "",
) -> dict[str, Any]:
    declaration = fixture.GATE_DECLARATIONS[criterion_id]
    group = str(declaration["group"])
    label = str(declaration["label"])
    unit = str(declaration["unit"])
    threshold = float(declaration["threshold"])
    number = float(value)
    if not (math.isfinite(number) and math.isfinite(threshold)):
        raise contract.OpenSimEngineError("a gate value is not finite")
    return {
        "criterion_id": criterion_id,
        "group": group,
        "label": label,
        "unit": unit,
        "value": number,
        "threshold": threshold,
        "status": "pass" if passed else "fail",
        "detail": detail[:240],
    }


def _validated_solver_versions(
    ipopt_version: str | None, mumps_version: str | None
) -> tuple[str, str]:
    """Require the real solver banner versions to equal the fixture pins."""
    if ipopt_version is None or mumps_version is None:
        raise contract.OpenSimEngineError(
            "the real solver banner did not report both IPOPT and MUMPS versions"
        )
    if ipopt_version != fixture.IPOPT_VERSION or mumps_version != fixture.MUMPS_VERSION:
        raise contract.OpenSimEngineError(
            "the real solver banner reports IPOPT "
            f"{ipopt_version} and MUMPS {mumps_version}, not the pinned IPOPT "
            f"{fixture.IPOPT_VERSION} and MUMPS {fixture.MUMPS_VERSION}"
        )
    return (ipopt_version, mumps_version)


def _bounded_reason(text: str) -> str:
    cleaned = "".join(character if 0x20 <= ord(character) <= 0x7E else " " for character in text)
    return cleaned[:240]


def run_optimal_control(
    *,
    model_bytes: bytes,
    reference_bytes: bytes,
    problem_bytes: bytes,
    task: int,
    control_bound: float,
    mesh_intervals: int,
    max_iterations: int,
    scratch: Path,
    progress: Callable[[dict[str, Any], bool], None] | None = None,
) -> EngineResult:
    """Run real OpenSim Moco optimal control and verify every predeclared gate."""
    _require_casadi_ipopt()
    _validate_configuration(
        task=task,
        control_bound=control_bound,
        mesh_intervals=mesh_intervals,
        max_iterations=max_iterations,
    )
    _validate_assets(model_bytes, reference_bytes, problem_bytes)
    levels_total = len(fixture.LEVEL_DIVISORS)
    level_meshes = tuple(int(mesh_intervals // divisor) for divisor in fixture.LEVEL_DIVISORS)
    configuration = {
        "task": int(task),
        "control_bound": float(control_bound),
        "mesh_intervals": int(mesh_intervals),
        "max_iterations": int(max_iterations),
    }
    work = scratch / "optimal-control-work"
    if work.exists():
        raise contract.OpenSimEngineError("the OpenSim optimal-control working directory exists")
    work.mkdir(parents=True)
    model_path = work / fixture.MODEL_FILE
    model_path.write_bytes(bytes(model_bytes))
    reference_path = work / fixture.REFERENCE_FILE
    reference_path.write_bytes(bytes(reference_bytes))
    previous_directory = Path.cwd()
    level_records: list[dict[str, Any]] = []
    trajectories: list[tuple[Any, ...]] = []
    progress_modes: list[str] = []
    solver_versions: tuple[str, str] | None = None
    _make_c_stdout_unbuffered()
    try:
        os.chdir(work)
        for level_index, level_mesh in enumerate(level_meshes, start=1):
            try:
                record, trajectory, mode, versions = _solve_level(
                    model_path=model_path,
                    reference_path=reference_path,
                    configuration=configuration,
                    level=level_index,
                    levels=levels_total,
                    level_mesh=level_mesh,
                    work_directory=work,
                    on_progress=progress,
                )
            except SolverFailure as failure:
                if failure.outcome != "infeasible" or level_index == levels_total:
                    raise
                finest_mesh = level_meshes[-1]
                try:
                    _finest_record, _finest_trajectory, _finest_mode, _finest_versions = (
                        _solve_level(
                            model_path=model_path,
                            reference_path=reference_path,
                            configuration=configuration,
                            level=levels_total,
                            levels=levels_total,
                            level_mesh=finest_mesh,
                            work_directory=work,
                            on_progress=progress,
                        )
                    )
                except SolverFailure as finest_failure:
                    if finest_failure.outcome == "infeasible":
                        raise finest_failure from None
                    reason = _bounded_reason(
                        f"level {failure.level} mesh {failure.mesh_intervals} local "
                        "infeasibility of the transcription at that mesh (not proof the "
                        f"continuous problem is infeasible); finest level {levels_total} "
                        f"mesh {finest_mesh} failed with {finest_failure.solver_status}; "
                        "mesh ladder incomplete; rejected iterate is not a result"
                    )
                    raise SolverFailure(
                        outcome="not_converged",
                        level=failure.level,
                        levels=levels_total,
                        mesh_intervals=failure.mesh_intervals,
                        max_iterations=failure.max_iterations,
                        solver_status=failure.solver_status,
                        iterations=failure.iterations,
                        rejected_objective=failure.rejected_objective,
                        constraint_violation=failure.constraint_violation,
                        reason=reason,
                    ) from finest_failure
                reason = _bounded_reason(
                    f"level {failure.level} mesh {failure.mesh_intervals} local "
                    "infeasibility of the transcription at that mesh (not proof the "
                    f"continuous problem is infeasible); finest level {levels_total} "
                    f"mesh {finest_mesh} solved but mesh ladder incomplete; rejected "
                    "iterate is not a result"
                )
                raise SolverFailure(
                    outcome="not_converged",
                    level=failure.level,
                    levels=levels_total,
                    mesh_intervals=failure.mesh_intervals,
                    max_iterations=failure.max_iterations,
                    solver_status=failure.solver_status,
                    iterations=failure.iterations,
                    rejected_objective=failure.rejected_objective,
                    constraint_violation=failure.constraint_violation,
                    reason=reason,
                ) from failure
            level_records.append(record)
            trajectories.append(trajectory)
            progress_modes.append(mode)
            solver_versions = versions
        for leftover in work.glob("delete_this_to_stop_optimization__*"):
            try:
                leftover.unlink()
            except OSError:
                pass
    finally:
        os.chdir(previous_directory)
        shutil.rmtree(work, ignore_errors=True)
    progress_mode = (
        "live-subinterpreter"
        if progress_modes and all(mode == "live-subinterpreter" for mode in progress_modes)
        else "post-solve-fallback"
    )

    finest_record = level_records[-1]
    finest_times, finest_states, finest_controls = trajectories[-1]
    finest_status = str(finest_record["status"])
    finest_iterations = int(finest_record["iterations"])
    finest_objective = float(finest_record["objective"])
    finest_constraint_violation = finest_record["final_infeasibilities"]["constraint_violation"]
    if not isinstance(finest_constraint_violation, (int, float)):
        finest_constraint_violation = None
    try:
        oracle = analytic.solve_oracle(int(task), float(control_bound))
    except analytic.OracleError as error:
        raise SolverFailure(
            outcome="gate_failed",
            level=levels_total,
            levels=levels_total,
            mesh_intervals=int(mesh_intervals),
            max_iterations=int(max_iterations),
            solver_status=finest_status,
            iterations=finest_iterations,
            rejected_objective=finest_objective,
            constraint_violation=(
                float(finest_constraint_violation)
                if isinstance(finest_constraint_violation, (int, float))
                else None
            ),
            reason=_bounded_reason(f"independent oracle did not converge: {error}"),
        ) from error

    oracle_states, oracle_controls = oracle.evaluate(finest_times)
    state_value_error = 0.0
    state_speed_error = 0.0
    for moco_state, oracle_state in zip(finest_states, oracle_states, strict=True):
        state_value_error = max(
            state_value_error,
            abs(moco_state[0] - oracle_state[0]),
            abs(moco_state[1] - oracle_state[1]),
        )
        state_speed_error = max(
            state_speed_error,
            abs(moco_state[2] - oracle_state[2]),
            abs(moco_state[3] - oracle_state[3]),
        )
    control_gate_info = analytic.control_gate_result(
        finest_controls,
        oracle_controls,
        float(control_bound),
    )
    control_comparison = list(control_gate_info["actuators"])
    control_error_max = float(control_gate_info["max_abs_error"])
    control_fractions_ok = bool(control_gate_info["fractions_ok"])
    objective_relative_error = abs(finest_objective - oracle.objective) / max(
        abs(oracle.objective), 1e-12
    )
    bound_violation_value = analytic.bound_violation(
        finest_times, finest_states, finest_controls, float(control_bound)
    )
    reentry_state = analytic.reintegrate_controls(finest_times, finest_controls)
    rk4_value_error = max(
        abs(reentry_state[0] - fixture.TERMINAL_STATE[0]),
        abs(reentry_state[1] - fixture.TERMINAL_STATE[1]),
    )
    rk4_speed_error = max(
        abs(reentry_state[2] - fixture.TERMINAL_STATE[2]),
        abs(reentry_state[3] - fixture.TERMINAL_STATE[3]),
    )
    rk4_normalized = max(
        rk4_value_error / fixture.GATES["rk4_endpoint_value_max_rad"],
        rk4_speed_error / fixture.GATES["rk4_endpoint_speed_max_rad_s"],
    )
    objectives = [float(record["objective"]) for record in level_records]
    denominator = max(abs(objectives[-1]), 1e-12)
    mesh_change_fine = abs(objectives[-1] - objectives[-2]) / denominator
    mesh_change_coarse = abs(objectives[-2] - objectives[-3]) / denominator
    mesh_pass = mesh_change_fine <= fixture.GATES[
        "mesh_objective_change_relative_max"
    ] and mesh_change_fine <= max(mesh_change_coarse, fixture.GATES["mesh_noise_floor_relative"])
    quadrature = analytic.quadrature_objective(
        finest_times, finest_states, finest_controls, int(task)
    )
    quadrature_relative_error = abs(quadrature.total - finest_objective) / max(
        abs(finest_objective), 1e-12
    )
    value_defects, speed_defects = analytic.local_dynamics_defect(
        finest_times, finest_states, finest_controls
    )
    dynamics_defect_value_max = max(value_defects) if value_defects else 0.0
    dynamics_defect_speed_max = max(speed_defects) if speed_defects else 0.0
    effort_term = float(finest_record["objective_terms"].get("effort", 0.0))
    tracking_term = float(finest_record["objective_terms"].get("tracking", 0.0))
    if int(task) == 0:
        tracking_term = 0.0
    final_constraint_violation = (
        float(finest_constraint_violation)
        if isinstance(finest_constraint_violation, (int, float))
        else bound_violation_value
    )
    solver_status_gate = _gate(
        "opensim.oc.solver-status",
        float(levels_total),
        all(record["status"] == fixture.GATES["solver_status"] for record in level_records),
    )
    oracle_residual_gate = _gate(
        "opensim.oc.oracle-shooting-residual",
        oracle.shooting_residual_max,
        oracle.shooting_residual_max <= fixture.GATES["oracle_shooting_residual_max"],
    )
    oracle_halving_gate = _gate(
        "opensim.oc.oracle-step-halving",
        oracle.step_halving_relative_change,
        oracle.step_halving_relative_change <= fixture.GATES["oracle_step_halving_relative_max"],
    )
    objective_gate = _gate(
        "opensim.oc.objective-error-relative",
        objective_relative_error,
        objective_relative_error <= fixture.GATES["objective_error_relative_max"],
    )
    state_value_gate = _gate(
        "opensim.oc.state-value-error",
        state_value_error,
        state_value_error <= fixture.GATES["state_value_error_max_rad"],
    )
    state_speed_gate = _gate(
        "opensim.oc.state-speed-error",
        state_speed_error,
        state_speed_error <= fixture.GATES["state_speed_error_max_rad_s"],
    )
    control_gate = _gate(
        "opensim.oc.control-error",
        control_error_max,
        control_error_max <= fixture.GATES["control_error_max"] and control_fractions_ok,
        detail=(
            "compared fractions: "
            + ", ".join(
                f"{item['actuator']}={item['compared']}/{item['total']}"
                for item in control_comparison
            )
        ),
    )
    bound_gate = _gate(
        "opensim.oc.bound-violation",
        bound_violation_value,
        bound_violation_value <= fixture.GATES["bound_violation_max"],
    )
    rk4_gate = _gate(
        "opensim.oc.rk4-endpoint",
        rk4_normalized,
        rk4_value_error <= fixture.GATES["rk4_endpoint_value_max_rad"]
        and rk4_speed_error <= fixture.GATES["rk4_endpoint_speed_max_rad_s"],
        detail=(f"value_error={rk4_value_error:.6g} rad, speed_error={rk4_speed_error:.6g} rad/s"),
    )
    mesh_gate = _gate(
        "opensim.oc.mesh-convergence",
        mesh_change_fine,
        mesh_pass,
        detail=(
            f"coarse_change={mesh_change_coarse:.6g} "
            "(coarse objectives worker-reported; coarse trajectories not sealed)"
        ),
    )
    quadrature_gate = _gate(
        "opensim.oc.objective-quadrature",
        quadrature_relative_error,
        quadrature_relative_error <= fixture.GATES["quadrature_objective_relative_max"],
    )
    gates = (
        solver_status_gate,
        oracle_residual_gate,
        oracle_halving_gate,
        objective_gate,
        state_value_gate,
        state_speed_gate,
        control_gate,
        bound_gate,
        rk4_gate,
        mesh_gate,
        quadrature_gate,
    )
    failing = [gate for gate in gates if gate["status"] != "pass"]
    if failing:
        first = failing[0]
        reason = (
            f"predeclared gate {first['criterion_id']} failed: value {first['value']:.6g} "
            f"threshold {first['threshold']:.6g}"
        )
        raise SolverFailure(
            outcome="gate_failed",
            level=levels_total,
            levels=levels_total,
            mesh_intervals=int(mesh_intervals),
            max_iterations=int(max_iterations),
            solver_status=finest_status,
            iterations=finest_iterations,
            rejected_objective=finest_objective,
            constraint_violation=(
                float(final_constraint_violation)
                if isinstance(final_constraint_violation, (int, float))
                else None
            ),
            reason=_bounded_reason(reason),
        )
    summary: dict[str, float] = {
        "objective": finest_objective,
        "objective_effort": effort_term,
        "objective_tracking": tracking_term,
        "relative_objective_error": objective_relative_error,
        "state_value_error_max_rad": state_value_error,
        "state_speed_error_max_rad_s": state_speed_error,
        "control_error_max": control_error_max,
        "bound_violation_max": bound_violation_value,
        "rk4_endpoint_value_error_rad": rk4_value_error,
        "rk4_endpoint_speed_error_rad_s": rk4_speed_error,
        "mesh_relative_change_fine": mesh_change_fine,
        "mesh_relative_change_coarse": mesh_change_coarse,
        "quadrature_relative_error": quadrature_relative_error,
        "oracle_shooting_residual_max": oracle.shooting_residual_max,
        "oracle_step_halving_relative_change": oracle.step_halving_relative_change,
        "oracle_discretization_error": oracle.discretization_error,
        "dynamics_defect_value_max": dynamics_defect_value_max,
        "dynamics_defect_speed_max": dynamics_defect_speed_max,
        "peak_control_abs": max(abs(value) for control in finest_controls for value in control),
        "peak_torque_nm": max(
            abs(finest_controls[index][axis]) * fixture.ACTUATOR_SPECS[axis].optimal_force_nm
            for index in range(len(finest_controls))
            for axis in range(2)
        ),
        "final_constraint_violation": final_constraint_violation,
    }
    if set(summary) != set(fixture.SUMMARY_FIELDS):
        raise contract.OpenSimEngineError("the summary fields are not the declared set")
    if any(not math.isfinite(value) for value in summary.values()):
        raise contract.OpenSimEngineError("a summary value is not finite")

    effort_rates, tracking_rates = analytic.oracle_integrand(
        finest_times, finest_states, finest_controls, int(task)
    )
    columns: dict[str, list[float]] = {
        name: [] for name in native_descriptors.OPENSIM_OC_SAMPLE_COLUMNS
    }
    sample_spacing = fixture.DURATION_S / (2 * int(mesh_intervals))
    for index, time_s in enumerate(finest_times):
        state = finest_states[index]
        control = finest_controls[index]
        oracle_state = oracle_states[index]
        oracle_control = oracle_controls[index]
        reference_hip, reference_knee = fixture.reference_angles(time_s)
        hip_torque = control[0] * fixture.ACTUATOR_SPECS[0].optimal_force_nm
        knee_torque = control[1] * fixture.ACTUATOR_SPECS[1].optimal_force_nm
        positions = analytic.body_positions(state[0], state[1])
        columns["t"].append(float(time_s))
        columns["state.hip_angle"].append(state[0])
        columns["state.knee_angle"].append(state[1])
        columns["state.hip_speed"].append(state[2])
        columns["state.knee_speed"].append(state[3])
        columns["control.tau_hip"].append(control[0])
        columns["control.tau_knee"].append(control[1])
        columns["torque.tau_hip_nm"].append(hip_torque)
        columns["torque.tau_knee_nm"].append(knee_torque)
        columns["reference.hip_angle"].append(reference_hip)
        columns["reference.knee_angle"].append(reference_knee)
        columns["oracle.hip_angle"].append(oracle_state[0])
        columns["oracle.knee_angle"].append(oracle_state[1])
        columns["oracle.hip_speed"].append(oracle_state[2])
        columns["oracle.knee_speed"].append(oracle_state[3])
        columns["oracle.control.tau_hip"].append(oracle_control[0])
        columns["oracle.control.tau_knee"].append(oracle_control[1])
        columns["state_error.hip_angle"].append(state[0] - oracle_state[0])
        columns["state_error.knee_angle"].append(state[1] - oracle_state[1])
        columns["state_error.hip_speed"].append(state[2] - oracle_state[2])
        columns["state_error.knee_speed"].append(state[3] - oracle_state[3])
        columns["control_error.tau_hip"].append(control[0] - oracle_control[0])
        columns["control_error.tau_knee"].append(control[1] - oracle_control[1])
        columns["objective.effort_rate"].append(effort_rates[index])
        columns["objective.tracking_rate"].append(tracking_rates[index])
        columns["dynamics_defect.value_max"].append(value_defects[index])
        columns["dynamics_defect.speed_max"].append(speed_defects[index])
        for body in ("thigh", "shank"):
            for suffix in ("origin", "com"):
                point = positions[f"body.{body}.{suffix}"]
                for axis_index, axis in enumerate(("x", "y", "z")):
                    columns[f"body.{body}.{suffix}.{axis}"].append(
                        point[axis_index] if axis_index < 2 else 0.0
                    )
        for joint in ("hip", "knee"):
            point = positions[f"joint.{joint}.position"]
            for axis_index, axis in enumerate(("x", "y", "z")):
                columns[f"joint.{joint}.position.{axis}"].append(
                    point[axis_index] if axis_index < 2 else 0.0
                )
    ordered_columns: dict[str, tuple[float, ...]] = {}
    for name in native_descriptors.OPENSIM_OC_SAMPLE_COLUMNS:
        values = columns[name]
        if len(values) != len(finest_times) or any(not math.isfinite(value) for value in values):
            raise contract.OpenSimEngineError(f"native column {name!r} is incomplete or not finite")
        ordered_columns[name] = tuple(values)
    methods = fixture.methods_declaration(
        task=int(task),
        segments=oracle.segments,
        steps_per_segment=oracle.steps_per_segment,
        coarse_steps_per_segment=oracle.coarse_steps_per_segment,
        tracking_weight=oracle.tracking_weight,
    )
    if solver_versions is None:
        raise contract.OpenSimEngineError("no real solver banner was observed")
    ipopt_version, mumps_version = solver_versions
    solver = {
        "solver_class": "MocoCasADiSolver",
        "optimizer": f"IPOPT {ipopt_version} + MUMPS {mumps_version}",
        "ipopt_version": ipopt_version,
        "mumps_version": mumps_version,
        "transcription_scheme": fixture.TRANSCRIPTION_SCHEME,
        "optim_convergence_tolerance": fixture.OPTIM_CONVERGENCE_TOLERANCE,
        "optim_constraint_tolerance": fixture.OPTIM_CONSTRAINT_TOLERANCE,
        "optim_hessian_approximation": fixture.HESSIAN_APPROXIMATION,
        "multibody_dynamics_mode": fixture.DYNAMICS_MODE,
        "parallel": 0,
        "max_iterations": int(max_iterations),
    }
    initial_guess = fixture.initial_guess_declaration()
    oracle_info = {
        "method": fixture.ORACLE_METHOD,
        "segments": oracle.segments,
        "steps_per_segment": oracle.steps_per_segment,
        "coarse_steps_per_segment": oracle.coarse_steps_per_segment,
        "objective": oracle.objective,
        "coarse_objective": oracle.coarse_objective,
        "discretization_error": oracle.discretization_error,
        "step_halving_relative_change": oracle.step_halving_relative_change,
        "shooting_residual_max": oracle.shooting_residual_max,
        "iterations": oracle.iterations,
        "control_bound": float(control_bound),
        "tracking_weight": oracle.tracking_weight,
    }
    return EngineResult(
        columns=ordered_columns,
        rows=len(finest_times),
        task=int(task),
        task_name=fixture.TASK_NAMES[int(task)],
        task_statement=fixture.TASK_STATEMENTS[int(task)],
        control_bound=float(control_bound),
        mesh_intervals=int(mesh_intervals),
        max_iterations=int(max_iterations),
        levels=tuple(level_records),
        gates=gates,
        summary=summary,
        oracle=oracle_info,
        control_comparison=tuple(control_comparison),
        methods=methods,
        solver=solver,
        initial_guess=initial_guess,
        model_sha256=hashlib.sha256(bytes(model_bytes)).hexdigest(),
        reference_sha256=hashlib.sha256(bytes(reference_bytes)).hexdigest(),
        problem_sha256=hashlib.sha256(bytes(problem_bytes)).hexdigest(),
        sample_spacing_s=float(sample_spacing),
        progress_mode=progress_mode,
    )
