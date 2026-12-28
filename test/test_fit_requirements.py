from unittest.mock import Mock

from test_model_acceptance import reply
from test_plate_requirements import setup, send, spec


def test_fit_conflict_waits(tmp_path):
    client, thread = setup(tmp_path)
    parts = send(client, thread, "轴径20 mm，轴套内径18 mm，要求径向间隙0.1 mm", "a")
    client._agent_request.assert_not_called()
    assert "20.2" in parts[0]["content"]["text"]
    assert not list(tmp_path.rglob("*.py"))
    assert spec(parts)["suggested_mm"]["bore"] == 20.2
    parts = send(client, thread, "不采用建议", "b")
    assert not spec(parts)["ready"]
    client._agent_request = Mock(return_value=reply(text="ok"))
    result = spec(send(client, thread, "轴径改为17.8 mm", "c"))
    assert result["confirmed_mm"]["bore"] == 18
    assert result["ready"] and client._agent_request.call_count == 1


def test_missing_fit_then_confirm(tmp_path):
    client, thread = setup(tmp_path)
    first = spec(send(client, thread, "做一套轴和轴套装配，轴长10 cm，要求间隙配合，轴径待定，轴套长40 mm", "a"))
    assert not first["ready"]
    p = spec(send(client, thread, "轴直径2 cm，径向间隙0.1 mm", "b"))
    assert not p["ready"] and p["suggested_mm"]["bore"] == 20.2
    assert "bore" not in p["confirmed_mm"]
    client._agent_request.assert_not_called()
    client._agent_request = Mock(return_value=reply(text="ok"))
    final = spec(send(client, thread, "采用建议", "c"))
    assert final["ready"]
    assert final["confirmed_mm"] == dict(shaft=20, bore=20.2, gap=0.1, shaft_length=100, sleeve_length=40)
    assert final["source"]["bore"] == "accepted_suggestion"
    assert "20.2" in client._agent_request.call_args.args[0]["messages"][-1]["content"]


def test_fit_complete_and_unrelated(tmp_path):
    client, thread = setup(tmp_path)
    client._agent_request = Mock(return_value=reply(text="ok"))
    assert spec(send(client, thread, "轴径20 mm，轴套内径20.1 mm，直径间隙0.1 mm", "x"))["ready"]
    assert client._agent_request.call_count == 1
    from simplecadapi.editor.fit_requirements import fit_request
    assert fit_request([], "采用建议") is None
    assert fit_request([], "做四孔板") is None
    assert fit_request([], "轴径20 mm，轴套内径19 mm，过盈配合") is None
    assert not fit_request([], "轴径20，轴套内径20.2，间隙0.1")["ready"]
    assert not fit_request([], "轴径20 mm，轴径22 mm，轴套内径20.2 mm，径向间隙0.1 mm")["ready"]


def test_restart_and_separate_thread(tmp_path):
    from simplecadapi.editor import task_trace
    client, thread = setup(tmp_path)
    send(client, thread, "轴径20 mm，轴套内径18 mm，径向间隙0.1 mm", "first")
    log, = task_trace.directory(tmp_path).glob("*.jsonl")
    events = task_trace.read(tmp_path, log.stem)
    assert any(e.get("event") == "fit_requirements" for e in events)
    assert not any(e.get("event") == "provider" for e in events)
    other = client.execute("create", {"title": "other"})["id"]
    client._agent_request = Mock(return_value=reply(text="ok"))
    assert len(send(client, other, "采用建议", "a")) == 1
    reopened = client.for_workspace(tmp_path)
    reopened._agent_request = Mock(return_value=reply(text="ok"))
    assert spec(send(reopened, thread, "采用建议", "b"))["ready"]
