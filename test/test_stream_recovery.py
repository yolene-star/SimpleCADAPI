"""Fault injection through the streaming decoder, persistent thread and isolated stage."""

import io
import json
import os
from http.client import IncompleteRead
from unittest.mock import Mock

import pytest
import test_isolated_drafts as drafts
from industrial_cases import PROMPTS
from test_agent_final_turn import ASSEMBLY, _worker
from test_isolated_drafts import READ, edit, returned, write
from test_model_acceptance import outcome, reply, route
from test_model_worker import RUN, source
from test_plate_requirements import send
from test_provider_stream import USAGE, delta, sse

from simplecadapi.editor import task_trace
from simplecadapi.editor.response_stream import ResponseError, completion

isolated = drafts.isolated
DRAWING = PROMPTS["ucp"][0]


class Broken(io.BytesIO):
    def readline(self, size=-1):
        line = super().readline(size)
        if not line:
            raise IncompleteRead(b"")
        return line


@pytest.mark.parametrize(
    "body,cause,phase",
    [
        (io.BytesIO(b""), "eof", "first_event"),
        (io.BytesIO(sse()), "done", "first_event"),
        (io.BytesIO(sse(delta("length"), {"usage": USAGE})), "length", "trailer"),
        (
            io.BytesIO(sse({"type": "response.incomplete"})),
            "provider_incomplete",
            "stream",
        ),
        (
            Broken(sse(delta(content="private"), done=False)),
            "http_interruption",
            "stream",
        ),
    ],
)
def test_interruption_is_classified_without_raw_content(body, cause, phase):
    with pytest.raises(ResponseError, match="INCOMPLETE_RESPONSE") as err:
        completion(body)
    fields = err.value.diagnostics
    assert fields["phase"] == phase and fields["cause"] == cause
    assert fields["usage_received"] == (cause == "length")
    assert "private" not in json.dumps(fields)


def test_http_disconnect_only_after_boundary():
    wire = sse(delta("stop", content="ok"), done=False)
    result = completion(Broken(wire))
    assert result["stream_interruption"] == "trailer" and result["usage"] is None
    assert result["choices"][0]["message"]["content"] == "ok"
    with pytest.raises(ResponseError):
        completion(Broken(wire + b"data: {\n"))


def packet(response):
    message = response["choices"][0]["message"]
    return io.BytesIO(
        sse(
            delta(
                "tool_calls",
                tool_calls=[
                    dict(c, index=i) for i, c in enumerate(message["tool_calls"])
                ],
            )
        )
    )


def partial():
    call = reply(write(source(), "never.py"))["choices"][0]["message"]["tool_calls"][0]
    incomplete = {
        "index": 1,
        "id": "b",
        "function": {"name": "write_file", "arguments": '{"secret":'},
    }
    return io.BytesIO(
        sse(delta(tool_calls=[dict(call, index=0), incomplete]), done=False)
    )


@pytest.mark.parametrize("saved", ["request", "draft", "checkpoint"])
def test_restart_after_eof_recovers_exact_drawing_and_only_committed_work(
    isolated, tmp_path, monkeypatch, saved
):
    client, thread, history = isolated
    client = client.for_workspace(tmp_path)
    worker = _worker(monkeypatch)
    responses = [packet(route(ASSEMBLY))]
    if saved == "draft":
        responses.append(packet(reply(write(source()))))
    if saved == "checkpoint":
        responses.append(
            packet(reply(write(source()), RUN, edit("10,20,5", "12,20,5")))
        )
    responses.append(partial())
    client._http.open = Mock(side_effect=responses)
    result = outcome(send(client, thread, DRAWING, "interrupted"))
    assert result["status"] == "failed" and "step" not in result
    assert result["continuation"]["kind"] == saved
    assert not (history / "current").exists()
    assert client._http.open.call_count == len(responses)
    (log,) = task_trace.directory(tmp_path).glob("*.jsonl")
    events = task_trace.read(tmp_path, log.stem)
    event = [e for e in events if e["event"] == "provider"][-1]
    assert event["error"] == "INCOMPLETE_RESPONSE" and event["usage"] is None
    assert event["phase"] == "stream" and event["cause"] == "eof"
    assert event["complete_calls"] == 1 and event["calls_seen"] == 2
    assert "never.py" not in log.read_text("utf8")
    assert not (tmp_path / "never.py").exists()
    assert events[-1]["status"] == "failed"
    # The same client message ID must not issue another paid request.
    assert list(
        client.stream(
            {
                "thread": thread,
                "client_message_id": "interrupted",
                "text": DRAWING,
                "agent_mode": True,
            }
        )
    ) == [{"done": True}]
    restarted = client.for_workspace(tmp_path)
    restarted._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source()) if saved == "request" else READ, RUN),
            reply(text="Done"),
        ]
    )
    parts = send(restarted, thread, "继续", "retry")
    assert outcome(parts)["status"] == "checked"
    if saved != "request":
        assert returned(parts, "read_file") == source()
    assert worker.call_args.args[2]["assembly"]["instances"] == 5
    assert "shaft_drawing" in worker.call_args.args[2]["assembly"]
    assert (history / "current").exists()
    assert not list(history.rglob("never.py"))


