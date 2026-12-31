"""Bounded XML admission of the declared muscle-actuated OpenSim model subset (RES-1009).

Pure Python; no engine import. The worker parses the materialized model bytes with this
validator before loading OpenSim: the reviewed planar-leg bodies, joints and markers are
required exactly, and the ForceSet must contain exactly the eight declared Thelen2003 muscles
with their two fixed path points and parameters and the three declared CoordinateActuator
reserves. Unknown elements, extra or missing forces, altered anthropometry, changed path
points, changed muscle parameters or bounds, disabled forces, doctypes and entities are
refused with a bounded reason. No arbitrary OpenSim model is loaded.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.opensim import fixture as base_fixture
from dynamisbench.adapters.opensim.musculoskeletal import fixture

__all__ = [
    "ALLOWED_TAGS",
    "MAX_MODEL_BYTES",
    "ModelSubsetError",
    "ModelSummary",
    "validate_model_xml",
]

MAX_MODEL_BYTES: Final = 2 * 1024 * 1024
_MAX_TEXT: Final = 200

ALLOWED_TAGS: Final = frozenset(
    {
        "OpenSimDocument",
        "Model",
        "Ground",
        "FrameGeometry",
        "gravity",
        "BodySet",
        "JointSet",
        "ControllerSet",
        "ForceSet",
        "MarkerSet",
        "objects",
        "groups",
        "Body",
        "mass",
        "mass_center",
        "inertia",
        "PinJoint",
        "PhysicalOffsetFrame",
        "frames",
        "coordinates",
        "Coordinate",
        "default_value",
        "range",
        "socket_parent",
        "socket_child",
        "socket_parent_frame",
        "socket_child_frame",
        "socket_frame",
        "translation",
        "orientation",
        "scale_factors",
        "Marker",
        "location",
        "Thelen2003Muscle",
        "min_control",
        "max_control",
        "GeometryPath",
        "PathPointSet",
        "PathPoint",
        "max_isometric_force",
        "optimal_fiber_length",
        "tendon_slack_length",
        "pennation_angle_at_optimal",
        "max_contraction_velocity",
        "CoordinateActuator",
        "appliesForce",
        "coordinate",
        "optimal_force",
    }
)


class ModelSubsetError(ValueError):
    """The model XML is outside the admitted muscle-actuated OpenSim model subset."""

    def __init__(self, message: str) -> None:
        super().__init__(message[:_MAX_TEXT])


@dataclass(frozen=True, slots=True)
class ModelSummary:
    """The validated structure of the admitted muscle-actuated planar-leg model."""

    body_names: tuple[str, ...]
    joint_names: tuple[str, ...]
    coordinate_names: tuple[str, ...]
    marker_names: tuple[str, ...]
    muscle_names: tuple[str, ...]
    reserve_names: tuple[str, ...]


def _floats(text: str | None, count: int, label: str) -> tuple[float, ...]:
    if text is None:
        raise ModelSubsetError(f"{label} is missing")
    try:
        values = tuple(float(token) for token in text.split())
    except ValueError as error:
        raise ModelSubsetError(f"{label} is not numeric") from error
    if len(values) != count or any(not math.isfinite(value) for value in values):
        raise ModelSubsetError(f"{label} must be {count} finite numbers")
    return values


def _close(observed: tuple[float, ...], expected: tuple[float, ...], label: str) -> None:
    if any(abs(a - b) > 1e-9 for a, b in zip(observed, expected, strict=True)):
        raise ModelSubsetError(f"{label} {observed} is not the admitted {expected}")


def _empty_set(model: ElementTree.Element, name: str) -> None:
    container = model.find(name)
    if container is None:
        raise ModelSubsetError(f"the model lacks its {name}")
    objects = container.find("objects")
    if objects is not None and len(objects):
        raise ModelSubsetError(f"the admitted model admits no {name} objects")


def _validate_bodies_and_joints(model: ElementTree.Element) -> None:
    gravity = _floats(model.findtext("gravity"), 3, "gravity")
    _close(gravity, (0.0, -fixture.GRAVITY_M_S2, 0.0), "gravity")
    if model.find("Ground") is None:
        raise ModelSubsetError("the model has no ground frame")

    bodies = model.find("BodySet/objects")
    if bodies is None:
        raise ModelSubsetError("the model has no BodySet objects")
    body_elements = list(bodies.findall("Body"))
    if len(body_elements) != len(fixture.BODY_SPECS):
        raise ModelSubsetError(
            f"the model has {len(body_elements)} bodies, not {len(fixture.BODY_SPECS)}"
        )
    by_name = {element.attrib.get("name"): element for element in body_elements}
    if set(by_name) != set(fixture.BODY_NAMES) or len(by_name) != len(body_elements):
        raise ModelSubsetError("the model bodies are not the declared thigh, shank and foot")
    for spec in fixture.BODY_SPECS:
        element = by_name[spec.name]
        assert element is not None
        mass = _floats(element.findtext("mass"), 1, f"{spec.name} mass")[0]
        if abs(mass - spec.mass_kg) > 1e-9:
            raise ModelSubsetError(f"{spec.name} mass is not the admitted value")
        _close(
            _floats(element.findtext("mass_center"), 3, f"{spec.name} mass_center"),
            spec.com_m,
            f"{spec.name} mass_center",
        )
        _close(
            _floats(element.findtext("inertia"), 6, f"{spec.name} inertia"),
            (*spec.inertia_kg_m2, 0.0, 0.0, 0.0),
            f"{spec.name} inertia",
        )

    joints = model.find("JointSet/objects")
    if joints is None:
        raise ModelSubsetError("the model has no JointSet objects")
    joint_elements = list(joints.findall("PinJoint"))
    if len(joint_elements) != len(fixture.COORDINATES) or len(list(joints)) != len(joint_elements):
        raise ModelSubsetError("the model joints are not exactly the declared PinJoints")
    joints_by_name = {element.attrib.get("name"): element for element in joint_elements}
    expected_joints = {spec.joint: spec for spec in fixture.COORDINATES}
    if set(joints_by_name) != set(expected_joints):
        raise ModelSubsetError("the model joint names are not the declared PinJoints")
    for joint_name, spec in expected_joints.items():
        element = joints_by_name[joint_name]
        assert element is not None
        children = sorted(child.tag for child in element)
        if children != ["coordinates", "frames", "socket_child_frame", "socket_parent_frame"]:
            raise ModelSubsetError(
                f"joint {joint_name!r} does not contain exactly the admitted child elements"
            )
        body = next(item for item in fixture.BODY_SPECS if item.coordinate.name == spec.name)
        parent_frame_name = "ground_offset" if body.parent == "ground" else f"{body.parent}_offset"
        child_frame_name = f"{body.name}_offset"
        if element.findtext("socket_parent_frame", "").strip() != parent_frame_name:
            raise ModelSubsetError(f"joint {joint_name!r} is not attached to its parent offset")
        if element.findtext("socket_child_frame", "").strip() != child_frame_name:
            raise ModelSubsetError(f"joint {joint_name!r} is not attached to its child offset")
        frames = list(element.findall("frames/PhysicalOffsetFrame"))
        frames_by_name = {frame.attrib.get("name"): frame for frame in frames}
        if len(frames) != 2 or set(frames_by_name) != {parent_frame_name, child_frame_name}:
            raise ModelSubsetError(
                f"joint {joint_name!r} does not carry the admitted offset frames"
            )
        for frame_name, expected_parent, expected_translation in (
            (parent_frame_name, body.parent, body.parent_offset_m),
            (child_frame_name, body.name, (0.0, 0.0, 0.0)),
        ):
            frame = frames_by_name[frame_name]
            assert frame is not None
            if sorted(child.tag for child in frame) != [
                "FrameGeometry",
                "orientation",
                "socket_parent",
                "translation",
            ]:
                raise ModelSubsetError(
                    f"joint offset frame {frame_name!r} does not carry the admitted elements"
                )
            expected_socket = (
                "/ground" if expected_parent == "ground" else f"/bodyset/{expected_parent}"
            )
            if frame.findtext("socket_parent", "").strip() != expected_socket:
                raise ModelSubsetError(f"joint offset frame {frame_name!r} parent changed")
            _close(
                _floats(frame.findtext("translation"), 3, f"{frame_name} translation"),
                expected_translation,
                f"{frame_name} translation",
            )
            _close(
                _floats(frame.findtext("orientation"), 3, f"{frame_name} orientation"),
                (0.0, 0.0, 0.0),
                f"{frame_name} orientation",
            )
        coords = list(element.findall("coordinates/Coordinate"))
        if len(coords) != 1 or coords[0].attrib.get("name") != spec.name:
            raise ModelSubsetError(f"joint {joint_name!r} does not carry its single coordinate")
        coordinate = coords[0]
        _close(
            _floats(coordinate.findtext("default_value"), 1, f"{spec.name} default_value"),
            (spec.default_rad,),
            f"{spec.name} default_value",
        )
        _close(
            _floats(coordinate.findtext("range"), 2, f"{spec.name} range"),
            (math.radians(spec.range_deg[0]), math.radians(spec.range_deg[1])),
            f"{spec.name} range",
        )


def _validate_markers(model: ElementTree.Element) -> None:
    markers = model.find("MarkerSet/objects")
    if markers is None:
        raise ModelSubsetError("the model has no MarkerSet objects")
    marker_elements = list(markers.findall("Marker"))
    if len(marker_elements) != len(fixture.MARKERS) or len(list(markers)) != len(marker_elements):
        raise ModelSubsetError("the model markers are not exactly the declared marker set")
    markers_by_name = {element.attrib.get("name"): element for element in marker_elements}
    expected_markers = {spec.name: spec for spec in fixture.MARKERS}
    if set(markers_by_name) != set(expected_markers):
        raise ModelSubsetError("the model marker names are not the declared marker set")
    for marker_name, spec in expected_markers.items():
        element = markers_by_name[marker_name]
        assert element is not None
        if element.findtext("socket_parent_frame", "").strip() != f"/bodyset/{spec.body}":
            raise ModelSubsetError(f"marker {marker_name!r} is not on its declared body")
        _close(
            _floats(element.findtext("location"), 3, f"marker {marker_name} location"),
            spec.position_m,
            f"marker {marker_name} location",
        )


def _validate_forces(model: ElementTree.Element) -> tuple[tuple[str, ...], tuple[str, ...]]:
    forceset = model.find("ForceSet")
    if forceset is None:
        raise ModelSubsetError("the model has no ForceSet")
    if sorted(child.tag for child in forceset) != ["groups", "objects"]:
        raise ModelSubsetError(
            "the model ForceSet must contain exactly the objects and groups elements"
        )
    objects = forceset.find("objects")
    if objects is None:
        raise ModelSubsetError("the model ForceSet has no objects")
    children = list(objects)
    muscles = [child for child in children if child.tag == "Thelen2003Muscle"]
    reserves = [child for child in children if child.tag == "CoordinateActuator"]
    if len(children) != len(muscles) + len(reserves):
        raise ModelSubsetError("the model ForceSet contains an unsupported force element")
    if len(muscles) != len(fixture.MUSCLE_SPECS):
        raise ModelSubsetError(
            f"the model has {len(muscles)} muscles, not {len(fixture.MUSCLE_SPECS)}"
        )
    if len(reserves) != len(fixture.RESERVE_SPECS):
        raise ModelSubsetError(
            f"the model has {len(reserves)} reserves, not {len(fixture.RESERVE_SPECS)}"
        )
    muscle_by_name = {element.attrib.get("name"): element for element in muscles}
    if set(muscle_by_name) != set(fixture.MUSCLE_NAMES) or len(muscle_by_name) != len(muscles):
        raise ModelSubsetError("the model muscles are not the declared muscle set")
    for spec in fixture.MUSCLE_SPECS:
        element = muscle_by_name[spec.name]
        assert element is not None
        expected_children = [
            "GeometryPath",
            "max_contraction_velocity",
            "max_control",
            "max_isometric_force",
            "min_control",
            "optimal_fiber_length",
            "pennation_angle_at_optimal",
            "tendon_slack_length",
        ]
        observed_children = sorted(child.tag for child in element)
        if observed_children != expected_children:
            raise ModelSubsetError(
                f"muscle {spec.name!r} does not carry exactly the admitted properties"
            )
        _close(
            _floats(element.findtext("min_control"), 1, f"{spec.name} min_control"),
            (spec.min_control,),
            f"{spec.name} min_control",
        )
        _close(
            _floats(element.findtext("max_control"), 1, f"{spec.name} max_control"),
            (spec.max_control,),
            f"{spec.name} max_control",
        )
        _close(
            _floats(
                element.findtext("max_isometric_force"),
                1,
                f"{spec.name} max_isometric_force",
            ),
            (spec.max_isometric_force_n,),
            f"{spec.name} max_isometric_force",
        )
        _close(
            _floats(
                element.findtext("optimal_fiber_length"),
                1,
                f"{spec.name} optimal_fiber_length",
            ),
            (spec.optimal_fiber_length_m,),
            f"{spec.name} optimal_fiber_length",
        )
        _close(
            _floats(
                element.findtext("tendon_slack_length"),
                1,
                f"{spec.name} tendon_slack_length",
            ),
            (spec.tendon_slack_length_m,),
            f"{spec.name} tendon_slack_length",
        )
        _close(
            _floats(
                element.findtext("pennation_angle_at_optimal"),
                1,
                f"{spec.name} pennation_angle_at_optimal",
            ),
            (spec.pennation_angle_at_optimal_rad,),
            f"{spec.name} pennation_angle_at_optimal",
        )
        _close(
            _floats(
                element.findtext("max_contraction_velocity"),
                1,
                f"{spec.name} max_contraction_velocity",
            ),
            (fixture.MUSCLE_MAX_CONTRACTION_VELOCITY,),
            f"{spec.name} max_contraction_velocity",
        )
        path = element.find("GeometryPath")
        if path is None:
            raise ModelSubsetError(f"muscle {spec.name!r} has no GeometryPath")
        if sorted(child.tag for child in path) != ["PathPointSet"]:
            raise ModelSubsetError(f"muscle {spec.name!r} path carries unsupported elements")
        path_objects = path.find("PathPointSet/objects")
        if path_objects is None:
            raise ModelSubsetError(f"muscle {spec.name!r} has no path points")
        points = list(path_objects.findall("PathPoint"))
        if len(points) != 2 or len(list(path_objects)) != 2:
            raise ModelSubsetError(f"muscle {spec.name!r} must carry exactly two fixed PathPoints")
        expected_points = {
            "p1": (
                "/ground" if spec.origin_body == "ground" else f"/bodyset/{spec.origin_body}",
                spec.origin_m,
            ),
            "p2": (f"/bodyset/{spec.insertion_body}", spec.insertion_m),
        }
        points_by_name = {point.attrib.get("name"): point for point in points}
        if set(points_by_name) != set(expected_points):
            raise ModelSubsetError(f"muscle {spec.name!r} path point names are not admitted")
        for point_name, (socket, location) in expected_points.items():
            point = points_by_name[point_name]
            assert point is not None
            if sorted(child.tag for child in point) != ["location", "socket_parent_frame"]:
                raise ModelSubsetError(
                    f"muscle {spec.name!r} path point {point_name!r} carries unsupported elements"
                )
            if point.findtext("socket_parent_frame", "").strip() != socket:
                raise ModelSubsetError(
                    f"muscle {spec.name!r} path point {point_name!r} is on another body"
                )
            _close(
                _floats(
                    point.findtext("location"),
                    3,
                    f"muscle {spec.name} path point {point_name} location",
                ),
                location,
                f"muscle {spec.name} path point {point_name} location",
            )

    reserve_by_name = {element.attrib.get("name"): element for element in reserves}
    if set(reserve_by_name) != set(fixture.RESERVE_NAMES) or len(reserve_by_name) != len(reserves):
        raise ModelSubsetError("the model reserves are not the declared reserve set")
    for spec in fixture.RESERVE_SPECS:
        element = reserve_by_name[spec.name]
        assert element is not None
        expected_children = [
            "appliesForce",
            "coordinate",
            "max_control",
            "min_control",
            "optimal_force",
        ]
        if sorted(child.tag for child in element) != expected_children:
            raise ModelSubsetError(
                f"reserve {spec.name!r} does not carry exactly the admitted properties"
            )
        if element.findtext("appliesForce", "").strip().lower() != "true":
            raise ModelSubsetError(f"reserve {spec.name!r} is not enabled")
        if element.findtext("coordinate", "").strip() != spec.coordinate:
            raise ModelSubsetError(f"reserve {spec.name!r} does not act on its coordinate")
        _close(
            _floats(element.findtext("min_control"), 1, f"{spec.name} min_control"),
            (spec.min_control,),
            f"{spec.name} min_control",
        )
        _close(
            _floats(element.findtext("max_control"), 1, f"{spec.name} max_control"),
            (spec.max_control,),
            f"{spec.name} max_control",
        )
        _close(
            _floats(element.findtext("optimal_force"), 1, f"{spec.name} optimal_force"),
            (spec.optimal_force_nm,),
            f"{spec.name} optimal_force",
        )
    groups = forceset.find("groups")
    if groups is not None and len(groups):
        raise ModelSubsetError("the model ForceSet groups must be empty")
    return fixture.MUSCLE_NAMES, fixture.RESERVE_NAMES


def validate_model_xml(raw: bytes) -> ModelSummary:
    """Validate the materialized model bytes against the declared muscle-actuated subset."""
    if len(raw) > MAX_MODEL_BYTES:
        raise ModelSubsetError("the model XML exceeds the admitted byte bound")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ModelSubsetError("the model is not valid UTF-8") from error
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ModelSubsetError("the model declares an XML doctype or entity and is refused")
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError as error:
        raise ModelSubsetError("the model XML is malformed") from error
    if root.tag != "OpenSimDocument":
        raise ModelSubsetError("the model document root is not OpenSimDocument")
    tags = {element.tag for element in root.iter()}
    unknown = sorted(tags - ALLOWED_TAGS)
    if unknown:
        raise ModelSubsetError(f"the model contains unsupported elements {unknown}")
    models = list(root.findall("Model"))
    if len(models) != 1:
        raise ModelSubsetError("the document must contain exactly one Model")
    model = models[0]
    if model.attrib.get("name") != base_fixture.MODEL_NAME:
        raise ModelSubsetError(f"the model name is not {base_fixture.MODEL_NAME!r}")
    _validate_bodies_and_joints(model)
    _empty_set(model, "ControllerSet")
    muscle_names, reserve_names = _validate_forces(model)
    _validate_markers(model)
    return ModelSummary(
        body_names=fixture.BODY_NAMES,
        joint_names=tuple(
            joint.attrib.get("name", "") for joint in model.findall("JointSet/objects/PinJoint")
        ),
        coordinate_names=fixture.COORDINATE_NAMES,
        marker_names=fixture.MARKER_NAMES,
        muscle_names=muscle_names,
        reserve_names=reserve_names,
    )
