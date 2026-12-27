"""Opt-in isolated CAD suite. A dry run displays the fixed task prompts."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

if __package__:
    from . import bench_flange
else:
    import bench_flange

PROMPTS = {
    "plate": (
        "做一块四孔板",
        "长100 mm，宽60 mm，厚5 mm，孔径6 mm，孔心距边10 mm，四角对称通孔。请用 SCA 建模并运行。",
    ),
    "assembly": (
        "制作一个两零件装配体，两个轴对齐的边长10 mm正方体，底面中心分别为(0,0,0)与(12,0,0) mm，均朝+Z延伸。用 SCA 建模并运行，检查装配干涉。",
    ),
    "flange": bench_flange.PROMPTS,
}
PLATE = {
    "length": (100, 1),
    "width": (60, 1),
    "thickness": (5, 1),
    "count": (4, 1),
    "position": (0, 4),
    "hole_diameter": (6, 4),
    "through": (1, 4),
}
BOUNDS = [-5, -5, 0, 17, 5, 10]


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def validate(name, result, turn, volumes):
    report = result.get("report", {})
    checks = report.get("checks", [])
    if not result.get("ok") or result.get("component_only"):
        return ["execution"]
    errors = []
    if not report.get("step_valid") or report.get("instances") != (
        2 if name == "assembly" else 1
    ):
        errors.append("step_or_instances")
    if not checks or not all(c["ok"] for c in checks):
        errors.append("checks")
    if name == "plate":
        for key, (target, count) in PLATE.items():
            values = [c["actual"] for c in checks if c["feature"] == key]
            if len(values) != count or any(
                v is None or abs(v - target) > 0.1 for v in values
            ):
                errors.append(key)
    elif name == "assembly":
        bounds = report.get("bounds", [])
        if len(bounds) != 6 or any(abs(x - y) > 0.1 for x, y in zip(bounds, BOUNDS)):
            errors.append("bounds")
        if abs(report.get("volume", 0) - 2000) > 0.001:
            errors.append("volume")
        if not any(
            c["feature"] == "interference"
            and c.get("relation") == "clear"
            and c["actual"] == 0
            for c in checks
        ):
            errors.append("clearance")
    else:
        errors.extend(
            bench_flange.verify_turn(dict(report, status="checked"), turn, volumes)
        )
    return errors


def _sum_reported(attempts):
    known = [usage for usage in attempts if usage is not None]
    if not known:
        return None
    return {
        k: sum(a[k] for a in known)
        for k in ("prompt_tokens", "completion_tokens", "total_tokens")
    }


def usage_metrics(events):
    attempts = [e.get("usage") for e in events if e["event"] == "provider"]
    missing = attempts.count(None)
    known = _sum_reported(attempts)
    return {
        "usage_by_request": attempts,
        "missing_usage": missing,
        "known_tokens": known,
        "tokens": known if not missing else None,
    }


def score(name, row, events, volumes):
    runs = [
        e["result"]
        for e in events
        if e.get("name") == "run_model" and e["event"] == "tool"
    ]
    times = [
        e.get("elapsed_s")
        for e in events
        if e.get("name") == "run_model" and e["event"] == "tool"
    ]
    first_valid = next(
        (t for t, r in zip(times, runs) if not validate(name, r, row["turn"], volumes)),
        None,
    )
    evidence = row["evidence"]
    errors = list(row["errors"])
    last = runs[-1] if runs else {}
    if not runs:
        errors.append("no_build")
    else:
        errors.extend(validate(name, last, row["turn"], volumes))
    if (
        evidence.get("status") != "checked"
        or not evidence.get("revision")
        or evidence["revision"] != last.get("revision")
    ):
        errors.append("unverified")
    reason = evidence.get("reason", "")
    failure = None
    if errors:
        if "轮上限" in reason or "AGENT_STEP_LIMIT" in errors:
            failure = "step_limit"
        elif "TimeoutExpired" in errors or (
            not last.get("ok") and "timed out" in str(last.get("error", "")).lower()
        ):
            failure = "timeout"
        elif "CloudError" in errors:
            failure = "provider"
        elif not runs:
            failure = "no_build"
        elif not last.get("ok"):
            failure = "geometry" if last.get("failures") else "execution"
        elif "ValueError" in errors or "rebuild" in errors:
            failure = "rebuild"
        else:
            failure = "validation"
    deviations = []
    for result in runs:
        report = result.get("report", {})
        values = [
            abs(c["deviation"])
            for c in report.get("checks", [])
            if c.get("deviation") is not None
            and c["feature"]
            not in ("count", "through", "extra_through", "interference", "angle")
        ]
        if name == "assembly":
            values.extend(abs(x - y) for x, y in zip(report.get("bounds", []), BOUNDS))
        deviations.append(max(values, default=None))
    return {
        "task": name,
        "turn": row["turn"],
        "first": bool(runs and not validate(name, runs[0], row["turn"], volumes)),
        "final": not errors,
        "errors": errors,
        "failure": failure,
        "attempts": len(runs),
        "first_valid_run_s": first_valid,
        **usage_metrics(events),
        "tool_calls": sum(e["event"] == "tool" for e in events),
        "provider_calls": sum(e["event"] == "provider" for e in events),
        "repairs": row.get("repairs", 0),
        "max_abs_mm_by_attempt": deviations,
        "seconds": row["seconds"],
        "models": sorted(
            {e["model"] for e in events if e["event"] == "provider" and e.get("model")}
        ),
    }


def run_task(client, path, name, *, prompts=None):
    from simplecadapi.editor import task_trace
    from simplecadapi.editor.physpace import CloudError

    thread = client.execute("create", {"title": name})["id"]
    logs = task_trace.directory(client.root)
    rows = []
    for turn, prompt in enumerate(prompts or PROMPTS[name], 1):
        dest = path / f"v{turn}"
        dest.mkdir()
        before = set(logs.glob("*.jsonl"))
        row = {
            "turn": turn,
            "prompt": prompt,
            "tools": [],
            "errors": [],
            "evidence": {},
            "repairs": 0,
        }
        started = time.monotonic()
        try:
            row["evidence"] = bench_flange.collect(client, thread, turn, prompt, row)
        except CloudError as exc:
            row["errors"].append(
                "AGENT_STEP_LIMIT" if str(exc) == "AGENT_STEP_LIMIT" else "CloudError"
            )
        for log in set(logs.glob("*.jsonl")) - before:
            events = task_trace.read(client.root, log.stem)
            if events[0]["thread"] == thread and events[0]["message"] == str(turn):
                task_trace.export(client.root, log.stem, dest / "trace.json")
                row["repairs"] = events[-1].get("repairs", 0)
                break
        row["seconds"] = round(time.monotonic() - started, 3)
        rows.append(row)
        save(path / "report.json", {"turns": rows, "model": client.model})
        print(name, turn, row["evidence"].get("status"), flush=True)
    return rows


def verify_snapshot(workspace, evidence):
    from simplecadapi.versioning.store import safe_path

    try:
        folder = workspace.resolve() / ".sca-editor" / "isolated"
        root = workspace.resolve() / evidence["directory"]
        if root.resolve() != root or not root.is_relative_to(folder):
            return False
        step = safe_path(root, evidence["step"])
        return hashlib.sha256(step.read_bytes()).hexdigest() == evidence["step_sha256"]
    except (KeyError, ValueError, OSError):
        return False


def summarize(path, mode, environment):
    scores = []
    clarified = False
    total = 0
    for name, prompts in PROMPTS.items():
        rows = json.loads((path / name / "report.json").read_text(encoding="utf8"))[
            "turns"
        ]
        if [r["turn"] for r in rows] != list(range(1, len(prompts) + 1)):
            raise ValueError(f"Incomplete task: {name}")
        volumes = []
        for row in rows:
            total += row["seconds"]
            trace = path / name / f"v{row['turn']}" / "trace.json"
            events = (
                json.loads(trace.read_text(encoding="utf8"))["events"]
                if trace.exists()
                else []
            )
            if name == "plate" and row["turn"] == 1:
                clarified = bool(
                    row.get("plate", {}).get("ready") is False
                    and row.get("answer")
                    and events
                    and events[-1].get("status") == "clarification"
                    and not any(e["event"] == "tool" for e in events)
                )
                continue
            result = score(name, row, events, volumes)
            if result["final"] and not verify_snapshot(
                path / name / "workspace", row["evidence"]
            ):
                result["errors"].append("step_digest")
                result.update(final=False, failure="delivery")
            scores.append(result)
            volumes.append(row["evidence"].get("volume"))
    return {
        "mode": mode,
        "environment": environment,
        "clarified": clarified,
        "turns": scores,
        "missing_usage": sum(r["missing_usage"] for r in scores),
        "known_tokens": _sum_reported(r["known_tokens"] for r in scores),
        "tokens": {k: sum(r["tokens"][k] for r in scores) for k in scores[0]["tokens"]}
        if all(r["tokens"] for r in scores)
        else None,
        "first_rate": sum(s["first"] for s in scores) / len(scores),
        "final_rate": sum(s["final"] for s in scores) / len(scores),
        "repairs": sum(s["repairs"] for s in scores),
        "failures": dict(Counter(s["failure"] for s in scores if s["failure"])),
        "seconds": round(total, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument(
        "--rescore", type=Path, help="Check a complete live suite again offline"
    )
    parser.add_argument("--isolated", action="store_true")
    parser.add_argument("--base")
    parser.add_argument("--model")
    parser.add_argument("--out", type=Path, default=Path(".tools/rubric26/live21"))
    args = parser.parse_args()
    if args.rescore:
        if args.live:
            parser.error("Use --rescore separately")
        env = json.loads((args.rescore / "environment.json").read_text(encoding="utf8"))
        summary = summarize(args.rescore, "live", env)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return int(not summary["clarified"] or summary["final_rate"] != 1)
    if not args.live:
        print(json.dumps(PROMPTS, ensure_ascii=False, indent=2))
        return 0
    if not (args.base and args.model and args.isolated):
        parser.error("--live requires --base --model --isolated")
    from simplecadapi.editor.direct_chat import connect_direct

    os.environ["SCA_AGENT_EXECUTION"] = "docker"
    root = Path(__file__).resolve().parents[1]
    environment = {
        "model": args.model,
        "python": platform.python_version(),
        "sca": next(
            line
            for line in (root / "pyproject.toml")
            .read_text(encoding="utf8")
            .splitlines()
            if line.startswith("version = ")
        ).split(chr(34))[1],
        "platform": platform.platform(),
        "commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True
        ).strip(),
        "image": subprocess.check_output(
            [
                "docker",
                "image",
                "inspect",
                "sca-agent-worker:local",
                "--format",
                "{{.Id}}",
            ],
            text=True,
        ).strip(),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    path = args.out.resolve() / uuid4().hex
    path.mkdir(parents=True)
    save(path / "environment.json", environment)
    save(path / "prompts.json", PROMPTS)
    print(path, flush=True)
    client = None
    for name in PROMPTS:
        workspace = path / name / "workspace"
        workspace.mkdir(parents=True)
        client = (
            client.for_workspace(workspace)
            if client
            else connect_direct(workspace, args.base, args.model)
        )
        if name == "flange":
            bench_flange.run(client, path / name, mode="live")
        else:
            run_task(client, path / name, name)
    summary = summarize(path, "live", environment)
    save(path / "summary.json", summary)
    return int(not summary["clarified"] or summary["final_rate"] != 1)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    sys.exit(main())
