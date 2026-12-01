"""Supervisor-owned copying and publication of a validated native output set.

This is the non-activating C2 half of the proposed ADR-027. It copies a worker's
``scratch/native`` into a private supervisor-owned directory, validates the *copy*, and
publishes the validated bytes into a staging bundle create-if-absent. Verification is
written last. It does not launch a worker, decide a run outcome, seal evidence, or expose
a route.

The source scratch is untrusted. The exact descriptor files are opened once with an
anchored, no-follow handle; the copy is read from those held handles, so a pathname swap
after enumeration cannot change the bytes. POSIX uses an opened parent directory plus
``dir_fd``; Windows uses ``CreateFileW`` with ``FILE_FLAG_OPEN_REPARSE_POINT``. A link, a
hardlink, a non-regular file, a name outside the descriptor, a size change during the copy,
or a changed source after the copy refuses the whole set. No partial ``native/`` directory
is published.
"""

from __future__ import annotations

import ctypes
import importlib
import os
import shutil
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from dynamisbench.evidence.bundle import RunId, is_link_or_reparse_point
from dynamisbench.evidence.staging import StagingBundle
from dynamisbench.execution.contracts import WorkerAdapterIdentity
from dynamisbench.execution.native_contract import (
    MAX_NATIVE_JSON_BYTES,
    NATIVE_DIRECTORY,
    NATIVE_INDEX_FILE,
    NativeEvidenceError,
    NativeOutputDescriptor,
    NativeOutputPolicy,
    NativeVerification,
    safe_native_detail,
    validate_native_set,
)
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.planning.runspec import ExecutionFingerprint

__all__ = ["NativeHarvestRequest", "harvest_native_output"]

READ_CHUNK_BYTES: Final = 1024 * 1024
_FILE_ATTRIBUTE_REPARSE_POINT: Final = 0x400
_INVALID_HANDLE_VALUE: Final = ctypes.c_void_p(-1).value


@dataclass(frozen=True, slots=True)
class NativeHarvestRequest:
    """The trusted values the supervisor already holds for one native-enabled run.

    The policy and descriptor are selected operational configuration; the digests are
    supervisor-authored admission facts. None of them is supplied by the worker.
    """

    policy: NativeOutputPolicy
    descriptor: NativeOutputDescriptor
    run_id: RunId
    execution_fingerprint: ExecutionFingerprint
    adapter: WorkerAdapterIdentity
    admission_binding_digest: str | None = None
    input_view_digest: str | None = None
    runtime_closure_digest: str | None = None

    def is_bound(self) -> bool:
        """Whether the caller supplied all three supervisor provenance digests.

        A protected caller leaves them unset: the supervisor derives them from the measured
        attempt. An unprotected caller must supply them, because no other authority binds the
        harvest to the run.
        """
        return all(
            value is not None
            for value in (
                self.admission_binding_digest,
                self.input_view_digest,
                self.runtime_closure_digest,
            )
        )


@dataclass(frozen=True, slots=True)
class _OpenedSource:
    """One held source handle and the size observed on it."""

    name: str
    descriptor: int
    size_bytes: int


def _list_names(source: Path, directory_fd: int | None) -> list[str]:
    """List the source names, preferably from the already-opened directory."""
    if directory_fd is not None:
        return os.listdir(directory_fd)
    return [entry.name for entry in os.scandir(source)]


def _open_source_directory(source: Path) -> int | None:
    """Open the source directory itself, anchored where the platform supports it."""
    if sys.platform == "win32":
        return None
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        return os.open(source, flags)
    except OSError as error:
        raise NativeEvidenceError(
            "the worker's native directory could not be opened as a plain directory "
            f"({safe_native_detail(error)})"
        ) from error


def _open_windows_no_follow(path: Path) -> int:
    """Open one final path component with reparse-point semantics on Windows.

    ``os.O_NOFOLLOW`` does not exist on Windows. ``CreateFileW`` with
    ``FILE_FLAG_OPEN_REPARSE_POINT`` opens the directory entry itself rather than following a
    symlink/junction target; the opened handle is then rejected if its attributes still show a
    reparse point. The handle becomes a normal file descriptor through ``msvcrt``.
    """
    msvcrt = importlib.import_module("msvcrt")
    win_dll = ctypes.__dict__["WinDLL"]
    kernel32 = win_dll("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = (
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    )
    create_file.restype = ctypes.c_void_p
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = (ctypes.c_void_p,)
    close_handle.restype = ctypes.c_int
    handle = create_file(
        str(path),
        0x80000000,  # GENERIC_READ
        0x00000001 | 0x00000002 | 0x00000004,  # FILE_SHARE_READ/WRITE/DELETE
        None,
        3,  # OPEN_EXISTING
        0x00200000 | 0x00000080,  # FILE_FLAG_OPEN_REPARSE_POINT | FILE_ATTRIBUTE_NORMAL
        None,
    )
    if handle is None or int(handle) == _INVALID_HANDLE_VALUE:
        raise OSError(
            ctypes.__dict__["get_last_error"](),
            "CreateFileW refused the native entry",
        )
    try:
        return msvcrt.open_osfhandle(
            handle,
            os.O_RDONLY | getattr(os, "O_BINARY", 0),
        )
    except OSError:
        close_handle(handle)
        raise


