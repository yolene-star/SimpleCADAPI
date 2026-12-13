"""Geometry replay and comparison use real B-reps, not preview mesh bounds."""

from pathlib import Path

import pytest

import simplecadapi as scad
from simplecadapi.runtime.config import read_notebook_config
from simplecadapi.runtime.params import write_saved_params
from simplecadapi.scene.preview import decode_preview_header
from simplecadapi.versioning.geometry import (
    check,
    compare,
    compare_regions,
    inspect_product,
    part_changes,
)
from simplecadapi.versioning.validation import _segments


def test_preview_edges_match_after_reordering_and_reversing():
    points = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0, 0.0]
    rebuilt = [1.0, 1.0, 0.0, -7e-18, 0.0, 0.0, 1.0, 0.0, 0.0]
    expected = _segments(points, [0, 1, 1, 2])
    assert _segments(rebuilt, [0, 2, 2, 1]) == expected
    assert _segments(rebuilt, [0, 1, 2, 1]) != expected
    rebuilt[3] = 1e-6
    assert _segments(rebuilt, [0, 2, 2, 1]) != expected


def box(size=10):
    return scad.make_box_rsolid(size, 10.0, 10.0)


def test_cut_can_return_two_disconnected_pieces(tmp_path):
    # A thinner box removes the central strip of the large box.
    result = compare_regions(box(2), box(), tmp_path)
    assert result == pytest.approx({"removed": 0.0, "added": 800.0, "common": 200.0})
    assert not (tmp_path / "removed.scapreview").exists()
    assert (
        len(
            decode_preview_header((tmp_path / "added.scapreview").read_bytes())["nodes"]
        )
        == 2
    )


def test_disjoint_boxes_have_no_common_solid(tmp_path):
    result = compare_regions(
        box(), scad.translate_shape(box(), (50.0, 0.0, 0.0)), tmp_path
    )
    assert result == pytest.approx({"removed": 1000.0, "added": 1000.0, "common": 0.0})


def test_assembly_placement_is_not_shape_change():
    def pair(distance):
        part = scad.make_part_rpart("cube", box())
        assembly = scad.make_assembly_rassembly("assembly")
        assembly = scad.add_component_rassembly(
            assembly, part, "base", scad.identity_placement_rplacement()
        )
        assembly = scad.ground_component_rassembly(assembly, "base")
        return scad.add_component_rassembly(
            assembly,
            part,
            "slide",
            scad.make_placement_rplacement((distance, 0.0, 0.0)),
        )

    a, b = pair(20), pair(40)
    metrics = inspect_product(a)
    assert metrics["ground"] == ["base"]
    assert metrics["explode"]["base"] == [0.0, 0.0, 0.0]
    assert metrics["explode"]["slide"][0] > 0
    assert metrics["bounds"] == pytest.approx([-5.0, -5.0, 0.0, 25.0, 5.0, 10.0])
    assert {row["id"]: row["status"] for row in part_changes(a, b)} == {
        "node/assembly/base": "unchanged",
        "node/assembly/slide": "moved",
    }


def test_edited_params_round_trip(tmp_path: Path):
    model = tmp_path / "block.py"
    model.write_text(
        """# /// script
# requires-python = ">=3.10"
# dependencies = ["simplecadapi"]
#
# [tool.simplecadapi]
# id = "block"
# revision = "1.0.0"
# ///
import marimo
app = marimo.App()

with app.setup:
    import simplecadapi as scad

@app.cell
def _():
    WIDTH = scad.var("width", 10.0, unit="mm")
    HEIGHT = scad.var("height", 5.0, unit="mm")
    return HEIGHT, WIDTH

@app.cell
def _(HEIGHT, WIDTH):
    body = scad.make_box_rsolid(WIDTH, 10., HEIGHT)
    return (body,)

@app.cell
def _(body):
    block = scad.make_part_rpart("block", body)
    return (block,)
""",
        encoding="utf-8",
    )
    before, after = tmp_path / "before", tmp_path / "after"
    assert check(model, before)["volume"] == pytest.approx(500.0)
    write_saved_params(read_notebook_config(model), {"WIDTH": 12.0})
    report = check(model, after)
    assert report["volume"] == pytest.approx(600.0)
    assert report["step_valid"]
    result = compare(
        before / "model.scadpkg", after / "model.scadpkg", tmp_path / "delta"
    )
    assert result["volumes"] == pytest.approx(
        {"removed": 0.0, "added": 100.0, "common": 500.0}
    )
    assert any(
        row["op"] == "make_box_rsolid" and row["status"] == "modified"
        for row in result["operations"]
    )
