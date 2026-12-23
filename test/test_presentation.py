import copy
import unittest

import simplecadapi as scad
from simplecadapi.artifacts import materialize_definition
from simplecadapi.editor.preview_parts import PartStore, parse_preview
from simplecadapi.product.packages import build_product_package, encode_product_package, load_product_package
from simplecadapi.runtime import run_notebook
from simplecadapi.scene.presentation import appearance_data, motion_data, set_inspection_motion, set_render_appearance
from simplecadapi.scene.preview import compile_preview, decode_preview_header, encode_preview
from test_notebook_runtime import NotebookTestCase, cell, notebook_text


JOINT = dict(id="slide", label="Slide", kind="prismatic", axis=[1, 0, 0], origin=[0, 0, 0],
             min=0, max=40, rest=0, targets=["node/machine/slider"])


class PresentationValidation(unittest.TestCase):
    def test_bad_appearance(self):
        for value in ({"finish": "unknown"}, {"roughness": float("nan")}, {"bump": -1},
                      {"texture_scale": 0}, {"color": [2, 0, 0]}, {"metalness": True}, {"unexpected": 1}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                appearance_data(value)

    def test_bad_motion(self):
        for change in ({"axis": [0, 0, 0]}, {"min": 50}, {"rest": -2}, {"targets": ["slider"]},
                       {"phase": float("inf")}, {"kind": "fixed"}, {"label": 42}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                motion_data({"joints": [{**JOINT, **change}]})
        with self.assertRaises(ValueError):
            motion_data({"joints": [JOINT, JOINT]})

    def test_normalizes_and_copies_data(self):
        row = copy.deepcopy(JOINT)
        row["axis"] = [2, 0, 0]
        result = motion_data({"joints": [row]})
        self.assertEqual(result["joints"][0]["axis"], [1, 0, 0])
        row["targets"].clear()
        self.assertEqual(result["joints"][0]["targets"], JOINT["targets"])

    def test_sdk_parameters_resolve_in_presentation_data(self):
        roughness = scad.var("roughness", .3)
        travel = scad.var("travel", 50.0)
        self.assertEqual(appearance_data({"roughness": roughness})["roughness"], .3)
        self.assertEqual(motion_data({"joints": [{**JOINT, "max": travel}]})["joints"][0]["max"], 50)

    def test_preview_part_store_preserves_motion(self):
        part = scad.make_part_rpart(part_id="slider", body=scad.make_box_rsolid(5, 6, 7))
        set_render_appearance(part, finish="wood", color=[.2, .3, .4])
        assembly = scad.make_assembly_rassembly(assembly_id="machine")
        assembly = scad.add_component_rassembly(assembly, component_id="slider", item=part, placement=scad.identity_placement_rplacement())
        set_inspection_motion(assembly, [JOINT])
        encoded = encode_preview(compile_preview(assembly))
        parsed = parse_preview(encoded)
        store = PartStore()
        store.put(parsed.parts)
        header = decode_preview_header(store.assemble(parsed.nodes))
        self.assertEqual(header["nodes"][0]["appearance"]["finish"], "wood")
        self.assertEqual(header["nodes"][0]["motion"]["joints"][0]["targets"], JOINT["targets"])


class PresentationPackage(NotebookTestCase):
    def test_motion_survives_assembly_package(self):
        self.write("slider.py", notebook_text(cell('''
            slider = scad.make_part_rpart(part_id=scad.notebook_id(), body=scad.make_box_rsolid(10,10,5))
        ''', returns="slider"), table='id = "slider"'))
        path = self.write("machine.py", notebook_text(cell('''
            from simplecadapi.scene.presentation import set_inspection_motion
            _part = scad.use("slider.py")
            machine = scad.make_assembly_rassembly(assembly_id=scad.notebook_id())
            machine = scad.add_component_rassembly(machine, _part, "slider", scad.identity_placement_rplacement())
            set_inspection_motion(machine, joints=[dict(id="slide",label="Slide",kind="prismatic",axis=[1,0,0],origin=[0,0,0],min=0,max=40,rest=0,targets=["node/machine/slider"])])
        ''', returns="machine"), table='id = "machine"'))
        definition = run_notebook(path).definition
        self.assertEqual(definition.metadata["inspection_motion"]["joints"][0]["id"], "slide")
        restored = materialize_definition(load_product_package(encode_product_package(build_product_package(definition))))
        self.assertEqual(compile_preview(restored).motion["joints"][0]["targets"], JOINT["targets"])

    def test_render_finish_survives_notebook_cache_package_and_scene(self):
        source = notebook_text(cell('''
            from simplecadapi.scene.presentation import set_render_appearance
            panel = scad.make_part_rpart(part_id=scad.notebook_id(), body=scad.make_box_rsolid(10, 10, 2))
            set_render_appearance(panel, finish="brushed", roughness=.25, metalness=.8, color=[.2,.3,.4])
        ''', returns="panel"), table='id = "panel"')
        path = self.write("panel.py", source)
        first = run_notebook(path)
        second = run_notebook(path)
        self.assertEqual(first.definition.content_hash, second.definition.content_hash)
        self.assertEqual(second.definition.metadata["render_appearance"]["finish"], "brushed")
        restored = materialize_definition(load_product_package(encode_product_package(build_product_package(second.definition))))
        self.assertEqual(restored.get_metadata("render_appearance")["roughness"], .25)
        from simplecadapi.artifacts.assembly_io import attached_definition
        set_render_appearance(restored, finish="wood", roughness=.7)
        changed = attached_definition(restored)
        self.assertEqual(changed.metadata["render_appearance"]["finish"], "wood")
        self.assertNotEqual(changed.content_hash, second.definition.content_hash)
        self.assertEqual(changed.interface_hashes.geometry, second.definition.interface_hashes.geometry)
        roundtrip = materialize_definition(load_product_package(encode_product_package(build_product_package(changed))))
        self.assertEqual(roundtrip.get_metadata("render_appearance")["finish"], "wood")
        from simplecadapi.scene.product_scene import compile_product_scene
        scene = compile_product_scene(second.definition)
        self.assertEqual(scene.manifest["nodes"][0]["properties"]["render_appearance"]["metalness"], .8)

