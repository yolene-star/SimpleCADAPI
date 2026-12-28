"""Only the model reply is scripted; image reading and geometry are real."""

import base64
import io
import json
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw
from test_model_acceptance import outcome, reply, route
from test_notebook_runtime import cell, notebook_text
from test_plate_requirements import setup

from simplecadapi.editor.image_plate import read_plate

PROMPT = "制作 100×60×5 mm 矩形板，按图加工通孔。"


def png(points):
    im = Image.new("L", (1000, 600), 255)
    for x, y in points:
        a, b = 500 + 10 * x, 300 - 10 * y
        ImageDraw.Draw(im).ellipse((a - 30, b - 30, a + 29, b + 29), fill=0)
    out = io.BytesIO()
    im.save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode("ascii")


@pytest.mark.parametrize(
    "points", [[(-35, 0), (35, 0)], [(-35, -15), (-35, 15), (35, -15), (35, 15)]]
)
def test_image_alone_changes_holes(tmp_path, points):
    c, t = setup(tmp_path)
    image = png(points)

    def respond(payload):
        assert image not in json.dumps(payload)
        if c._agent_request.call_count == 1:
            return route()
        if c._agent_request.call_count == 2:
            user = next(
                m["content"] for m in payload["messages"] if m["role"] == "user"
            )
            spec = json.loads(user.split("PLATE_MM=")[1])
            return build_reply(spec)
        return reply(text="Done")

    c._agent_request = Mock(side_effect=respond)
    result = list(
        c.stream(
            {
                "thread": t,
                "client_message_id": "image",
                "text": PROMPT,
                "plate_png": image,
                "agent_mode": True,
            }
        )
    )
    ev = outcome(result[-1]["items"][-1]["parts"])
    assert ev["status"] == "checked"
    measured = [
        row["measured_center"] for row in ev["checks"] if row["feature"] == "position"
    ]
    assert len(measured) == len(points)
    assert all(
        any(abs(x - a) < 0.1 and abs(y - b) < 0.1 for a, b in measured)
        for x, y in points
    )
    assert all(r["ok"] for r in ev["checks"])


def build_reply(spec):
    source = notebook_text(
        cell(
            f"""
        _body = scad.make_box_rsolid({spec["length"]}, {spec["width"]}, {spec["thickness"]})
        _holes = [scad.make_cylinder_rsolid({spec["hole"] / 2}, {spec["thickness"] + 2}, bottom_face_center=(x,y,-1)) for x,y in {spec["centers"]}]
        plate = scad.make_part_rpart(part_id=scad.notebook_id(),body=scad.cut_rsolid(_body,_holes))
    """,
            returns="plate",
        ),
        table='id = "plate"',
    )
    return reply(
        ("write_file", {"path": "plate.py", "content": source}),
        ("run_model", {"path": "plate.py"}),
    )


def test_question_before_execution(tmp_path):
    c, t = setup(tmp_path)
    for i, (prompt, img) in enumerate(
        [
            (PROMPT, png([])),
            (PROMPT + "四个孔", png([(-35, 0), (35, 0)])),
            (PROMPT, "invalid"),
            (PROMPT + "孔径8 mm", png([(0, 0)])),
        ]
    ):
        result = list(
            c.stream(
                {
                    "thread": t,
                    "client_message_id": str(i),
                    "text": prompt,
                    "plate_png": img,
                    "agent_mode": True,
                }
            )
        )
        assert "请" in result[-1]["items"][-1]["parts"][0]["content"]["text"]
    c._agent_request.assert_not_called()
    assert not list(tmp_path.glob("*.py"))


@pytest.mark.parametrize(
    "extra", ["4个Ø6通孔", "直径为8mm", "半径4", "孔距72", "孔径0.8cm"]
)
def test_image_conflicts(extra):
    with pytest.raises(ValueError, match="请"):
        read_plate(PROMPT + extra, png([(-35, 0), (35, 0)]))


def test_image_text_agrees():
    assert (
        read_plate(PROMPT + "2个Ø6通孔", png([(-35, 0), (35, 0)]))["plate"]["count"]
        == 2
    )


def test_diameter_is_not_a_hole_count():
    assert read_plate(PROMPT + "Ø6通孔", png([(0, 0)]))["plate"]["count"] == 1


