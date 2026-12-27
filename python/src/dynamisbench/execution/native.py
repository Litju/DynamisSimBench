"""Compatibility exports for a worker that writes the native index.

The supervisor-owned contract lives in :mod:`dynamisbench.execution.native_contract` and the
harvest in :mod:`dynamisbench.execution.native_harvest`. A worker only needs the directory and
index names plus :class:`NativeIndex` and :func:`native_file_entry`; this module re-exports
exactly that surface so worker code does not import the supervisor-side harvest.
"""

from __future__ import annotations

from dynamisbench.execution.native_contract import (
    NATIVE_DIRECTORY,
    NATIVE_INDEX_FILE,
    NativeFileEntry,
    NativeIndex,
    native_file_entry,
)

__all__ = [
    "NATIVE_DIRECTORY",
    "NATIVE_INDEX_FILE",
    "NativeFileEntry",
    "NativeIndex",
    "native_file_entry",
]
