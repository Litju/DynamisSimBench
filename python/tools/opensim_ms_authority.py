"""Check or regenerate the OpenSim musculoskeletal pinned authority, or write its workspace.

    uv run python tools/opensim_ms_authority.py --check
    uv run python tools/opensim_ms_authority.py --write-pins
    uv run python tools/opensim_ms_authority.py --workspace <directory>

``--check`` recomputes every semantic digest from
:mod:`dynamisbench.adapters.opensim.musculoskeletal.case` and fails (exit 1) when one differs
from :mod:`.pins`. ``--write-pins`` rewrites the pinned digests in ``pins.py`` (a reviewed
change). ``--workspace`` initialises a DynamisBench workspace whose source authority holds
the musculoskeletal benchmark release, realization, system under test, both platform
environments, the configuration study and the five model/fixture assets. It writes nothing
outside ``<directory>``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Final

from dynamisbench.adapters.opensim.musculoskeletal import case, contract, pins
from dynamisbench.workspace import SourceCategory, initialize_workspace

PINS_PATH: Final = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "dynamisbench"
    / "adapters"
    / "opensim"
    / "musculoskeletal"
    / "pins.py"
)

_PIN_NAMES: Final = {
    "benchmark": "BENCHMARK_SEMANTIC_DIGEST",
    "scenario": "SCENARIO_SEMANTIC_DIGEST",
    "realization": "REALIZATION_SEMANTIC_DIGEST",
    "system_under_test": "SUT_SEMANTIC_DIGEST",
}

PREDECLARED_CASES: Final = {
    "nominal": {},
    "low-activation-exponent": {"f.opensim.ms-activation-exponent": 1.75},
    "high-activation-exponent": {"f.opensim.ms-activation-exponent": 3.0},
    "limited-reserves": {"f.opensim.ms-reserve-optimal-force": 5.0},
    "amplified-reserves": {"f.opensim.ms-reserve-optimal-force": 35.0},
}


def _pinned() -> dict[str, str]:
    return {
        "benchmark": pins.BENCHMARK_SEMANTIC_DIGEST.hex,
        "scenario": pins.SCENARIO_SEMANTIC_DIGEST.hex,
        "realization": pins.REALIZATION_SEMANTIC_DIGEST.hex,
        "system_under_test": pins.SUT_SEMANTIC_DIGEST.hex,
        **{
            f"environment_{tag.replace('-', '_')}": digest.hex
            for tag, digest in pins.ENVIRONMENT_SEMANTIC_DIGESTS.items()
        },
    }


def check() -> int:
    observed = case.authority_digests()
    pinned = _pinned()
    stale = sorted(name for name in observed if observed[name] != pinned.get(name))
    print(json.dumps({"observed": observed, "stale": stale}, indent=2, sort_keys=True))
    return 1 if stale else 0


def write_pins() -> int:
    observed = case.authority_digests()
    text = PINS_PATH.read_text(encoding="utf-8")
    for name, constant in _PIN_NAMES.items():
        text = re.sub(
            rf'({constant}: Final = SemanticDigest\(\s*hex=")[0-9a-f]{{64}}(")',
            rf"\g<1>{observed[name]}\g<2>",
            text,
        )
    for tag in pins.ENVIRONMENT_SEMANTIC_DIGESTS:
        key = f"environment_{tag.replace('-', '_')}"
        text = re.sub(
            rf'("{tag}": SemanticDigest\(\s*hex=")[0-9a-f]{{64}}(")',
            rf"\g<1>{observed[key]}\g<2>",
            text,
        )
    PINS_PATH.write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps(observed, indent=2, sort_keys=True))
    return 0


def _json(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_workspace(directory: Path) -> dict[str, str]:
    """Initialise source and evidence roots with the musculoskeletal authority."""
    source = directory / "source"
    evidence = directory / "evidence"
    initialize_workspace(source, evidence, sources=tuple(SourceCategory))
    documents: dict[str, Any] = {
        "benchmarks/benchmark/opensim_musculoskeletal.json": case.benchmark_release(),
        "realizations/realization/opensim_musculoskeletal.json": case.realization_definition(),
        "realizations/sut/opensim_planar_leg_musculoskeletal.json": case.system_under_test(),
        "studies/study/opensim_musculoskeletal.json": case.study_definition(),
        **{
            f"realizations/environment/opensim_musculoskeletal_{tag}.json": (
                case.environment_definition(platform_tag=tag)
            )
            for tag in sorted(pins.ENVIRONMENT_SEMANTIC_DIGESTS)
        },
    }
    for relative, model in documents.items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_json(model.model_dump(mode="json")), encoding="utf-8", newline="\n")
    assets: dict[str, bytes] = {
        pins.MODEL_SOURCE_PATH: contract.model_bytes(),
        pins.KINEMATICS_SOURCE_PATH: contract.asset_bytes(contract.KINEMATICS_ASSET_PATH),
        pins.EXTERNAL_LOADS_SOURCE_PATH: contract.asset_bytes(contract.EXTERNAL_LOADS_ASSET_PATH),
        pins.EXTERNAL_LOADS_XML_SOURCE_PATH: contract.asset_bytes(
            contract.EXTERNAL_LOADS_XML_ASSET_PATH
        ),
        pins.METADATA_SOURCE_PATH: contract.asset_bytes(contract.METADATA_ASSET_PATH),
    }
    digests: dict[str, str] = {}
    for relative, content in assets.items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        digests[relative] = hashlib.sha256(content).hexdigest()
    return {"source_root": str(source), "evidence_root": str(evidence), **digests}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--write-pins", action="store_true")
    group.add_argument("--workspace", type=Path)
    arguments = parser.parse_args(argv)
    if arguments.check:
        return check()
    if arguments.write_pins:
        return write_pins()
    arguments.workspace.mkdir(parents=True, exist_ok=True)
    print(json.dumps(write_workspace(arguments.workspace), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
