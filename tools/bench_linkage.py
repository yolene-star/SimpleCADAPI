"""Rebuild two four-bar variants independently and measure their real solids."""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/four_bar_linkage"
LINKS = {
    "ground": ("ad", 40, 0),
    "crank": ("ab", 20, 4.3),
    "coupler": ("bc", 50, 8.6),
    "rocker": ("dc", 35, 4.3),
}


def near(actual, target):
    if not math.isclose(actual, target, abs_tol=0.0001):
        raise ValueError(f"Expected {target} mm, measured {actual} mm")
    return round(actual, 6)


def inspect(folder, diameter):
    from simplecadapi.editor.model_acceptance import _cylinders, interference
    from simplecadapi.runtime import run_notebook
    from simplecadapi.scene.preview import compile_preview
    from simplecadapi.versioning.geometry import (
        _world_body,
        export_checked_step,
        inspect_product,
    )

    run = run_notebook(folder / "src/four_bar_linkage.py", cache=False)
    scene = compile_preview(run.product)
    metrics = inspect_product(run.product, scene)
    if len(scene.nodes) != 8:
        raise ValueError("Expected 8 occurrences")
    bodies = {
        n.node_id.split("/")[-1]: _world_body(scene.solids[n.part_key], n.placement)
        for n in scene.nodes
    }
    pairs = list(interference(scene, metrics["parts"]))
    if not pairs or any(not p["ok"] for p in pairs):
        raise ValueError(f"Unexpected interference: {pairs}")
    pins = {}
    for label in "abcd":
        body = bodies["bolt_" + label]
        (shaft,) = [
            c for c in _cylinders(body) if not c[3] and abs(c[2] - diameter) < 0.001
        ]
        x, y, d = shaft[:3]
        bounds = body._bounds()
        node = next(n for n in scene.nodes if n.node_id.endswith("/bolt_" + label))
        local_bounds = scene.solids[node.part_key]._bounds()
        base = 0 if label in "ad" else 4.3
        pins[label] = {
            "center": [x, y],
            "diameter": near(d, diameter),
            "head_span": near(local_bounds[3] - local_bounds[0], diameter + 2.8),
            "bottom": near(bounds[2], base - 2.1),
            "top": near(bounds[5], base + 9),
        }
    links = {}
    for name, (labels, length, z) in LINKS.items():
        body = bodies[name]
        holes = [
            c
            for c in _cylinders(body)
            if c[3] and c[4] and abs(c[2] - diameter - 0.1) < 0.001
        ]
        if len(holes) != 2:
            raise ValueError(f"Expected two through bores on {name}")
        ends = {}
        for label in labels:
            pin = pins[label]
            hole = min(holes, key=lambda h: math.dist(h[:2], pin["center"]))
            ends[label] = {
                "bore": near(hole[2], diameter + 0.1),
                "axis_error": near(math.dist(hole[:2], pin["center"]), 0),
                "radial_gap": near((hole[2] - pin["diameter"]) / 2, 0.05),
            }
        links[name] = {
            "ends": ends,
            "spacing": near(math.dist(holes[0][:2], holes[1][:2]), length),
            "bottom": near(body._bounds()[2], z - 2),
            "top": near(body._bounds()[5], z + 2),
        }
    step_volume = export_checked_step(run.definition, metrics, folder / "model.step")
    report = {
        "pins": pins,
        "links": links,
        "interference": pairs,
        "step_volume": step_volume,
        "layer_gap": near(links["crank"]["bottom"] - links["ground"]["top"], 0.3),
    }
    (folder / "measurements.json").write_text(
        json.dumps(report, indent=2), encoding="utf8"
    )


def section(reports, output):
    """Dimensioned local XZ section at A. Crop through the eyes at ±4 mm."""
    parts = [
        """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 530">
<defs><pattern id="h" width="7" height="7" patternUnits="userSpaceOnUse">
<path d="M0 7 L7 0" stroke="#fff" opacity=".48"/></pattern></defs>
<rect width="900" height="530" fill="#f7f9fc"/>
<g font-family="Arial,sans-serif" fill="#17324c" text-anchor="middle">
<text x="450" y="37" font-size="22" font-weight="bold">Pivot A  /  Local XZ section  ·  mm</text>
<path d="M450 70 V463" stroke="#becbd8"/>"""
    ]
    for cx, label, report in zip((228, 672), ("BEFORE", "AFTER"), reports, strict=True):
        pin = report["pins"]["a"]
        lower = report["links"]["ground"]
        upper = report["links"]["crank"]
        bore = lower["ends"]["a"]["bore"]
        d = pin["diameter"]
        parts.append(
            f'<text x="{cx}" y="80" font-size="17">{label}    Ø{d:.1f} pin  /  Ø{bore:.1f} bore</text>'
        )

        def rect(left, right, bottom, top, color, cx=cx):
            parts.append(
                f'<rect x="{cx + left * 28}" y="{376 - top * 28}" width="{(right - left) * 28}" height="{(top - bottom) * 28}" fill="{color}"/>'
            )

        for link, color in [(lower, "#46658d"), (upper, "#148780")]:
            for start, end in [(-4, -bore / 2), (bore / 2, 4)]:
                for fill in (color, "url(#h)"):
                    rect(start, end, link["bottom"], link["top"], fill)
        radius = pin["head_span"] / 2
        rect(-d / 2, d / 2, pin["bottom"], upper["top"], "#e3a449")
        rect(-radius, radius, upper["top"], pin["top"] - 0.3, "#e3a449")
        rect(-radius * 0.8, radius * 0.8, pin["top"] - 0.3, pin["top"], "#e3a449")
        parts.append(
            f'<path d="M{cx} 104 V446" stroke="#17324c" stroke-dasharray="12 4 2 4"/>'
        )
        parts.append(
            f'<text x="{cx}" y="473" font-size="16">Radial gap {lower["ends"]["a"]["radial_gap"]:.2f}   ·   Layer gap {report["layer_gap"]:.2f}</text>'
        )
    parts.append(
        '<text x="450" y="509" font-size="14">Gold  ·  pin      /      Teal  ·  crank      /      Blue  ·  ground      /      Crop at ±4 mm</text></g></svg>'
    )
    output.write_text("\n".join(parts), encoding="utf8")


def build(out):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), SCA_JOBS="1", PYTHONUTF8="1")
    reports = []
    for name, d in [("before", 4.0), ("after", 5.0)]:
        folder = out / name
        src = folder / "src"
        src.mkdir(parents=True)
        for file in (
            "four_bar_linkage.py",
            "dimensions.py",
            "pivot_bolt.py",
            "link_bar.py",
        ):
            shutil.copyfile(EXAMPLE / file, src / file)
        dimensions = src / "dimensions.py"
        source = dimensions.read_text(encoding="utf8")
        if source.count("PIN_DIAMETER = 4.0") != 1:
            raise ValueError("Unexpected baseline pin diameter")
        dimensions.write_text(
            source.replace("PIN_DIAMETER = 4.0", f"PIN_DIAMETER = {d}"), encoding="utf8"
        )
        subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                str(folder),
                "--measure",
                str(d),
            ],
            env=env,
            cwd=src,
            check=True,
            timeout=240,
        )
        reports.append(json.loads((folder / "measurements.json").read_text()))
    for label in "abcd":
        near(math.dist(*(r["pins"][label]["center"] for r in reports)), 0)
    section(reports, out / "section.svg")
    return reports


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--measure", type=float, choices=(4.0, 5.0))
    args = parser.parse_args()
    if args.measure:
        inspect(args.output.resolve(), args.measure)
    else:
        build(args.output.resolve())
