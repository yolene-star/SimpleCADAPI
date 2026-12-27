import simplecadapi as scad
from simplecadapi.editor.local_agent import LocalTools


def test_docs_show_reuse_and_returned_object(tmp_path):
    tools = LocalTools(tmp_path)
    help_text = tools.execute("api_reference", {"name": "add_component_rassembly"})
    assert help_text.startswith("add_component_rassembly(")
    assert "returns a new Assembly" in help_text
    sample = help_text.split("```python\n")[1].split("```")[0]
    part = scad.make_part_rpart("seat", scad.make_box_rsolid(10, 12, 3))
    scope = {"scad": scad, "part": part}
    exec(sample, scope)  # noqa: S102 - fixed SDK documentation maintained in this checkout
    result = scope["assembly"]
    assert len(result.component_ids()) == 2
    assert [result.get_component(k).placement.origin[0] for k in ("left", "right")] == [
        -80,
        80,
    ]
    assert "mm" in tools.execute("api_reference", {"name": "make_placement_rplacement"})
    assert "add_component_rassembly" in tools.execute(
        "api_reference", {"name": "add_component"}
    )
