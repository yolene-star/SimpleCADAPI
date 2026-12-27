from unittest.mock import Mock

import pytest
from test_notebook_runtime import cell, notebook_text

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
