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


def reference(name):
    import simplecadapi as scad

    value = getattr(scad, name, None) or getattr(presentation, name, None)
    if value is None or name.startswith("_"):
        return [
            n for n in dir(scad) if name.lower() in n.lower() and not n.startswith("_")
        ][:100]
    try:
        signature = str(inspect.signature(value))
    except (ValueError, TypeError):
        signature = ""
    doc = (inspect.getdoc(value) or "")[:16000]
    return "\n".join(filter(None, (name + signature, doc, NOTES.get(name))))
