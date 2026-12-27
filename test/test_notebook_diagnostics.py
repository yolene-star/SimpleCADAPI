"""Exercise actual notebook parser failures found during the live CAD suite."""

from test_plate_requirements import plate_source

from simplecadapi.editor.local_agent import LocalTools, notebook_error


def test_notebook_diagnostics(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")
    tools = LocalTools(tmp_path)
    source = plate_source().replace('# id = "plate"', '# id = "plate"\n# revision = 1')
    path = tmp_path / "plate.py"
    for content, expected in [
        (source, 'revision = "r1"'),
        (
            source.split("import marimo")[0].replace("revision = 1", 'revision = "1"')
            + "import simplecadapi as scad\n",
            "marimo.App()",
        ),
    ]:
        path.write_text(content, encoding="utf8")
        result = tools.execute("run_model", {"path": "plate.py"})
        assert not result["ok"] and expected in result["diagnostic"]
        assert result["error"] == tools.run_error[-12000:]
        assert path.read_text(encoding="utf8") == content
    assert notebook_error("other failure") == {"ok": False, "error": "other failure"}
