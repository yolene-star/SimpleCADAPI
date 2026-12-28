"""Offline image-pair control: fixed provider, real PNG parser, tool execution and STEP."""

import base64
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import Mock

from simplecadapi.editor import task_trace
from simplecadapi.versioning.geometry import _native, _solids
from test_image_requirements import PROMPT, build_reply, png
from test_model_acceptance import outcome, reply, route
from test_plate_requirements import setup
from tools.bench_suite import verify_snapshot


def reopened(step):
    from simplecadapi.editor.model_acceptance import _cylinders
    from simplecadapi.versioning.geometry import _volume
    import math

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


def run():
    os.environ["SCA_AGENT_EXECUTION"] = "docker"
    target = Path("docs/evidence/image-pair")
    target.mkdir(exist_ok=True, parents=True)
    reports = []
    for label, points in [
        ("A", [(-35, 0), (35, 0)]),
        ("B", [(-35, -15), (-35, 15), (35, -15), (35, 15)]),
    ]:
        image = png(points)
        (target / f"{label}.png").write_bytes(base64.b64decode(image))
        with tempfile.TemporaryDirectory() as tmp:
            c, t = setup(Path(tmp))

            def respond(payload):
                if c._agent_request.call_count == 1:
                    return route()
                if c._agent_request.call_count == 2:
                    text = next(
                        m["content"] for m in payload["messages"] if m["role"] == "user"
                    )
                    return build_reply(json.loads(text.split("PLATE_MM=")[1]))
                return reply(text="Done")

            c._agent_request = Mock(side_effect=respond)
            chunks = list(
                c.stream(
                    dict(
                        thread=t,
                        client_message_id=label,
                        agent_mode=True,
                        text=PROMPT,
                        plate_png=image,
                    )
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
                dict(
                    image=label,
                    prompt=PROMPT,
                    detection=next(
                        e["report"] for e in events if e["event"] == "image_plate"
                    ),
                    tools=[e["name"] for e in events if e["event"] == "tool"],
                    step_sha256=result["step_sha256"],
                    dimensions=dims,
                    holes=holes,
                    checks=result["checks"],
                )
            )
            print(label, dims, holes, flush=True)
    (target / "results.json").write_text(
        json.dumps(
            {"provider": "scripted", "execution": "docker", "cases": reports},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        "utf8",
    )


if __name__ == "__main__":
    run()
