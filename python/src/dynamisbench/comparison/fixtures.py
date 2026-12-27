"""Frozen reference and negative mismatch fixtures for the RES-571 protocol.

The fixtures are package data under ``comparison/fixtures``. They are protocol-level
fixtures, not sealed scientific evidence: the reference proposal and synthetic canonical
series exercise admissibility and discrepancy reporting, and the mismatch cases mutate the
reference proposal to prove every refusal rule fails closed.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from importlib.resources import files
from typing import Any, Final

from dynamisbench.comparison.compatibility import (
    ComparisonProposal,
    ComparisonSeries,
    CompatibilityRefusalCode,
)

__all__ = [
    "MISMATCH_CASES_FIXTURE",
    "REFERENCE_PROPOSAL_FIXTURE",
    "REFERENCE_SERIES_FIXTURE",
    "MismatchCase",
    "ReferenceSeriesCase",
    "apply_mismatch",
    "fixture_bytes",
    "fixture_sha256",
    "load_mismatch_cases",
    "load_reference_proposal",
    "load_reference_series_cases",
]

REFERENCE_PROPOSAL_FIXTURE: Final = "reference_proposal.json"
REFERENCE_SERIES_FIXTURE: Final = "reference_series.json"
MISMATCH_CASES_FIXTURE: Final = "mismatch_cases.json"


@dataclass(frozen=True, slots=True)
class ReferenceSeriesCase:
    """One frozen reference series pair with its expected protocol verdict."""

    case_id: str
    expected_status: str
    description: str
    left: ComparisonSeries
    right: ComparisonSeries


@dataclass(frozen=True, slots=True)
class MismatchCase:
    """One negative fixture mutation of the reference proposal."""

    case_id: str
    expected_code: CompatibilityRefusalCode
    description: str
    set_paths: dict[str, Any]
    delete_paths: tuple[str, ...]
    remove_matching: tuple[tuple[str, dict[str, Any]], ...]


def fixture_bytes(name: str) -> bytes:
    """Raw bytes of one package fixture."""
    return files("dynamisbench.comparison").joinpath("fixtures", name).read_bytes()


def fixture_sha256(name: str) -> str:
    """Raw-byte SHA-256 of one package fixture."""
    return hashlib.sha256(fixture_bytes(name)).hexdigest()


def _load_json(name: str) -> dict[str, Any]:
    raw = fixture_bytes(name)
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError(f"fixture {name!r} is not a JSON object")
    return parsed


def load_reference_proposal() -> ComparisonProposal:
    """The frozen admissible reference proposal."""
    return ComparisonProposal.model_validate(_load_json(REFERENCE_PROPOSAL_FIXTURE))


def load_reference_series_cases() -> tuple[ReferenceSeriesCase, ...]:
    """The frozen synthetic canonical series pairs and their expected verdicts."""
    document = _load_json(REFERENCE_SERIES_FIXTURE)
    quantity_id = str(document["quantity_id"])
    cases: list[ReferenceSeriesCase] = []
    raw_cases = document.get("cases")
    if not isinstance(raw_cases, list):
        raise ValueError("the reference series fixture has no cases list")
    for item in raw_cases:
        if not isinstance(item, dict):
            raise ValueError("a reference series case is not an object")
        left_raw = item["left"]
        right_raw = item["right"]
        left = ComparisonSeries(
            quantity_id=quantity_id,
            t=tuple(float(value) for value in left_raw["t"]),
            values=tuple(float(value) for value in left_raw["values"]),
        )
        right = ComparisonSeries(
            quantity_id=quantity_id,
            t=tuple(float(value) for value in right_raw["t"]),
            values=tuple(float(value) for value in right_raw["values"]),
        )
        cases.append(
            ReferenceSeriesCase(
                case_id=str(item["case_id"]),
                expected_status=str(item["expected_status"]),
                description=str(item["description"]),
                left=left,
                right=right,
            )
        )
    return tuple(cases)


def load_mismatch_cases() -> tuple[MismatchCase, ...]:
    """The frozen negative mismatch fixtures over the reference proposal."""
    document = _load_json(MISMATCH_CASES_FIXTURE)
    raw_cases = document.get("cases")
    if not isinstance(raw_cases, list):
        raise ValueError("the mismatch fixture has no cases list")
    cases: list[MismatchCase] = []
    for item in raw_cases:
        if not isinstance(item, dict):
            raise ValueError("a mismatch case is not an object")
        remove = item.get("remove_matching", [])
        parsed_remove: list[tuple[str, dict[str, Any]]] = []
        if isinstance(remove, list):
            for spec in remove:
                if not isinstance(spec, dict) or not isinstance(spec.get("path"), str):
                    raise ValueError("a remove_matching entry needs a path")
                match = spec.get("where")
                if not isinstance(match, dict):
                    raise ValueError("a remove_matching entry needs a where object")
                parsed_remove.append((str(spec["path"]), dict(match)))
        set_paths = item.get("set", {})
        delete_paths = item.get("delete", [])
        if not isinstance(set_paths, dict) or not isinstance(delete_paths, list):
            raise ValueError("a mismatch case has malformed set/delete fields")
        cases.append(
            MismatchCase(
                case_id=str(item["case_id"]),
                expected_code=CompatibilityRefusalCode(str(item["expected_code"])),
                description=str(item["description"]),
                set_paths=dict(set_paths),
                delete_paths=tuple(str(path) for path in delete_paths),
                remove_matching=tuple(parsed_remove),
            )
        )
    return tuple(cases)


def _tokens(path: str) -> list[str]:
    if not path:
        raise ValueError("an empty mutation path is not valid")
    return path.split(".")


def _resolve(document: Any, tokens: list[str]) -> Any:
    current = document
    for token in tokens:
        if isinstance(current, list):
            if not token.isdigit():
                raise KeyError(f"list segment {token!r} is not an index")
            current = current[int(token)]
        elif isinstance(current, dict):
            current = current[token]
        else:
            raise KeyError(f"cannot descend into {type(current).__name__} with {token!r}")
    return current


def _set_path(document: Any, path: str, value: Any) -> None:
    tokens = _tokens(path)
    parent = _resolve(document, tokens[:-1])
    leaf = tokens[-1]
    if isinstance(parent, list):
        if not leaf.isdigit():
            raise KeyError(f"list segment {leaf!r} is not an index")
        parent[int(leaf)] = copy.deepcopy(value)
    elif isinstance(parent, dict):
        parent[leaf] = copy.deepcopy(value)
    else:
        raise KeyError(f"cannot set {leaf!r} on {type(parent).__name__}")


def _delete_path(document: Any, path: str) -> None:
    tokens = _tokens(path)
    parent = _resolve(document, tokens[:-1])
    leaf = tokens[-1]
    if isinstance(parent, list):
        if not leaf.isdigit():
            raise KeyError(f"list segment {leaf!r} is not an index")
        parent.pop(int(leaf))
    elif isinstance(parent, dict):
        del parent[leaf]
    else:
        raise KeyError(f"cannot delete {leaf!r} on {type(parent).__name__}")


def apply_mismatch(base: dict[str, Any], case: MismatchCase) -> dict[str, Any]:
    """Return a deep copy of the reference proposal with one mismatch applied."""
    document = copy.deepcopy(base)
    for path_key, value in case.set_paths.items():
        _set_path(document, path_key, value)
    for path in case.delete_paths:
        _delete_path(document, path)
    for path, match in case.remove_matching:
        target = _resolve(document, _tokens(path))
        if not isinstance(target, list):
            raise KeyError(f"remove_matching target {path!r} is not a list")
        kept = [
            item
            for item in target
            if not (
                isinstance(item, dict)
                and all(item.get(key) == expected for key, expected in match.items())
            )
        ]
        if len(kept) == len(target):
            raise KeyError(f"remove_matching matched nothing in {path!r}")
        _set_path(document, path, kept)
    return document