@pytest.mark.parametrize("damage", ["manifest", "base"])
def test_stale_draft_rejected_before_request(isolated, tmp_path, damage):
    client, thread, history = isolated
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source())),
            ResponseError("INCOMPLETE_RESPONSE", None),
        ]
    )
    send(client, thread, DRAWING, "interrupted")
    if damage == "manifest":
        draft = history / "draft.json"
        draft.write_bytes(draft.read_bytes() + b" ")
    else:
        (tmp_path / "added.py").write_text("# changed")
    client._agent_request.reset_mock()
    answer = send(client, thread, "继续", "retry")
    assert "已变化" in answer[0]["content"]["text"]
    client._agent_request.assert_not_called()


def test_repeated_interruptions_do_not_load_a_different_draft(
    isolated, tmp_path, monkeypatch
):
    client, thread, history = isolated
    worker = _worker(monkeypatch)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source())),
            reply(text="Done"),
            ResponseError("INCOMPLETE_RESPONSE", None),
            ResponseError("CONNECTION_FAILED", None),
            route(ASSEMBLY),
            reply(drafts.LIST, write(source()), RUN),
            reply(text="Done"),
        ]
    )
    send(client, thread, "新建支架", "old")
    assert (history / "draft.json").exists()
    for mid, text in [("new", DRAWING), ("again", "继续")]:
        record = outcome(send(client, thread, text, mid))
        assert record["continuation"]["kind"] == "request"
    done = send(client, thread, "继续", "resume")
    assert returned(done, "list_files") == []
    assert outcome(done)["status"] == "checked"
    assert worker.call_args.args[2]["assembly"]["instances"] == 5


@pytest.mark.skipif(
    os.getenv("SCA_TEST_DOCKER") != "1", reason="requires Docker worker"
)
def test_real_shaft_rebuilt_from_interrupted_draft(isolated, tmp_path, monkeypatch):
    from industrial_cases import notebooks
    from test_industrial_recovery import _verified

    client, thread, history = isolated
    client = client.for_workspace(tmp_path)
    monkeypatch.setenv("SCA_AGENT_ASSEMBLY_HINTS", "1")
    monkeypatch.setenv("SCA_AGENT_AUTO_DELIVERY", "1")
    files = notebooks("ucp")
    client._http.open = Mock(
        side_effect=[
            packet(route(ASSEMBLY)),
            packet(reply(*(write(value, name) for name, value in files.items()))),
            partial(),
        ]
    )
    first = outcome(send(client, thread, DRAWING, "first"))
    assert first["continuation"]["kind"] == "draft"
    assert not (history / "current").exists()
    restarted = client.for_workspace(tmp_path)
    restarted._http.open = Mock(
        side_effect=[
            packet(route(ASSEMBLY)),
            packet(reply(("run_model", {"path": "main.py"}))),
        ]
    )
    final = outcome(send(restarted, thread, "继续", "retry"))
    assert final["status"] == "checked" and final["auto_delivered"]
    assert len(final["checks"]) == 72 and all(c["ok"] for c in final["checks"])
    assert restarted._http.open.call_count == 2
    _verified(tmp_path, final, files, "ucp", 1)


def test_interrupted_before_headers_does_not_replay_post(isolated, tmp_path):
    client, thread, history = isolated
    client = client.for_workspace(tmp_path)
    client._http.open = Mock(side_effect=IncompleteRead(b""))
    failed = outcome(send(client, thread, DRAWING, "first"))
    assert failed["failed_run"]["phase"] == "open"
    assert failed["continuation"]["kind"] == "request"
    client._http.open.assert_called_once()
    assert not (history / "current").exists()


