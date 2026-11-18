"""Offline environment checks, not acceptance tests for the course agent."""

from pathlib import Path

import pytest
import simplecadapi as scad
from simplecadapi.inspect.brep import (
    inspect_shape_rbrepinspection,
    inspect_step_rbrepinspection,
)
from simplecadapi.kernel.ocp_export import export_step_shapes


@pytest.mark.geometry
@pytest.mark.parametrize("dimensions", [(10.0, 20.0, 30.0), (2.5, 7.0, 4.0)])
def test_sca_box_dimensions_and_step_roundtrip(tmp_path: Path, dimensions: tuple[float, ...]):
    """Catch a broken kernel, changed dimension semantics, or lossy STEP export."""
    width, height, depth = dimensions
    solid = scad.make_box_rsolid(width, height, depth)
    before = inspect_shape_rbrepinspection(solid.wrapped)

    step_path = tmp_path / "box.step"
    export_step_shapes([solid.wrapped], str(step_path))
    assert step_path.is_file()
    assert "ISO-10303-21" in step_path.read_text(encoding="utf-8")
    after = inspect_step_rbrepinspection(step_path)

    # Independently assert the intended dimensions, not merely equality to the original.
    for inspection in (before, after):
        assert inspection.valid
        assert inspection.counts["solid"] == 1
        assert inspection.counts["open_shell"] == 0
        assert inspection.volume == pytest.approx(width * height * depth, abs=1e-6)
        bounds = inspection.bounding_box
        measured = tuple(bounds[i + 3] - bounds[i] for i in range(3))
        assert measured == pytest.approx(dimensions, abs=1e-6)
