"""Bounded XML admission of the declared planar-leg OpenSim model subset.

Pure Python; no engine import. The worker parses the materialized model bytes with this
validator before loading OpenSim: unknown elements (muscles, actuators, contacts,
constraints, geometry files, controllers or custom joints), altered anthropometry, missing
or extra bodies/joints/markers, non-unit axes or changed gravity are refused with a
bounded reason. No arbitrary OpenSim model is loaded.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from typing import Final

from dynamisbench.adapters.opensim import fixture

__all__ = [
    "ALLOWED_TAGS",
    "MAX_MODEL_BYTES",
    "ModelSubsetError",
    "ModelSummary",
    "validate_model_xml",
]

MAX_MODEL_BYTES: Final = 1024 * 1024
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
    }
)


class ModelSubsetError(ValueError):
    """The model XML is outside the admitted OpenSim model subset."""

    def __init__(self, message: str) -> None:
        super().__init__(message[:_MAX_TEXT])


@dataclass(frozen=True, slots=True)
class ModelSummary:
    """The validated structure of the admitted planar-leg model."""

    body_names: tuple[str, ...]
    joint_names: tuple[str, ...]
    coordinate_names: tuple[str, ...]
    marker_names: tuple[str, ...]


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


def validate_model_xml(raw: bytes) -> ModelSummary:
    """Validate the materialized model bytes against the declared planar-leg subset."""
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
    gravity = _floats(model.findtext("gravity"), 3, "gravity")
    _close(gravity, (0.0, -fixture.GRAVITY_M_S2, 0.0), "gravity")
    if model.find("Ground") is None:
        raise ModelSubsetError("the model has no ground frame")
    _empty_set(model, "ControllerSet")
    _empty_set(model, "ForceSet")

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

    return ModelSummary(
        body_names=fixture.BODY_NAMES,
        joint_names=tuple(joint.attrib.get("name", "") for joint in joint_elements),
        coordinate_names=fixture.COORDINATE_NAMES,
        marker_names=fixture.MARKER_NAMES,
    )
