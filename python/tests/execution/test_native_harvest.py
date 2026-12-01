"""Harvest/publication checks for the non-activating native evidence path."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from dynamisbench.evidence.bundle import RunOutcome
from dynamisbench.evidence.staging import create_staging_bundle, finalize_bundle
from dynamisbench.execution.native_contract import NativeEvidenceError
from dynamisbench.execution.native_harvest import (
    NativeHarvestRequest,
    harvest_native_output,
)
from dynamisbench.workspace import initialize_workspace
from tests.execution.test_native_contract import (
    ADAPTER,
    FINGERPRINT,
    RUN_ID,
    _test_descriptor,
    _test_policy,
    _write_set,
)


def _request():
    descriptor = _test_descriptor()
    return NativeHarvestRequest(
        policy=_test_policy(),
        descriptor=descriptor,
        run_id=RUN_ID,
        execution_fingerprint=FINGERPRINT,
        adapter=ADAPTER,
        admission_binding_digest="b" * 64,
        input_view_digest="c" * 64,
        runtime_closure_digest="d" * 64,
    )


@pytest.fixture
def workspace(tmp_path: Path):
    return initialize_workspace(tmp_path / "source", tmp_path / "evidence")


def test_a_valid_native_set_is_copied_validated_and_published(tmp_path: Path, workspace) -> None:
    scratch = tmp_path / "scratch"
    _write_set(scratch / "native", _test_descriptor())
    bundle = create_staging_bundle(workspace, RUN_ID)
    verification = harvest_native_output(
        scratch,
        bundle,
        _request(),
        process_tree_empty=True,
        stdin_delivered=True,
    )
    assert verification.outcome == "verified"
    native = bundle.path / "native"
    assert {path.name for path in native.iterdir()} == {
        "index.json",
        "record.json",
        "samples.parquet",
        "verification.json",
    }
    sealed = finalize_bundle(bundle, RunOutcome.SUCCEEDED)
    assert "native/verification.json" in {entry.relative_path for entry in sealed.manifest.files}


def test_an_invalid_native_set_publishes_nothing(tmp_path: Path, workspace) -> None:
    scratch = tmp_path / "scratch"
    source = scratch / "native"
    _write_set(source, _test_descriptor())
    (source / "index.json").write_bytes(b"{}")
    bundle = create_staging_bundle(workspace, RUN_ID)
    with pytest.raises(NativeEvidenceError):
        harvest_native_output(
            scratch,
            bundle,
            _request(),
            process_tree_empty=True,
            stdin_delivered=True,
        )
    assert not (bundle.path / "native").exists()


def test_a_source_mutation_during_copy_publishes_nothing(
    tmp_path: Path, workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = tmp_path / "scratch"
    source = scratch / "native"
    _write_set(source, _test_descriptor())
    bundle = create_staging_bundle(workspace, RUN_ID)
    import dynamisbench.execution.native_harvest as harvest

    original = harvest._copy_opened_sources

    def _mutating_copy(opened, destination, descriptor, policy) -> None:
        original(opened, destination, descriptor, policy)
        (source / "record.json").write_bytes((source / "record.json").read_bytes() + b" ")

    monkeypatch.setattr(harvest, "_copy_opened_sources", _mutating_copy)
    with pytest.raises(NativeEvidenceError, match="changed during the copy"):
        harvest_native_output(
            scratch,
            bundle,
            _request(),
            process_tree_empty=True,
            stdin_delivered=True,
        )
    assert not (bundle.path / "native").exists()


def test_a_preexisting_native_directory_is_not_overwritten(tmp_path: Path, workspace) -> None:
    scratch = tmp_path / "scratch"
    _write_set(scratch / "native", _test_descriptor())
    bundle = create_staging_bundle(workspace, RUN_ID)
    existing = bundle.path / "native"
    existing.mkdir()
    (existing / "sentinel.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(NativeEvidenceError, match="already has a native directory"):
        harvest_native_output(
            scratch,
            bundle,
            _request(),
            process_tree_empty=True,
            stdin_delivered=True,
        )
    assert (existing / "sentinel.txt").read_text(encoding="utf-8") == "keep"


def test_an_unproven_process_tree_refuses(tmp_path: Path, workspace) -> None:
    scratch = tmp_path / "scratch"
    _write_set(scratch / "native", _test_descriptor())
    bundle = create_staging_bundle(workspace, RUN_ID)
    with pytest.raises(NativeEvidenceError, match="process tree"):
        harvest_native_output(
            scratch,
            bundle,
            _request(),
            process_tree_empty=False,
            stdin_delivered=True,
        )
    assert not (bundle.path / "native").exists()


def test_an_unreaped_worker_refuses_before_reading_scratch(tmp_path: Path, workspace) -> None:
    """No untrusted source inspection may precede proof of process-tree emptiness."""
    bundle = create_staging_bundle(workspace, RUN_ID)
    with pytest.raises(NativeEvidenceError, match="process tree"):
        harvest_native_output(
            tmp_path / "scratch-does-not-exist",
            bundle,
            _request(),
            process_tree_empty=False,
            stdin_delivered=True,
        )
    assert not (bundle.path / "native").exists()


def test_an_undelivered_request_refuses_before_reading_scratch(tmp_path: Path, workspace) -> None:
    bundle = create_staging_bundle(workspace, RUN_ID)
    with pytest.raises(NativeEvidenceError, match="fully delivered"):
        harvest_native_output(
            tmp_path / "scratch-does-not-exist",
            bundle,
            _request(),
            process_tree_empty=True,
            stdin_delivered=False,
        )


def test_a_closed_staging_bundle_refuses_before_inspecting_worker_output(
    tmp_path: Path, workspace
) -> None:
    bundle = create_staging_bundle(workspace, RUN_ID)
    bundle.close_for_payload()
    with pytest.raises(NativeEvidenceError, match="closed"):
        harvest_native_output(
            tmp_path / "scratch-does-not-exist",
            bundle,
            _request(),
            process_tree_empty=True,
            stdin_delivered=True,
        )


def test_supervisor_private_copy_never_resides_in_worker_scratch(
    tmp_path: Path, workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    import dynamisbench.execution.native_harvest as harvest

    scratch = tmp_path / "scratch"
    _write_set(scratch / "native", _test_descriptor())
    bundle = create_staging_bundle(workspace, RUN_ID)
    observed: list[Path] = []
    original = harvest._copy_opened_sources

    def inspected_copy(opened, destination, descriptor, policy) -> None:
        observed.append(destination.parent)
        original(opened, destination, descriptor, policy)

    monkeypatch.setattr(harvest, "_copy_opened_sources", inspected_copy)
    harvest_native_output(
        scratch,
        bundle,
        _request(),
        process_tree_empty=True,
        stdin_delivered=True,
    )
    assert observed == [bundle.path]
    assert not list(scratch.glob(".native-copy-*"))
    assert not list(bundle.path.glob(".native-copy-*"))


def test_published_native_bytes_are_the_validated_private_copy(
    tmp_path: Path, workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The publication path must not re-copy bytes after their verification."""
    import dynamisbench.execution.native_harvest as harvest

    scratch = tmp_path / "scratch"
    _write_set(scratch / "native", _test_descriptor())
    bundle = create_staging_bundle(workspace, RUN_ID)

    def forbid_copy(*_args, **_kwargs) -> None:
        raise AssertionError("a validated native set must be renamed, not copied again")

    monkeypatch.setattr(harvest.shutil, "copyfile", forbid_copy)
    verification = harvest_native_output(
        scratch,
        bundle,
        _request(),
        process_tree_empty=True,
        stdin_delivered=True,
    )
    assert verification.outcome == "verified"
    assert (bundle.path / "native" / "verification.json").is_file()


