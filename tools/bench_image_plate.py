"""Offline image-pair control: fixed provider, real PNG parser, tool execution and STEP."""

import base64
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import Mock

from test_image_requirements import PROMPT, build_reply, png
from test_model_acceptance import outcome, reply, route
from test_plate_requirements import setup

from simplecadapi.editor import task_trace
from simplecadapi.versioning.geometry import _native, _solids
from tools.bench_suite import verify_snapshot


def reopened(step):
    import math

    from simplecadapi.editor.model_acceptance import _cylinders
    from simplecadapi.versioning.geometry import _volume

    (solid,) = _solids(_native.import_step(step, require_valid=True)._native_wrapped)
    bounds = solid._bounds()
    dims = [bounds[i + 3] - bounds[i] for i in range(3)]
    if any(abs(v - w) > 0.1 for v, w in zip(dims, (100, 60, 5))):
        raise ValueError("Wrong plate dimensions")
    holes = []
    for x, y, diameter, inner, through in _cylinders(solid):
        if not inner or not through:
            raise ValueError("Hole obstructed after STEP reimport")
        holes.append([x, y, diameter])
    if abs(_volume(solid) - (100 * 60 - 9 * math.pi * len(holes)) * 5) > 0.001:
        raise ValueError("Through-hole volume mismatch")
    return dims, sorted(holes)


def run(*, guidance=False):
    os.environ["SCA_AGENT_EXECUTION"] = "docker"
    drawings = Path("docs/evidence/image-pair")
    target = drawings / "guided" if guidance else drawings
    target.mkdir(exist_ok=True, parents=True)
    reports = []
    for label, points in [
        ("A", [(-35, 0), (35, 0)]),
        ("B", [(-35, -15), (-35, 15), (35, -15), (35, 15)]),
    ]:
        if guidance:
            image = base64.b64encode((drawings / f"{label}.png").read_bytes()).decode(
                "ascii"
            )
        else:
            image = png(points)
            (target / f"{label}.png").write_bytes(base64.b64decode(image))
        with tempfile.TemporaryDirectory() as tmp:
            c, t = setup(Path(tmp))

            def respond(payload, c=c):
                if c._agent_request.call_count == 1:
                    return route()
                if c._agent_request.call_count == 2:
                    if guidance:
                        data = json.loads(payload["messages"][-1]["content"])
                        source = data["plate_guidance"]["example"]
                        return reply(
                            ("write_file", {"path": "plate.py", "content": source}),
                            ("run_model", {"path": "plate.py"}),
                        )
                    text = next(
                        m["content"] for m in payload["messages"] if m["role"] == "user"
                    )
                    return build_reply(json.loads(text.split("PLATE_MM=")[1]))
                return reply(text="Done")

            c._agent_request = Mock(side_effect=respond)
            chunks = list(
                c.stream(
                    {
                        "thread": t,
                        "client_message_id": label,
                        "agent_mode": True,
                        "text": PROMPT,
                        "plate_png": image,
                    }
                )
            )
            result = outcome(chunks[-1]["items"][-1]["parts"])
            if result["status"] != "checked" or not verify_snapshot(c.root, result):
                raise ValueError(str(result.get("reason")))
            path = c.root / result["directory"]
            step = target / f"{label}.step"
            step.write_bytes((path / result["step"]).read_bytes())
            (target / f"{label}.py").write_bytes((path / result["entry"]).read_bytes())
            dims, holes = reopened(step)
            if len(holes) != len(points) or any(
                not any(
                    abs(a - x) < 0.1 and abs(b - y) < 0.1 and abs(d - 6) < 0.1
                    for a, b, d in holes
                )
                for x, y in points
            ):
                raise ValueError("Wrong hole pattern")
            (log,) = task_trace.directory(c.root).glob("*.jsonl")
            events = task_trace.read(c.root, log.stem)
            reports.append(
                {
                    "image": label,
                    "prompt": PROMPT,
                    "detection": next(
                        e["report"] for e in events if e["event"] == "image_plate"
                    ),
                    "tools": [e["name"] for e in events if e["event"] == "tool"],
                    "step_sha256": result["step_sha256"],
                    "dimensions": dims,
                    "holes": holes,
                    "checks": result["checks"],
                }
            )
            print(label, dims, holes, flush=True)
    (target / "results.json").write_text(
        json.dumps(
            {
                "provider": "scripted-guidance" if guidance else "scripted",
                "execution": "docker",
                "cases": reports,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        "utf8",
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--guidance", action="store_true", help="Use the image workflow SDK example"
    )
    run(guidance=parser.parse_args().guidance)
