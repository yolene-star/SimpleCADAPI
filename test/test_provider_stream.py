"""Bound the real response parser and the DirectChat boundary without opening a socket."""

import io
import json
from unittest.mock import Mock

import pytest
from test_agent_usage import USAGE
from test_model_acceptance import route
from test_plate_requirements import send

from simplecadapi.editor import task_trace
from simplecadapi.editor.direct_chat import DirectChat, _deltas, _events
from simplecadapi.editor.local_agent import completion
from simplecadapi.editor.physpace import CloudError


def sse(*events, done=True):
    parts = [b"data: " + json.dumps(event).encode() + b"\n\n" for event in events]
    if done:
        parts.append(b"data: [DONE]\n\n")
    return b"".join(parts)


def delta(finish=None, **fields):
    return {"choices": [{"delta": fields, "finish_reason": finish}]}


def test_large_valid_stream_reaches_trailer_without_counting_sse_as_content():
    # A new JSON envelope around every tiny delta must not consume the content limit.
    chunk = sse(
        dict(delta(reasoning_content="x"), model="test", id="batch-" + "0" * 45),
        done=False,
    )
    n = (8 << 20) // len(chunk) + 1
    data = chunk * n + sse(
        delta(
            tool_calls=[
                {
                    "index": 0,
                    "id": "f",
                    "function": {"name": "read_file", "arguments": '{"path":'},
                }
            ]
        ),
        delta(
            "tool_calls",
            tool_calls=[{"index": 0, "function": {"arguments": '"part.py"}'}}],
        ),
        {"choices": [], "usage": USAGE},
    )
    assert len(data) > 8 << 20
    result = completion(io.BytesIO(data))
    msg = result["choices"][0]["message"]
    assert msg["reasoning_content"] == "x" * n
    assert msg["tool_calls"][0]["function"]["arguments"] == '{"path":"part.py"}'
    assert result["usage"] == USAGE


