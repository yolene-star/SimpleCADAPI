"""Measure five fixed document schedules up to the first component call.

Stop at the provider boundary before any worker invocation. The optional final
comparison runs a complete pair using the same real Docker controls as the main
benchmark. No requests can leave this process.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from tools import bench_assembly_pacing as bench


class ReachedFirstCheck(Exception):
    pass


original_schedule = bench.schedule


def schedules(cut):
    def grouped(case, turn, batch):
        for group in original_schedule(case, turn, batch):
            if turn == 1 and batch and group and group[0] == bench.LIST and cut:
                assert group == [
                    bench.LIST,
                    bench.GUIDES,
                    bench.PARTS,
                    bench.BODIES,
                    bench.COMPONENTS,
                ]
                yield group[:cut]
                yield group[cut:]
            else:
                yield group

    return grouped


def prefix(base, case, cut):
    with tempfile.TemporaryDirectory(dir=base, prefix="prefix-") as folder:
        root = Path(folder) / "workspace"
        root.mkdir()
        client = bench.DirectChat(
            root, "https://example.invalid", "offline-script", "offline-only"
        )
        client._http.open = Mock(side_effect=AssertionError("Unexpected network"))
        with patch.object(bench, "schedule", schedules(cut)):
            recorder = bench.Script(case, "11")

        def reply(payload):
            result = recorder.respond(payload)
            calls = result["choices"][0]["message"]["tool_calls"]
            if calls and calls[0]["function"]["name"] == "run_model":
                raise ReachedFirstCheck()
            return result

        client._agent_request = reply
        with patch.object(
            bench.model_worker, "execute", side_effect=AssertionError("Unexpected CAD")
        ):
            try:
                bench.run_task(
                    client, Path(folder), case, prompts=bench.PROMPTS[case][:1]
                )
            except ReachedFirstCheck:
                pass
            else:
                raise AssertionError("Incomplete schedule")
        assert client._http.open.call_count == 0
        sizes = recorder.sizes[1]
        assert len(sizes) == (4 + int(cut != 0))
        return {
            "case": case,
            "cut": cut,
            "request_bytes": sizes,
            "peak_bytes": max(sizes),
            "bytes": sum(sizes),
            "pages": len(recorder.pages[1]),
            "actions": recorder.actions[1],
        }


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--out", type=Path, required=True)
    arg.add_argument("--run-docker", action="store_true")
    options = arg.parse_args()
    if not __debug__:
        raise SystemExit("Validation requires Python assertions")
    options.out.mkdir(parents=True, exist_ok=False)
    os.environ.update(
        SCA_AGENT_EXECUTION="docker",
        SCA_AGENT_ASSEMBLY_HINTS="1",
        SCA_AGENT_EFFICIENCY="1",
    )
    scans = []
    for case in bench.PROMPTS:
        rows = [prefix(options.out, case, cut) for cut in range(5)]
        assert len({(r["actions"], r["pages"]) for r in rows}) == 1
        scans.extend(rows)
        print(case, [(r["cut"], r["peak_bytes"], r["bytes"]) for r in rows], flush=True)
    (options.out / "prefix.json").write_text(
        json.dumps(scans, indent=2), encoding="utf8"
    )
    if not options.run_docker:
        return
    # Scan is explanatory. Fix the split boundary at the end of the SDK pages.
    assert "--network=none" in bench.model_worker.command("check")
    worker = subprocess.check_output(
        ["docker", "image", "inspect", "--format={{.Id}}", bench.model_worker.IMAGE],
        text=True,
    ).strip()
    result = []
    for case in bench.PROMPTS:
        with (
            tempfile.TemporaryDirectory(dir=options.out, prefix="split-") as tmp,
            patch.object(bench, "schedule", schedules(3)),
        ):
            rows = bench.run_pair(Path(tmp), case, "11")
        ref = next(r for r in scans if r["cut"] == 3 and r["case"] == case)
        assert rows[0]["request_bytes"][:5] == ref["request_bytes"]
        assert rows[0]["requests"] == 8 and rows[1]["requests"] == 6
        assert rows[0]["action_sha256"] == ref["actions"]
        result.extend(rows)
        (options.out / (case + ".json")).write_text(
            json.dumps(rows, indent=2), encoding="utf8"
        )
    assert (
        worker
        == subprocess.check_output(
            [
                "docker",
                "image",
                "inspect",
                "--format={{.Id}}",
                bench.model_worker.IMAGE,
            ],
            text=True,
        ).strip()
    )
    out = {
        "mode": "offline-split-real-docker",
        "worker": worker,
        "rows": result,
        "totals": bench.compare({"00": result})["00"],
    }
    (options.out / "results.json").write_text(
        json.dumps(out, indent=2), encoding="utf8"
    )
    print("Split", out["totals"], flush=True)


if __name__ == "__main__":
    main()
