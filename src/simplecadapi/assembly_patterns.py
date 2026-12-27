"""Place repeated Part or Assembly instances through the standard SCA operators.

Distances are in mm and angles in degrees. Frames are expressed in the parent
assembly, independent of the active sketch workplane. Each call returns a new
assembly. These operations set explicit placements, without adding constraints.
"""

from __future__ import annotations

from collections.abc import Sequence

from ._internal.semantic import _finite_float, _validate_identifier
from .operators.product import add_component_rassembly, place_component_rassembly
from .product.assembly import Assembly, ConnectorRef, Part
from .product.connector import (
    resolve_connector_ref_placement,
    resolve_item_connector_placement,
)
from .product.placement import (
    Placement,
    Vec3,
    _normalize_axis,
    _vec3,
    identity_placement,
    inverse_placement,
    rotate_z_placement,
)

_AXES = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}


def _frame(value: Placement | None) -> Placement:
    if value is None:
        return identity_placement()
    if not isinstance(value, Placement):
        raise TypeError("frame must be a Placement")
    return value


def _pattern_ids(assembly: Assembly, prefix: str, count: int) -> list[str]:
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise ValueError("count must be a positive integer")
    prefix = _validate_identifier(prefix, field_name="prefix")
    ids = [f"{prefix}_{i + 1}" for i in range(count)]
    duplicate = set(assembly.component_ids()).intersection(ids)
    if duplicate:
        raise ValueError(f"Component already exists: {min(duplicate)}")
    return ids


def add_linear_pattern(
    assembly: Assembly,
    item: Part | Assembly,
    prefix: str,
    count: int,
    spacing: float,
    *,
    axis: str | Vec3 = "X",
    frame: Placement | None = None,
    centered: bool = False,
) -> Assembly:
    """Return a new assembly with count instances of one item, prefix_1 through prefix_N.

    spacing is the positive center-to-center pitch in mm. axis is X, Y, Z or
    a direction in frame coordinates. The frame gives the first origin and
    orientation. With centered=True it gives the pattern midpoint instead.
    For a symmetric pair at X=±100 mm, reuse a single seat definition::

        a = scad.add_linear_pattern(a, seat, "seat", 2, 200, centered=True)
    """
    spacing = _finite_float(spacing, field_name="spacing")
    if spacing <= 0:
        raise ValueError("spacing must be positive")
    if not isinstance(centered, bool):
        raise TypeError("centered must be a boolean")
    if isinstance(axis, str):
        if axis.upper() not in _AXES:
            raise ValueError("axis must be X, Y, Z or a nonzero direction")
        axis = _AXES[axis.upper()]
    direction = _normalize_axis(axis, field_name="axis")
    frame = _frame(frame)
    ids = _pattern_ids(assembly, prefix, count)
    start = -(count - 1) / 2 if centered else 0
    for index, component_id in enumerate(ids):
        distance = (start + index) * spacing
        local = Placement(tuple(distance * v for v in direction))
        assembly = add_component_rassembly(
            assembly, item, component_id, frame.compose(local)
        )
    return assembly


def add_circular_pattern(
    assembly: Assembly,
    item: Part | Assembly,
    prefix: str,
    count: int,
    radius: float,
    *,
    frame: Placement | None = None,
    start_degrees: float = 0,
    rotate: bool = True,
) -> Assembly:
    """Return a new assembly with prefix_1 through prefix_N on a full circle.

    The frame origin is the center. Measure radius in mm, angles from local
    +X toward +Y about +Z. Each instance's +X points outwards unless rotate
    is False, which keeps all orientations parallel to frame. Reuse item::

        a = scad.add_circular_pattern(a, pin, "pin", 6, 27.5)
    """
    radius = _finite_float(radius, field_name="radius")
    if radius <= 0:
        raise ValueError("radius must be positive")
    if not isinstance(rotate, bool):
        raise TypeError("rotate must be a boolean")
    start = _finite_float(start_degrees, field_name="start_degrees") % 360
    frame = _frame(frame)
    ids = _pattern_ids(assembly, prefix, count)
    for index, component_id in enumerate(ids):
        turn = rotate_z_placement(start + 360 * index / count)
        origin = turn.transform_point((radius, 0, 0))
        local = (
            Placement(origin, turn.x_axis, turn.y_axis) if rotate else Placement(origin)
        )
        assembly = add_component_rassembly(
            assembly, item, component_id, frame.compose(local)
        )
    return assembly


def mate_component(
    assembly: Assembly,
    item: Part | Assembly,
    component_id: str,
    target: Placement | ConnectorRef,
    *,
    source: Placement | str | None = None,
    gap: float = 0,
    opposed: bool = False,
) -> Assembly:
    """Return a new assembly with item's source aligned coaxially to target.

    target is a parent frame or an existing component's connector reference.
    source is an item-local frame, connector name, or the item origin by
    default. A positive gap offsets the source along target +Z in mm.
    Use opposed=True for face contact with opposite outward normals (+Z).
    X axes coincide. This places the item once, without a solver constraint::

        ref = scad.make_connector_ref_rconnectorref("plate", "top")
        a = scad.mate_component(a, pin, "pin_1", ref, source="base", opposed=True)
    """
    gap = _finite_float(gap, field_name="gap")
    if gap < 0:
        raise ValueError("gap must not be negative")
    if not isinstance(opposed, bool):
        raise TypeError("opposed must be a boolean")
    if isinstance(target, ConnectorRef):
        target = resolve_connector_ref_placement(assembly, target)
    if not isinstance(target, Placement):
        raise TypeError("target must be a Placement or ConnectorRef")
    if isinstance(source, str):
        source = resolve_item_connector_placement(item, source)
    # Rotate 180° about local X for opposite normals while keeping a right-handed frame.
    offset = Placement((0, 0, gap), y_axis=(0, -1 if opposed else 1, 0))
    pose = target.compose(offset).compose(inverse_placement(_frame(source)))
    return add_component_rassembly(assembly, item, component_id, pose)


def move_components(
    assembly: Assembly, component_ids: Sequence[str], offset: Vec3
) -> Assembly:
    """Return a new assembly translated only at the specified direct instances.

    offset is a vector in parent coordinates in mm. Orientations, relative
    distances and unselected placements are preserved. Move a subassembly
    by its parent component ID to include all its children::

        a = scad.move_components(a, ["table", "slider_1", "slider_2"], (40, 0, 0))
    """
    if isinstance(component_ids, str) or not isinstance(component_ids, Sequence):
        raise TypeError("component_ids must be a sequence of IDs")
    ids = [
        _validate_identifier(key, field_name="component_id") for key in component_ids
    ]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("Expected one or more distinct component IDs")
    missing = set(ids).difference(assembly.component_ids())
    if missing:
        raise ValueError(f"Unknown component: {min(missing)}")
    translation = Placement(_vec3(offset, field_name="offset"))
    for key in ids:
        current = assembly.get_component(key).placement
        assembly = place_component_rassembly(
            assembly, key, translation.compose(current)
        )
    return assembly
