"""A position request without a reference pose cannot be certified by a collision check."""

import json

from simplecadapi.editor.local_agent import LocalTools, ModelOutcome, source_revision


def test_unavailable_reference_position_is_disclosed(tmp_path):
    tools = LocalTools(tmp_path, prompt="导轨不动，滑块沿 +X 平移 40 mm，导出末态 STEP")
    outcome = ModelOutcome()
    outcome.record(
        "run_model",
        {},
        {
            "component_only": False,
            "ok": True,
            "path": "assembly.py",
            "revision": source_revision(tmp_path),
            "report": {"checks": [{"feature": "interference", "ok": True}]},
        },
    )
    event, message = outcome.finish(tools, "")
    saved = json.loads(json.loads(event["tool"])["text"])
    assert saved["status"] == "failed" and "step" not in saved
    assert saved["coverage"]["status"] == "partial"
    assert "位移" in message["text"]


def test_failed_feed_explains_sample_and_reopened_step(tmp_path):
    tools = LocalTools(tmp_path, prompt="进给 40 mm")
    outcome = ModelOutcome()
    pose = {
        "has_motion": True,
        "static_required": True,
        "sample_match": {"feed": 40},
        "static_match": False,
        "step_matches_static": True,
        "step_match": False,
    }
    outcome.record("run_model", {}, {"ok": False, "report": {"placement": pose}})
    event, message = outcome.finish(tools, "")
    saved = json.loads(json.loads(event["tool"])["text"])
    assert saved["failed_run"]["placement"] == pose
    assert "采样已达到" in message["text"] and "STEP 未达到" in message["text"]
    assert "step" not in saved