def test_interrupted_edit_retains_current_until_checked(isolated, monkeypatch):
    client, thread, history = isolated
    _worker(monkeypatch)
    client._agent_request = Mock(
        side_effect=[
            route(ASSEMBLY),
            reply(write(source()), RUN),
            reply(text="Done"),
            route(ASSEMBLY),
            reply(READ, edit("10,20,5", "12,20,5")),
            ResponseError("INCOMPLETE_RESPONSE", None),
            route(ASSEMBLY),
            reply(READ, RUN),
            reply(text="Done"),
        ]
    )
    send(client, thread, DRAWING, "initial")
    pointer = (history / "current").read_bytes()
    attempted = outcome(send(client, thread, "把支架加宽到12mm", "edit"))
    assert attempted["continuation"]["kind"] == "draft"
    assert pointer == (history / "current").read_bytes()
    fixed = send(client, thread, "继续", "resume")
    assert "12,20,5" in returned(fixed, "read_file")
    assert outcome(fixed)["status"] == "checked"
    assert pointer != (history / "current").read_bytes()


def test_interrupted_plate_reuses_local_measurements_without_png(isolated, tmp_path):
    from test_image_requirements import PROMPT, png

    client, thread, _ = isolated
    image = png([(-35, 0), (35, 0)])
    client._agent_request = Mock(side_effect=ResponseError("INCOMPLETE_RESPONSE", None))
    list(
        client.stream(
            {
                "thread": thread,
                "client_message_id": "image",
                "text": PROMPT,
                "plate_png": image,
                "agent_mode": True,
            }
        )
    )
    client = client.for_workspace(tmp_path)
    client._agent_request = Mock(side_effect=ResponseError("INCOMPLETE_RESPONSE", None))
    result = send(client, thread, "继续", "resume")
    assert len(returned(result, "image_plate")["plate"]["centers"]) == 2
    payload = client._agent_request.call_args.args[0]
    assert "PLATE_MM=" in payload["messages"][-1]["content"]
    assert image not in json.dumps(payload)


def test_recovered_trailer_executes_valid_batch_once(isolated, tmp_path):
    client, thread, history = isolated
    client = client.for_workspace(tmp_path)
    batch = packet(reply(write(source()))).getvalue().split(b"data: [DONE]")[0]
    client._http.open = Mock(
        side_effect=[
            packet(route(ASSEMBLY)),
            Broken(batch),
            partial(),
        ]
    )
    result = outcome(send(client, thread, DRAWING, "interrupted"))
    assert result["continuation"]["kind"] == "draft"
    assert (history / "draft.json").exists()
    (log,) = task_trace.directory(tmp_path).glob("*.jsonl")
    events = task_trace.read(tmp_path, log.stem)
    assert sum(e.get("name") == "write_file" for e in events) == 1
    assert sum(e.get("stream_interruption") == "trailer" for e in events) == 1
    assert client._http.open.call_count == 3


def test_public_trace_exposes_only_bounded_stream_diagnostics():
    from tools.review_cad_pairs import match_attempts

    events = [
        {"event": "start", "model": "test"},
        {
            "event": "provider",
            "attempt": 1,
            "model": "test",
            "stream_interruption": "trailer",
        },
        {
            "event": "provider",
            "attempt": 1,
            "error": "INCOMPLETE_RESPONSE",
            "phase": "stream",
            "cause": "eof",
            "events_received": 7,
            "calls_seen": 2,
            "complete_calls": 1,
            "finish_reason": "sensitive value",
        },
        {
            "event": "provider",
            "attempt": 1,
            "error": "INVALID_RESPONSE",
            "phase": "trailer",
            "cause": "sensitive value",
            "events_received": -1,
            "complete_calls": "sensitive value",
        },
    ]
    requests = [
        {"response": True},
        {"error": "ResponseError"},
        {"error": "ResponseError"},
    ]
    match_attempts(events, requests, "test")
    assert requests[0]["trailer_interruption"] is True
    assert requests[1]["cause"] == "eof" and requests[1]["events_received"] == 7
    assert requests[1]["calls_seen"] == 2 and requests[1]["complete_calls"] == 1
    assert "events_received" not in requests[2]
    assert "sensitive" not in json.dumps(requests)
