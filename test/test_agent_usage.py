"""Usage accounting must preserve missing retries and accept SSE trailer chunks."""

import io
import json
from unittest.mock import Mock

from test_model_acceptance import reply
from test_plate_requirements import send, setup

from simplecadapi.editor.local_agent import completion, token_usage
from simplecadapi.editor.physpace import CloudError
from simplecadapi.editor.task_trace import directory, read

USAGE = {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}


def test_sse_usage_after_finish():
    events = [
        {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": dict(USAGE, private="omit")},
    ]
    data = (
        "".join("data: " + json.dumps(e) + "\n\n" for e in events) + "data: [DONE]\n\n"
    )
    assert completion(io.BytesIO(data.encode()))["usage"] == USAGE
    for value in [
        None,
        {},
        dict(USAGE, total_tokens=-1),
        dict(USAGE, prompt_tokens=True),
    ]:
        assert token_usage(value) is None


def test_missing_retry_accounted(tmp_path):
    client, thread = setup(tmp_path)
    client._agent_request = Mock(
        side_effect=[
            CloudError("INCOMPLETE_RESPONSE"),
            dict(reply(text="ok"), usage=dict(USAGE, private="omit")),
        ]
    )
    send(client, thread, "Hello", "1")
    (log,) = directory(tmp_path).glob("*.jsonl")
    events = read(tmp_path, log.stem)
    assert [e["usage"] for e in events if e["event"] == "provider"] == [None, USAGE]


def test_metrics_count_all_requests():
    from tools.bench_suite import usage_metrics

    events = [
        {"event": "provider", "usage": USAGE},
        {"event": "tool"},
        {"event": "provider", "usage": USAGE},
    ]
    assert usage_metrics(events)["tokens"] == {k: v * 2 for k, v in USAGE.items()}
    events.insert(0, {"event": "provider", "error": "INCOMPLETE_RESPONSE"})
    metrics = usage_metrics(events)
    assert metrics["missing_usage"] == 1
    assert metrics["tokens"] is None
    assert metrics["known_tokens"] == {k: v * 2 for k, v in USAGE.items()}
    assert metrics["usage_by_request"] == [None, USAGE, USAGE]
    assert usage_metrics(events[:1])["known_tokens"] is None
    assert usage_metrics([])["known_tokens"] is None
