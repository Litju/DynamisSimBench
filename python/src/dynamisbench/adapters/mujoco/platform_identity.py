"""Environment-independent host architecture discovery for isolated workers.

The supervisor rebuilds a worker's process environment from an explicit minimal mapping.
On Windows that mapping deliberately omits ``PROCESSOR_ARCHITECTURE`` and
``PROCESSOR_ARCHITEW6432``. Python's :func:`platform.machine` queries WMI first and falls
back to those environment variables, so a transient WMI failure under load makes it return
an empty string for a perfectly valid x86-64 worker. An empty architecture then refuses an
otherwise qualified execution for the wrong reason.

This module is the single discovery point for the two qualified adapter platform tags.
On Windows it asks the native ``GetNativeSystemInfo`` API for the host processor
architecture, which does not depend on the process environment or on a WMI query. On POSIX
:func:`platform.machine` already reads the kernel ``uname`` result directly. No fallback
invents an identity: an unrecognised or unqualified architecture remains a refusal in the
adapter's own authority check.
"""

from __future__ import annotations

import platform as _platform
import sys
from typing import Any, Final, cast

__all__ = ["host_machine"]

_WINDOWS_ARCHITECTURES: Final = {
    0: "x86",
    5: "ARM",
    6: "ia64",
    9: "AMD64",
    12: "ARM64",
}
"""``PROCESSOR_ARCHITECTURE_*`` values returned by ``GetNativeSystemInfo``."""


def _windows_host_machine() -> str:
    """Return the native Windows processor architecture without WMI or environment.

    ``GetNativeSystemInfo`` reports the architecture of the host, including the native
    architecture seen from a WOW64 process, matching the meaning of the previous WMI-backed
    ``platform.machine`` result. The kernel32 call has no failure return; an unavailable
    API is an error rather than a guessed or empty identity.
    """
    import ctypes

    class _SystemInfo(ctypes.Structure):
        _fields_ = [
            ("wProcessorArchitecture", ctypes.c_uint16),
            ("wReserved", ctypes.c_uint16),
            ("dwPageSize", ctypes.c_uint32),
            ("lpMinimumApplicationAddress", ctypes.c_void_p),
            ("lpMaximumApplicationAddress", ctypes.c_void_p),
            ("dwActiveProcessorMask", ctypes.c_size_t),
            ("dwNumberOfProcessors", ctypes.c_uint32),
            ("dwProcessorType", ctypes.c_uint32),
            ("dwAllocationGranularity", ctypes.c_uint32),
            ("wProcessorLevel", ctypes.c_uint16),
            ("wProcessorRevision", ctypes.c_uint16),
        ]

    kernel32: Any = cast(Any, ctypes).WinDLL("kernel32", use_last_error=True)
    get_native_system_info = kernel32.GetNativeSystemInfo
    get_native_system_info.argtypes = [ctypes.POINTER(_SystemInfo)]
    get_native_system_info.restype = None
    information = _SystemInfo()
    get_native_system_info(ctypes.byref(information))
    return _WINDOWS_ARCHITECTURES.get(int(information.wProcessorArchitecture), "")


def host_machine() -> str:
    """Return the host processor architecture as the qualified platform checks expect."""
    if sys.platform == "win32":
        return _windows_host_machine()
    return _platform.machine()
