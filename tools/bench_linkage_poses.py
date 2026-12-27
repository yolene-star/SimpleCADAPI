"""Rebuild the coplanar regression and five closed four-bar configurations."""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

if __package__:
    from . import bench_linkage as linkage
else:
    import bench_linkage as linkage

ANGLES = (-30, -15, 0, 15, 30)
FILES = ("four_bar_linkage.py", "dimensions.py", "pivot_bolt.py", "link_bar.py")


def joint_centers(angle):
    """Positive circle-intersection branch, with A and D fixed."""
    theta = math.radians(angle)
    bx, by = 20 * math.cos(theta), 20 * math.sin(theta)
    dx, dy = 40 - bx, -by
    span = math.hypot(dx, dy)
    along = (50**2 - 35**2 + span**2) / (2 * span)
    height = math.sqrt(50**2 - along**2)
    cx = bx + (along * dx - height * dy) / span
    cy = by + (along * dy + height * dx) / span
    return {"a": (0.0, 0.0), "b": (bx, by), "c": (cx, cy), "d": (40.0, 0.0)}


def prepare(src, angle, *, legacy=False):
    src.mkdir(parents=True)
    for file in FILES:
        shutil.copyfile(linkage.EXAMPLE / file, src / file)
    if legacy:
        entry = src / "four_bar_linkage.py"
        source = entry.read_text(encoding="utf8")
        if source.count("LAYER_PITCH = 4.3") != 1:
            raise ValueError("Unknown layer configuration")
        entry.write_bytes(
            source.replace("LAYER_PITCH = 4.3", "LAYER_PITCH = 0.0").encode()
        )
        return
    if angle == 0:
        return
    centers = joint_centers(angle)
    path = src / "dimensions.py"
    replacements = {
        "CRANK_TIP": centers["b"],
        "COUPLER_TIP": centers["c"],
        "CRANK_ASSEMBLED_ANGLE_DEG": float(angle),
    }
    lines = path.read_text(encoding="utf8").splitlines()
    for i, line in enumerate(lines):
        key = line.partition(" = ")[0]
        if key in replacements:
            lines[i] = f"{key} = {replacements.pop(key)!r}"
    if replacements:
        raise ValueError("Missing pose parameters")
    path.write_bytes(("\n".join(lines) + "\n").encode())


def baseline(folder):
    from simplecadapi.editor.model_acceptance import interference
    from simplecadapi.runtime import run_notebook
    from simplecadapi.scene.preview import compile_preview
    from simplecadapi.versioning.geometry import export_checked_step, inspect_product

    run = run_notebook(folder / "src/four_bar_linkage.py", cache=False)
    scene = compile_preview(run.product)
    metrics = inspect_product(run.product, scene)
    pairs = list(interference(scene, metrics["parts"]))
    overlaps = {
        frozenset(key.split("/")[-1] for key in p["pair"]): p["actual"]
        for p in pairs
        if p["relation"] == "overlap"
    }
    bars = [pair for pair in overlaps if pair <= linkage.LINKS.keys()]
    if len(scene.nodes) != 8 or len(bars) != 5 or len(overlaps) != 14:
        raise ValueError("Coplanar interference regression changed")
    if abs(overlaps[frozenset(("ground", "crank"))] - 452.543) > 0.001:
        raise ValueError("Unexpected crank/ground volume")
    volume = export_checked_step(run.definition, metrics, folder / "model.step")
    (folder / "measurements.json").write_text(
        json.dumps({"interference": pairs, "step_volume": volume}), encoding="utf8"
    )


def check_pose(data, angle):
    for label, point in joint_centers(angle).items():
        linkage.near(math.dist(data["pins"][label]["center"], point), 0)
    seats = {"a": "crank", "d": "rocker", "b": "coupler", "c": "coupler"}
    expected = {frozenset((host, "bolt_" + pin)) for pin, host in seats.items()}
    contacts = set()
    for pair in data["interference"]:
        if not pair["ok"] or pair["relation"] not in ("contact", "clear"):
            raise ValueError(f"Unexpected overlap at {angle}")
        if pair["relation"] == "contact":
            contacts.add(frozenset(key.split("/")[-1] for key in pair["pair"]))
    if contacts != expected:
        raise ValueError(f"Incorrect bolt head contacts at {angle}")


def build(out):
    out = out.resolve()
    out.mkdir(parents=True)
    report = {}
    for angle in (None, *ANGLES):
        label = "coplanar" if angle is None else str(angle)
        folder = out / label
        src = folder / "src"
        prepare(src, angle, legacy=angle is None)
        subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), str(folder), "--measure"],
            cwd=src,
            env=dict(
                os.environ,
                PYTHONPATH=str(linkage.ROOT / "src"),
                SCA_JOBS="1",
                PYTHONUTF8="1",
            ),
            check=True,
            timeout=240,
        )
        data = json.loads((folder / "measurements.json").read_text(encoding="utf8"))
        if angle is not None:
            check_pose(data, angle)
        report[label] = data
        print(label, len(data["interference"]), data["step_volume"], flush=True)
    (out / "poses.json").write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--measure", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.measure:
        build(args.folder)
    elif args.folder.name == "coplanar":
        baseline(args.folder)
    else:
        linkage.inspect(args.folder, 4.0)
