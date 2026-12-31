"""Deterministic pure-Python renderer for the RES-1009 muscle-actuated planar-leg model.

Pure Python; no engine import. The model keeps the reviewed three-body, three-PinJoint,
eight-marker planar leg from RES-1006 and adds eight declared two-point Thelen2003 muscles
and three CoordinateActuator reserves to the empty ForceSet. All numeric values are rendered
from :mod:`fixture` with fixed formatting so the bytes are identical on Windows and Linux.
"""

from __future__ import annotations

from typing import Final

from dynamisbench.adapters.opensim import contract as base_contract
from dynamisbench.adapters.opensim.musculoskeletal import fixture

__all__ = [
    "MODEL_PROVENANCE_COMMENT",
    "muscle_model_bytes",
]

MODEL_PROVENANCE_COMMENT: Final = (
    "\n\t\t<!-- RES-1009 muscle-actuated musculoskeletal fixture copy; bodies, joints and "
    "markers identical to the reviewed planar-leg model; ForceSet adds the declared "
    "Thelen2003Muscle paths and CoordinateActuator reserves. -->"
)

_BASE_ANCHOR: Final = b'<Model name="planar_leg">'
_FORCESET_OPEN: Final = '<ForceSet name="forceset">'
_FORCESET_CLOSE: Final = "</ForceSet>"


def _number(value: float) -> str:
    rounded = round(float(value), 12)
    if rounded == 0.0:
        rounded = 0.0
    return f"{rounded:.12g}"


def _vec3(values: tuple[float, float, float]) -> str:
    return " ".join(_number(value) for value in values)


def _muscle_xml(spec: fixture.MuscleSpec) -> str:
    return (
        f'\t\t\t\t<Thelen2003Muscle name="{spec.name}">\n'
        f"\t\t\t\t\t<min_control>{_number(spec.min_control)}</min_control>\n"
        f"\t\t\t\t\t<max_control>{_number(spec.max_control)}</max_control>\n"
        '\t\t\t\t\t<GeometryPath name="path">\n'
        "\t\t\t\t\t\t<PathPointSet>\n"
        "\t\t\t\t\t\t\t<objects>\n"
        '\t\t\t\t\t\t\t\t<PathPoint name="p1">\n'
        f"\t\t\t\t\t\t\t\t\t<socket_parent_frame>"
        f"{'/ground' if spec.origin_body == 'ground' else '/bodyset/' + spec.origin_body}"
        "</socket_parent_frame>\n"
        f"\t\t\t\t\t\t\t\t\t<location>{_vec3(spec.origin_m)}</location>\n"
        "\t\t\t\t\t\t\t\t</PathPoint>\n"
        '\t\t\t\t\t\t\t\t<PathPoint name="p2">\n'
        f"\t\t\t\t\t\t\t\t\t<socket_parent_frame>/bodyset/{spec.insertion_body}"
        "</socket_parent_frame>\n"
        f"\t\t\t\t\t\t\t\t\t<location>{_vec3(spec.insertion_m)}</location>\n"
        "\t\t\t\t\t\t\t\t</PathPoint>\n"
        "\t\t\t\t\t\t\t</objects>\n"
        "\t\t\t\t\t\t\t<groups />\n"
        "\t\t\t\t\t\t</PathPointSet>\n"
        "\t\t\t\t\t</GeometryPath>\n"
        f"\t\t\t\t\t<max_isometric_force>{_number(spec.max_isometric_force_n)}"
        "</max_isometric_force>\n"
        f"\t\t\t\t\t<optimal_fiber_length>{_number(spec.optimal_fiber_length_m)}"
        "</optimal_fiber_length>\n"
        f"\t\t\t\t\t<tendon_slack_length>{_number(spec.tendon_slack_length_m)}"
        "</tendon_slack_length>\n"
        f"\t\t\t\t\t<pennation_angle_at_optimal>"
        f"{_number(spec.pennation_angle_at_optimal_rad)}</pennation_angle_at_optimal>\n"
        f"\t\t\t\t\t<max_contraction_velocity>"
        f"{_number(fixture.MUSCLE_MAX_CONTRACTION_VELOCITY)}</max_contraction_velocity>\n"
        "\t\t\t\t</Thelen2003Muscle>\n"
    )


def _reserve_xml(spec: fixture.ReserveSpec) -> str:
    return (
        f'\t\t\t\t<CoordinateActuator name="{spec.name}">\n'
        "\t\t\t\t\t<appliesForce>true</appliesForce>\n"
        f"\t\t\t\t\t<min_control>{_number(spec.min_control)}</min_control>\n"
        f"\t\t\t\t\t<max_control>{_number(spec.max_control)}</max_control>\n"
        f"\t\t\t\t\t<coordinate>{spec.coordinate}</coordinate>\n"
        f"\t\t\t\t\t<optimal_force>{_number(spec.optimal_force_nm)}</optimal_force>\n"
        "\t\t\t\t</CoordinateActuator>\n"
    )


def _forceset_block() -> str:
    body = "".join(_muscle_xml(spec) for spec in fixture.MUSCLE_SPECS) + "".join(
        _reserve_xml(spec) for spec in fixture.RESERVE_SPECS
    )
    return (
        f"{_FORCESET_OPEN}\n\t\t\t<objects>\n{body}\t\t\t</objects>\n"
        "\t\t\t<groups />\n\t\t</ForceSet>"
    )


def muscle_model_bytes(base_model_bytes: bytes | None = None) -> bytes:
    """Render the deterministic muscle-actuated model XML bytes."""
    source = base_model_bytes if base_model_bytes is not None else base_contract.model_bytes()
    if b"<!DOCTYPE" in source.upper() or b"<!ENTITY" in source.upper():
        raise base_contract.OpenSimModelError(
            "the reviewed base planar-leg model declares a doctype or entity"
        )
    if _BASE_ANCHOR not in source:
        raise base_contract.OpenSimModelError(
            "the reviewed base planar-leg model has no declared Model anchor"
        )
    if source.count(_FORCESET_OPEN.encode()) != 1:
        raise base_contract.OpenSimModelError(
            "the reviewed base planar-leg model does not carry exactly one ForceSet"
        )
    start = source.index(_FORCESET_OPEN.encode())
    end = source.index(_FORCESET_CLOSE.encode(), start) + len(_FORCESET_CLOSE)
    rendered = source[:start] + _forceset_block().encode("utf-8") + source[end:]
    return rendered.replace(
        _BASE_ANCHOR, _BASE_ANCHOR + MODEL_PROVENANCE_COMMENT.encode("utf-8"), 1
    )
