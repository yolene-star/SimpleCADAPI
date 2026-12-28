import json
from unittest.mock import Mock

import pytest
from test_isolated_drafts import edit, write
from test_model_acceptance import reply, route
from test_modeling_skill import _results
from test_notebook_runtime import cell, notebook_text
from test_plate_requirements import send, setup

from simplecadapi.editor import model_worker
from simplecadapi.editor.local_agent import LocalTools


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ('scad.use("../parts/missing.py")', "missing_reference"),
        ('scad.add_component_rassembly(unit, part, "seat", pose)', "discarded_return"),
        ('scad.use("../parts/seat.py", seat_x=10)', "override_case"),
    ],
)
def test_preflight_reports_source_before_worker(body, code, tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    worker = Mock(side_effect=AssertionError("worker must not start"))
    monkeypatch.setattr(model_worker, "execute", worker)
    tools = LocalTools(tmp_path)
    part = notebook_text(cell("SEAT_X = 0", returns="SEAT_X"), table='id="seat"')
    main = notebook_text(cell(body), table='id="unit"')
    tools.execute("write_file", {"path": "parts/seat.py", "content": part})
    tools.execute("write_file", {"path": "sub/unit.py", "content": main})
    result = tools.execute("run_model", {"path": "sub/unit.py"})
    assert result["ok"] is False and result["code"] == code
    assert result["path"] == "sub/unit.py"
    assert body in main.splitlines()[result["line"] - 1]
    assert result["diagnostic"]
    worker.assert_not_called()


def test_duplicate_public_definition(tmp_path):
    tools = LocalTools(tmp_path)
    book = notebook_text(
        cell("seat = 0", returns="seat"),
        cell("seat = 1", returns="seat"),
        table='id="pair"',
    )
    tools.execute("write_file", {"path": "unit.py", "content": book})
    assert (
        tools.execute("run_model", {"path": "unit.py"})["code"]
        == "duplicate_definition"
    )


def test_write_edit_and_run_share_all_conflicts_without_executing(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    worker = Mock(side_effect=AssertionError("worker must not start"))
    monkeypatch.setattr(model_worker, "execute", worker)
    tools = LocalTools(tmp_path)
    source = notebook_text(
        cell("assembly = 0\nrail_y = 60\nassembly = 1\n_temp = 0"),
        cell("assembly = 2\nrail_y = 80\nrail_y = 85\n_temp = 1"),
        table='id="main"',
    )
    entry = {"path": "main.py"}
    saved = tools.execute("write_file", dict(entry, content=source))
    assert saved["written"] == "main.py"
    assert (tmp_path / "main.py").read_text() == source
    warnings = saved["preflight"]
    assert warnings["code"] == "duplicate_definition"
    assert [c["name"] for c in warnings["conflicts"]] == ["assembly", "rail_y"]
    for c in warnings["conflicts"]:
        assert c["first_line"] < c["line"]
        for k in ("first_line", "line"):
            assert source.splitlines()[c[k] - 1].strip().startswith(c["name"] + " =")
    blocked = tools.execute("run_model", entry)
    assert blocked["ok"] is False and blocked["conflicts"] == warnings["conflicts"]
    fixed = tools.execute(
        "edit_file", dict(entry, old="assembly = 2", new="_assembly = 2")
    )
    assert [c["name"] for c in fixed["preflight"]["conflicts"]] == ["rail_y"]
    clean = tools.execute(
        "edit_file", dict(entry, old="rail_y = 60", new="_rail_y = 60")
    )
    assert clean == {"written": "main.py"}
    from simplecadapi.editor.preflight import diagnose

    assert diagnose(tmp_path, tmp_path / "main.py") is None
    worker.assert_not_called()


def test_repeated_imports_reported_on_save_until_last_conflict_is_repaired(tmp_path):
    tools = LocalTools(tmp_path)
    entry = {"path": "nut.py"}
    book = notebook_text(
        cell("import math\nradius = 10"),
        cell("import math\nstep = 2"),
        cell("import math\nlead = 5"),
    )
    saved = tools.execute("write_file", dict(entry, content=book))
    lines = [
        i for i, s in enumerate(book.splitlines(), 1) if s.strip() == "import math"
    ]
    conflicts = saved["preflight"]["conflicts"]
    assert conflicts == [
        {"name": "math", "first_line": lines[0], "line": n} for n in lines[1:]
    ]
    assert tools.execute("run_model", entry)["conflicts"] == conflicts
    for name in ("step", "lead"):
        result = tools.execute(
            "edit_file",
            dict(
                entry,
                old=f"import math\n    {name}",
                new=f"import math as _m\n    {name}",
            ),
        )
        if name == "step":
            assert result["preflight"]["conflicts"] == conflicts[1:]
        else:
            assert result == {"written": entry["path"]}


@pytest.mark.parametrize(
    ("first", "second", "name"),
    [
        ("import xml.etree", "import xml.dom", "xml"),
        ("import math as m", "from math import sin as m", "m"),
        ("import os, math", "math = 0", "math"),
        ("sin = 1", "from math import cos, sin", "sin"),
        ("def build(): pass", "async def build(): pass", "build"),
        ("class Seat: pass", "Seat = 0", "Seat"),
    ],
)
def test_detect_actual_bound_name_in_other_cell(first, second, name):
    from simplecadapi.editor.preflight import write_diagnostics

    book = notebook_text(cell(first), cell(second))
    (conflict,) = write_diagnostics(book)["conflicts"]
    assert conflict["name"] == name
    assert book.splitlines()[conflict["first_line"] - 1].strip() == first
    assert book.splitlines()[conflict["line"] - 1].strip() == second


def test_imports_do_not_create_overrides_or_leak_out_of_helpers(tmp_path):
    from simplecadapi.editor.preflight import diagnose, write_diagnostics

    child = notebook_text(
        cell("import math\nimport math as _m\nclass Seat: pass"),
        cell("import math as _m\ndef _local():\n    import math\n    class Seat: pass"),
        cell("import math").replace("@app.cell", "@app.cell(disabled=True)"),
        cell("if enabled:\n    import math"),
    )
    assert write_diagnostics(child) is None
    (tmp_path / "part.py").write_text(child)
    entry = tmp_path / "main.py"
    entry.write_text(notebook_text(cell('ref = scad.use("part.py", MATH=1, seat=2)')))
    assert diagnose(tmp_path, entry) is None


def test_chained_destructured_and_annotated_assignments(tmp_path):
    tools = LocalTools(tmp_path)
    source = notebook_text(
        cell("a = b = c = 0\nd = 1\ne = 2"),
        cell("a, (b, *c) = (0, [1, 2])\nd: int = 3\ne: int"),
    )
    saved = tools.execute("write_file", {"path": "test.py", "content": source})
    assert [c["name"] for c in saved["preflight"]["conflicts"]] == list("abcd")


def test_multiple_definitions_do_not_include_local_or_disabled_cells(tmp_path):
    tools = LocalTools(tmp_path)
    source = notebook_text(
        cell("a = 0\na = 1\n_x = 1"),
        cell("a = 2").replace("@app.cell", "@app.cell(disabled=True)"),
        cell("_x = 7\nif condition:\n    a = 8"),
    )
    result = tools.execute("write_file", {"path": "allowed.py", "content": source})
    assert result == {"written": "allowed.py"}
    changed = tools.execute(
        "edit_file",
        {"path": "allowed.py", "old": "disabled=True", "new": "disabled=False"},
    )
    assert changed["preflight"]["conflicts"][0]["name"] == "a"


def test_write_skips_plain_helpers_and_does_not_follow_incomplete_paths(tmp_path):
    tools = LocalTools(tmp_path)
    helper = "# not a marimo notebook\n" + cell("a = 1") + cell("a = 2")
    assembly = notebook_text(cell('child = scad.use("next.py")'))
    for name, text in (("helper.py", helper), ("assembly.py", assembly)):
        saved = tools.execute("write_file", {"path": name, "content": text})
        assert saved == {"written": name}
    assert (
        tools.execute("run_model", {"path": "assembly.py"})["code"]
        == "missing_reference"
    )


def test_provider_receives_warnings_on_save_before_a_single_run(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")
    client, thread = setup(tmp_path)
    body = "\n".join(f"axis_{i} = {i}" for i in range(20))
    book = notebook_text(cell(body), cell(body))
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(write(book)),
            reply(edit(book, notebook_text(cell(body)))),
            reply(text="未运行"),
        ]
    )
    parts = send(client, thread, "创建零件", "save")
    requests = [c.args[0] for c in client._agent_request.call_args_list]
    issue = _results(requests[2])[-1]["preflight"]
    assert len(issue["conflicts"]) + issue["more"] == 20 and issue["more"] > 0
    assert "preflight" not in _results(requests[3])[-1]
    assert parts[2]["state"] == "completed"
    assert json.loads(parts[2]["content"]["text"])["preflight"] == issue


def test_defer_dynamic_and_conditional_references(tmp_path):
    from simplecadapi.editor.preflight import diagnose

    path = tmp_path / "main.py"
    path.write_text(
        notebook_text(
            cell("""
        if enabled:
            _item = scad.use("optional.py")
        _p = scad.use(file_name)
        assembly = scad.add_component_rassembly(assembly, _p, "left", pose)
    """),
            table='id="main"',
        )
    )
    assert diagnose(tmp_path, path) is None


@pytest.mark.parametrize(
    ("op", "code"),
    [
        ("scad.add_circle_rsketch(sk, 'rim', (0,0), radius)", "sketch_point_ref"),
        ("scad.add_line_rsketch(sk, 'edge', 'p', [1,2])", "sketch_point_ref"),
        (
            "scad.add_arc_rsketch(sk, 'edge', 'p', 'q', center=(x,y))",
            "sketch_point_ref",
        ),
        (
            "scad.add_fixed_constraint_rassembly(unit, 'mate', ref, 'pin.axis')",
            "connector_ref",
        ),
    ],
)
def test_only_opt_in_definite_sdk_errors_skip_worker(tmp_path, monkeypatch, op, code):
    from simplecadapi.editor.preflight import diagnose

    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "1")
    worker = Mock(side_effect=AssertionError("unexpected CAD execution"))
    monkeypatch.setattr(model_worker, "execute", worker)
    tools = LocalTools(tmp_path)
    src = notebook_text(cell("value = " + op), table='id="item"')
    wrote = tools.execute("write_file", {"path": "item.py", "content": src})
    assert wrote["modeling_notes"][0]["code"] == code
    result = tools.execute("run_model", {"path": "item.py"})
    assert not result["ok"] and result["code"] == code
    assert op in src.splitlines()[result["line"] - 1]
    worker.assert_not_called()
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "0")
    assert diagnose(tmp_path, tmp_path / "item.py") is None