def test_reopen_image_archive():
    import hashlib
    from pathlib import Path

    from tools.bench_image_plate import reopened

    folder = Path("docs/evidence/image-pair")
    data = json.loads((folder / "results.json").read_bytes())
    assert [r["image"] for r in data["cases"]] == ["A", "B"]
    for row in data["cases"]:
        step = folder / (row["image"] + ".step")
        assert hashlib.sha256(step.read_bytes()).hexdigest() == row["step_sha256"]
        dims, holes = reopened(step)
        assert dims == pytest.approx([100, 60, 5])
        assert len(holes) == (2 if row["image"] == "A" else 4)
        assert len(holes) == len(row["holes"])
        for actual, expected in zip(holes, row["holes"]):
            assert actual == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        PROMPT + "2个孔，另要求4个孔",
        PROMPT + "孔数为4",
        PROMPT + "孔径：8 mm",
        PROMPT + "4×Ø6 通孔",
        PROMPT + "直径6 mm，半径为4 mm",
        PROMPT + "板厚为7 mm",
        PROMPT + "板外形 100×60×8 mm",
        "制作 -100×60×5 mm 板，按图加工通孔。",
    ],
)
def test_inconsistent_callouts_never_start_a_model(text):
    with pytest.raises(ValueError, match="请"):
        read_plate(text, png([(-35, 0), (35, 0)]))


@pytest.mark.parametrize(
    "extra",
    ["孔数2，孔径：6 mm", "2×Ø6 通孔", "板厚5 mm", "直径0.6 cm", "2个直径为6 mm的通孔"],
)
def test_compatible_callouts(extra):
    spec = read_plate(PROMPT + extra, png([(-35, 0), (35, 0)]))
    assert spec["plate"]["count"] == 2


def test_ambiguous_mark_does_not_disappear():
    # A very faint mark beside a valid hole must not quietly become a one-hole model.
    raw = base64.b64decode(png([(-35, 0)]))
    with Image.open(io.BytesIO(raw)) as im:
        ImageDraw.Draw(im).ellipse((820, 270, 879, 329), fill=205)
        out = io.BytesIO()
        im.save(out, "PNG")
    with pytest.raises(ValueError, match="请"):
        read_plate(PROMPT, base64.b64encode(out.getvalue()).decode("ascii"))


def test_guidance_on_new_pattern_after_lookup_loop(tmp_path):
    """Explicitly use the suggested code on a third pattern, with no live provider."""
    client, thread = setup(tmp_path)
    points = [(-27, 13), (3, -7), (28, 10)]
    encoded = png(points)
    source = None

    def respond(payload):
        nonlocal source
        calls = client._agent_request.call_count
        if calls == 1:
            return route()
        feedback = json.loads(payload["messages"][-1]["content"])
        if calls == 2:
            source = feedback["plate_guidance"]["example"]
            assert "plate_progress" in feedback
        names = {t["function"]["name"] for t in payload["tools"]}
        if calls < 7:
            assert "api_reference" in names
            return reply(("api_reference", {"name": "make_box_rsolid"}))
        if calls == 7:
            assert not {"api_reference", "read_skill"} & names
            assert "write_file" in names and "run_model" in names
            return reply(("write_file", {"path": "plate.py", "content": source}))
        if calls == 8:
            assert "api_reference" in names
            return reply(("run_model", {"path": "plate.py"}))
        return reply(text="Done")

    client._agent_request = Mock(side_effect=respond)
    result = list(
        client.stream(
            {
                "thread": thread,
                "client_message_id": "third",
                "text": PROMPT,
                "plate_png": encoded,
                "agent_mode": True,
            }
        )
    )
    ev = outcome(result[-1]["items"][-1]["parts"])
    assert ev["status"] == "checked"
    measured = [
        c["measured_center"] for c in ev["checks"] if c["feature"] == "position"
    ]
    assert len(measured) == 3
    for point in points:
        assert any(tuple(v) == pytest.approx(point, abs=0.1) for v in measured)


def test_image_trials_cannot_spend_last_requests_on_scratch(tmp_path):
    from simplecadapi.editor.local_agent import LocalTools
    from simplecadapi.editor.probe_budget import EXHAUSTED, SINGLE, ProbeBudget

    tools = LocalTools(tmp_path)
    budget = ProbeBudget(tools, limit=32, image_plate=True)
    args = {"path": "scratch/probe.py", "content": "x = 1"}
    assert budget.execute(SINGLE, 21, "write_file", args)["code"] == EXHAUSTED
    assert not (tmp_path / args["path"]).exists()
    assert budget.execute(SINGLE, 31, "write_file", dict(args, path="real.py"))[
        "written"
    ]
    assert ProbeBudget(tools).execute(SINGLE, 31, "write_file", args)["written"]


def test_read_only_plate_does_not_suggest_writes():
    from simplecadapi.editor.assembly_progress import AssemblyProgress
    from simplecadapi.editor.probe_budget import SINGLE

    progress = AssemblyProgress("只看图片，解释孔数", None, 32, plate={})
    assert not progress.active(SINGLE)
    assert progress.guidance(SINGLE) is None