def _open_regular(
    source: Path,
    name: str,
    directory_fd: int | None,
    limit: int,
) -> _OpenedSource:
    """Open one expected regular file with a held, no-follow handle."""
    try:
        if directory_fd is not None:
            descriptor = os.open(
                name,
                os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0),
                dir_fd=directory_fd,
            )
        elif sys.platform == "win32":
            descriptor = _open_windows_no_follow(source / name)
        else:
            descriptor = os.open(
                source / name,
                os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
            )
    except OSError as error:
        raise NativeEvidenceError(
            f"a native file could not be opened ({safe_native_detail(error)})"
        ) from error
    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise NativeEvidenceError(
                "the worker's native output contains a link, hardlink, or non-regular file"
            )
        if info.st_size > limit:
            raise NativeEvidenceError(f"a native file is larger than the {limit}-byte bound")
        return _OpenedSource(name=name, descriptor=descriptor, size_bytes=info.st_size)
    except BaseException:
        os.close(descriptor)
        raise


def _open_source_set(
    source: Path,
    descriptor: NativeOutputDescriptor,
    policy: NativeOutputPolicy,
) -> dict[str, _OpenedSource]:
    """Open the exact descriptor files once, and hold those handles through the copy."""
    try:
        info = source.lstat()
    except OSError as error:
        raise NativeEvidenceError(
            f"the worker's native directory could not be read ({safe_native_detail(error)})"
        ) from error
    if is_link_or_reparse_point(source) or not stat.S_ISDIR(info.st_mode):
        raise NativeEvidenceError("the worker's native output is not a plain directory")

    directory_fd = _open_source_directory(source)
    expected = {NATIVE_INDEX_FILE, *descriptor.names}
    opened: dict[str, _OpenedSource] = {}
    try:
        try:
            names = set(_list_names(source, directory_fd))
        except OSError as error:
            raise NativeEvidenceError(
                f"the worker's native directory could not be listed ({safe_native_detail(error)})"
            ) from error
        if names != expected:
            raise NativeEvidenceError(
                "the worker's native output is not the exact descriptor file set "
                f"(missing {sorted(expected - names)}, extra {sorted(names - expected)})"
            )
        for name in sorted(expected):
            limit = (
                min(policy.max_json_bytes, MAX_NATIVE_JSON_BYTES)
                if name == NATIVE_INDEX_FILE
                else policy.max_file_bytes
            )
            opened[name] = _open_regular(source, name, directory_fd, limit)
        # The exact set is rechecked after the handles are held. A file added after this
        # point cannot enter the copy; a file removed or replaced at a path does not change
        # the bytes read through the held handle.
        try:
            names_after = set(_list_names(source, directory_fd))
        except OSError as error:
            raise NativeEvidenceError(
                "the worker's native directory changed while it was opened "
                f"({safe_native_detail(error)})"
            ) from error
        if names_after != expected:
            raise NativeEvidenceError("the worker's native file set changed while it was opened")
        return opened
    except BaseException:
        for item in opened.values():
            os.close(item.descriptor)
        raise
    finally:
        if directory_fd is not None:
            os.close(directory_fd)


def _copy_from_handle(descriptor: int, destination: Path, limit: int) -> None:
    """Copy one held source handle into a private destination, bounded and rewindable."""
    try:
        os.lseek(descriptor, 0, os.SEEK_SET)
        with destination.open("wb") as handle:
            total = 0
            while True:
                chunk = os.read(descriptor, min(READ_CHUNK_BYTES, limit + 1 - total))
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise NativeEvidenceError(
                        f"a native file is larger than the {limit}-byte bound"
                    )
                handle.write(chunk)
    except OSError as error:
        raise NativeEvidenceError(
            f"a native file could not be copied ({safe_native_detail(error)})"
        ) from error


def _copy_opened_sources(
    opened: dict[str, _OpenedSource],
    destination: Path,
    descriptor: NativeOutputDescriptor,
    policy: NativeOutputPolicy,
) -> None:
    """Copy the held descriptor files into the private supervisor-owned tree."""
    for name in sorted(opened):
        limit = (
            min(policy.max_json_bytes, MAX_NATIVE_JSON_BYTES)
            if name == NATIVE_INDEX_FILE
            else policy.max_file_bytes
        )
        _copy_from_handle(opened[name].descriptor, destination / name, limit)


def _source_unchanged(source: Path, opened: dict[str, _OpenedSource]) -> bool:
    """Detect a source pathname/size change after the held-handle copy.

    This is detection only. The authoritative bytes are the ones already read from the
    held handles; this check refuses a set whose pathname set or size changed while it was
    being harvested.
    """
    try:
        current = {entry.name: Path(entry.path).lstat() for entry in os.scandir(source)}
    except OSError:
        return False
    if set(current) != set(opened):
        return False
    for name, info in current.items():
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT
            or info.st_size != opened[name].size_bytes
        ):
            return False
    return True


