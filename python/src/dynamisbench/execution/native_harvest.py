"""Supervisor-owned copying and publication of a validated native output set.

This is the non-activating C2 half of the proposed ADR-027. It copies a worker's
``scratch/native`` into a private supervisor-owned directory, validates the *copy*, and
publishes the validated bytes into a staging bundle create-if-absent. Verification is
written last. It does not launch a worker, decide a run outcome, seal evidence, or expose
a route.

The source scratch is untrusted. A link, a hardlink, a non-regular file, a name outside
the descriptor, a size change during the copy, or a changed source after the copy refuses
the whole set. No partial ``native/`` directory is published.
"""

from __future__ import annotations

import ctypes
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
    validate_native_set,
)
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.planning.runspec import ExecutionFingerprint

__all__ = ["NativeHarvestRequest", "harvest_native_output"]

READ_CHUNK_BYTES: Final = 1024 * 1024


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
    admission_binding_digest: str
    input_view_digest: str
    runtime_closure_digest: str


def _source_names(source: Path, descriptor: NativeOutputDescriptor) -> dict[str, int]:
    """Enumerate the untrusted source directory and return its exact name/size set."""
    try:
        info = source.lstat()
    except OSError as error:
        raise NativeEvidenceError(
            f"the worker's native directory could not be read: {error}"
        ) from error
    if is_link_or_reparse_point(source) or not stat.S_ISDIR(info.st_mode):
        raise NativeEvidenceError("the worker's native output is not a plain directory")
    sizes: dict[str, int] = {}
    try:
        entries = sorted(os.scandir(source), key=lambda entry: entry.name)
    except OSError as error:
        raise NativeEvidenceError(
            f"the worker's native directory could not be listed: {error}"
        ) from error
    for entry in entries:
        path = Path(entry.path)
        try:
            entry_info = path.lstat()
        except OSError as error:
            raise NativeEvidenceError(
                f"a native entry disappeared while it was inspected: {error}"
            ) from error
        if (
            is_link_or_reparse_point(path)
            or not stat.S_ISREG(entry_info.st_mode)
            or entry_info.st_nlink != 1
        ):
            raise NativeEvidenceError(
                "the worker's native output contains a link, hardlink, or non-regular file"
            )
        sizes[entry.name] = entry_info.st_size
    expected = {NATIVE_INDEX_FILE, *descriptor.names}
    if set(sizes) != expected:
        raise NativeEvidenceError(
            "the worker's native output is not the exact descriptor file set "
            f"(missing {sorted(expected - set(sizes))}, extra {sorted(set(sizes) - expected)})"
        )
    return sizes


def _copy_regular(source: Path, destination: Path, limit: int) -> None:
    """Copy one regular, singly-linked, no-follow file in bounded memory."""
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(source, flags)
    except OSError as error:
        raise NativeEvidenceError(f"a native file could not be opened: {error}") from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise NativeEvidenceError("a native entry is not one regular, singly-linked file")
        if info.st_size > limit:
            raise NativeEvidenceError(f"a native file is larger than the {limit}-byte bound")
        with destination.open("wb") as handle:
            remaining = limit + 1
            while remaining > 0:
                chunk = os.read(descriptor, min(READ_CHUNK_BYTES, remaining))
                if not chunk:
                    break
                handle.write(chunk)
                remaining -= len(chunk)
    finally:
        os.close(descriptor)


def _copy_tree(
    source: Path,
    destination: Path,
    descriptor: NativeOutputDescriptor,
    policy: NativeOutputPolicy,
) -> None:
    """Copy the exact descriptor files from the untrusted source into a private tree."""
    for name in sorted({NATIVE_INDEX_FILE, *descriptor.names}):
        limit = (
            min(policy.max_json_bytes, MAX_NATIVE_JSON_BYTES)
            if name == NATIVE_INDEX_FILE
            else policy.max_file_bytes
        )
        _copy_regular(source / name, destination / name, limit)


def _source_sizes(source: Path, descriptor: NativeOutputDescriptor) -> dict[str, int] | None:
    """Re-enumerate the source after the copy; a change refuses the harvest."""
    try:
        current = {entry.name: Path(entry.path).lstat() for entry in os.scandir(source)}
    except OSError:
        return None
    expected = {NATIVE_INDEX_FILE, *descriptor.names}
    if set(current) != expected:
        return None
    sizes: dict[str, int] = {}
    for name, info in current.items():
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return None
        sizes[name] = info.st_size
    return sizes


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
                f"the native output could not be published without replacement: {error}"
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
            "the native output could not be published without replacement: "
            f"{OSError(error_number, os.strerror(error_number))}"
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

    ``scratch`` is the supervisor-created worker working directory. Only after a
    proven process-tree exit does the function copy from ``scratch/native`` into
    the supervisor-owned staging root, validate the copy, and publish the
    complete set with a directory rename, and writes ``native/verification.json`` last.
    A failure removes the private copies and leaves no ``native/`` success set.

    :raises NativeEvidenceError: on any source, copy, validation or publication refusal.
    """
    # Observe lifecycle authority before looking at worker-controlled output: even
    # copying untrusted bytes is not permitted while the worker tree is still alive.
    if not process_tree_empty:
        raise NativeEvidenceError("the worker process tree was not proven empty before harvest")
    if not stdin_delivered:
        raise NativeEvidenceError("the worker request was not fully delivered before harvest")
    if not bundle.accepts_payload:
        raise NativeEvidenceError("the staging bundle is closed for native publication")

    source = scratch / NATIVE_DIRECTORY
    before = _source_names(source, request.descriptor)
    destination = bundle.path / NATIVE_DIRECTORY
    if destination.exists() or destination.is_symlink():
        raise NativeEvidenceError("the staging bundle already has a native directory")

    # The worker may write anywhere under scratch; a 'private' copy created there
    # is not supervisor-private. Keep both temporary trees under staging, which the
    # protected worker cannot access under the adopted launch allowlist/DACL.
    private_root = Path(tempfile.mkdtemp(prefix=".native-copy-", dir=bundle.path))
    try:
        _copy_tree(source, private_root, request.descriptor, request.policy)
        if _source_sizes(source, request.descriptor) != before:
            raise NativeEvidenceError("the worker's native output changed during the copy")
        verification = validate_native_set(
            private_root,
            policy=request.policy,
            descriptor=request.descriptor,
            run_id=request.run_id,
            execution_fingerprint=request.execution_fingerprint,
            adapter=request.adapter,
            admission_binding_digest=request.admission_binding_digest,
            input_view_digest=request.input_view_digest,
            runtime_closure_digest=request.runtime_closure_digest,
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
        shutil.rmtree(private_root, ignore_errors=True)
