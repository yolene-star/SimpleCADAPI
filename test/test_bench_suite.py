"""Scripted responses only. Exercise actual CAD and trace collection."""

import json
from unittest.mock import Mock

from test_model_acceptance import reply, route
from test_plate_requirements import plate_source, setup

from tools.bench_suite import run_task, score, validate


def test_plate_repair(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")
    client, _ = setup(tmp_path / "workspace")
    run = ("run_model", {"path": "plate.py"})
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(
                ("write_file", {"path": "plate.py", "content": plate_source(11)}), run
            ),
            reply(
                ("edit_file", {"path": "plate.py", "old": "50-11", "new": "50-10"}), run
            ),
            reply(text="Done"),
        ]
    )
    first, second = run_task(client, tmp_path, "plate")
    assert first["plate"]["ready"] is False
    events = json.loads((tmp_path / "v2" / "trace.json").read_text(encoding="utf8"))[
        "events"
    ]
    runs = [e["result"] for e in events if e.get("name") == "run_model"]
    assert not runs[0]["ok"] and runs[1]["ok"]
    # Local execution does not export a STEP. Require the isolated worker's flag.
    assert "step_or_instances" in validate("plate", runs[1], 2, [])
    runs[1]["report"]["step_valid"] = True
    result = score("plate", second, events, [])
    assert result["final"] and not result["first"]
    assert result["attempts"] == 2 and result["repairs"] == 1
    assert result["max_abs_mm_by_attempt"] == [1, 0]


def test_exhaustion(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")
    client, _ = setup(tmp_path / "workspace")
    client._agent_request = Mock(
        side_effect=[reply(("list_files", {})) for _ in range(32)]
    )
    (row,) = run_task(client, tmp_path, "assembly")
    events = json.loads((tmp_path / "v1" / "trace.json").read_text(encoding="utf8"))[
        "events"
    ]
    assert sum(e["event"] == "tool" for e in events) == 32
    assert score("assembly", row, events, [])["failure"] == "step_limit"


def test_assembly():
    report = {
        "step_valid": True,
        "instances": 2,
        "volume": 2000,
        "bounds": [-5, -5, 0, 17, 5, 10],
        "checks": [
            {"feature": "interference", "relation": "clear", "actual": 0, "ok": True}
        ],
    }
    result = {"ok": True, "report": report}
    assert not validate("assembly", result, 1, [])
    report["bounds"][3] += 1
    assert "bounds" in validate("assembly", result, 1, [])
    report["checks"][0]["relation"] = "contact"
    assert "clearance" in validate("assembly", result, 1, [])


def test_summary_and_changed_step(tmp_path):
    import hashlib

    import pytest

    from tools.bench_suite import PROMPTS, save, summarize

    for name, prompts in PROMPTS.items():
        path = tmp_path / name
        rows = []
        for i, prompt in enumerate(prompts, 1):
            dest = path / f"v{i}"
            dest.mkdir(parents=True)
            row = {
                "turn": i,
                "prompt": prompt,
                "evidence": {},
                "errors": [],
                "seconds": 1,
            }
            rows.append(row)
            if name == "plate" and i == 1:
                row.update(plate={"ready": False}, answer="尺寸？")
                save(
                    dest / "trace.json",
                    {"events": [{"event": "end", "status": "clarification"}]},
                )
            if name == "assembly":
                directory = ".sca-editor/isolated/test"
                step = path / "workspace" / directory / "example.step"
                step.parent.mkdir(parents=True)
                step.write_bytes(b"test")
                row["evidence"] = {
                    "revision": "abc",
                    "status": "checked",
                    "directory": directory,
                    "step": step.name,
                    "step_sha256": hashlib.sha256(b"test").hexdigest(),
                }
                result = {
                    "ok": True,
                    "revision": "abc",
                    "report": {
                        "bounds": [-5, -5, 0, 17, 5, 10],
                        "instances": 2,
                        "volume": 2000,
                        "step_valid": True,
                        "checks": [
                            {
                                "feature": "interference",
                                "actual": 0,
                                "relation": "clear",
                                "ok": True,
                            }
                        ],
                    },
                }
                save(
                    dest / "trace.json",
                    {
                        "events": [
                            {"event": "tool", "name": "run_model", "result": result}
                        ]
                    },
                )
        save(path / "report.json", {"turns": rows})
    summary = summarize(tmp_path, "scripted", {})
    assert summary["clarified"] and summary["seconds"] == 8
    assert summary["first_rate"] == summary["final_rate"] == 1 / 7
    assert summary["failures"] == {"no_build": 6}
    step.write_bytes(b"tamper")
    assert summarize(tmp_path, "scripted", {})["failures"]["delivery"] == 1
    save(tmp_path / "plate" / "report.json", {"turns": []})
    with pytest.raises(ValueError, match="Incomplete"):
        summarize(tmp_path, "scripted", {})
