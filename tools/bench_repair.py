"""Opt-in real provider regression for four-bar repair and five-turn flange."""

import argparse
import ast
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

if __package__:
    from . import bench_flange, bench_suite
    from .bench_linkage_poses import FILES, linkage, prepare
else:
    import bench_flange
    import bench_suite
    from bench_linkage_poses import FILES, linkage, prepare

PROMPT = (
    "请先运行 four_bar_linkage.py 检查现有装配干涉，报告相交杆件对。"
    "根据实测结果，只调整入口中的层距参数，使相邻杆层的轴向间隙为 0.3 mm，"
    "保留原杆长、销轴和孔径及所有约束。重新运行并检查八个实体的干涉。"
)


def normalized_entry(source):
    """Allow two explicit representations of the same 4.3 mm layer pitch."""
    tree = ast.parse(source)
    expected = ast.parse(
        "AXIAL_CLEARANCE = 0.3\nLAYER_PITCH = BAR_THICKNESS + AXIAL_CLEARANCE"
    ).body
    for node in tree.body:
        if (
            isinstance(node, ast.FunctionDef)
            and len(node.body) == 3
            and all(ast.dump(a) == ast.dump(b) for a, b in zip(node.body[:2], expected))
        ):
            node.body[:2] = ast.parse("LAYER_PITCH = 4.3").body
    return tree


def same_design(root):
    """Compare syntax without importing or executing the candidate files."""
    if {p.relative_to(root).as_posix() for p in root.rglob("*.py")} != set(FILES):
        return False
    for name in FILES:
        actual = (root / name).read_text(encoding="utf8")
        target = (linkage.EXAMPLE / name).read_text(encoding="utf8")
        if actual.split("# ///\n", 1)[0] != target.split("# ///\n", 1)[0]:
            return False
        candidate = (
            normalized_entry(actual)
            if name == "four_bar_linkage.py"
            else ast.parse(actual)
        )
        if ast.dump(candidate) != ast.dump(ast.parse(target)):
            return False
    return True


def verify(path, row, events):
    runs = [
        e["result"]
        for e in events
        if e.get("name") == "run_model" and e["event"] == "tool"
    ]
    if len(runs) < 2:
        return False
    pairs = [c for c in runs[0].get("failures", []) if c.get("relation") == "overlap"]
    bars = [
        c
        for c in pairs
        if all(key.split("/")[-1] in linkage.LINKS for key in c["pair"])
    ]
    evidence = row["evidence"]
    last = runs[-1]
    report = last.get("report", {})
    checks = report.get("checks", [])
    workspace = path / "workspace"
    return bool(
        not row["errors"]
        and len(bars) == 5
        and len(pairs) == 14
        and row["repairs"] > 0
        and last.get("ok")
        and not last.get("component_only")
        and report.get("instances") == 8
        and report.get("step_valid")
        and checks
        and all(
            c.get("ok") and c.get("relation") in ("clear", "contact") for c in checks
        )
        and evidence.get("status") == "checked"
        and evidence.get("revision") == last.get("revision")
        and bench_suite.verify_snapshot(workspace, evidence)
        and same_design(workspace / evidence["directory"])
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--isolated", action="store_true")
    parser.add_argument("--base")
    parser.add_argument("--model")
    parser.add_argument("--out", type=Path, default=Path(".tools/rubric26/live14"))
    args = parser.parse_args()
    if not args.live:
        print(PROMPT, *bench_flange.PROMPTS, sep="\n")
        return 0
    if not (args.base and args.model and args.isolated):
        parser.error("--live requires --base --model --isolated")
    from simplecadapi.editor.direct_chat import connect_direct

    os.environ["SCA_AGENT_EXECUTION"] = "docker"
    root = args.out.resolve() / uuid4().hex
    path = root / "linkage"
    workspace = path / "workspace"
    prepare(workspace, None, legacy=True)
    print(root, flush=True)
    client = connect_direct(workspace, args.base, args.model)
    (row,) = bench_suite.run_task(client, path, "linkage", prompts=(PROMPT,))
    trace = path / "v1/trace.json"
    events = (
        json.loads(trace.read_text(encoding="utf8"))["events"] if trace.exists() else []
    )
    passed = verify(path, row, events)
    bench_suite.save(
        path / "summary.json",
        {
            "mode": "live",
            "model": client.model,
            "passed": passed,
            "seconds": row["seconds"],
            **bench_suite.usage_metrics(events),
        },
    )
    flange = root / "flange"
    workspace = flange / "workspace"
    workspace.mkdir(parents=True)
    summary = bench_flange.run(client.for_workspace(workspace), flange, mode="live")
    return int(not passed or summary["passed"] != len(bench_flange.PROMPTS))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    sys.exit(main())
