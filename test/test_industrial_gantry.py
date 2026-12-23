"""Run the Agent-authored industrial example through the editor preview path."""
from pathlib import Path
import shutil

from simplecadapi.runtime import run_notebook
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
