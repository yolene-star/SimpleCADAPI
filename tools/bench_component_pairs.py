"""Offline crossover for simultaneous read-only component checks in archived tool batches.

The trace directory must be a trusted local bench_suite run. Restore only replayable,
hash-matched Python text, and send it only to the original, isolated Docker worker.
This benchmark never runs an agent, writes to its workspace or changes its scheduler.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from simplecadapi.editor import model_worker
from simplecadapi.editor.local_agent import LocalTools, source_revision


def digest(data):
    return hashlib.sha256(data).hexdigest()


def image_id():
    return subprocess.check_output(
        ["docker", "image", "inspect", "--format={{.Id}}", model_worker.IMAGE],
        text=True,
    ).strip()


def outcome(result):
    if result.get("ok"):
        return "ok"
    detail = result.get("error", "")
    if result.get("code") == "duplicate_definition":
        return "MultipleDefinitionError"
    if "No module named 'OCP'" in detail:
        return "OCP"
    for kind in (
        "MultipleDefinitionError",
        "ProductSceneError",
        "ProductNotFoundError",
    ):
        if kind + ":" in detail:
            return kind
    raise ValueError("Unclassified failure, cannot compare safely")


def signature(result):
    kind = outcome(result)
    if kind == "MultipleDefinitionError":
        # Current preflight catches some cross-cell imports before marimo.
        # Require the same symbol as the archived error as well as the category.
        if result.get("code") == "duplicate_definition":
            return kind, result["conflicts"][0]["name"]
        match = re.search(r"multiple definitions of the name (\w+)", result["error"])
        assert match
        return kind, match[1]
    if kind != "ok":
        return kind, None
    report = result["report"]
    assert report["step_valid"] and all(c["ok"] for c in report["checks"])
    # Compare all observations including bounds, mass properties and placements.
    return kind, digest(json.dumps(report, sort_keys=True, allow_nan=False).encode())


def track(event, sources):
    name, args, result = event["name"], event["arguments"], event["result"]
    if name not in ("write_file", "edit_file", "read_file"):
        return
    path = args["path"].replace("\\", "/")
    if not path.endswith(".py"):
        return
    if name == "read_file" and isinstance(result, str):
        sources[path] = result
    elif isinstance(result, dict) and result.get("written"):
        if name == "write_file":
            sources[path] = args["content"]
        else:
            assert sources[path].count(args["old"]) == 1
            sources[path] = sources[path].replace(args["old"], args["new"])


def batches(archive, case):
    sources, hashes = {}, {}
    for turn in (1, 2):
        trace = json.loads((archive / case / f"v{turn}" / "trace.json").read_bytes())
        rounds = []
        for event in trace["events"]:
            if event["event"] == "provider":
                rounds.append([])
            if event["event"] == "tool":
                rounds[-1].append(event)
        for n, events in enumerate(rounds, 1):
            for event in events:
                track(event, sources)
                hashes.update(event["files"])
            if len(events) < 2 or not all(
                event["name"] == "run_model"
                and event["arguments"].get("component_only") is True
                for event in events
            ):
                continue
            # Only distinct, read-only entries. Never move an action across a reply.
            paths = [e["arguments"]["path"] for e in events]
            if len(set(paths)) != len(paths):
                continue
            assert all(
                set(e["arguments"]) <= {"path", "component_only", "interference"}
                for e in events
            )
            files = {}
            for path, text in sources.items():
                assert re.fullmatch(r"(?:[\w-]+/)*[\w-]+\.py", path)
                raw = text.encode()
                if digest(raw) != hashes[path]:
                    raw = text.replace("\n", "\r\n").encode()
                if digest(raw) != hashes[path]:
                    raise ValueError("Source omitted or redacted, replay is not exact")
                files[path] = raw
            assert all(e["files"] and set(e["files"]) <= set(files) for e in events)
            yield (case, turn, n), files, events


def run_once(root, events, width):
    revision = source_revision(root)
    wanted = [signature(e["result"]) for e in events]
    assert all(e["result"].get("revision", revision) == revision for e in events)

    def verify(event):
        # Every task gets independent caches and scratch state. There are no writes.
        tools = LocalTools(root)
        result = tools.execute("run_model", event["arguments"])
        assert not result.get("cache_hit")
        assert result.get("revision", revision) == revision
        return result

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=width) as pool:
        results = list(pool.map(verify, events))
    elapsed = time.perf_counter() - start
    assert source_revision(root) == revision
    assert [signature(r) for r in results] == wanted, "Changed report or error category"
    return round(elapsed, 5), [r.get("code") == "duplicate_definition" for r in results]


def main():
    if not __debug__:
        raise SystemExit("Verification requires Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    os.environ.update(SCA_AGENT_EXECUTION="docker", SCA_AGENT_EFFICIENCY="1")
    worker = json.loads((args.archive / "run.json").read_bytes())["worker"]
    assert image_id() == worker and "--network=none" in model_worker.command("check")
    pending = [
        item for case in ("bnf", "ucp", "hsr") for item in batches(args.archive, case)
    ]
    assert pending
    args.out.mkdir(parents=True, exist_ok=False)
    results = []
    for idx, ((case, turn, n), files, events) in enumerate(pending):
        # ABBA or BAAB, counterbalancing the first and last position.
        order = (1, 2, 2, 1) if idx % 2 == 0 else (2, 1, 1, 2)
        with tempfile.TemporaryDirectory(dir=args.out) as scratch:
            root = Path(scratch).resolve()
            for path, raw in files.items():
                dest = root / path
                assert dest.resolve().is_relative_to(root)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(raw)
            row = {
                "case": case,
                "turn": turn,
                "request": n,
                "revision": source_revision(root),
                "outcomes": [signature(e["result"]) for e in events],
                "historical_seconds": round(sum(e["seconds"] for e in events), 4),
                "order": order,
                "seconds": [],
            }
            for width in order:
                elapsed, preflight = run_once(root, events, width)
                assert row.setdefault("preflight", preflight) == preflight
                row["seconds"].append(elapsed)
                print(case, turn, n, "workers", width, "seconds", elapsed, flush=True)
            results.append(row)
            assert image_id() == worker
            (args.out / "timing.json").write_text(
                json.dumps({"worker": worker, "rows": results}, indent=2),
                encoding="utf8",
            )


if __name__ == "__main__":
    main()