@pytest.mark.parametrize(
    "body",
    [
        "if False:\n    value = scad.add_circle_rsketch(sk, 'rim', (0,0), r)",
        "value = scad.add_circle_rsketch(sk, 'rim', name, r)",
        "value = scad.add_circle_rsketch(sk, 'rim', 'center', r)",
        "value = scad.add_circle_rsketch(*args, (0,0), r)",
        "value = other.add_circle_rsketch(sk, 'rim', (0,0), r)",
        "scad = other\nvalue = scad.add_circle_rsketch(sk, 'rim', (0,0), r)",
        "def helper():\n    return scad.add_fixed_constraint_rassembly(a, 'x', 'a', 'b')",
    ],
)
def test_ambiguous_sdk_types_still_go_to_worker(tmp_path, monkeypatch, body):
    from simplecadapi.editor.preflight import diagnose

    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "1")
    path = tmp_path / "item.py"
    path.write_text(notebook_text(cell(body), table='id="item"'), encoding="utf8")
    assert diagnose(tmp_path, path) is None


def test_point_ids_against_installed_sdk():
    import simplecadapi as scad

    sketch = scad.make_sketch_rsketch()
    with pytest.raises(TypeError):
        scad.add_circle_rsketch(sketch, "rim", (0, 0), 1)
    sketch = scad.add_point_rsketch(sketch, "p0", 0, 0)
    assert scad.add_circle_rsketch(sketch, "rim", "p0", 1) is not None