def _publish_directory_noreplace(source: Path, destination: Path) -> None:
    """Atomically publish a validated staging directory without replacing a competitor.

    Both paths live under the same supervisor-controlled staging bundle. Linux requires
    renameat2(RENAME_NOREPLACE); Windows os.rename refuses an existing destination.
    Do not fall back to os.replace or a racy check-then-rename on another platform.
    """
    if sys.platform == "win32":
        try:
            os.rename(source, destination)
        except OSError as error:
            raise NativeEvidenceError(
                "the native output could not be published without replacement "
                f"({safe_native_detail(error)})"
            ) from error
        return
    if sys.platform != "linux":
        raise NativeEvidenceError("atomic native publication is unsupported on this platform")

    try:
        library = ctypes.CDLL(None, use_errno=True)
        renameat2 = library.renameat2
    except (OSError, AttributeError) as error:
        raise NativeEvidenceError(
            "atomic native publication requires Linux renameat2(RENAME_NOREPLACE)"
        ) from error
    renameat2.argtypes = (
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    )
    renameat2.restype = ctypes.c_int
    at_fdcwd = -100
    rename_noreplace = 1
    if (
        renameat2(
            at_fdcwd,
            os.fsencode(source),
            at_fdcwd,
            os.fsencode(destination),
            rename_noreplace,
        )
        != 0
    ):
        error_number = ctypes.get_errno()
        raise NativeEvidenceError(
            "the native output could not be published without replacement "
            f"({type(OSError(error_number, os.strerror(error_number))).__name__}"
            f"(errno={error_number}))"
        )


def harvest_native_output(
    scratch: Path,
    bundle: StagingBundle,
    request: NativeHarvestRequest,
    *,
    process_tree_empty: bool,
    stdin_delivered: bool,
) -> NativeVerification:
    """Copy, validate, and publish a native set into staging, or publish nothing.

    ``scratch`` is the supervisor-created worker working directory. Only after a proven
    process-tree exit does the function open ``scratch/native``, hold the exact source
    handles, copy from them into the supervisor-owned staging root, validate the copy, and
    publish the complete set with a directory rename. Verification is written last. A
    failure removes the private copies and leaves no ``native/`` success set.
    """
    # Observe lifecycle authority before looking at worker-controlled output: even
    # copying untrusted bytes is not permitted while the worker tree is still alive.
    if not process_tree_empty:
        raise NativeEvidenceError("the worker process tree was not proven empty before harvest")
    if not stdin_delivered:
        raise NativeEvidenceError("the worker request was not fully delivered before harvest")
    if not bundle.accepts_payload:
        raise NativeEvidenceError("the staging bundle is closed for native publication")
    if not request.is_bound():
        raise NativeEvidenceError(
            "the native harvest request has no supervisor-acquired provenance digests"
        )
    admission_binding_digest = request.admission_binding_digest
    input_view_digest = request.input_view_digest
    runtime_closure_digest = request.runtime_closure_digest
    assert admission_binding_digest is not None
    assert input_view_digest is not None
    assert runtime_closure_digest is not None

    source = scratch / NATIVE_DIRECTORY
    destination = bundle.path / NATIVE_DIRECTORY
    if destination.exists() or destination.is_symlink():
        raise NativeEvidenceError("the staging bundle already has a native directory")

    opened = _open_source_set(source, request.descriptor, request.policy)
    # Keep the private tree in staging; the protected worker cannot access it under the
    # adopted launch allowlist/DACL.
    private_root = Path(tempfile.mkdtemp(prefix=".native-copy-", dir=bundle.path))
    try:
        _copy_opened_sources(opened, private_root, request.descriptor, request.policy)
        if not _source_unchanged(source, opened):
            raise NativeEvidenceError("the worker's native output changed during the copy")
        verification = validate_native_set(
            private_root,
            policy=request.policy,
            descriptor=request.descriptor,
            run_id=request.run_id,
            execution_fingerprint=request.execution_fingerprint,
            adapter=request.adapter,
            admission_binding_digest=admission_binding_digest,
            input_view_digest=input_view_digest,
            runtime_closure_digest=runtime_closure_digest,
            process_tree_empty=process_tree_empty,
            stdin_delivered=stdin_delivered,
        )
        # Publish the exact validated inode tree, without a second post-verification
        # copy. A concurrent destination cannot be replaced on either platform.
        _publish_directory_noreplace(private_root, destination)
        try:
            bundle.write_payload(
                f"{NATIVE_DIRECTORY}/verification.json",
                canonical_semantic_bytes(verification),
            )
        except Exception:
            shutil.rmtree(destination, ignore_errors=True)
            raise
        return verification
    finally:
        for item in opened.values():
            os.close(item.descriptor)
        shutil.rmtree(private_root, ignore_errors=True)
