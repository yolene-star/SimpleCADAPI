"""Coverage is independent of the legacy task completion flag."""

from test_model_acceptance import conversation, outcome, reply, route
from test_notebook_runtime import cell, notebook_text


def pair(offset=80):
    return [
        (
            "write_file",
            {
                "path": "box.py",
                "content": notebook_text(
                    cell(
                        "part = scad.make_part_rpart(scad.notebook_id(), scad.make_box_rsolid(10,20,5))",
                        returns="part",
                    ),
                    table='id="box"',
                ),
            },
        ),
        (
            "write_file",
            {
                "path": "assembly.py",
                "content": notebook_text(
                    cell(
                        f"""
        _part = scad.use("box.py")
        unit = scad.make_assembly_rassembly(scad.notebook_id())
        unit = scad.add_linear_pattern(unit, _part, "seat", 2, {2 * offset}, centered=True)
        """,
                        returns="unit",
                    ),
                    table='id="unit"',
                ),
            },
        ),
        ("run_model", {"path": "assembly.py"}),
    ]


def test_scope_and_snapshot_survive_delivery(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")
    parts = conversation(
        tmp_path,
        "组装两座中心 X=±80，共2件，检查干涉",
        route("assembly-product-build"),
        reply(*pair()),
        reply(text="Done"),
    )
    event = outcome(parts)
    assert event["status"] == "checked", str(parts)[-1200:]
    assert event["coverage"]["status"] == "partial"
    assert "未验收" in parts[0]["content"]["text"]
    assert len(event["placement"]["static"]) == 2
    assert any(c["feature"] == "seat.spacing_x" for c in event["checks"])


def test_bad_geometry_identifies_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")
    parts = conversation(
        tmp_path,
        "组装两座中心 X=±80，共2件，检查干涉",
        route("assembly-product-build"),
        reply(*pair(50)),
        reply(text="Done"),
    )
    event = outcome(parts)
    assert event["status"] == "failed"
    assert event["failed_run"]["coverage"]["status"] == "failed"
    assert any(
        c["feature"] == "seat.spacing_x" and c["actual"] == 100
        for c in event["failed_run"]["failures"]
    )
