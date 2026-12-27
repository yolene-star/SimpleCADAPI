"""Export allowlisted counters and independent geometry from a live flange run."""

import argparse
import hashlib
import json
import math
from pathlib import Path

if __package__:
    from . import bench_flange, bench_suite
else:
    import bench_flange
    import bench_suite


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def export(root):
    report = read(root / "report.json")
    rows = report["turns"]
    if (
        report["mode"] != "live"
        or report["execution"] != "docker"
        or tuple(r["prompt"] for r in rows) != bench_flange.PROMPTS
    ):
        raise ValueError("Expected a complete live isolated flange task")
    volumes = []
    records = []
    for turn, row in enumerate(rows, 1):
        folder = root / f"v{turn}"
        events = read(folder / "trace.json")["events"]
        if (
            row["turn"] != turn
            or events[0]["message"] != str(turn)
            or events[0]["prompt"] != row["prompt"]
        ):
            raise ValueError("Turn mismatch")
        score = bench_suite.score("flange", row, events, volumes)
        evidence = row["evidence"]
        tools = [e for e in events if e["event"] == "tool"]
        score["tools"] = [
            {
                "name": e["name"],
                "elapsed_s": e["elapsed_s"],
                "ok": e["result"].get("ok", True)
                if isinstance(e["result"], dict)
                else True,
            }
            for e in tools
        ]
        score["prompt"] = row["prompt"]
        score["generation_checks"] = len(evidence.get("checks", []))
        volume = None
        if score["final"]:
            delivery = folder / "delivery"
            rebuilt = read(delivery / "report.json")
            volume = rebuilt["volume"]
            if (
                not bench_suite.verify_snapshot(root / "workspace", evidence)
                or not rebuilt["step_valid"]
                or rebuilt["instances"] != 1
                or not math.isclose(
                    volume, evidence["volume"], abs_tol=0.001, rel_tol=0
                )
                or not all(c["ok"] for c in rebuilt["checks"])
                or bench_flange.verify_turn(
                    dict(rebuilt, status="checked"), turn, volumes
                )
            ):
                raise ValueError(f"Rebuild mismatch in turn {turn}")
            score.update(
                volume_mm3=volume,
                original_sha256=evidence["step_sha256"],
                rebuilt_sha256=hashlib.sha256(
                    (delivery / "model.step").read_bytes()
                ).hexdigest(),
                measurements=rebuilt["checks"],
            )
        records.append(score)
        volumes.append(volume)
    return {
        "mode": "live",
        "execution": "docker",
        "model": report["model"],
        "platform": report["platform"],
        "python": report["python"],
        "turns": records,
        "passed": sum(r["final"] for r in records),
        "total_seconds": round(sum(r["seconds"] for r in records), 3),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    print(json.dumps(export(args.root.resolve()), indent=2))