def test_concurrent_native_destination_cannot_replace_an_existing_directory(
    tmp_path: Path, workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The final publish must refuse even when a destination appears after admission."""
    import dynamisbench.execution.native_harvest as harvest

    scratch = tmp_path / "scratch"
    _write_set(scratch / "native", _test_descriptor())
    bundle = create_staging_bundle(workspace, RUN_ID)
    original = harvest._publish_directory_noreplace

    def raced_publish(source: Path, destination: Path) -> None:
        destination.mkdir()
        (destination / "sentinel.txt").write_text("keep", encoding="utf-8")
        original(source, destination)

    monkeypatch.setattr(harvest, "_publish_directory_noreplace", raced_publish)
    with pytest.raises(NativeEvidenceError, match="without replacement"):
        harvest_native_output(
            scratch,
            bundle,
            _request(),
            process_tree_empty=True,
            stdin_delivered=True,
        )
    assert (bundle.path / "native" / "sentinel.txt").read_text(encoding="utf-8") == "keep"
    assert not list(bundle.path.glob(".native-copy-*"))


def test_verification_write_failure_rolls_back_published_native_directory(
    tmp_path: Path, workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No native success directory survives a failed last-write verification record."""
    from dynamisbench.evidence.staging import StagingBundle

    scratch = tmp_path / "scratch"
    _write_set(scratch / "native", _test_descriptor())
    bundle = create_staging_bundle(workspace, RUN_ID)

    def fail_verification(self, relative_path, data) -> None:
        raise OSError("injected supervisor staging write failure")

    monkeypatch.setattr(StagingBundle, "write_payload", fail_verification)
    with pytest.raises(OSError, match="injected supervisor"):
        harvest_native_output(
            scratch,
            bundle,
            _request(),
            process_tree_empty=True,
            stdin_delivered=True,
        )
    assert not (bundle.path / "native").exists()
    assert not list(bundle.path.glob(".native-copy-*"))


def test_a_source_symlink_at_an_expected_name_is_refused(tmp_path: Path, workspace) -> None:
    """S1: a path swapped to a link is not followed into the native copy."""
    scratch = tmp_path / "scratch"
    source = scratch / "native"
    _write_set(source, _test_descriptor())
    target = source / "record.json"
    link = source / "samples.parquet"
    link.unlink()
    try:
        link.symlink_to(target)
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("host symlink privilege is unavailable")
        raise
    bundle = create_staging_bundle(workspace, RUN_ID)
    with pytest.raises(NativeEvidenceError, match="link|could not be opened"):
        harvest_native_output(
            scratch,
            bundle,
            _request(),
            process_tree_empty=True,
            stdin_delivered=True,
        )
    assert not (bundle.path / "native").exists()


def test_a_source_hardlink_at_an_expected_name_is_refused(tmp_path: Path, workspace) -> None:
    """S1: a hardlinked entry has a second pathname and is not self-contained."""
    scratch = tmp_path / "scratch"
    source = scratch / "native"
    _write_set(source, _test_descriptor())
    link = source / "samples.parquet"
    link.unlink()
    os.link(source / "record.json", link)
    bundle = create_staging_bundle(workspace, RUN_ID)
    with pytest.raises(NativeEvidenceError, match="link"):
        harvest_native_output(
            scratch,
            bundle,
            _request(),
            process_tree_empty=True,
            stdin_delivered=True,
        )
    assert not (bundle.path / "native").exists()


def test_a_refusal_does_not_disclose_the_absolute_source_path(tmp_path: Path, workspace) -> None:
    """S2: operator-visible refusals carry no absolute worker/host path."""
    bundle = create_staging_bundle(workspace, RUN_ID)
    with pytest.raises(NativeEvidenceError) as raised:
        harvest_native_output(
            tmp_path / "missing-scratch",
            bundle,
            _request(),
            process_tree_empty=True,
            stdin_delivered=True,
        )
    assert str(tmp_path) not in str(raised.value)
    assert str(tmp_path) not in raised.value.as_refusal().message
