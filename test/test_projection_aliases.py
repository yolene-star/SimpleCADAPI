"""The last cell can publish the very same assembly its input named."""

from pathlib import Path

import pytest

import simplecadapi as scad
from simplecadapi.runtime.config import NotebookConfig
from simplecadapi.runtime.projection import ProductNotFoundError, find_product

CONFIG = NotebookConfig(Path("rig.py"), "rig", "1.0.0", "simplecad-default", (), "assembly")


@pytest.fixture(scope="module")
def built():
    @scad.part(id="block")
    def block():
        body = scad.make_box_rsolid(width=1.0, height=1.0, depth=1.0)
        return scad.make_part_rpart(part_id="block", body=body)

    item = block()

    @scad.assemble(id="rig", definitions=(item,))
    def rig():
        return scad.add_component_rassembly(
            assembly=scad.make_assembly_rassembly(assembly_id="rig"),
            item=item.value,
            component_id="block",
            placement=scad.identity_placement_rplacement(),
        )

    return rig()


@pytest.mark.parametrize("wrap_final", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_unread_alias_of_a_read_assembly_is_the_product(built, wrap_final, reverse):
    values = {
        "initial": scad.make_assembly_rassembly(assembly_id="rig"),
        "assembly_public": built.value,
        "final": built if wrap_final else built.value,
    }
    if reverse:
        values = dict(reversed(values.items()))
    assert find_product(CONFIG, values, {"initial", "assembly_public"}) is built.value


def test_unread_alias_does_not_hide_another_independent_leaf(built):
    values = {
        "assembly_public": built,
        "final": built.value,
        "other": scad.make_assembly_rassembly(assembly_id="rig"),
    }
    with pytest.raises(ProductNotFoundError, match="final, other"):
        find_product(CONFIG, values, {"assembly_public"})
