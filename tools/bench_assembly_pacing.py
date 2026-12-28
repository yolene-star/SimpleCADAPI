"""Offline 2x2 assembly control. Script only the provider, keep real Docker and STEP.

Run from the repository with src, test and the root on PYTHONPATH. Requires
the standard worker image. No model API, no credentials and no external files.
The measured request sizes are serialized JSON bytes, never billed tokens.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from industrial_cases import EDITS, PROMPTS, notebooks
from industrial_oracle import check_step
from test_model_acceptance import reply

from simplecadapi.editor import model_worker
from simplecadapi.editor.direct_chat import DirectChat
from simplecadapi.editor.modeling_skill import ModelingSkill
from tools.bench_suite import run_task, verify_snapshot

# Rotate the order within each assembly. No shared workspace or CAD result cache.
ORDERS = {
    "bnf": ("00", "11", "10", "01"),
    "ucp": ("11", "01", "00", "10"),
    "hsr": ("01", "10", "11", "00"),
}
COUNTS = {"bnf": 8, "ucp": 5, "hsr": 23}
ROUTE = ("read_skill", {"workflow": "assembly-product-build"})
LIST = ("list_files", {})
GUIDES = (
    "read_skill",
    {
        "pages": [
            "docs/guides/notebook-runtime.md",
            "docs/guides/notebook-composition-and-cache.md",
            "discipline/mechanical-modeling.md",
        ]
    },
)
PARTS = (
    "read_skill",
    {
        "pages": [
            "workflows/single-part-modeling.md",
            "discipline/feature-tree-convention.md",
            "discipline/notebook-cell-design.md",
        ]
    },
)
BODIES = (
    "api_reference",
    {"names": ["make_cylinder_rsolid", "make_part_rpart", "cut_rsolid", "union"]},
)
COMPONENTS = (
    "api_reference",
    {
        "names": [
            "make_assembly_rassembly",
            "make_placement_rplacement",
            "add_component_rassembly",
            "ground_component_rassembly",
        ]
    },
)
ENTRY = "main.py"
WHOLE = ("run_model", {"path": ENTRY, "component_only": False, "interference": True})


def groups(case, turn):
    """Dependency barriers. Inputs, order and individual tools remain identical."""
    files = notebooks(case)
    yield [ROUTE]
    if turn == 1:
        main = files.pop(ENTRY)
        yield [LIST, GUIDES, PARTS, BODIES, COMPONENTS]
        yield [
            ("write_file", {"path": path, "content": src})
            for path, src in files.items()
        ]
        yield [("run_model", {"path": path, "component_only": True}) for path in files]
        yield [("write_file", {"path": ENTRY, "content": main})]
    else:
        yield [LIST, GUIDES]
        yield [("read_file", {"path": path}) for path in files]
        old, new = EDITS[case]
        yield [("edit_file", {"path": ENTRY, "old": old, "new": new})]
    yield [WHOLE]


def schedule(case, turn, batch):
    for group in groups(case, turn):
        if batch:
            yield group
        else:
            for call in group:
                yield [call]
    yield []  # completion after seeing the whole-model result


def fingerprint(data):
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()


def controls(case, turn, arm):
    plan = list(schedule(case, turn, arm[1] == "1"))
    actions = [call for step in plan for call in step]
    reference = [call for step in schedule(case, turn, False) for call in step]
    assert actions == reference and plan[-2:] == [[WHOLE], []]
    assert all(len(step) <= 8 for step in plan)
    return plan, fingerprint(actions)


class Script:
    """Capture the exact payload size at the DirectChat serialization boundary."""

    def __init__(self, case, arm):
        self.queue = []
        self.sizes = {1: [], 2: []}
        self.guidance = {1: 0, 2: 0}
        self.pages = {1: set(), 2: set()}
        self.page_text = ModelingSkill()._pages
        self.actions = {}
        for turn in (1, 2):
            plan, self.actions[turn] = controls(case, turn, arm)
            self.queue.extend((turn, step) for step in plan)

    def respond(self, payload):
        turn, step = self.queue.pop(0)
        available = {t["function"]["name"] for t in payload["tools"]}
        assert all(name in available for name, _ in step)
        messages = payload["messages"]
        # Count the last tool batch once. Verify full first deliveries.
        for message in reversed(messages):
            if message["role"] != "tool":
                break
            result = json.loads(message["content"])
            if not isinstance(result, dict):
                continue
            assert result.get("ok") is not False, str(result)[:200]
            self.guidance[turn] += int("assembly_guidance" in result)
            for path, text in result.get("pages", {}).items():
                assert text == self.page_text[path]
                self.pages[turn].add(path)
        self.sizes[turn].append(len(json.dumps(payload).encode()))
        return reply(*step) if step else reply(text="Done")


def run_pair(scratch, case, arm):
    workspace = scratch / "workspace"
    workspace.mkdir()
    client = DirectChat(
        workspace, "https://example.invalid", "offline-script", "offline-only"
    )
    client._http.open = Mock(side_effect=AssertionError("Network use is forbidden"))
    strategy = Script(case, arm)
    client._agent_request = strategy.respond
    with patch.dict(
        os.environ,
        {
            "SCA_AGENT_ASSEMBLY_HINTS": arm[0],
            "SCA_AGENT_EXECUTION": "docker",
            "SCA_AGENT_EFFICIENCY": "1",
        },
    ):
        runs = run_task(client, scratch, case, prompts=PROMPTS[case])
    assert not strategy.queue and client._http.open.call_count == 0
    output = []
    previous = None
    for turn, run in enumerate(runs, 1):
        record = run["evidence"]
        assert record["status"] == "checked" and verify_snapshot(workspace, record)
        assert record["revision"] != previous
        previous = record["revision"]
        assert record["checks"] and all(c["ok"] for c in record["checks"])
        assert any(c["feature"] == "interference" for c in record["checks"])
        if turn == 2:
            assert record["placement"]["static_match"]
        step = workspace / record["directory"] / record["step"]
        check_step(step, case, turn)
        events = json.loads((scratch / f"v{turn}/trace.json").read_bytes())["events"]
        tools = [e for e in events if e["event"] == "tool"]
        cad = [e for e in tools if e["name"] == "run_model"]
        assert len(cad) == (len(notebooks(case)) if turn == 1 else 1)
        assert all(
            e["result"].get("ok") and not e["result"].get("cache_hit") for e in cad
        )
        assert cad[-1]["result"]["report"]["instances"] == COUNTS[case]
        assert len(tools) == sum(map(len, groups(case, turn)))
        assert strategy.guidance[turn] == int(arm[0])
        sizes = strategy.sizes[turn]
        assert len(sizes) == len([e for e in events if e["event"] == "provider"])
        output.append(
            {
                "case": case,
                "turn": turn,
                "hints": bool(int(arm[0])),
                "batch": bool(int(arm[1])),
                "action_sha256": strategy.actions[turn],
                "revision": record["revision"],
                "step_sha256": record["step_sha256"],
                "step_ok": True,
                "instances": COUNTS[case],
                "checks": len(record["checks"]),
                "tools": len(tools),
                "cad": len(cad),
                "requests": len(sizes),
                "whole": len(sizes) - 1,
                "total_bytes": sum(sizes),
                "request_bytes": sizes,
                "peak_bytes": max(sizes),
                "pages": len(strategy.pages[turn]),
                "page_sha256": fingerprint(sorted(strategy.pages[turn])),
                "seconds": run["seconds"],
                "cad_seconds": round(sum(e["seconds"] for e in cad), 4),
            }
        )
        print(case, arm, turn, len(sizes), sum(sizes), run["seconds"], flush=True)
    return output


def compare(results):
    totals = {}
    fixed = (
        "case",
        "turn",
        "action_sha256",
        "revision",
        "tools",
        "cad",
        "pages",
        "page_sha256",
        "instances",
        "step_ok",
        "checks",
    )
    for arm, rows in sorted(results.items()):
        assert len(rows) == 6
        for control, trial in zip(results["00"], rows, strict=True):
            for field in fixed:
                assert control[field] == trial[field], (arm, trial["case"], field)
        totals[arm] = {
            name: round(sum(row[name] for row in rows), 4)
            for name in (
                "requests",
                "tools",
                "cad",
                "total_bytes",
                "seconds",
                "cad_seconds",
                "checks",
                "instances",
                "step_ok",
            )
        }
        totals[arm]["peak_bytes"] = max(row["peak_bytes"] for row in rows)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("verification needs assertions enabled")
    if args.out.exists():
        parser.error("choose a new output folder")
    assert "--network=none" in model_worker.command("check")
    worker = subprocess.check_output(
        ["docker", "image", "inspect", "--format={{.Id}}", model_worker.IMAGE],
        text=True,
    ).strip()
    args.out.mkdir(parents=True, exist_ok=False)
    results = {arm: [] for arm in ORDERS["bnf"]}
    for case, order in ORDERS.items():
        for arm in order:
            with tempfile.TemporaryDirectory(dir=args.out, prefix="sample-") as scratch:
                rows = run_pair(Path(scratch), case, arm)
                results[arm].extend(rows)
                (args.out / f"{case}-{arm}.json").write_text(
                    json.dumps(rows, indent=2, allow_nan=False), encoding="utf-8"
                )
    assert (
        worker
        == subprocess.check_output(
            ["docker", "image", "inspect", "--format={{.Id}}", model_worker.IMAGE],
            text=True,
        ).strip()
    )
    summary = {
        "mode": "offline-script-real-docker",
        "worker": worker,
        "order": ORDERS,
        "totals": compare(results),
        "rows": results,
    }
    (args.out / "results.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False), encoding="utf-8"
    )
    print(summary["totals"])


if __name__ == "__main__":
    main()
