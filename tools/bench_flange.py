"""Opt-in five-turn flange benchmark. Default mode only displays the prompts."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

PROMPTS = (
    (
        "制作法兰，外径100 mm，总高30，厚度10，8×Ø11通孔，PCD 84.5，中心孔 Ø30。"
        "法兰底面中心为原点，轴向+Z，凸台半径27.5，首孔沿+X，等角均布。"
        "其余细节可自行决定。请在空项目用 SCA 编写并运行一个参数化零件。"
    ),
    "厚度改为12毫米，总高保持30毫米，保留其余尺寸。",
    "在(35,14)增加直径4的通孔，其余不变。",
    "删除刚才增加的通孔，其余不变。",
    "保持8孔，将分布圆修改为82毫米，其余不变。",
)


def verify_turn(evidence, turn, volumes):
    """Compare measurements with fixed benchmark expectations, independent of prompt parsing."""
    expected = {
        "diameter": (100, 1),
        "height": (30, 1),
        "bore": (30, 1),
        "count": (8, 1),
        "through": (1, 8),
        "hole_diameter": (11, 8),
        "pcd": (82 if turn == 5 else 84.5, 8),
        "flange_thickness": (10 if turn == 1 else 12, 8),
    }
    if turn == 3:
        expected.update(
            extra_position=(0, 1), extra_diameter=(4, 1), extra_through=(1, 1)
        )
    checks = evidence.get("checks", [])
    errors = []
    if evidence.get("status") != "checked":
        errors.append("build_or_validation")
    for feature, (value, n) in expected.items():
        readings = [c["actual"] for c in checks if c["feature"] == feature]
        if len(readings) != n or any(
            v is None or not math.isclose(v, value, abs_tol=0.1) for v in readings
        ):
            errors.append(feature)
    radius = expected["pcd"][0] / 2
    centers = [c["center"] for c in checks if c["feature"] == "pcd"]
    for i in range(8):
        angle = i * math.pi / 4
        point = (radius * math.cos(angle), radius * math.sin(angle))
        if not any(math.dist(point, c) <= 0.1 for c in centers):
            errors.append("bolt_position")
            break
    volume = evidence.get("volume")
    if not volume:
        errors.append("volume")
    elif turn >= 3:
        previous = volumes[1]
        delta = 48 * math.pi if turn == 3 else 0
        if previous is None or not math.isclose(
            previous - volume, delta, abs_tol=0.001
        ):
            errors.append("volume_delta")
    return errors


def collect(client, thread, turn, prompt, row):
    from simplecadapi.editor import task_trace

    evidence = {}
    for chunk in client.stream(
        {
            "thread": thread,
            "client_message_id": str(turn),
            "text": prompt,
            "agent_mode": True,
        }
    ):
        if "text" in chunk:
            row["answer"] = row.get("answer", "") + task_trace.sanitize(
                chunk["text"], client._key
            )
        if "model" in chunk:
            row["model"] = chunk["model"]
        if "tool" not in chunk:
            continue
        event = json.loads(chunk["tool"])
        if event["state"] == "running":
            continue
        row["tools"].append([event["name"], event["state"]])
        if event["name"] == "plate_requirements":
            row["plate"] = json.loads(event["text"])
        if event["name"] == "model_acceptance":
            evidence = json.loads(event["text"])
    return evidence


def run(client, output, *, mode):
    from simplecadapi.editor import model_worker, task_trace
    from simplecadapi.editor.physpace import CloudError
    from simplecadapi.versioning.store import safe_path

    isolated = os.environ.get("SCA_AGENT_EXECUTION") == "docker"
    logs = task_trace.directory(client.root)

    thread = client.execute("create", {"title": "Flange acceptance"})["id"]
    records = []
    volumes = []
    for turn, prompt in enumerate(PROMPTS, 1):
        started = time.monotonic()
        row = {"turn": turn, "prompt": prompt, "tools": [], "errors": []}
        before = set(logs.glob("*.jsonl"))
        evidence = {}
        dest = output / f"v{turn}"
        dest.mkdir()
        try:
            evidence = collect(client, thread, turn, prompt, row)
            row["errors"] = verify_turn(evidence, turn, volumes)
            if not row["errors"]:
                src = dest / "src"
                root = client.root.resolve()
                if isolated:
                    folder = root / ".sca-editor" / "isolated"
                    root = root / evidence["directory"]
                    if root.resolve() != root or not root.is_relative_to(folder):
                        raise ValueError("Missing isolated snapshot")
                    step = safe_path(root, evidence["step"])
                    if (
                        hashlib.sha256(step.read_bytes()).hexdigest()
                        != evidence["step_sha256"]
                    ):
                        raise ValueError("Changed STEP")
                for path in root.rglob("*.py"):
                    rel = path.relative_to(root)
                    if (
                        not path.is_file()
                        or any(
                            p.startswith(".") or p == "__marimo__" for p in rel.parts
                        )
                        or not path.resolve().is_relative_to(root)
                    ):
                        continue
                    (src / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, src / rel)
                entry = (src / evidence["entry"]).resolve()
                if not entry.is_relative_to(src.resolve()) or not entry.is_file():
                    raise ValueError("Missing staged entry")
                delivery = dest / "delivery"
                if isolated:
                    result, rebuilt = model_worker.execute(
                        src.resolve(), entry, {"flange": evidence["flange"]}
                    )
                    if result.returncode or not rebuilt:
                        raise ValueError("Isolated rebuild failed")
                    line = result.stdout.strip().splitlines()[-1]
                    rebuilt_report = json.loads(line.removeprefix("SCA_ACCEPTANCE "))
                    if verify_turn(
                        dict(rebuilt_report, status="checked"), turn, volumes
                    ) or not all(c["ok"] for c in rebuilt_report["checks"]):
                        raise ValueError("Rebuilt dimensions differ")
                    delivery.mkdir()
                    (delivery / "model.step").write_bytes(rebuilt)
                    (delivery / "report.json").write_text(
                        json.dumps(rebuilt_report, indent=2), encoding="utf8"
                    )
                else:
                    subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "simplecadapi.versioning.geometry",
                            "check",
                            str(entry),
                            str(delivery.resolve()),
                        ],
                        check=True,
                        timeout=120,
                        stdout=subprocess.DEVNULL,
                    )
                report = json.loads(
                    (delivery / "report.json").read_text(encoding="utf8")
                )
                if not report["step_valid"] or not math.isclose(
                    report["volume"], evidence["volume"], abs_tol=0.001
                ):
                    row["errors"].append("rebuild")
        except (
            CloudError,
            ValueError,
            OSError,
            RuntimeError,
            subprocess.SubprocessError,
        ) as exc:
            row["errors"].append(
                "AGENT_STEP_LIMIT"
                if str(exc) == "AGENT_STEP_LIMIT"
                else type(exc).__name__
            )
        for log in set(logs.glob("*.jsonl")) - before:
            events = task_trace.read(client.root, log.stem)
            if events[0]["thread"] == thread and events[0]["message"] == str(turn):
                task_trace.export(client.root, log.stem, dest / "trace.json")
                row["task"] = log.stem
                row["repairs"] = events[-1].get("repairs", 0)
                break
        row["seconds"] = round(time.monotonic() - started, 3)
        row["evidence"] = evidence
        volumes.append(evidence.get("volume"))
        attempts = [s for name, s in row["tools"] if name == "run_model"]
        row["rebuilds"] = len(attempts)
        row["failed_runs"] = attempts.count("failed")
        records.append(row)
        summary = {
            "mode": mode,
            "execution": "docker" if isolated else "local",
            "python": platform.python_version(),
            "platform": platform.system(),
            "model": client.model,
            "turns": records,
            "passed": sum(not r["errors"] for r in records),
            "total_seconds": round(sum(r["seconds"] for r in records), 3),
        }
        (output / "report.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8"
        )
        print(turn, row["errors"] or "passed", row["seconds"], flush=True)
    return summary


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--isolated", action="store_true")
    parser.add_argument("--base")
    parser.add_argument("--model")
    parser.add_argument("--out", type=Path, default=Path("outputs/flange-benchmark"))
    args = parser.parse_args()
    if not args.live:
        print("\n".join(PROMPTS))
        return 0
    if not args.base or not args.model:
        parser.error("--live requires --base and --model")
    from simplecadapi.editor.direct_chat import connect_direct

    if args.isolated:
        os.environ["SCA_AGENT_EXECUTION"] = "docker"
    output = args.out.resolve() / uuid4().hex
    workspace = output / "workspace"
    workspace.mkdir(parents=True)
    print(output)
    client = connect_direct(workspace, args.base, args.model)
    return int(run(client, output, mode="live")["passed"] != len(PROMPTS))


if __name__ == "__main__":
    sys.exit(main())
