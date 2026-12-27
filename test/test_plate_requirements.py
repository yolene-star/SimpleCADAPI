"""Scripted provider, actual chat persistence, file tools and CAD execution."""

import json
from unittest.mock import Mock

import pytest
from test_model_acceptance import outcome, reply, route
from test_notebook_runtime import cell, notebook_text

from simplecadapi.editor.direct_chat import DirectChat
from simplecadapi.editor.plate_requirements import plate_request


def send(client, thread, text, mid):
    chunks = list(
        client.stream(
            {
                "thread": thread,
                "client_message_id": mid,
                "text": text,
                "agent_mode": True,
            }
        )
    )
    parts = chunks[-1]["items"][-1]["parts"]
    print(
        text, [p["content"].get("name") for p in parts[1:]], parts[0]["content"]["text"]
    )
    return parts


def spec(parts):
    return json.loads(parts[1]["content"]["text"])


def setup(tmp_path):
    client = DirectChat(tmp_path, "https://example.com/v1", "fixture", "fixture")
    client._agent_request = Mock(side_effect=AssertionError("premature request"))
    return client, client.execute("create", {"title": "test"})["id"]


def plate_source(edge=10):
    return notebook_text(
        cell(
            f"""
        _body = scad.make_box_rsolid(100,60,5)
        _cutters = [scad.make_cylinder_rsolid(radius=3, height=7, bottom_face_center=(sx*(50-{edge}),sy*20,-1)) for sx in (-1,1) for sy in (-1,1)]
        plate = scad.make_part_rpart(part_id=scad.notebook_id(),body=scad.cut_rsolid(_body,_cutters))
    """,
            returns="plate",
        ),
        table='id = "plate"',
    )


def provider(edge):
    return Mock(
        side_effect=[
            route(),
            reply(
                ("write_file", {"path": "plate.py", "content": plate_source(edge)}),
                ("run_model", {"path": "plate.py"}),
            ),
            reply(text="Done"),
        ]
    )


def test_missing_then_resume(tmp_path):
    c, t = setup(tmp_path)
    p = send(c, t, "做一块四孔板", "a")
    assert not spec(p)["confirmed_mm"]
    assert not list(tmp_path.glob("*.py"))
    p = send(c, t, "长10 cm，宽6 cm，厚0.5 cm", "b")
    assert spec(p)["confirmed_mm"]["width"] == 60
    c._agent_request.assert_not_called()
    c = c.for_workspace(tmp_path)
    c._agent_request = provider(10)
    p = send(c, t, "孔径6 mm，孔心距边10 mm", "c")
    assert outcome(p)["status"] == "checked"
    assert spec(p)["confirmed_mm"] == {
        "length": 100,
        "width": 60,
        "thickness": 5,
        "hole": 6,
        "edge": 10,
    }
    assert any(
        m["role"] == "user" and '"width": 60' in m["content"]
        for m in c._agent_request.call_args.args[0]["messages"]
    )


def test_conflict_then_correction(tmp_path):
    c, t = setup(tmp_path)
    p = send(c, t, "宽 20 mm 的板开 Ø30 mm 的完整通孔", "a")
    assert spec(p)["conflicts"] and "孔径 30" in p[0]["content"]["text"]
    assert not list(tmp_path.glob("*.py"))
    c._agent_request.assert_not_called()
    c._agent_request = Mock(return_value=reply(text="收到"))
    p = send(c, t, "长80，厚5，孔径改为8，居中", "b")
    assert spec(p)["ready"] and spec(p)["confirmed_mm"]["width"] == 20
    assert spec(p)["confirmed_mm"]["hole"] == 8
    c._agent_request.assert_called_once()


def test_complete_but_misplaced(tmp_path):
    c, t = setup(tmp_path)
    c._agent_request = provider(11)
    p = send(c, t, "制作100×60×5 mm四孔板，孔径6，孔心距边10", "a")
    assert spec(p)["ready"]
    assert outcome(p)["failed_run"]["failures"][0]["feature"] == "position"


def test_suggestions_require_confirmation(tmp_path):
    c, t = setup(tmp_path)
    p = send(c, t, "做一块四孔板，板宽70 mm", "a")
    assert spec(p)["confirmed_mm"] == {"width": 70}
    c._agent_request = Mock(return_value=reply(text="收到"))
    p = send(c, t, "采用建议", "b")
    assert spec(p)["inputs"]["width"] == [70, "mm", "user"]
    assert spec(p)["inputs"]["edge"][-1] == "accepted_suggestion"


@pytest.mark.parametrize("text", ["如何制作四孔板？", "生成法兰盘", "请解释四孔板"])
def test_unrelated(text):
    assert plate_request([], text) is None


def test_unitless_does_not_inherit_suggested_unit(tmp_path):
    c, t = setup(tmp_path)
    send(c, t, "做一块四孔板，长100", "a")
    p = send(c, t, "采用建议", "b")
    assert not spec(p)["ready"]
    assert "单位" in p[0]["content"]["text"]
    c._agent_request.assert_not_called()


@pytest.mark.parametrize("edge", [2, 27, 28])
def test_tangent_or_overlapping_holes(edge):
    spec = plate_request([], f"制作100×60×5 mm四孔板，孔径6，边距{edge}")
    assert spec["conflicts"] and not spec["ready"]


def test_thread_isolation(tmp_path):
    c, t = setup(tmp_path)
    send(c, t, "做一块四孔板", "a")
    other = c.execute("create", {"title": "other"})["id"]
    c._agent_request = Mock(return_value=reply(text="no active request"))
    p = send(c, other, "采用建议", "b")
    assert len(p) == 1


def test_clarification_reply_cannot_skip_build(tmp_path):
    c, t = setup(tmp_path)
    send(c, t, "做一块四孔板", "a")
    c._agent_request = Mock(return_value=reply(text="已完成"))
    parts = send(c, t, "采用建议", "b")
    assert outcome(parts)["status"] == "failed"
    assert "已完成" not in parts[0]["content"]["text"]
