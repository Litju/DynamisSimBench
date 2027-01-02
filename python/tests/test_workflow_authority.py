"""ADR-025 portable-qualification CI authority, enforced by the repository.

ADR-025 makes ephemeral GitHub-hosted runners authoritative for portable software
qualification: Windows x64 and Linux x64 stay distinct qualification targets, each on
an explicitly pinned image, each resolving its own platform environment. Self-hosted
runners are not a higher-authority tier; they exist only for a claim that needs an
environment GitHub cannot represent.

Because these runners are ephemeral and isolated, pull-request code — including code
from a public fork — executes here. Every property that follows from that is a
configuration invariant rather than a review convention, so it is checked here: one
portable qualification workflow, every gate on an approved explicit hosted image,
both platforms present in every gate, nothing routed to a persistent self-hosted
runner, least privilege with no tolerated failures, and published runner-image and
toolchain identity.

These are the gates that stop the ADR-024 model from returning quietly. Re-adding
``self-hosted``, a floating ``-latest`` image, ``pull_request_target``, a write
scope, a secret, ``continue-on-error``, or a second overlapping hosted workflow fails
here rather than waiting to be noticed.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"

QUALIFICATION_WORKFLOW = "quality.yml"
IDENTITY_JOB = "platform-identity"

# The eight required ADR-025 gates are these four jobs, each on both pinned images.
# Additional jobs (the MuJoCo receipt comparator, the RES-555 B2 comparator and the
# RES-555 protected-supervisor execution) are explicitly not gates and must not be
# counted as one of the eight.
REQUIRED_ADR025_GATES = (
    "platform-identity",
    "python",
    "frontend",
    "desktop",
)
ADDITIONAL_NON_GATE_JOBS = (
    "mujoco-receipt-comparison",
    "res555-gate-b2-comparison",
    "res555-protected-supervisor",
    "res555-protected-squat-native",
    "res1006-opensim-native",
    "res1007-opensim-id-native",
    "res1009-opensim-ms-native",
    "res1010-opensim-moco-native",
)

# Pinned images, deliberately never ``-latest``: a qualification result has to be
# interpretable against a named runner image. ``self-hosted`` is not a portable
# target under ADR-025, so it cannot be added to this set.
APPROVED_HOSTED_IMAGES = frozenset({"windows-2025", "ubuntu-24.04"})
PORTABLE_TARGETS = frozenset(APPROVED_HOSTED_IMAGES)

# Every one of these must appear in the identity record; the set is what makes a
# hosted result interpretable without asking the runner for anything.
REQUIRED_IDENTITY_KEYS = (
    "github_sha",
    "runner_os",
    "runner_arch",
    "image_os",
    "image_version",
    "declared_python",
    "python",
    "uv",
    "node",
    "pnpm",
    "rustc",
    "cargo",
)

# Sniffing that existed only to tell the old self-hosted Linux target apart from
# WSL. The Linux qualification target is now a real VM, so none of it is evidence.
OBSOLETE_IDENTITY_PROBES = ("uname", "WSL", "/proc/version", "RUNNER_TEMP")

FORBIDDEN_TRIGGERS = frozenset({"pull_request_target", "workflow_run"})


def _load(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _triggers(workflow: dict[str, Any]) -> dict[Any, Any]:
    # PyYAML resolves the bare key ``on`` to the boolean ``True``.
    triggers = next((value for key, value in workflow.items() if key in ("on", True)), None)
    return triggers if isinstance(triggers, dict) else {}


def _resolved_images(job: dict[str, Any]) -> list[str]:
    """Every concrete runner image a job can reach, with its matrix expanded.

    Resolving the matrix is the point: an unknown, self-hosted, or floating image
    smuggled into a matrix entry is inspected rather than hidden behind the
    ``${{ matrix.* }}`` expression that names it.
    """
    runs_on = job["runs-on"]
    if isinstance(runs_on, str) and "matrix." in runs_on:
        match = re.search(r"matrix\.([A-Za-z0-9_-]+)", runs_on)
        assert match is not None, f"unresolvable matrix reference: {runs_on!r}"
        axis = match.group(1)
        matrix = job.get("strategy", {}).get("matrix", {})
        included = [entry[axis] for entry in matrix.get("include", []) if axis in entry]
        if included:
            return [str(image) for image in included]
        values = matrix.get(axis)
        assert isinstance(values, list), f"{runs_on!r} names no matrix axis or include entry"
        return [str(image) for image in values]
    labels = [runs_on] if isinstance(runs_on, str) else runs_on
    return [str(label) for label in labels]


def _qualification() -> dict[str, Any]:
    return _load(WORKFLOW_DIR / QUALIFICATION_WORKFLOW)


def _gates() -> dict[str, dict[str, Any]]:
    gates = _qualification()["jobs"]
    assert gates, "the qualification workflow must define portable gates"
    return gates


def test_portable_qualification_is_exactly_one_workflow() -> None:
    """ADR-025 retired the authoritative/self-hosted split.

    The old model needed a second, visibly non-authoritative hosted workflow because
    the authoritative one could not run fork code. Ephemeral runners remove that
    constraint, so a second overlapping hosted workflow would only be a second place
    for the qualification contract to drift.
    """
    workflows = sorted(path.name for path in WORKFLOW_DIR.glob("*.yml"))
    assert workflows == [QUALIFICATION_WORKFLOW]


def test_no_workflow_uses_a_privileged_pull_request_trigger() -> None:
    """``pull_request_target`` runs with a privileged token against untrusted head code."""
    offenders = {
        path.name: sorted(set(_triggers(_load(path))) & FORBIDDEN_TRIGGERS)
        for path in WORKFLOW_DIR.glob("*.yml")
    }
    assert not {name: events for name, events in offenders.items() if events}


def test_every_gate_runs_on_an_approved_explicit_hosted_image() -> None:
    """Portable gates run on GitHub-hosted runners, and nothing else.

    A gate routed to ``self-hosted`` is exactly the ADR-024 model ADR-025 superseded,
    so it is rejected here along with floating ``-latest`` labels and any image that
    is not one this project deliberately pinned.
    """
    unapproved = {
        f"{job_id} -> {image}"
        for job_id, job in _gates().items()
        for image in _resolved_images(job)
        if image not in APPROVED_HOSTED_IMAGES
    }
    assert not unapproved, (
        f"portable gates must name an approved hosted image {sorted(APPROVED_HOSTED_IMAGES)}; "
        f"self-hosted runners are not a portable qualification target: {sorted(unapproved)}"
    )


def test_the_eight_required_adr025_gates_are_preserved() -> None:
    """The accepted M1-M3 qualification matrix is exactly the four two-platform jobs."""
    gates = _gates()
    missing = [job_id for job_id in REQUIRED_ADR025_GATES if job_id not in gates]
    assert not missing, f"the required ADR-025 gates are missing: {missing}"

    partial = {
        job_id: sorted(set(_resolved_images(gates[job_id])))
        for job_id in REQUIRED_ADR025_GATES
        if set(_resolved_images(gates[job_id])) != PORTABLE_TARGETS
    }
    assert not partial, (
        f"each required ADR-025 gate must run on {sorted(PORTABLE_TARGETS)}: {partial}"
    )

    # Every job is either one of the eight required gates or an explicitly reviewed
    # additional job. A new job cannot quietly become a ninth gate - and an entry left
    # behind here cannot silently reserve a name for a job that no longer exists.
    declared = set(REQUIRED_ADR025_GATES) | set(ADDITIONAL_NON_GATE_JOBS)
    unreviewed = sorted(set(gates) - declared)
    assert not unreviewed, f"unreviewed qualification job(s): {unreviewed}"
    phantom = sorted(set(ADDITIONAL_NON_GATE_JOBS) - set(gates))
    assert not phantom, f"additional non-gate jobs that no longer exist: {phantom}"


def test_the_receipt_comparator_is_an_additional_non_gate_job() -> None:
    """The comparison is useful evidence but is not one of the eight required gates."""
    job = _gates()["mujoco-receipt-comparison"]
    assert job["name"] == "mujoco-receipt-comparison"
    assert job["needs"] == "python"
    assert set(_resolved_images(job)) <= APPROVED_HOSTED_IMAGES
    assert set(_resolved_images(job)) != PORTABLE_TARGETS


def test_the_gate_b2_comparator_is_an_additional_non_gate_job() -> None:
    """RES-555 probe evidence is additional acceptance evidence, not a ninth gate."""
    job = _gates()["res555-gate-b2-comparison"]
    assert job["name"] == "res555-gate-b2-comparison"
    assert job["needs"] == "python"
    assert set(_resolved_images(job)) <= APPROVED_HOSTED_IMAGES
    assert set(_resolved_images(job)) != PORTABLE_TARGETS
    assert "res555-gate-b2-comparison" in ADDITIONAL_NON_GATE_JOBS


def test_the_protected_supervisor_is_an_additional_non_gate_job() -> None:
    """The real protected execution is Linux evidence, not a ninth ADR-025 gate.

    It runs on one pinned image because the adopted mechanism it exercises -
    Landlock, seccomp, a delegated cgroup v2 subtree and a dedicated scratch
    filesystem - is the Linux mechanism. The generic ``python`` gate still runs on
    both images, and the Windows contract step stays in that gate.
    """
    job = _gates()["res555-protected-supervisor"]
    assert job["name"] == "res555-protected-supervisor"
    assert set(_resolved_images(job)) == {"ubuntu-24.04"}
    assert "res555-protected-supervisor" in ADDITIONAL_NON_GATE_JOBS
    assert "res555-protected-supervisor" not in REQUIRED_ADR025_GATES


def test_the_protected_supervisor_executes_the_fail_closed_route() -> None:
    """The job must run the real pinned-reference route, not a contract-only stub.

    Both opt-ins are asserted: one makes the module runnable, the other makes a
    missing mechanism a failure rather than a skip. An absent mechanism may never
    fall back to an unprotected launch, so the step may not tolerate failure.
    """
    job = _gates()["res555-protected-supervisor"]
    steps = {str(step.get("name", "")): step for step in job["steps"]}
    execution = steps.get("Run the protected pinned-reference supervisor execution")
    assert execution is not None, "the job must execute the protected supervisor module"
    run = str(execution.get("run", ""))
    assert "tests/execution/mujoco/test_protected_supervisor_execution.py" in run
    env = execution.get("env") or {}
    assert env.get("DYNAMISBENCH_PROTECTED_ROUTE") == "1"
    assert env.get("DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE") == "1"
    assert not execution.get("continue-on-error")


def test_the_protected_squat_native_run_is_an_additional_non_gate_job() -> None:
    """The real protected squat-native execution is Linux evidence, not a ninth gate.

    It exercises the same adopted Linux mechanism as the protected-reference job but with
    the RES-595 native producer. The hosted Windows runner is elevated, so Windows cannot
    execute this route and the non-elevated Windows qualification is retained separately.
    """
    job = _gates()["res555-protected-squat-native"]
    assert job["name"] == "res555-protected-squat-native"
    assert set(_resolved_images(job)) == {"ubuntu-24.04"}
    assert "res555-protected-squat-native" in ADDITIONAL_NON_GATE_JOBS
    assert "res555-protected-squat-native" not in REQUIRED_ADR025_GATES

    steps = {str(step.get("name", "")): step for step in job["steps"]}
    execution = steps.get("Run the protected RES-595 squat-native qualification")
    assert execution is not None, "the job must execute the protected squat-native test"
    run = str(execution.get("run", ""))
    assert "tests/execution/mujoco_squat/test_protected_squat_native.py" in run
    env = execution.get("env") or {}
    assert env.get("DYNAMISBENCH_PROTECTED_ROUTE") == "1"
    assert env.get("DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE") == "1"
    assert not execution.get("continue-on-error")


def test_the_protected_opensim_native_run_is_an_additional_non_gate_job() -> None:
    """The real protected OpenSim scaling/IK execution is Linux evidence, not a ninth gate."""
    job = _gates()["res1006-opensim-native"]
    assert job["name"] == "res1006-opensim-native"
    assert set(_resolved_images(job)) == {"ubuntu-24.04"}
    assert "res1006-opensim-native" in ADDITIONAL_NON_GATE_JOBS
    assert "res1006-opensim-native" not in REQUIRED_ADR025_GATES

    steps = {str(step.get("name", "")): step for step in job["steps"]}
    execution = steps.get("Run the protected RES-1006 OpenSim scaling/IK qualification")
    assert execution is not None, "the job must execute the protected OpenSim-native test"
    run = str(execution.get("run", ""))
    assert "tests/execution/opensim/test_protected_opensim_native.py" in run
    env = execution.get("env") or {}
    assert env.get("DYNAMISBENCH_PROTECTED_ROUTE") == "1"
    assert env.get("DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE") == "1"
    assert env.get("DYNAMISBENCH_REQUIRE_OPENSIM") == "1"
    assert not execution.get("continue-on-error")


def test_the_protected_opensim_inverse_dynamics_run_is_an_additional_non_gate_job() -> None:
    """The real protected OpenSim inverse-dynamics execution is Linux evidence, not a gate."""
    job = _gates()["res1007-opensim-id-native"]
    assert job["name"] == "res1007-opensim-id-native"
    assert set(_resolved_images(job)) == {"ubuntu-24.04"}
    assert "res1007-opensim-id-native" in ADDITIONAL_NON_GATE_JOBS
    assert "res1007-opensim-id-native" not in REQUIRED_ADR025_GATES

    steps = {str(step.get("name", "")): step for step in job["steps"]}
    execution = steps.get("Run the protected RES-1007 OpenSim inverse-dynamics qualification")
    assert execution is not None, "the job must execute the protected inverse-dynamics test"
    run = str(execution.get("run", ""))
    assert (
        "tests/execution/opensim_inverse_dynamics/test_protected_inverse_dynamics_native.py" in run
    )
    env = execution.get("env") or {}
    assert env.get("DYNAMISBENCH_PROTECTED_ROUTE") == "1"
    assert env.get("DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE") == "1"
    assert env.get("DYNAMISBENCH_REQUIRE_OPENSIM") == "1"
    assert not execution.get("continue-on-error")


def test_the_protected_opensim_musculoskeletal_run_is_an_additional_non_gate_job() -> None:
    """The real protected OpenSim musculoskeletal execution is Linux evidence, not a gate."""
    job = _gates()["res1009-opensim-ms-native"]
    assert job["name"] == "res1009-opensim-ms-native"
    assert set(_resolved_images(job)) == {"ubuntu-24.04"}
    assert "res1009-opensim-ms-native" in ADDITIONAL_NON_GATE_JOBS
    assert "res1009-opensim-ms-native" not in REQUIRED_ADR025_GATES

    steps = {str(step.get("name", "")): step for step in job["steps"]}
    execution = steps.get("Run the protected RES-1009 OpenSim musculoskeletal qualification")
    assert execution is not None, "the job must execute the protected musculoskeletal test"
    run = str(execution.get("run", ""))
    assert "tests/execution/opensim_musculoskeletal/test_protected_musculoskeletal_native.py" in run
    env = execution.get("env") or {}
    assert env.get("DYNAMISBENCH_PROTECTED_ROUTE") == "1"
    assert env.get("DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE") == "1"
    assert env.get("DYNAMISBENCH_REQUIRE_OPENSIM") == "1"
    assert not execution.get("continue-on-error")


def test_the_protected_opensim_optimal_control_run_is_an_additional_non_gate_job() -> None:
    """The real protected OpenSim Moco optimal-control execution is Linux evidence, not a gate."""
    job = _gates()["res1010-opensim-moco-native"]
    assert job["name"] == "res1010-opensim-moco-native"
    assert set(_resolved_images(job)) == {"ubuntu-24.04"}
    assert "res1010-opensim-moco-native" in ADDITIONAL_NON_GATE_JOBS
    assert "res1010-opensim-moco-native" not in REQUIRED_ADR025_GATES

    steps = {str(step.get("name", "")): step for step in job["steps"]}
    execution = steps.get("Run the protected RES-1010 OpenSim optimal-control qualification")
    assert execution is not None, "the job must execute the protected optimal-control test"
    run = str(execution.get("run", ""))
    assert "tests/execution/opensim_optimal_control/test_protected_optimal_control_native.py" in run
    env = execution.get("env") or {}
    assert env.get("DYNAMISBENCH_PROTECTED_ROUTE") == "1"
    assert env.get("DYNAMISBENCH_REQUIRE_PROTECTED_ROUTE") == "1"
    assert env.get("DYNAMISBENCH_REQUIRE_OPENSIM") == "1"
    assert env.get("DYNAMISBENCH_PROTECTED_OPENSIM_OC_EVIDENCE_DIR") == (
        "evidence/res1010-opensim-moco-native"
    )
    assert not execution.get("continue-on-error")

    # The existing python windows/linux matrix runs the adapter tests through the same
    # provisioned worker-opensim environment and full pytest invocation as RES-1009.
    python_job = _gates()["python"]
    assert {"windows-2025", "ubuntu-24.04"} <= set(_resolved_images(python_job))
    provision = [
        str(step.get("run", ""))
        for step in python_job["steps"]
        if "worker-opensim" in str(step.get("run", ""))
    ]
    assert provision and "DYNAMISBENCH_REQUIRE_OPENSIM=1" in "\n".join(provision)
    assert any(
        "uv run" in str(step.get("run", "")) and "pytest" in str(step.get("run", ""))
        for step in python_job["steps"]
    )


PYTHON_VERSION_FILE = REPO_ROOT / "python" / ".python-version"
SETUP_UV = "astral-sh/setup-uv"
# The inputs a setup action would have to be given to name a Python, none of which belongs here:
# ``version``/``version-file`` name the uv release to install, not the interpreter to run, and
# ``python-version`` would be a second source of truth that can drift from the version file.
PYTHON_NAMING_INPUTS = ("version", "version-file", "python-version", "python-version-file")


def test_the_qualified_python_is_whatever_the_repository_declares() -> None:
    """Both images must run the interpreter the repository pins, not the one they ship.

    Two ways this goes wrong, both silent. An input name a setup action does not accept is
    ignored with a warning, so a pin that looks present resolves nothing; and a declaration that
    names only a minor version is satisfied by whatever patch the image happens to carry, so the
    two qualification platforms run different interpreters while both claim to be qualified. The
    first was real - ``python-version-file`` is not an input ``setup-uv`` has - and it shipped
    3.12.10 and 3.12.3 on the two images. Neither drift is visible to the identity record, which
    faithfully reports the interpreter that ran rather than the one that was declared.
    """
    steps = [
        (job_id, step)
        for job_id, job in _gates().items()
        for step in job["steps"]
        if str(step.get("uses", "")).startswith(SETUP_UV)
    ]
    assert steps, f"no gate prepares the locked Python environment through {SETUP_UV}"
    overridden = {
        f"{job_id} / {step['uses']}": {
            key: value
            for key, value in (step.get("with") or {}).items()
            if key in PYTHON_NAMING_INPUTS
        }
        for job_id, step in steps
        if set(PYTHON_NAMING_INPUTS) & set(step.get("with") or {})
    }
    assert not overridden, (
        f"{PYTHON_VERSION_FILE.name} is the single source of the qualified Python; uv reads it "
        f"itself, so a version given here can only drift from it: {overridden}"
    )
    declared = PYTHON_VERSION_FILE.read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", declared), (
        f"{declared!r} names a minor version, which each runner image may satisfy with a "
        "different patch release; the qualified interpreter must be named exactly"
    )


def test_workflow_permissions_stay_read_only_and_no_gate_tolerates_failure() -> None:
    assert _qualification().get("permissions") == {"contents": "read"}
    tolerated = {job_id for job_id, job in _gates().items() if job.get("continue-on-error")}
    assert not tolerated, f"a qualification gate may not tolerate failure: {tolerated}"
    # Fork code now executes here, so no step may hand the job token to a later step
    # or reach for a secret that fork code could read.
    leaking = [
        f"{job_id} / {step.get('name', step.get('uses'))}"
        for job_id, job in _gates().items()
        for step in job["steps"]
        if str(step.get("uses", "")).startswith("actions/checkout")
        and (step.get("with") or {}).get("persist-credentials") is not False
    ]
    assert not leaking, f"checkouts must not persist the job token: {leaking}"
    secret_use = [
        line
        for line in (WORKFLOW_DIR / QUALIFICATION_WORKFLOW).read_text(encoding="utf-8").splitlines()
        if "secrets." in line
    ]
    assert not secret_use, f"hosted qualification must not consume secrets: {secret_use}"


def test_pull_requests_reach_the_matrix_without_a_fork_trust_gate() -> None:
    """Hosted runners are ephemeral, so the ADR-024 fork trust condition is obsolete.

    Gating jobs on ``pull_request.head.repo.full_name == github.repository`` would
    silently drop every fork contribution out of qualification while looking
    deliberate. Pull requests from any repository run the same matrix.
    """
    triggers = _triggers(_qualification())
    assert triggers.get("push", {}).get("branches") == ["main"]
    assert triggers.get("pull_request", {}).get("branches") == ["main"]
    assert "workflow_dispatch" in triggers
    gated = {job_id: job["if"] for job_id, job in _gates().items() if job.get("if")}
    assert not gated, f"hosted ephemeral runners need no fork trust gate: {gated}"


def test_platform_identity_publishes_image_and_toolchain_evidence() -> None:
    """The run must be interpretable after the fact, from the record it left behind."""
    identity = _gates()[IDENTITY_JOB]
    assert set(_resolved_images(identity)) == PORTABLE_TARGETS
    published = [
        step
        for step in identity["steps"]
        if str(step.get("uses", "")).startswith("actions/upload-artifact")
    ]
    assert published, "the identity gate must publish its record as an artifact"
    assert all((step.get("with") or {}).get("if-no-files-found") == "error" for step in published)

    scripts = [
        str(step["run"])
        for step in identity["steps"]
        if step.get("run") and "platform-identity" in str(step["run"])
    ]
    assert scripts, "the identity gate must run the recorder that builds the record"
    recorded = "\n".join(scripts)
    missing = [key for key in REQUIRED_IDENTITY_KEYS if f'"{key}"' not in recorded]
    assert not missing, f"the identity record omits required evidence: {missing}"
    stale = [probe for probe in OBSOLETE_IDENTITY_PROBES if probe in recorded]
    assert not stale, f"hosted Linux is a real VM; obsolete runner probing: {stale}"


# Runner-local state is not scientific authority. Each job publishes exactly the
# artifact it is entitled to, by exact name and path - never a prefix-shaped surface
# that a later step could widen without this failing.
EXPECTED_ARTIFACTS: dict[str, tuple[dict[str, object], ...]] = {
    IDENTITY_JOB: (
        {
            "name": "platform-identity-${{ matrix.name }}",
            "path": "evidence/platform-identity.json",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
    "python": (
        {
            "name": "arrow-allocation-${{ matrix.name }}",
            "path": "python/evidence/arrow-allocation-${{ matrix.name }}.json",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
        {
            "name": "res555-gate-b2-${{ matrix.name }}",
            "path": "python/evidence/res555-gate-b2/",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
        {
            "name": "m1-qualification-${{ matrix.name }}",
            "path": "python/evidence/m1-qualification-${{ matrix.name }}.json",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
        {
            "name": "mujoco-qualification-${{ matrix.name }}",
            "path": "python/evidence/mujoco-qualification-${{ matrix.name }}.json",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
    "frontend": (
        {
            "name": "arrow-allocation-frontend-${{ matrix.name }}",
            "path": "apps/workbench/evidence/arrow-allocation-frontend-${{ matrix.name }}.json",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
    "mujoco-receipt-comparison": (
        {
            "name": "mujoco-receipt-comparison",
            "path": "python/evidence/mujoco-receipt-comparison.json",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
    "res555-gate-b2-comparison": (
        {
            "name": "res555-gate-b2-comparison",
            "path": "python/evidence/res555-gate-b2-comparison.json",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
    "res555-protected-supervisor": (
        {
            "name": "res555-protected-supervisor-linux-x64",
            "path": "python/evidence/res555-protected-supervisor/",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
    "res555-protected-squat-native": (
        {
            "name": "res555-protected-squat-native-linux-x64",
            "path": "python/evidence/res555-protected-squat-native/",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
    "res1006-opensim-native": (
        {
            "name": "res1006-opensim-native-linux-x64",
            "path": "python/evidence/res1006-opensim-native/",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
    "res1007-opensim-id-native": (
        {
            "name": "res1007-opensim-id-native-linux-x64",
            "path": "python/evidence/res1007-opensim-id-native/",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
    "res1009-opensim-ms-native": (
        {
            "name": "res1009-opensim-ms-native-linux-x64",
            "path": "python/evidence/res1009-opensim-ms-native/",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
    "res1010-opensim-moco-native": (
        {
            "name": "res1010-opensim-moco-native-linux-x64",
            "path": "python/evidence/res1010-opensim-moco-native/",
            "if-no-files-found": "error",
            "retention-days": 90,
        },
    ),
}

NO_ARTIFACT_JOBS = ("desktop",)


def test_qualification_artifacts_publish_exactly_their_intended_surface() -> None:
    """Each entitled job publishes exactly its reviewed, exact-name artifacts.

    A same-prefix allowance admits any number of artifacts under that prefix, which
    is a publication surface rather than an authority. The identity record, the M1
    report, Arrow allocation receipts, the two platform MuJoCo receipts and their
    comparison, the two platform B2 probe records and their comparison, and the
    Linux protected-supervisor record are the whole of it; desktop publishes no
    qualification artifact.
    """
    gates = _gates()
    unexpected = set(gates) - set(EXPECTED_ARTIFACTS) - set(NO_ARTIFACT_JOBS)
    assert not unexpected, f"unreviewed qualification job(s): {sorted(unexpected)}"
    for job_id, job in gates.items():
        uploads = [
            step
            for step in job["steps"]
            if str(step.get("uses", "")).startswith("actions/upload-artifact")
        ]
        expected = EXPECTED_ARTIFACTS.get(job_id)
        if expected is None:
            assert job_id in NO_ARTIFACT_JOBS, f"unreviewed qualification job: {job_id}"
            assert not uploads, f"{job_id} must publish no qualification artifact: {uploads}"
            continue
        assert len(uploads) == len(expected), (
            f"{job_id} must publish exactly {len(expected)} qualification artifact(s), "
            f"found {len(uploads)}"
        )
        published = tuple(dict(upload.get("with") or {}) for upload in uploads)
        assert published == expected, (
            f"{job_id} artifact publication drifted from its exact authority: {published!r}"
        )


def test_no_gate_is_marked_non_authoritative() -> None:
    """The hosted/self-hosted authority split is gone, including its vocabulary."""
    workflow = _qualification()
    names = [str(workflow["name"])] + [
        str(job.get("name", job_id)) for job_id, job in _gates().items()
    ]
    marked = [name for name in names if "NON-AUTHORITATIVE" in name]
    assert not marked, f"every gate here is authoritative: {marked}"


def test_the_windows_columnar_cold_start_regression_stays_a_required_step() -> None:
    """The concurrent cold-import failure was found on Windows; its regression must run there.

    The ``python`` job runs on both pinned images, so naming the regression suites in their
    own step makes them required on ``windows-2025`` without a second job.
    """
    python_job = _qualification()["jobs"]["python"]
    images = set(_resolved_images(python_job))
    assert "windows-2025" in images
    regression = [
        str(step.get("run", ""))
        for step in python_job["steps"]
        if "tests/transport/test_columnar.py" in str(step.get("run", ""))
    ]
    assert len(regression) == 1
    assert "tests/api/test_sidecar_cold_start.py" in regression[0]
    assert "continue-on-error" not in str(python_job)
