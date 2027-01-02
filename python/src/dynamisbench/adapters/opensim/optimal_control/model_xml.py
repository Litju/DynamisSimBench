"""Deterministic pure-Python renderer for the RES-1010 swing-leg OpenSim model.

Pure Python; no engine import. All numbers and structure come from :mod:`.fixture`.
The rendered XML is the minimal admitted OpenSim 4.6 subset (two bodies, two PinJoints,
two ideal CoordinateActuators) and is exactly the asset pinned in :mod:`.contract`.
"""

from __future__ import annotations

from typing import Final

from dynamisbench.adapters.opensim.optimal_control import fixture

__all__ = ["MODEL_PROVENANCE", "swing_leg_model_bytes"]

MODEL_PROVENANCE: Final = (
    "RES-1010 swing-leg optimal-control fixture; authored synthetic planar two-link "
    "swing leg; not human motion."
)


def _num(value: float) -> str:
    rounded = round(float(value), 12)
    if rounded == 0.0:
        rounded = 0.0
    return f"{rounded:.12g}"


def _vec(values: tuple[float, ...]) -> str:
    return " ".join(_num(value) for value in values)


def _body_xml(spec: fixture.BodySpec) -> str:
    return (
        f'\t\t\t\t<Body name="{spec.name}">\n'
        '\t\t\t\t\t<FrameGeometry name="frame_geometry">\n'
        "\t\t\t\t\t\t<socket_frame>..</socket_frame>\n"
        f"\t\t\t\t\t\t<scale_factors>{_vec((0.2, 0.2, 0.2))}</scale_factors>\n"
        "\t\t\t\t\t</FrameGeometry>\n"
        f"\t\t\t\t\t<mass>{_num(spec.mass_kg)}</mass>\n"
        f"\t\t\t\t\t<mass_center>{_vec(spec.com_m)}</mass_center>\n"
        f"\t\t\t\t\t<inertia>{_vec(spec.inertia_kg_m2)}</inertia>\n"
        "\t\t\t\t</Body>\n"
    )


def _offset_frame_xml(
    name: str,
    parent: str,
    translation: tuple[float, float, float],
) -> str:
    return (
        f'\t\t\t\t\t\t<PhysicalOffsetFrame name="{name}">\n'
        '\t\t\t\t\t\t\t<FrameGeometry name="frame_geometry">\n'
        "\t\t\t\t\t\t\t\t<socket_frame>..</socket_frame>\n"
        f"\t\t\t\t\t\t\t\t<scale_factors>{_vec((0.2, 0.2, 0.2))}</scale_factors>\n"
        "\t\t\t\t\t\t\t</FrameGeometry>\n"
        f"\t\t\t\t\t\t\t<socket_parent>{parent}</socket_parent>\n"
        f"\t\t\t\t\t\t\t<translation>{_vec(translation)}</translation>\n"
        f"\t\t\t\t\t\t\t<orientation>{_vec((0.0, 0.0, 0.0))}</orientation>\n"
        "\t\t\t\t\t\t</PhysicalOffsetFrame>\n"
    )


def _joint_xml(
    name: str,
    coordinate: str,
    parent_frame: str,
    child_frame: str,
    parent_socket: str,
    child_socket: str,
    parent_translation: tuple[float, float, float],
) -> str:
    return (
        f'\t\t\t\t<PinJoint name="{name}">\n'
        f"\t\t\t\t\t<socket_parent_frame>{parent_frame}</socket_parent_frame>\n"
        f"\t\t\t\t\t<socket_child_frame>{child_frame}</socket_child_frame>\n"
        "\t\t\t\t\t<coordinates>\n"
        f'\t\t\t\t\t\t<Coordinate name="{coordinate}" />\n'
        "\t\t\t\t\t</coordinates>\n"
        "\t\t\t\t\t<frames>\n"
        + _offset_frame_xml(parent_frame, parent_socket, parent_translation)
        + _offset_frame_xml(child_frame, child_socket, (0.0, 0.0, 0.0))
        + "\t\t\t\t\t</frames>\n"
        "\t\t\t\t</PinJoint>\n"
    )


def _actuator_xml(spec: fixture.ActuatorSpec) -> str:
    return (
        f'\t\t\t\t<CoordinateActuator name="{spec.name}">\n'
        f"\t\t\t\t\t<min_control>{_num(spec.min_control)}</min_control>\n"
        f"\t\t\t\t\t<max_control>{_num(spec.max_control)}</max_control>\n"
        f"\t\t\t\t\t<coordinate>{spec.coordinate}</coordinate>\n"
        f"\t\t\t\t\t<optimal_force>{_num(spec.optimal_force_nm)}</optimal_force>\n"
        "\t\t\t\t</CoordinateActuator>\n"
    )


def swing_leg_model_bytes() -> bytes:
    """Render the deterministic synthetic planar swing-leg OpenSim model XML."""
    bodies = "".join(_body_xml(spec) for spec in fixture.BODY_SPECS)
    joints = _joint_xml(
        "hip",
        "hip_angle",
        "ground_offset",
        "thigh_offset",
        "/ground",
        "/bodyset/thigh",
        fixture.HIP_OFFSET_M,
    ) + _joint_xml(
        "knee",
        "knee_angle",
        "thigh_offset",
        "shank_offset",
        "/bodyset/thigh",
        "/bodyset/shank",
        fixture.KNEE_OFFSET_M,
    )
    actuators = "".join(_actuator_xml(spec) for spec in fixture.ACTUATOR_SPECS)
    gravity = _vec((0.0, -fixture.GRAVITY_M_S2, 0.0))
    return (
        '<?xml version="1.0" encoding="UTF-8" ?>\n'
        '<OpenSimDocument Version="40600">\n'
        f'\t<Model name="{fixture.MODEL_NAME}">\n'
        f"\t\t<!--{MODEL_PROVENANCE}-->\n"
        '\t\t<Ground name="ground">\n'
        '\t\t\t<FrameGeometry name="frame_geometry">\n'
        "\t\t\t\t<socket_frame>..</socket_frame>\n"
        f"\t\t\t\t<scale_factors>{_vec((0.2, 0.2, 0.2))}</scale_factors>\n"
        "\t\t\t</FrameGeometry>\n"
        "\t\t</Ground>\n"
        f"\t\t<gravity>{gravity}</gravity>\n"
        '\t\t<BodySet name="bodyset">\n'
        "\t\t\t<objects>\n"
        f"{bodies}"
        "\t\t\t</objects>\n"
        "\t\t\t<groups />\n"
        "\t\t</BodySet>\n"
        '\t\t<JointSet name="jointset">\n'
        "\t\t\t<objects>\n"
        f"{joints}"
        "\t\t\t</objects>\n"
        "\t\t\t<groups />\n"
        "\t\t</JointSet>\n"
        '\t\t<ControllerSet name="controllerset">\n'
        "\t\t\t<objects />\n"
        "\t\t\t<groups />\n"
        "\t\t</ControllerSet>\n"
        '\t\t<ForceSet name="forceset">\n'
        "\t\t\t<objects>\n"
        f"{actuators}"
        "\t\t\t</objects>\n"
        "\t\t\t<groups />\n"
        "\t\t</ForceSet>\n"
        "\t</Model>\n"
        "</OpenSimDocument>\n"
    ).encode()
