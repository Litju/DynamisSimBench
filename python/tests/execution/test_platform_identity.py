"""Windows worker platform discovery must not depend on WMI or inherited variables."""

from __future__ import annotations

import platform
import sys

import pytest

from dynamisbench.adapters.mujoco import platform_identity, reference
from dynamisbench.adapters.mujoco.squat import pins as squat_pins


def _qualified_machine() -> tuple[str, str]:
    if sys.platform == "win32":
        return "AMD64", "windows-x86-64"
    return "x86_64", "linux-x86-64"


def test_both_adapters_map_a_qualified_machine_to_their_platform_tag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    machine, expected = _qualified_machine()
    monkeypatch.setattr(reference, "host_machine", lambda: machine)
    monkeypatch.setattr(squat_pins, "host_machine", lambda: machine)

    assert reference.platform_tag() == expected
    assert squat_pins.platform_tag() == expected


def test_both_adapters_refuse_an_unqualified_machine_with_observed_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reference, "host_machine", lambda: "ARM64")
    monkeypatch.setattr(squat_pins, "host_machine", lambda: "ARM64")

    with pytest.raises(reference.ReferencePlatformError, match="machine='ARM64'"):
        reference.platform_tag()
    with pytest.raises(squat_pins.SquatAuthorityError, match="machine='ARM64'"):
        squat_pins.platform_tag()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX platform discovery probe")
def test_posix_host_machine_reads_platform_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")

    assert platform_identity.host_machine() == "x86_64"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows WMI/environment regression")
def test_windows_host_machine_survives_wmi_failure_with_sanitized_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(platform, "_uname_cache", None)
    healthy_machine = platform.machine()
    assert healthy_machine
    for name in ("PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432"):
        monkeypatch.delenv(name, raising=False)
    if hasattr(platform, "_wmi_query"):

        def fail_wmi(*_args: object, **_kwargs: object) -> None:
            raise OSError("simulated transient WMI query failure")

        monkeypatch.setattr(platform, "_wmi_query", fail_wmi)
    monkeypatch.setattr(platform, "_uname_cache", None)

    # This is the exact fragile state the isolated, sanitized worker exposed.
    assert platform.machine() == ""
    assert platform_identity.host_machine() == healthy_machine
    if healthy_machine.lower() in {"amd64", "x86_64", "x64"}:
        assert reference.platform_tag() == "windows-x86-64"
        assert squat_pins.platform_tag() == "windows-x86-64"
    else:
        with pytest.raises(reference.ReferencePlatformError):
            reference.platform_tag()
        with pytest.raises(squat_pins.SquatAuthorityError):
            squat_pins.platform_tag()