@pytest.mark.parametrize("single", [True, False])
def test_single_joint_sample_reaches_worker_with_interference(
    tmp_path, monkeypatch, single
):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    worker = Mock(side_effect=TimeoutError("observed input"))
    monkeypatch.setattr(model_worker, "execute", worker)
    tools = LocalTools(tmp_path)
    src = notebook_text(cell("value=1"), table='id="unit"')
    tools.execute("write_file", {"path": "unit.py", "content": src})
    sample = {"shaft_rotation": 90.0, "slide": -3}
    args = {"path": "unit.py", "poses": sample if single else [sample]}
    result = tools.execute("run_model", args)
    assert result["code"] == "WORKER_TIMEOUT" and not result["ok"]
    assert worker.call_args.args[2]["poses"] == [sample]
    assert worker.call_args.args[2]["interference"] is True
    assert isinstance(args["poses"], dict if single else list)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        [{}] * 9,
        ["invalid"],
        {" ": 2},
        {"theta": True},
        {"theta": "90"},
        [{"theta": float("inf")}],
        {"angle": float("nan")},
        {"theta": 10**700},
    ],
)
def test_malformed_pose_stops_before_cad(bad, tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    worker = Mock()
    monkeypatch.setattr(model_worker, "execute", worker)
    tools = LocalTools(tmp_path)
    src = notebook_text(cell("value=1"), table='id="unit"')
    tools.execute("write_file", {"path": "unit.py", "content": src})
    with pytest.raises((ValueError, TypeError)):
        tools.execute("run_model", {"path": "unit.py", "poses": bad})
    worker.assert_not_called()
