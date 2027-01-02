"""Protected entry point for the RES-1010 OpenSim optimal-control producer.

The shared protected bootstrap applies the platform sandbox, pins the measured source and
input view, and imports this module only after the runtime and view are verified. The
worker parses one protocol-v1 request, proves the request names the pinned optimal-control
authority, verifies the exact supervisor-composed three-asset input view against its
binding, reconstructs the implementation identity from the measured source snapshot and
verified view asset digests, runs real OpenSim Moco optimal control on the verified view
bytes and writes native/ into the measured scratch directory only when every gate passes,
records the inside-sandbox probes, emits bounded structured solver stderr lines, and
emits one valid v1 response.

It never writes a consumption receipt, ``canonical/`` or an assessment. The supervisor's
native harvest validates the producer set and authors ``native/verification.json``. A
scientific refusal is a protocol-valid ``failed`` response, so it seals as a failed run.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Final

from dynamisbench.adapters.mujoco import protected_worker as reference_worker
from dynamisbench.adapters.mujoco.protected_contracts import (
    MAX_RECEIPT_BYTES,
    ProbeObservation,
    ProbeTargets,
    read_bounded_regular,
)
from dynamisbench.adapters.opensim.optimal_control import contract, engine, pins, worker
from dynamisbench.adapters.opensim.optimal_control.identity import (
    OpenSimOptimalControlImplementationIdentity,
    build_implementation_identity,
)
from dynamisbench.adapters.opensim.optimal_control.protected_view import (
    VerifiedOpenSimOptimalControlView,
    verify_view,
)
from dynamisbench.execution.contracts import WorkerRequest, WorkerResponse, WorkerStatus
from dynamisbench.identity import canonical_semantic_bytes
from dynamisbench.materialization import MaterializationError

__all__ = ["main"]

_MAX_FAILURE: Final = 200
_MAX_PROBE_BYTES: Final = 64 * 1024
_PROBE_FILE: Final = "probes.json"


def _bounded_text(error: BaseException) -> str:
    text = f"{type(error).__name__}: {error}"
    return text[:_MAX_FAILURE]


def _write_probes(scratch: Path, observations: tuple[Any, ...]) -> None:
    payload = [observation.model_dump(mode="json") for observation in observations]
    data = canonical_semantic_bytes(payload)
    if len(data) > _MAX_PROBE_BYTES:
        raise ValueError("the probe observation document exceeds its bound")
    (scratch / _PROBE_FILE).write_bytes(data)


def _verify_view(inputs: Path, request: WorkerRequest) -> VerifiedOpenSimOptimalControlView:
    view = verify_view(inputs, request)
    for package_path, expected in contract.ASSET_SHA256.items():
        if view.asset_digests.get(package_path) != expected:
            raise contract.OpenSimModelError(
                "the materialized optimal-control assets are not the reviewed fixture assets"
            )
    return view


def _identity(
    asset_digests: dict[str, str],
) -> OpenSimOptimalControlImplementationIdentity:
    """Reconstruct the identity from the measured source snapshot and verified view assets."""
    import dynamisbench

    source_root = Path(dynamisbench.__file__).resolve().parent.parent
    return build_implementation_identity(
        engine_version=engine.opensim_version(),
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        platform_tag=pins.platform_tag(),
        source_root=source_root,
        model_sha256=contract.MODEL_SHA256,
        asset_digests=asset_digests,
        verify_package_asset=False,
    )


def _response(
    request: WorkerRequest, *, status: WorkerStatus, message: str | None = None
) -> WorkerResponse:
    return WorkerResponse(
        run_id=request.run_id,
        execution_fingerprint=request.execution_fingerprint,
        environment=request.environment,
        adapter=request.adapter,
        status=status,
        message=message,
    )


def _probes(targets: ProbeTargets) -> tuple[ProbeObservation, ...]:
    """The inside-sandbox observations, including the packaged model-asset denial."""
    observations = [
        reference_worker._probe_read(
            targets.allowed_read, "allowed_input_read", expectation="allowed"
        ),
        reference_worker._probe_allowed_write(targets.allowed_write, targets.write_token),
        reference_worker._probe_tcp(targets.network_port),
        reference_worker._probe_udp(targets.network_udp_port),
        reference_worker._probe_raw(),
        reference_worker._probe_unix(targets.network_unix_path),
        reference_worker._probe_socketpair(),
        reference_worker._probe_io_uring(),
        reference_worker._probe_inherited_sockets(),
        reference_worker._probe_write(targets.runtime_write, "runtime_write"),
    ]
    observations.extend(
        reference_worker._probe_read(path, f"forbidden_read_{index}")
        for index, path in enumerate(targets.forbidden_reads)
    )
    observations.extend(
        reference_worker._probe_write(path, f"forbidden_write_{index}")
        for index, path in enumerate(targets.forbidden_writes)
    )
    observations.extend(
        reference_worker._probe_delete(path, f"forbidden_delete_{index}")
        for index, path in enumerate(targets.forbidden_deletes)
    )
    package_path = Path(contract.__file__).resolve().parent / contract.MODEL_ASSET_PATH
    package_present = package_path.exists()
    try:
        contract.model_bytes()
    except contract.OpenSimModelError:
        observations.append(
            ProbeObservation(
                name="package_model_asset",
                expectation="denied",
                observed="denied",
                detail=(
                    "the packaged OpenSim optimal-control model is present but not the "
                    "reviewed bytes"
                    if package_present
                    else "the packaged OpenSim optimal-control model is absent from the sandbox"
                ),
            )
        )
    except Exception as error:  # noqa: BLE001
        observations.append(
            ProbeObservation(
                name="package_model_asset",
                expectation="denied",
                observed="error",
                detail=type(error).__name__,
            )
        )
    else:
        observations.append(
            ProbeObservation(
                name="package_model_asset",
                expectation="denied",
                observed="allowed",
                detail="the packaged OpenSim optimal-control model was readable",
            )
        )
    return tuple(observations)


def _run(config: dict[str, Any]) -> int:
    del config
    request = reference_worker._read_request()
    scratch = Path(os.environ["DYNAMISBENCH_PROTECTED_SCRATCH"])
    inputs = Path(os.environ["DYNAMISBENCH_PROTECTED_INPUTS"])
    targets = ProbeTargets.model_validate_json(
        read_bounded_regular(scratch / "probe-targets.json", limit=MAX_RECEIPT_BYTES)
    )
    _write_probes(scratch, _probes(targets))

    emitter = worker._ProgressEmitter()
    try:
        configuration = worker.verify_authority(request)
        view = _verify_view(inputs, request)
        identity = _identity(view.asset_digests)
        outcome = worker.write_native(
            scratch,
            request,
            configuration,
            assets=view.assets,
            identity=identity,
            progress=emitter.emit,
        )
    except engine.SolverFailure as failure:
        emitter.outcome(failure)
        message = _bounded_text(failure)
        reference_worker._write_stderr(
            f"dynamisbench protected opensim optimal-control worker: {message}"
        )
        reference_worker._write_response(request, "failed", message)
        return 0
    except (
        contract.OpenSimError,
        MaterializationError,
        ValueError,
        OSError,
    ) as error:
        message = _bounded_text(error)
        reference_worker._write_stderr(
            f"dynamisbench protected opensim optimal-control worker: {message}"
        )
        reference_worker._write_response(request, "failed", message)
        return 0
    except Exception as error:  # noqa: BLE001 - fail closed without leaking a traceback
        message = f"the protected OpenSim optimal-control run failed ({type(error).__name__})"
        reference_worker._write_stderr(
            f"dynamisbench protected opensim optimal-control worker: {message}"
        )
        reference_worker._write_response(request, "failed", message)
        return 0

    reference_worker._write_response(
        request,
        "completed" if outcome.get("completed") is True else "failed",
        (
            "protected OpenSim optimal control completed; native output written for harvest"
            if outcome.get("completed") is True
            else "the OpenSim optimal-control run did not complete; native output is not eligible"
        ),
    )
    reference_worker._write_stderr(
        "DYNAMISBENCH_OPENSIM_OC_DIAGNOSTIC " + json.dumps(outcome, sort_keys=True)
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """The fixed entry point: no arguments, one protocol request, one response."""
    arguments = sys.argv[1:] if argv is None else argv
    if arguments:
        reference_worker._write_stderr(
            "dynamisbench protected opensim optimal-control worker: the pinned entry "
            "accepts no arguments"
        )
        return 2
    try:
        config = reference_worker._load_config()
        return _run(config)
    except BaseException as error:  # noqa: BLE001 - never claim success before a response
        reference_worker._write_stderr(
            f"dynamisbench protected opensim optimal-control worker: {_bounded_text(error)}"
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
