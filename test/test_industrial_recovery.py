"""Replay three industrial handoff failures with scripted replies and real CAD."""

import os
from collections import Counter
from unittest.mock import Mock

import pytest
from industrial_cases import EDITS, PROMPTS, notebooks
from industrial_oracle import check_step
from test_model_acceptance import outcome, reply, route
from test_model_worker import source
from test_plate_requirements import send, setup

from simplecadapi.editor import model_worker, task_trace
from simplecadapi.editor.local_agent import source_revision
from tools.bench_suite import verify_snapshot

pytestmark = pytest.mark.skipif(
    os.getenv("SCA_TEST_DOCKER") != "1", reason="requires the real Docker worker"
)

_ENTRY = {"path": "main.py"}
_RUN = ("run_model", _ENTRY)
_LIST = ("list_files", {})
_OFFSETS = {
    "bnf": {0: 1, 40: 7},
    "ucp": {0: 1, -20: 2, 20: 2},
    "hsr": {0: 2, 40: 21},
}
_BROKEN_MOTION = """
    from simplecadapi.scene.presentation import set_inspection_motion
    product = set_inspection_motion(product, joints=[{
        "id": "slide", "kind": "prismatic", "axis": (1, 0, 0), "origin": (0, 0, 0),
        "min": 0, "max": 40, "rest": 0, "targets": ["node/does-not-exist/probe"],
    }])
    return (product,)
"""


def _initial(case, files):
    create = [
        ("write_file", {"path": path, "content": content})
        for path, content in files.items()
    ]
    if case == "bnf":
        probe = source().replace('id = "panel"', 'id = "probe"')
        return [
            reply(
                ("write_file", {"path": "probe.py", "content": probe}),
                ("run_model", {"path": "probe.py", "component_only": True}),
            ),
            reply(*create, _RUN),
            reply(text="Done"),
        ]
    if case == "ucp":
        # The modified housing still builds by itself, but its slot is wider.
        change = {
            "path": "housing.py",
            "old": "make_box_rsolid(14, 4, 16",
            "new": "make_box_rsolid(14, 5, 16",
        }
        final = ("run_model", {"path": "housing.py", "component_only": True})
    else:
        change = {**_ENTRY, "old": "    return (product,)", "new": _BROKEN_MOTION}
        final = _RUN
    # Advance to the last allowed request without repeating expensive CAD runs.
    return [
        reply(*create, _RUN),
        *[reply(_LIST) for _ in range(29)],
        reply(("edit_file", change), final),
    ]


def _turn(client, thread, prompt, mid, replies):
    logs = task_trace.directory(client.root)
    before = set(logs.glob("*.jsonl"))
    replies = [route("assembly-product-build"), *replies]
    client._agent_request = Mock(side_effect=replies)
    result = outcome(send(client, thread, prompt, mid))
    assert client._agent_request.call_count == len(replies)
    (log,) = set(logs.glob("*.jsonl")) - before
    events = task_trace.read(client.root, log.stem)
    calls = [e for e in events if e["event"] == "tool"]
    return result, calls


def _verified(root, record, files, case, turn):
    assert record["entry"] == "main.py"
    assert verify_snapshot(root, record)
    folder = root / record["directory"]
    assert record["revision"] == source_revision(folder)
    assert set(model_worker.sources(folder)) == set(files)
    for name, content in files.items():
        assert (folder / name).read_text(encoding="utf8") == content
    check_step(folder / record["step"], case, turn)


@pytest.mark.parametrize("case", PROMPTS)
def test_verified_assembly_survives_trials_and_plain_followup(
    tmp_path, monkeypatch, case
):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    client, thread = setup(tmp_path)
    initial, followup = PROMPTS[case]
    files = notebooks(case)
    first, calls = _turn(client, thread, initial, "initial", _initial(case, files))
    runs = [c["result"] for c in calls if c["name"] == "run_model"]
    assert len(runs) == 2
    if case == "bnf":
        assert runs[0]["ok"] and runs[0]["component_only"]
        assert runs[1]["ok"] and not runs[1]["component_only"]
        assert first["status"] == "checked"
        baseline = first
    else:
        assert runs[0]["ok"] and not runs[0]["component_only"]
        assert calls[-2]["name"] == "edit_file" and "written" in calls[-2]["result"]
        if case == "ucp":
            assert runs[1]["ok"] and runs[1]["component_only"]
        else:
            assert not runs[1]["ok"] and "Missing motion target" in runs[1]["error"]
        assert first["status"] == "failed" and "32" in first["reason"]
        assert "step" not in first
        baseline = first["checkpoint"]
    _verified(tmp_path, baseline, files, case, 1)

    # The natural second prompt must resume the verified sources after a restart,
    # without an explicit restore instruction or recreating any file.
    old, new = EDITS[case]
    second, calls = _turn(
        client.for_workspace(tmp_path),
        thread,
        followup,
        "followup",
        [
            reply(_LIST),
            reply(
                ("read_file", _ENTRY),
                ("edit_file", {**_ENTRY, "old": old, "new": new}),
                _RUN,
            ),
            reply(text="Done"),
        ],
    )
    assert calls[0]["name"] == "read_skill"
    assert calls[1]["name"] == "list_files" and set(calls[1]["result"]) == set(files)
    assert calls[2]["result"] == files["main.py"]
    assert second["status"] == "checked", second
    placement = second["placement"]
    assert placement["static_match"] and placement["step_match"]
    offsets = (round(x, 6) for x in placement["offsets_mm"].values())
    assert Counter(offsets) == _OFFSETS[case]
    assert all(c["ok"] for c in second["checks"])
    assert {"static_position_error", "step_position", "interference"} <= {
        c["feature"] for c in second["checks"]
    }
    assert second["revision"] != baseline["revision"]
    files["main.py"] = files["main.py"].replace(old, new)
    _verified(tmp_path, second, files, case, 2)
    assert verify_snapshot(tmp_path, baseline)
    assert baseline["revision"] == source_revision(tmp_path / baseline["directory"])
