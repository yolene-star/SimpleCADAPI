"""Short authoring examples for operations whose signatures omit ownership or units."""

import inspect

from ..scene import presentation

_ADD = """This operation returns a new Assembly. Keep its return value. The input is unchanged.
Give each occurrence a unique component_id. Reuse the same part/subassembly definition
when only the origin changes. Placement is in the parent frame, in mm.
Example with an existing Part named part:
```python
assembly = scad.make_assembly_rassembly("support")
for key, x in [("left", -80), ("right", 80)]:
    pose = scad.make_placement_rplacement(origin=(x, 0, 0))
    assembly = scad.add_component_rassembly(assembly, part, key, pose)
```
Related: ground_component_rassembly, use."""

NOTES = {
    "add_component_rassembly": _ADD,
    "make_assembly_rassembly": "An empty Assembly needs components before it can be drawn. Use the notebook ID, then assign the result of add_component_rassembly.",
    "ground_component_rassembly": 'Use an existing component ID. Keep the returned Assembly: assembly = scad.ground_component_rassembly(assembly, "left").',
    "make_placement_rplacement": "Returns a Placement. Origin is in parent coordinates (mm), axes are directions. Example: pose = scad.make_placement_rplacement(origin=(0, 20, 0)). Pass it to add_component_rassembly.",
    "use": 'In assemblies/main.py: seat = scad.use("../parts/seat.py"). Overrides are case-sensitive cell names. Give each independently overridden parameter its own cell. Reuse identical geometry with different placements.',
}

_NOTEBOOK = """SimpleCAD notebook template. Use a unique id without path separators,
a quoted revision and one public definition per name across cells.
```python
# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
# [tool.simplecadapi]
# id = "seat"
# revision = "1.0.0"
# ///
import marimo
app = marimo.App()

with app.setup:
    import simplecadapi as scad

@app.cell
def _():
    seat = scad.make_part_rpart(scad.notebook_id(), scad.make_box_rsolid(10, 12, 3))
    return (seat,)
```
For an assembly use make_assembly_rassembly(scad.notebook_id()) and add_component_rassembly."""

_SUMMARY = {
    "cut": "Subtract the tools from the first solid. A split returns Pieces by default. Use on_split='error' to require a single Solid.",
    "union": "Merge into one manifold Solid. Face contact or overlap can join solids. Edge or point contact alone cannot.",
    "make_part_rpart": "Wrap one Solid per Part. Example: part = scad.make_part_rpart(scad.notebook_id(), body). Put separate solids in separate Parts.",
    "make_box_rsolid": "Sizes are along X, Y and Z. bottom_face_center is the center of the bottom face, not a corner. The box extends upward by depth.",
    "make_cylinder_rsolid": "The cylinder starts at bottom_face_center and extends height along axis.",
}

_SUGGEST = {
    "simplecadapi": (
        "notebook_id",
        "use",
        "make_box_rsolid",
        "make_cylinder_rsolid",
        "union",
        "cut",
        "make_part_rpart",
        "make_assembly_rassembly",
        "make_placement_rplacement",
        "add_component_rassembly",
        "move_components",
    ),
    "difference": ("cut", "cut_rsolid"),
    "subtract": ("cut", "cut_rsolid"),
    "boolean_cut": ("cut", "cut_rsolid"),
    "fuse": ("union", "union_rsolid"),
    "boolean_union": ("union", "union_rsolid"),
}


def canonical_name(name):
    """Accept the SDK's usual import prefixes without evaluating dotted paths."""
    name = name.strip()
    if name == "scad":
        return "simplecadapi"
    for prefix in ("scad.", "simplecadapi."):
        if name.startswith(prefix):
            name = name[len(prefix) :]
            break
    if name.lower() in {
        "notebook",
        "header",
        "revision",
        "pep723",
        "marimo",
        "notebook header",
        "tool.simplecadapi",
    }:
        return "notebook"
    return name


def brief(name, value):
    """Keep the actual signature and curated guidance. Details remain queryable."""
    if isinstance(value, list):
        if len(value) <= 12:
            return value

        def rank(match):
            text = match.lower()
            return (
                not text.startswith(name.lower()),
                not text.startswith(
                    ("make_", "add_component_", "place_", "ground_", "solve_")
                ),
                len(text),
                text,
            )

        return sorted(value, key=rank)[:12]
    if name in NOTES or len(value) <= 550 or name == "notebook":
        return value
    signature, _, doc = value.partition("\n")
    alias = {
        "cut_rsolid": "cut",
        "union_rsolid": "union",
        "create_box": "make_box_rsolid",
        "create_cylinder": "make_cylinder_rsolid",
    }.get(name, name)
    summary = _SUMMARY.get(alias) or " ".join(doc.split("\n\n", 1)[0].split())
    if len(summary) > 300:
        summary = summary[:297] + "..."
    concise = f"{signature}\n{summary}\nUse full=true for details."
    return concise if len(concise) < len(value) else value


def reference(name):
    import simplecadapi as scad

    if name == "notebook":
        return _NOTEBOOK
    value = getattr(scad, name, None) or getattr(presentation, name, None)
    if value is None or name.startswith("_"):
        matches = [
            n for n in dir(scad) if name.lower() in n.lower() and not n.startswith("_")
        ][:100]
        return matches or list(_SUGGEST.get(name, ()))
    try:
        signature = str(inspect.signature(value))
    except (ValueError, TypeError):
        signature = ""
    doc = (inspect.getdoc(value) or "")[:16000]
    return "\n".join(filter(None, (name + signature, doc, NOTES.get(name))))
