# SimpleCADAPI Examples

Each example keeps its model and local dependencies together. Export scripts write generated artifacts under `examples/<example>/out/`, which Git ignores.

## How an example is laid out

- **Part notebooks** (`<part>.py`): one marimo notebook per part, one FTC
  feature block per cell. The PEP 723 header names the product id
  (`[tool.simplecadapi] id = "..."`); the last cell builds the `Part`.
- **Part families**: one notebook used with different parameters. The product
  takes its id from `scad.notebook_id()`, and each use gives its own id:
  `scad.use("link_bar.py", id="crank", CENTER_DISTANCE=40.0)`.
- **Assembly notebooks** (`<product>.py`): `scad.use(...)` cells load the
  child parts and sub-assemblies, later cells add components, constraints and
  the strict solve. Sub-assemblies are notebooks too.
- **Plain modules** (`dimensions.py`, `common.py`, `materials.py`, ...):
  parameters, specs and geometry helpers. Notebooks import them; they never
  import notebooks.
- **Scripts** (`export.py`, `export_*.py`, `verify.py`, ...): load the product
  with `run_notebook(...)`, write the `.scadpkg` with `scad.capture(...)`, then
  export, translate or check. Code is the model; the package is only for
  exchange and publishing.

Work with a notebook from the repository root:

```bash
marimo edit examples/four_bar_linkage/link_bar.py     # interactive, cell-cached
sca run examples/four_bar_linkage/four_bar_linkage.py # headless, prints content_hash
uv run python examples/four_bar_linkage/export.py     # package + exchange files in out/
```

## Examples by category

Start with the [Windows setup and walkthrough](../README.md). Keep each assembly's notebooks and helper files together.

| Example | Entry | Focus |
| --- | --- | --- |
| [Flange](flange_plate/flange_plate.py) | `flange_plate.py` | Parameters, through holes and export |
| [Four-bar linkage](four_bar_linkage/four_bar_linkage.py) | `four_bar_linkage.py` | Constraints and part families |
| [Star lamp](star_lamp/star_lamp.py) | `star_lamp.py` | Selection and exploded views |
| [Industrial gantry](industrial_gantry/main.py) | `main.py` | Nested motion and placement |
| [Constrained sketch](constrained_sketch/constrained_sketch.py) | `constrained_sketch.py` | Sketch solving |
| [Nested gear trains](external_reference_gear_train/nested_external_reference_gear_trains.py) | `nested_external_reference_gear_trains.py` | External references |
| [U-link mount](u_link_motor_mount/u_link_motor_mount.py) | `u_link_motor_mount.py` | CLI example bundled in the SDK |
| [Hydraulic rod](hydraulic_rod_assembly/hydraulic_rod_assembly.py) | `hydraulic_rod_assembly.py` | Assembly hierarchy |
| [Planetary reducer](compact_two_stage_planetary_reducer/compact_two_stage_planetary_reducer.py) | `compact_two_stage_planetary_reducer.py` | Repeated parts and gearing |
| [BLDC actuator](integrated_bldc_joint_actuator/integrated_bldc_joint_actuator.py) | `integrated_bldc_joint_actuator.py` | Subassemblies and bearings |
| [Bracket](ap242_gmsh_volume_mesh/bracket.py) | `bracket.py` | AP242 and optional FEM tools |
| [HistCAD](histcad_demo/) | `*.ftc.py` | Translation scripts with plain Python functions |

## FEM / data exchange workflow (`ap242_gmsh_volume_mesh/`)

The model is the `bracket.py` notebook. `bracket_package.py` runs it and writes
`out/ap242_gmsh_bracket.scadpkg`; every script below starts from that package:

```bash
uv run python examples/ap242_gmsh_volume_mesh/export_fcstd.py
uv run python examples/ap242_gmsh_volume_mesh/export_step.py
uv run --extra gmsh python examples/ap242_gmsh_volume_mesh/export_stl.py
uv run --extra gmsh python examples/ap242_gmsh_volume_mesh/export_obj.py
uv run python examples/ap242_gmsh_volume_mesh/translate_freecad_script.py
uv run python examples/ap242_gmsh_volume_mesh/translate_fusion360_script.py
uv run python examples/ap242_gmsh_volume_mesh/translate_solidworks_script.py
```

The outputs are editable FreeCAD `.FCStd`, AP242 `.step`, triangulated `.stl`,
quad-preserving `.obj`, and standalone Python scripts for FreeCAD, Fusion 360,
and SolidWorks.

FEM meshing consumes the STEP produced by `export_step.py`; the static solve
needs the CalculiX solver (`ccx`) on PATH or in `CALCULIX_BIN`:

```bash
uv run --extra gmsh python examples/ap242_gmsh_volume_mesh/export_fem_mesh.py
uv run --extra fem python examples/ap242_gmsh_volume_mesh/run_calculix.py
```
