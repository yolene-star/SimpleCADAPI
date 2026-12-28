"""Two real chat turns. Model-produced Python runs only in the offline worker."""
from pathlib import Path
import hashlib
import json
import math
import os
import shutil
import tempfile
import time
from zipfile import ZipFile

from simplecadapi.editor import task_trace
from simplecadapi.versioning.geometry import _native, _solids
from tools.attempt_limit import attempt_limit
from tools.bench_flange import collect
from tools.bench_suite import verify_snapshot
from tools.check_submission import compare

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_FILES = ("four_bar_linkage.py", "dimensions.py", "link_bar.py", "pivot_bolt.py")
PROMPTS = (
    "运行当前 four_bar_linkage.py 四杆装配体，检查装配干涉、销轴和各处间隙，保存基准 STEP。不改源码，用 run_model 运行整机。",
    "将四根销从 Ø4 改为 Ø5 mm，保持径向间隙、销头外伸、轴距、层间隙及装配位置，不新增干涉。保留参数化关联和其余结构。在同一装配体运行整机检查干涉并交付 STEP。",
)


def check_after(data):
    links = data["links"]
    ends = [p for link in links.values() for p in link["ends"].values()]
    valid = (
        len(ends) == 8 and len(data["pins"]) == 4
        and all(p["diameter"] == 5 for p in data["pins"].values())
        and all((p["bore"], p["radial_gap"], p["axis_error"]) == (5.1, 0.05, 0) for p in ends)
        and data["layer_gap"] == 0.3
        and [links[k]["spacing"] for k in ("ground","crank","coupler","rocker")] == [40,20,50,35]
        and all(p["ok"] for p in data["interference"])
    )
    if not valid:
        raise ValueError("Linkage dimensions changed")


def check_linkage(path, version):
    """Match each reopened solid to the independently measured reference."""
    root = ROOT / "docs/evidence/linkage"
    reference = json.loads((root / (version+".json")).read_text("utf8"))
    if version == "after":
        check_after(reference)
    def bodies(file):
        return list(_solids(_native.import_step(file, require_valid=True)._native_wrapped))
    actual = bodies(path)
    with tempfile.TemporaryDirectory() as tmp, ZipFile(root / "linkage-step.zip") as archive:
        file = Path(archive.extract(version + ".step", tmp))
        if hashlib.sha256(file.read_bytes()).hexdigest() != reference["step_sha256"]:
            raise ValueError("Reference digest mismatch")
        expected = bodies(file)
    if len(actual) != 8 or len(expected) != 8:
        raise ValueError("Expected eight occurrences")
    deltas = []
    for part in expected:
        nearest = min(range(len(actual)), key=lambda i: math.dist(actual[i]._bounds(), part._bounds()))
        candidate = actual.pop(nearest)
        delta = compare(candidate, part) + compare(part, candidate)
        if not math.isfinite(delta) or delta > 0.001:
            raise ValueError("Linkage geometry mismatch")
        deltas.append(delta)
    return deltas


def run_turn(client, thread, turn, prompt, output):
    if os.environ.get("SCA_AGENT_EXECUTION") != "docker":
        raise ValueError("Isolated worker required")
    output.mkdir(parents=True, exist_ok=False)
    logs = task_trace.directory(client.root)
    previous = set(logs.glob("*.jsonl"))
    row = {"tools": [], "prompt": prompt, "turn": turn}
    start = time.monotonic()
    with attempt_limit(client, output / "requests"):
        try:
            row["evidence"] = collect(client, thread, turn, prompt, row)
        except Exception as error:
            row["error"] = type(error).__name__
    row["elapsed_s"] = round(time.monotonic() - start, 3)
    evidence = row.get("evidence", {})
    row["delivered"] = evidence.get("status") == "checked" and verify_snapshot(client.root, evidence)
    new_logs = set(logs.glob("*.jsonl")) - previous
    if len(new_logs) == 1:
        log = new_logs.pop()
        events = task_trace.read(client.root, log.stem)
        runs = [e for e in events if e.get("name") == "run_model"
                and e.get("event") == "tool" and not e.get("arguments", {}).get("component_only")]
        row["first_valid_s"] = next((e["elapsed_s"] for e in runs if e["result"].get("ok")), None)
        row["failed_runs"] = sum(not e["result"].get("ok") for e in runs)
        row["task"] = log.stem
        task_trace.export(client.root, log.stem, output / "trace.json")
    attempts = [json.loads(p.read_text("utf8")) for p in sorted((output / "requests").glob("*.json"))]
    row["attempts"] = len(attempts)
    row["missing_usage"] = sum(not a.get("usage") for a in attempts)
    row["known_tokens"] = {k: sum((a.get("usage") or {}).get(k, 0) for a in attempts)
                           for k in ("prompt_tokens", "completion_tokens", "total_tokens")}
    (output / "result.json").write_text(json.dumps(row, ensure_ascii=False, indent=2), "utf8")
    return row


def run_linkage(client, output):
    if any(p.name != ".sca-editor" for p in client.root.iterdir()):
        raise ValueError("Use a new empty project")
    for name in EXAMPLE_FILES:
        shutil.copyfile(ROOT / "examples/four_bar_linkage" / name, client.root / name)
    thread = client.execute("create", {"title": "四杆同会话改径"})["id"]
    for turn, (prompt, version) in enumerate(zip(PROMPTS, ("before", "after")), 1):
        folder = output / version
        row = run_turn(client, thread, turn, prompt, folder)
        if row["delivered"]:
            evidence = row["evidence"]
            try:
                row["differences_mm3"] = check_linkage(
                    client.root / evidence["directory"] / evidence["step"], version)
            except Exception as error:
                row["comparison_error"] = type(error).__name__
        (folder / "result.json").write_text(json.dumps(row, ensure_ascii=False, indent=2), "utf8")
        print(version, row["attempts"], row["known_tokens"], row["elapsed_s"],
              row["delivered"], row.get("differences_mm3"), row.get("error"), flush=True)
        if not row["delivered"] and not row["known_tokens"]["total_tokens"]:
            break
