"""Recheck the submitted measurements without a provider or the original CAD files."""

import json
from pathlib import Path

from tools.bench_flange import PROMPTS, verify_turn
from tools.bench_suite import usage_metrics


def test_live_flange_archive():
    path = Path(__file__).parents[1] / "docs/evidence/flange-live.json"
    report = json.loads(path.read_text(encoding="utf8"))
    assert report["mode"] == "live" and report["execution"] == "docker"
    assert len(report["turns"]) == report["passed"] == 5
    volumes = []
    for i, row in enumerate(report["turns"], 1):
        assert row["prompt"] == PROMPTS[i - 1]
        assert row["turn"] == i and row["final"]
        assert all(c["ok"] for c in row["measurements"])
        evidence = {
            "checks": row["measurements"],
            "status": "checked",
            "volume": row["volume_mm3"],
        }
        assert verify_turn(evidence, i, volumes) == []
        volumes.append(evidence["volume"])
        attempts = [{"event": "provider", "usage": u} for u in row["usage_by_request"]]
        assert row["provider_calls"] == len(attempts)
        assert usage_metrics(attempts)["tokens"] == row["tokens"]
        assert row["tool_calls"] == len(row["tools"])
        assert len(row["rebuilt_sha256"]) == len(row["original_sha256"]) == 64
