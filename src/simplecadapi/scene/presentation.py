"""Optional render appearance and kinematic inspection data, carried with products.

These helpers describe display only. Geometry and assembly constraints remain the
source of truth for manufactured surfaces and solved assembly placements.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


def _number(value, label):
    if isinstance(value, (bool, str, bytes)):
        raise ValueError(f"{label} must be finite")
    try:
        number = float(value)  # SDK Var/Expr parameters resolve at the current build.
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{label} must be finite") from None
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite")
    return number


def _vector(value, label):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{label} must have three coordinates")
    return [_number(v, label) for v in value]


def appearance_data(value):
    if not isinstance(value, Mapping):
        raise ValueError("render appearance must be an object")
    allowed = {"finish", "roughness", "metalness", "texture_scale", "bump", "color"}
    if set(value) - allowed:
        raise ValueError("unknown render appearance field")
    finish = value.get("finish", "plain")
    if finish not in {"plain", "brushed", "wood", "grain", "checker"}:
        raise ValueError("unknown surface finish")
    out = {"finish": finish}
    for key, default in (("roughness", .52), ("metalness", .08), ("texture_scale", 10), ("bump", .15)):
        out[key] = _number(value.get(key, default), key)
        if not (0 <= out[key] <= 1 if key != "texture_scale" else .01 <= out[key] <= 1000):
            raise ValueError(f"{key} out of range")
    if "color" in value:
        out["color"] = _vector(value["color"], "color")
        if any(c < 0 or c > 1 for c in out["color"]):
            raise ValueError("color must be linear RGB in [0, 1]")
    return out


def set_render_appearance(part, **appearance):
    """Set a Part's display finish; texture_scale is the tile size in mm.

    Call after assigning material/body appearance. Returns the same product, as
    set_metadata does; rebuilding its source reproduces the finish.
    """
    from simplecadapi._cpp import Part
    if not isinstance(part, Part):
        raise TypeError("render appearance requires a Part")
    _set_presentation(part, "render_appearance", appearance_data(appearance))
    return part


def motion_data(value):
    if not isinstance(value, Mapping) or set(value) - {"duration", "joints"}:
        raise ValueError("motion must contain duration and joints")
    duration = _number(value.get("duration", 6), "duration")
    if not .1 <= duration <= 3600:
        raise ValueError("duration out of range")
    rows = value.get("joints")
    if not isinstance(rows, (list, tuple)) or not 1 <= len(rows) <= 64:
        raise ValueError("motion requires 1–64 joints")
    joints, ids = [], set()
    for row in rows:
        if not isinstance(row, Mapping) or set(row) - {"id", "label", "kind", "axis", "origin", "min", "max", "rest", "targets", "phase"}:
            raise ValueError("invalid motion joint")
        key = row.get("id")
        if not isinstance(key, str) or not key or key in ids:
            raise ValueError("joint ids must be unique nonempty strings")
        ids.add(key)
        kind = row.get("kind")
        if kind not in {"revolute", "prismatic"}:
            raise ValueError("joint kind must be revolute or prismatic")
        axis = _vector(row.get("axis"), "axis")
        length = math.hypot(*axis)
        if length < 1e-12:
            raise ValueError("joint axis must be nonzero")
        low, high = _number(row.get("min"), "min"), _number(row.get("max"), "max")
        rest = _number(row.get("rest", low), "rest")
        if not low < high or not low <= rest <= high:
            raise ValueError("joint limits/rest invalid")
        targets = row.get("targets")
        if not isinstance(targets, (list, tuple)) or not targets or any(
            not isinstance(t, str) or not t.startswith("node/") or t.endswith("/") or "//" in t or t in {"node/", "node"}
            for t in targets
        ):
            raise ValueError("targets must be exact node paths or subtree prefixes")
        label = row.get("label", key)
        if not isinstance(label, str) or not label:
            raise ValueError("joint label must be a nonempty string")
        joints.append(dict(id=key, label=label, kind=kind, axis=[v / length for v in axis],
                           origin=_vector(row.get("origin", [0, 0, 0]), "origin"),
                           min=low, max=high, rest=rest, targets=list(targets),
                           phase=_number(row.get("phase", 0), "phase")))
    return {"duration": duration, "joints": joints}


def set_inspection_motion(assembly, joints: Sequence[Mapping], *, duration=6):
    """Set ordered ancestor-first display joints in the CAD rest frame (mm/degrees).

    Targets name exact preview node paths or whole subtrees. Include downstream
    moving parts in each ancestor joint. This is kinematic inspection, not a
    dynamics or collision solver. Rest values match the assembly's built pose.
    """
    from simplecadapi._cpp import Assembly
    if not isinstance(assembly, Assembly):
        raise TypeError("inspection motion requires an Assembly")
    _set_presentation(assembly, "inspection_motion", motion_data({"duration": duration, "joints": joints}))
    return assembly


def _set_presentation(product, key, data):
    # use() / @part results already carry a frozen definition. Keep its
    # display metadata in step with the runtime without rebuilding its solid.
    from dataclasses import replace
    from ..artifacts.assembly_io import attached_definition, attach_definition
    definition = attached_definition(product)
    updated = replace(definition, metadata={**definition.metadata, key: data}, content_hash="") if definition else None
    product.set_metadata(key, data)
    if updated is not None:
        attach_definition(product, updated)


def presentation_metadata(product):
    """Only validated, portable presentation fields enter definition metadata."""
    out = {}
    for key, validate in (("render_appearance", appearance_data), ("inspection_motion", motion_data)):
        value = product.get_metadata(key)
        if value is not None:
            out[key] = validate(value)
    return out