def test_plain_json_multiline_crlf_and_event_limits(monkeypatch):
    from simplecadapi.editor import response_stream as stream

    data = b': keepalive\r\ndata: {"choices":\r\ndata: []}\r\n\r\ndata: [DONE]\r\n\r\n'
    assert list(_events(io.BytesIO(data))) == [{"choices": []}]
    raw = {
        "choices": [
            {"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}
        ],
        "usage": USAGE,
    }
    blob = json.dumps(raw, indent=2).encode()
    assert completion(io.BytesIO(blob))["usage"] == USAGE
    monkeypatch.setattr(stream, "MAX_EVENT_BYTES", 32)
    for bad in (
        blob,
        b'data: {"a":"' + b"x" * 35 + b'"}\n\n',
        b"data: [\n" + b"data: 0,\n" * 20 + b"data: 0]\n\n",
    ):
        with pytest.raises(CloudError, match="RESPONSE_TOO_LARGE"):
            list(_events(io.BytesIO(bad)))
    monkeypatch.setattr(stream, "MAX_WIRE_BYTES", 64)
    with pytest.raises(CloudError, match="RESPONSE_TOO_LARGE"):
        list(_events(io.BytesIO(b": ping\n\n" * 20)))


def test_cumulative_decoded_limit_includes_multibyte_reasoning_and_tool_args(
    monkeypatch,
):
    from simplecadapi.editor import response_stream as stream

    monkeypatch.setattr(stream, "MAX_CONTENT_BYTES", 6)
    ok = sse(delta(content="中"), delta("stop", content="文"))
    assert completion(io.BytesIO(ok))["choices"][0]["message"]["content"] == "中文"
    for data in [
        sse(delta(reasoning_content="abc"), delta("stop", content="abcd")),
        sse(delta(content="中"), delta("stop", content="文a")),
        sse(
            delta(
                tool_calls=[{"index": 0, "function": {"name": "a", "arguments": "123"}}]
            ),
            delta(
                "tool_calls",
                tool_calls=[{"index": 0, "function": {"arguments": "4567"}}],
            ),
        ),
    ]:
        with pytest.raises(CloudError, match="RESPONSE_TOO_LARGE"):
            completion(io.BytesIO(data))
    with pytest.raises(CloudError, match="RESPONSE_TOO_LARGE"):
        list(
            _deltas(
                io.BytesIO(sse(delta(content="123"), delta("stop", content="4567")))
            )
        )


@pytest.mark.parametrize(
    "kind",
    [
        "limit",
        "length",
        "empty",
        "early_eof",
        "plain_length",
        "after_finish",
        "bad_json",
        "bad_batch",
        "duplicate_id",
        "hole",
        "timeout",
    ],
)
def test_never_execute_partial_write_or_retry_a_consumed_reply(
    tmp_path, monkeypatch, kind
):
    from simplecadapi.editor import response_stream as stream

    client = DirectChat(tmp_path, "https://example.org", "test", "fixture-key")
    thread = client.execute("create", {"title": "short stream"})["id"]
    client._http = Mock()
    message = route("assembly-product-build")["choices"][0]["message"]
    first = sse(
        delta("tool_calls", tool_calls=[dict(message["tool_calls"][0], index=0)])
    )
    call = {
        "index": 0,
        "id": "w",
        "function": {
            "name": "write_file",
            "arguments": json.dumps({"path": "file.md", "content": "never"}),
        },
    }
    usage = {"usage": dict(USAGE, private="omit"), "choices": []}
    if kind == "limit":
        monkeypatch.setattr(stream, "MAX_CONTENT_BYTES", 160)
        events = sse(
            usage,
            delta(tool_calls=[call]),
            delta("tool_calls", reasoning_content="x" * 161),
        )
    elif kind == "length":
        events = sse(delta("length", tool_calls=[call]), usage)
    elif kind in {"bad_batch", "duplicate_id", "hole"}:
        second = dict(call, index=1, id="next")
        if kind == "bad_batch":
            second["function"] = {"name": "read_file", "arguments": '{"path":'}
        elif kind == "duplicate_id":
            second["id"] = call["id"]
        else:
            second["index"] = 2
        events = sse(delta("tool_calls", tool_calls=[call, second]), usage)
    elif kind == "timeout":
        events = sse(delta(tool_calls=[call]), usage, done=False)
    elif kind == "early_eof":
        events = sse(delta(tool_calls=[call]), done=False)
    elif kind == "empty":
        events = sse()
    elif kind == "plain_length":
        events = json.dumps(
            {
                "choices": [
                    {
                        "message": {"role": "assistant", "tool_calls": [call]},
                        "finish_reason": "length",
                    }
                ],
                "usage": USAGE,
            }
        ).encode()
    elif kind == "after_finish":
        events = sse(
            delta("tool_calls", tool_calls=[call]), usage, delta(content="more")
        )
    else:
        events = sse(delta(tool_calls=[call]), usage, done=False) + b"data: {broken\n\n"

    class Interrupted(io.BytesIO):
        def readline(self, size=-1):
            line = super().readline(size)
            if not line:
                raise TimeoutError
            return line

    body = Interrupted(events) if kind == "timeout" else io.BytesIO(events)
    client._http.open.side_effect = [io.BytesIO(first), body]
    with pytest.raises(
        CloudError,
        match="RESPONSE_TOO_LARGE|INCOMPLETE_RESPONSE|INVALID_RESPONSE|CONNECTION_TIMEOUT",
    ):
        send(client, thread, "新建装配体", "first")
    assert client._http.open.call_count == 2
    assert not (tmp_path / "file.md").exists()
    (log,) = task_trace.directory(tmp_path).glob("*.jsonl")
    events = task_trace.read(tmp_path, log.stem)
    request = [e for e in events if e["event"] == "provider"][-1]
    assert request["usage"] == (None if kind in {"early_eof", "empty"} else USAGE)
    assert request["error"]
    assert not any(e.get("name") == "write_file" for e in events)


def test_usage_only_empty_choice_and_plain_tool_response():
    trailer = {"usage": USAGE, "choices": [{"delta": {}, "finish_reason": None}]}
    assert (
        completion(io.BytesIO(sse(delta("stop", content="ok"), trailer)))["usage"]
        == USAGE
    )
    data = route("assembly-product-build")
    data["choices"][0]["finish_reason"] = "tool_calls"
    data["usage"] = USAGE
    result = completion(io.BytesIO(json.dumps(data).encode()))
    assert result["choices"][0]["message"] == data["choices"][0]["message"]
    assert result["usage"] == USAGE


class Idle(io.BytesIO):
    def readline(self, size=-1):
        line = super().readline(size)
        if not line:
            raise TimeoutError
        return line


@pytest.mark.parametrize(
    "body,phase",
    [
        (b": keepalive\n\n", "first_event"),
        (sse(delta(content="partial"), done=False), "stream"),
    ],
)
def test_timeout_phase(body, phase):
    with pytest.raises(CloudError, match="CONNECTION_TIMEOUT") as error:
        completion(Idle(body))
    assert error.value.phase == phase


def test_missing_trailer_can_only_recover_a_complete_message():
    body = sse(delta("stop", content="done"), done=False)
    result = completion(Idle(body))
    assert result["choices"][0]["message"]["content"] == "done"
    assert result["stream_timeout"] == "trailer" and result["usage"] is None
    with pytest.raises(CloudError):
        completion(Idle(body + b"data: {broken\n"))
    bad = {"id": "a", "index": 0, "function": {"name": "write_file", "arguments": "{"}}
    with pytest.raises(CloudError):
        completion(Idle(sse(delta("tool_calls", tool_calls=[bad]), done=False)))


@pytest.mark.parametrize(
    "value,expected", [("180", 180), ("nan", 240), ("0", 240), ("601", 240)]
)
def test_agent_timeout_setting(tmp_path, monkeypatch, value, expected):
    monkeypatch.setenv("SCA_AGENT_TIMEOUT_SECONDS", value)
    client = DirectChat(tmp_path, "https://example.org", "test", "dummy")
    client._http = Mock()
    client._http.open.return_value = io.BytesIO(sse(delta("stop", content="ok")))
    client._agent_request({})
    assert client._http.open.call_args.kwargs["timeout"] == expected


def test_idle_trailer_accepts_complete_call_once(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "local")
    client = DirectChat(tmp_path, "https://example.org", "test", "dummy")
    thread = client.execute("create", {"title": "trailer"})["id"]
    client._http = Mock()
    skill = route("assembly-product-build")["choices"][0]["message"]["tool_calls"][0]
    tool = {
        "index": 0,
        "id": "report",
        "function": {
            "name": "write_file",
            "arguments": json.dumps({"path": "report.md", "content": "ok"}),
        },
    }
    client._http.open.side_effect = [
        io.BytesIO(sse(delta("tool_calls", tool_calls=[dict(skill, index=0)]))),
        Idle(sse(delta("tool_calls", tool_calls=[tool]), done=False)),
        io.BytesIO(sse(delta("stop", content="done"))),
    ]
    send(client, thread, "写入报告", "trailer")
    assert (tmp_path / "report.md").read_text() == "ok"
    assert client._http.open.call_count == 3
    (log,) = task_trace.directory(tmp_path).glob("*.jsonl")
    events = task_trace.read(tmp_path, log.stem)
    assert len([e for e in events if e.get("name") == "write_file"]) == 1
    provider = [e for e in events if e.get("stream_timeout") == "trailer"]
    assert len(provider) == 1 and provider[0]["usage"] is None
