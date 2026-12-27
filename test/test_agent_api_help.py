from unittest.mock import Mock

import pytest

import simplecadapi as scad
from simplecadapi.editor import api_help
from simplecadapi.editor.local_agent import LocalTools
from simplecadapi.editor.tool_efficiency import ReferenceCache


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


def test_batch_reference_preserves_signatures_and_limits(tmp_path):
    tools = LocalTools(tmp_path)
    names = [
        "add_component_rassembly",
        "add_linear_pattern",
        "mate_component",
        "move_components",
        "add_circular_pattern",
    ]
    batch = tools.execute("api_reference", {"names": names + names[:1]})
    assert list(batch) == names
    for name in names:
        assert batch[name].startswith(name + "(")
        assert batch[name] == tools.execute("api_reference", {"name": name})
    for args in [
        {"names": []},
        {"names": ["use"] * 9},
        {"names": [None]},
        {"name": "use", "names": names},
        {},
        {"name": " "},
        {"name": "scad."},
        {"name": "use", "full": "false"},
    ]:
        with pytest.raises(ValueError):
            tools.execute("api_reference", args)


def test_brief_preserves_signature_and_full_query_reuses_lookup(tmp_path, monkeypatch):
    monkeypatch.delenv("SCA_AGENT_EFFICIENCY", raising=False)
    expected = api_help.reference("cut")
    introspect = Mock(wraps=api_help.reference)
    monkeypatch.setattr(api_help, "reference", introspect)
    tools = LocalTools(tmp_path)
    short = tools.execute("api_reference", {"name": "cut"})
    assert short.splitlines()[0] == expected.splitlines()[0]
    assert "on_split='error'" in short and "full=true" in short
    assert len(short) < len(expected) / 2
    batch = tools.execute(
        "api_reference", {"names": ["scad.cut", "simplecadapi.cut"], "full": True}
    )
    assert batch == {"scad.cut": expected, "simplecadapi.cut": expected}
    introspect.assert_called_once_with("cut")
    LocalTools(tmp_path).execute("api_reference", {"name": "cut"})
    assert introspect.call_count == 2
    monkeypatch.setenv("SCA_AGENT_EFFICIENCY", "0")
    for _ in range(2):
        assert tools.execute("api_reference", {"name": "cut"}) == expected
    assert introspect.call_count == 4


def test_bounded_partial_matches_and_no_shared_mutable_results(monkeypatch):
    monkeypatch.delenv("SCA_AGENT_EFFICIENCY", raising=False)
    cache = ReferenceCache()
    matches = cache.query({"name": "assembly"})
    original = matches.copy()
    assert len(matches) == 12
    assert {"make_assembly_rassembly", "add_component_rassembly"} <= set(matches)
    matches.clear()
    assert cache.query({"name": "assembly"}) == original
    expanded = cache.query({"name": "assembly", "full": True})
    assert set(original) < set(expanded)
    expanded.clear()
    assert cache.query({"name": "assembly"}) == original
    assert cache.query({"name": "difference"}) == ["cut", "cut_rsolid"]
    catalog = cache.query({"name": "scad"})
    assert "make_part_rpart" in catalog and all(hasattr(scad, name) for name in catalog)


def test_reference_cache_evicts_and_retries_failures(monkeypatch):
    monkeypatch.delenv("SCA_AGENT_EFFICIENCY", raising=False)
    introspect = Mock(side_effect=ValueError("unavailable"))
    monkeypatch.setattr(api_help, "reference", introspect)
    cache = ReferenceCache()
    with pytest.raises(ValueError, match="unavailable"):
        cache.query({"name": "cut"})
    introspect.side_effect = lambda name: name + "()"
    assert cache.query({"name": "cut"}) == "cut()"
    for n in range(64):
        cache.query({"name": "operation" + str(n)})
    cache.query({"name": "cut"})
    assert introspect.call_count == 67


def test_notebook_help_builds_a_real_part(tmp_path):
    from simplecadapi.runtime import run_notebook

    docs = LocalTools(tmp_path).execute(
        "api_reference", {"names": ["revision", "notebook", "PEP723"]}
    )
    assert docs["revision"] == docs["PEP723"] == docs["notebook"]
    path = tmp_path / "seat.py"
    path.write_text(
        docs["notebook"].split("```python\n")[1].split("```")[0], encoding="utf8"
    )
    assert run_notebook(path, cache=False).product.part_id == "seat"
