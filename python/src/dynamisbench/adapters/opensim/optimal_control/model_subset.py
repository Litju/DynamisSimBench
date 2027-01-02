"""Bounded XML admission of the declared swing-leg OpenSim model subset (RES-1010).

Pure Python; no engine import. The worker parses the materialized model bytes with this
validator before loading OpenSim: the reviewed two-body, two-PinJoint, two-actuator model
is required exactly, and unknown elements, altered anthropometry, changed joint offsets,
changed boundaries, disabled or changed actuators, doctypes and entities are refused with
a bounded reason. No arbitrary OpenSim model is loaded.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.opensim.optimal_control import fixture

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
        "socket_parent",
        "socket_parent_frame",
        "socket_child_frame",
        "socket_frame",
        "translation",
        "orientation",
        "scale_factors",
        "CoordinateActuator",
        "min_control",
        "max_control",
        "coordinate",
        "optimal_force",
    }
)


class ModelSubsetError(ValueError):
    """The model XML is outside the admitted swing-leg OpenSim model subset."""

    def __init__(self, message: str) -> None:
        super().__init__(message[:_MAX_TEXT])


@dataclass(frozen=True, slots=True)
class ModelSummary:
    """The validated structure of the admitted planar swing-leg model."""

    body_names: tuple[str, ...]
    joint_names: tuple[str, ...]
    coordinate_names: tuple[str, ...]
    actuator_names: tuple[str, ...]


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


def _validate_geometry(element: ElementTree.Element, label: str) -> None:
    geometry = element.find("FrameGeometry")
    if geometry is None:
        raise ModelSubsetError(f"{label} has no FrameGeometry")
    if sorted(child.tag for child in geometry) != ["scale_factors", "socket_frame"]:
        raise ModelSubsetError(f"{label} FrameGeometry is not the admitted subset")
    if geometry.findtext("socket_frame", "").strip() != "..":
        raise ModelSubsetError(f"{label} FrameGeometry socket is not '..'")
    _close(
        _floats(geometry.findtext("scale_factors"), 3, f"{label} scale_factors"),
        (0.2, 0.2, 0.2),
        f"{label} scale_factors",
    )


def _validate_bodies_and_joints(model: ElementTree.Element) -> None:
    gravity = _floats(model.findtext("gravity"), 3, "gravity")
    _close(gravity, (0.0, -fixture.GRAVITY_M_S2, 0.0), "gravity")
    ground = model.find("Ground")
    if ground is None:
        raise ModelSubsetError("the model has no ground frame")
    _validate_geometry(ground, "ground")

    body_set = model.find("BodySet")
    if body_set is None or sorted(child.tag for child in body_set) != ["groups", "objects"]:
        raise ModelSubsetError("the model BodySet is not the admitted objects and groups set")
    bodies = model.find("BodySet/objects")
    if bodies is None:
        raise ModelSubsetError("the model has no BodySet objects")
    body_elements = list(bodies.findall("Body"))
    if len(body_elements) != len(fixture.BODY_SPECS) or len(list(bodies)) != len(body_elements):
        raise ModelSubsetError(
            f"the model has {len(body_elements)} bodies, not {len(fixture.BODY_SPECS)}"
        )
    by_name = {element.attrib.get("name"): element for element in body_elements}
    if set(by_name) != set(fixture.BODY_NAMES) or len(by_name) != len(body_elements):
        raise ModelSubsetError("the model bodies are not the declared thigh and shank")
    for spec in fixture.BODY_SPECS:
        element = by_name[spec.name]
        assert element is not None
        expected_children = ["FrameGeometry", "inertia", "mass", "mass_center"]
        if sorted(child.tag for child in element) != expected_children:
            raise ModelSubsetError(f"body {spec.name!r} does not carry the admitted properties")
        _validate_geometry(element, spec.name)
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
            spec.inertia_kg_m2,
            f"{spec.name} inertia",
        )

    joint_set = model.find("JointSet")
    if joint_set is None or sorted(child.tag for child in joint_set) != ["groups", "objects"]:
        raise ModelSubsetError("the model JointSet is not the admitted objects and groups set")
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
        body = next(item for item in fixture.BODY_SPECS if item.coordinate == joint_name)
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
            _validate_geometry(frame, frame_name)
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
        if len(list(coords[0])):
            raise ModelSubsetError(f"coordinate {spec.name!r} carries unsupported properties")


def _validate_controllers_and_forces(model: ElementTree.Element) -> tuple[str, ...]:
    controllers = model.find("ControllerSet")
    if controllers is None:
        raise ModelSubsetError("the model has no ControllerSet")
    if sorted(child.tag for child in controllers) != ["groups", "objects"]:
        raise ModelSubsetError("the model ControllerSet is not the admitted empty set")
    objects = controllers.find("objects")
    if objects is None or len(objects):
        raise ModelSubsetError("the model ControllerSet admits no controllers")
    controller_groups = controllers.find("groups")
    if controller_groups is not None and len(controller_groups):
        raise ModelSubsetError("the model ControllerSet groups must be empty")

    forceset = model.find("ForceSet")
    if forceset is None:
        raise ModelSubsetError("the model has no ForceSet")
    if sorted(child.tag for child in forceset) != ["groups", "objects"]:
        raise ModelSubsetError("the model ForceSet must contain exactly objects and groups")
    force_groups = forceset.find("groups")
    if force_groups is not None and len(force_groups):
        raise ModelSubsetError("the model ForceSet groups must be empty")
    objects = forceset.find("objects")
    if objects is None:
        raise ModelSubsetError("the model ForceSet has no objects")
    children = list(objects)
    actuators = [child for child in children if child.tag == "CoordinateActuator"]
    if len(children) != len(actuators):
        raise ModelSubsetError("the model ForceSet contains an unsupported force element")
    if len(actuators) != len(fixture.ACTUATOR_SPECS):
        raise ModelSubsetError(
            f"the model has {len(actuators)} actuators, not {len(fixture.ACTUATOR_SPECS)}"
        )
    by_name = {element.attrib.get("name"): element for element in actuators}
    if set(by_name) != set(fixture.ACTUATOR_NAMES) or len(by_name) != len(actuators):
        raise ModelSubsetError("the model actuators are not the declared actuator set")
    for spec in fixture.ACTUATOR_SPECS:
        element = by_name[spec.name]
        assert element is not None
        expected_children = [
            "coordinate",
            "max_control",
            "min_control",
            "optimal_force",
        ]
        if sorted(child.tag for child in element) != expected_children:
            raise ModelSubsetError(
                f"actuator {spec.name!r} does not carry exactly the admitted properties"
            )
        if element.findtext("coordinate", "").strip() != spec.coordinate:
            raise ModelSubsetError(f"actuator {spec.name!r} does not act on its coordinate")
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
    return fixture.ACTUATOR_NAMES


def validate_model_xml(raw: bytes) -> ModelSummary:
    """Validate the materialized model bytes against the declared swing-leg subset."""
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
    if model.attrib.get("name") != fixture.MODEL_NAME:
        raise ModelSubsetError(f"the model name is not {fixture.MODEL_NAME!r}")
    _validate_bodies_and_joints(model)
    actuator_names = _validate_controllers_and_forces(model)
    return ModelSummary(
        body_names=fixture.BODY_NAMES,
        joint_names=("hip", "knee"),
        coordinate_names=fixture.COORDINATE_NAMES,
        actuator_names=actuator_names,
    )
