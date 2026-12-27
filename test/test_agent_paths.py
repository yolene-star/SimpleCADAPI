"""File tools and nested CAD references deliberately resolve from different roots."""
import pytest
from test_notebook_runtime import cell, notebook_text

from simplecadapi.editor.local_agent import INSTRUCTIONS, LocalTools


def test_relative_use_and_scoped_tools(tmp_path, monkeypatch):
    assert "relative to the calling notebook" in INSTRUCTIONS
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")
    tools = LocalTools(tmp_path)
    part = notebook_text(
        cell("piece = scad.make_part_rpart(scad.notebook_id(), scad.make_box_rsolid(1,2,3))", returns="piece"),
        table='id = "piece"',
    )
    main = notebook_text(
        cell("""
        _piece = scad.use("../parts/piece.py")
        unit = scad.make_assembly_rassembly(scad.notebook_id())
        unit = scad.add_component_rassembly(unit, _piece, "piece", scad.identity_placement_rplacement())
        """, returns="unit"),
        table='id = "unit"',
    )
    for path, content in [("parts/piece.py", part), ("assemblies/unit.py", main)]:
        tools.execute("write_file", {"path": path, "content": content})
    with pytest.raises(ValueError):
        tools.path("../parts/piece.py")
    result = tools.execute("run_model", {"path": "assemblies/unit.py"})
    assert result["ok"], result
    assert result["report"]["sources"] == ["assemblies/unit.py", "parts/piece.py"]
    assert result["report"]["volume"] == pytest.approx(6)
