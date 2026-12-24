"""Run the Agent-authored industrial example through the editor preview path."""
from pathlib import Path
import shutil

from simplecadapi.runtime import run_notebook
from simplecadapi.runtime.params import list_parameters
from simplecadapi.scene.preview import compile_preview


def test_gantry_preview(tmp_path):
    source = Path(__file__).resolve().parents[1] / "examples" / "industrial_gantry"
    for path in [*source.glob("*.py"), *source.glob("parts/*.py")]:
        dest = tmp_path / path.relative_to(source)
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(path, dest)
    scene = compile_preview(run_notebook(tmp_path / "main.py", timeout=150).product)
    ids = {n.node_id for n in scene.nodes}
    assert len(ids) == len(scene.nodes) >= 30
    assert len({n.definition_id for n in scene.nodes}) >= 12
    assert {"brushed", "wood"} <= {n.appearance["finish"] for n in scene.nodes if n.appearance}
    joints = scene.motion["joints"]
    assert len(joints) == 5
    groups = []
    for joint in joints:
        moved = set()
        for target in joint["targets"]:
            matches = {n for n in ids if n == target or n.startswith(target + "/")}
            assert matches
            moved.update(matches)
        assert not any("/bed/" in n for n in moved)
        groups.append(moved)
    slide, lift, wrist, left, right = groups
    assert left.isdisjoint(right)
    assert left | right < wrist < lift < slide
    assert joints[3]["axis"] == [-v for v in joints[4]["axis"]]


def test_declared_ranges_cover_gantry_defaults():
    source = Path(__file__).resolve().parents[1] / "examples" / "industrial_gantry"
    for path in source.rglob("*.py"):
        for spec in list_parameters(path):
            assert spec.control == "slider" and not spec.issues, (path, spec)
            assert spec.min <= spec.default <= spec.max, (path, spec)


def test_gantry_layout_extremes(tmp_path):
    source = Path(__file__).resolve().parents[1] / "examples" / "industrial_gantry"
    shutil.copytree(source, tmp_path, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".*", "__pycache__"))
    entry = tmp_path / "main.py"
    specs = list_parameters(entry)
    assert len(specs) == 8
    for edge, ram_y in (("min", "max"), ("max", "min")):
        values = {p.name: getattr(p, ram_y if p.name == "RAM_Y" else edge) for p in specs}
        scene = compile_preview(run_notebook(entry, overrides=values, timeout=150).product)
        assert len(scene.nodes) == 41
        assert scene.motion["joints"][0]["max"] == values["X_TRAVEL"]
