"""ADR-001 and ADR-004 gates for the scientific core.

Four independent guarantees are checked:

* no simulator library is imported by importing the core package or any module
  boundary, including every submodule the domain package discovers at runtime;
* no simulator library or control-plane service is declared as a dependency;
* no source file in the core contains a simulator import statement;
* no boundary required by the architecture authority is missing, so the core cannot
  silently drop a module.

The domain submodule set is discovered with ``pkgutil`` rather than listed, so a new
module added in a later issue is covered by this gate without editing it.
"""

from __future__ import annotations

import ast
import functools
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "src" / "dynamisbench"
PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
ADAPTER_PACKAGE = PACKAGE_ROOT / "adapters" / "mujoco"
OPEN_SIM_ADAPTER_PACKAGE = PACKAGE_ROOT / "adapters" / "opensim"
"""The authorized engine-adapter ownership boundaries (ADR-001).

Each is importable without its engine because its ``__init__`` and pure modules do not import
the engine. Only ``mujoco/physics.py``, ``mujoco/squat/engine.py`` and
``opensim/engine.py`` may import their engine, and they are imported only by the isolated
worker entry points.
"""

BOUNDARIES = (
    "domain.spec",
    "identity",
    "execution",
    "adapters",
    "planning",
    "normalization",
    "evaluation",
    "evidence",
    "query",
    "api",
)

FORBIDDEN_SIMULATOR_MODULES = frozenset(
    {"mujoco", "opensim", "simtk", "gym", "gymnasium", "pybullet", "brax", "dm_control"}
)
FORBIDDEN_SERVICE_DEPENDENCIES = frozenset(
    {
        "airflow",
        "celery",
        "dagster",
        "kafka",
        "mlflow",
        "postgres",
        "prefect",
        "ray",
        "redis",
        "sqlalchemy",
    }
)
FORBIDDEN_ROOT_MODULES = FORBIDDEN_SIMULATOR_MODULES | FORBIDDEN_SERVICE_DEPENDENCIES

_IMPORT_PROBE = "\n".join(
    [
        "import importlib",
        "import pkgutil",
        "import sys",
        "import dynamisbench",
        f"for name in {BOUNDARIES!r}:",
        "    importlib.import_module(f'dynamisbench.{name}')",
        "import dynamisbench.domain",
        "for module in pkgutil.walk_packages(",
        "    dynamisbench.domain.__path__, prefix='dynamisbench.domain.'",
        "):",
        "    importlib.import_module(module.name)",
        "print('\\n'.join(sorted(sys.modules)))",
    ]
)


@functools.lru_cache(maxsize=1)
def loaded_modules_after_core_import() -> frozenset[str]:
    result = subprocess.run(
        [sys.executable, "-c", _IMPORT_PROBE],
        capture_output=True,
        text=True,
        check=True,
    )
    return frozenset(result.stdout.split())


@functools.lru_cache(maxsize=1)
def domain_modules() -> tuple[str, ...]:
    """Every module the domain package owns, discovered rather than listed."""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "\n".join(
                [
                    "import pkgutil",
                    "import dynamisbench.domain",
                    "names = ['dynamisbench.domain']",
                    "names += [m.name for m in pkgutil.walk_packages(",
                    "    dynamisbench.domain.__path__, prefix='dynamisbench.domain.'",
                    ")]",
                    "print('\\n'.join(sorted(names)))",
                ]
            ),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return tuple(result.stdout.split())


def test_import_probe_covers_every_required_boundary() -> None:
    loaded = loaded_modules_after_core_import()
    assert "dynamisbench" in loaded
    missing = [boundary for boundary in BOUNDARIES if f"dynamisbench.{boundary}" not in loaded]
    assert not missing
    # Importing the adapters package must not reach the engine-specific module. The engine
    # is loaded only when the isolated worker imports physics explicitly.
    assert "dynamisbench.adapters.mujoco" not in loaded
    assert "dynamisbench.adapters.mujoco.physics" not in loaded
    assert "dynamisbench.adapters.opensim" not in loaded
    assert "dynamisbench.adapters.opensim.engine" not in loaded


def test_import_probe_covers_every_domain_module() -> None:
    loaded = loaded_modules_after_core_import()
    modules = domain_modules()
    assert len(modules) > len(BOUNDARIES)
    missing = [module for module in modules if module not in loaded]
    assert not missing, f"the probe did not import {missing}"


@given(st.sampled_from(sorted(FORBIDDEN_SIMULATOR_MODULES)))
def test_importing_the_core_never_loads_a_simulator_library(module_name: str) -> None:
    assert module_name not in loaded_modules_after_core_import()


def _simulator_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots & FORBIDDEN_SIMULATOR_MODULES


def test_source_files_outside_the_adapter_contain_no_simulator_import_statements() -> None:
    """No engine-independent boundary may even *name* a simulator import.

    The authorized MuJoCo adapter is the sole exception. This scan is deliberately
    file-by-file rather than package-by-package: a new module in the domain, planning,
    execution, evidence, query or API package is covered without editing the gate.
    """
    offenders: dict[str, set[str]] = {}
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        if path.is_relative_to(ADAPTER_PACKAGE) or path.is_relative_to(OPEN_SIM_ADAPTER_PACKAGE):
            continue
        forbidden = _simulator_imports(path)
        if forbidden:
            offenders[path.relative_to(PACKAGE_ROOT).as_posix()] = forbidden
    assert not offenders


def test_only_the_mujoco_adapter_physics_modules_import_the_engine() -> None:
    """Only fixed, reviewed physical-model modules may import the engine."""
    importers = {
        path.relative_to(ADAPTER_PACKAGE).as_posix(): _simulator_imports(path)
        for path in sorted(ADAPTER_PACKAGE.rglob("*.py"))
        if _simulator_imports(path)
    }
    assert importers == {
        "physics.py": {"mujoco"},
        "squat/engine.py": {"mujoco"},
    }


def test_only_the_opensim_adapter_engine_module_imports_the_engine() -> None:
    """Only the reviewed OpenSim engine module may import OpenSim."""
    importers = {
        path.relative_to(OPEN_SIM_ADAPTER_PACKAGE).as_posix(): _simulator_imports(path)
        for path in sorted(OPEN_SIM_ADAPTER_PACKAGE.rglob("*.py"))
        if _simulator_imports(path)
    }
    assert importers == {
        "engine.py": {"opensim"},
        "inverse_dynamics/engine.py": {"opensim"},
        "musculoskeletal/engine.py": {"opensim"},
        "optimal_control/engine.py": {"opensim"},
    }


def test_declared_dependencies_exclude_simulators_and_control_plane_services() -> None:
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    declared: set[str] = set()
    for requirement in project["dependencies"]:
        declared.update(re.split(r"[-_.]+", requirement.lower()))
    assert not declared & FORBIDDEN_ROOT_MODULES
