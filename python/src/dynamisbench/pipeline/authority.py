"""Read a workspace's validated source authority, for planning one run.

Every document comes through the workspace's own discovery and inspection — the same
root-scoped, strict, digesting reader the application API uses — so a run is planned only from
documents that validated *now*, and a document that fails validation is reported, never used.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from dynamisbench.domain.spec import (
    BenchmarkRelease,
    EnvironmentDefinition,
    RealizationDefinition,
    StudyDefinition,
    SUTDefinition,
)
from dynamisbench.workspace import Workspace
from dynamisbench.workspace.discovery import discover_sources
from dynamisbench.workspace.source_authority import inspect_locator

__all__ = ["WorkspaceAuthority", "load_workspace_authority"]


@dataclass(frozen=True, slots=True)
class WorkspaceAuthority:
    """The valid definitions of one workspace, by kind, with the invalid ones counted."""

    benchmarks: tuple[BenchmarkRelease, ...] = ()
    realizations: tuple[RealizationDefinition, ...] = ()
    systems_under_test: tuple[SUTDefinition, ...] = ()
    environments: tuple[EnvironmentDefinition, ...] = ()
    studies: tuple[StudyDefinition, ...] = ()
    references: dict[str, str] = field(default_factory=dict)
    """Portable logical reference of each loaded document, keyed by ``kind:identifier@version``."""
    invalid: int = 0

    def study(self, study_id: str, version: str | None = None) -> StudyDefinition | None:
        for study in self.studies:
            if str(study.study_id) == study_id and (version is None or study.version == version):
                return study
        return None


_MODELS: dict[str, Any] = {
    "benchmark": BenchmarkRelease,
    "realization": RealizationDefinition,
    "sut": SUTDefinition,
    "environment": EnvironmentDefinition,
    "study": StudyDefinition,
}


def _key(kind: str, model: Any) -> str:
    identifier = {
        "benchmark": "benchmark_id",
        "realization": "realization_id",
        "sut": "sut_id",
        "environment": "environment_id",
        "study": "study_id",
    }[kind]
    version = getattr(model, "version", "")
    return f"{kind}:{getattr(model, identifier)}@{version}"


def load_workspace_authority(workspace: Workspace) -> WorkspaceAuthority:
    """Discover and validate every source document the planner can use."""
    found: dict[str, list[Any]] = {kind: [] for kind in _MODELS}
    references: dict[str, str] = {}
    invalid = 0
    for locator in discover_sources(workspace).locators:
        model_type = _MODELS.get(locator.kind)
        if model_type is None:
            continue
        inspection = inspect_locator(workspace, locator)
        if not inspection.valid or inspection.content is None:
            invalid += 1
            continue
        model = model_type.model_validate(inspection.content)
        found[locator.kind].append(model)
        references[_key(locator.kind, model)] = locator.logical_reference
    return WorkspaceAuthority(
        benchmarks=tuple(found["benchmark"]),
        realizations=tuple(found["realization"]),
        systems_under_test=tuple(found["sut"]),
        environments=tuple(found["environment"]),
        studies=tuple(found["study"]),
        references=references,
        invalid=invalid,
    )
