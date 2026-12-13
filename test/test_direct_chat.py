import io
import json
from unittest.mock import Mock

import pytest

from simplecadapi.editor.direct_chat import DirectChat, endpoint
from simplecadapi.editor.physpace import CloudError


@pytest.mark.parametrize(
    "base",
    [
        "http://ainet-hub.com/v1",
        "https://user:secret@example.com",
        "https://example.org/?key=x",
        "http://localhost.example/v1",
    ],
)
def test_no_plaintext_remote_or_inline_secrets(base):
    with pytest.raises(ValueError):
        endpoint(base)


def test_responses_context_and_retry(tmp_path):
    api = DirectChat(tmp_path, "https://example.org/v1/", "deepseek-flash", "fake")
    api._http = Mock()

    def answer(*args, **kwargs):
        return io.BytesIO(
            json.dumps(
                {
                    "model": "reported-model",
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": "ok"}],
                        }
                    ],
                }
            ).encode()
        )

    api._http.open.side_effect = answer
    thread = api.execute("create", {"title": "CAD"})["id"]
    msg = {"thread": thread, "text": "hello", "client_message_id": "a"}
    api.execute("send", msg)
    api.execute("send", msg)
    assert api._http.open.call_count == 1
    api.execute("send", dict(msg, text="again", client_message_id="b"))
    req = api._http.open.call_args.args[0]
    assert req.full_url == "https://example.org/v1/responses"
    data = json.loads(req.data)
    assert data["model"] == "deepseek-flash" and not data["store"]
    assert [m["content"] for m in data["input"]] == ["hello", "ok", "again"]
    api._http.open.side_effect = TimeoutError
    with pytest.raises(CloudError):
        api.execute("send", dict(msg, client_message_id="c"))
    reopened = DirectChat(tmp_path, api.base, api.model, "fake")
    items = reopened.execute("messages", {"thread": thread, "after": 2})["items"]
    assert len(items) == 2 and items[-1]["model_name"] == "reported-model"
    assert not DirectChat(tmp_path, api.base, "other", "fake").execute("threads", {})[
        "items"
    ]


def test_direct_does_not_infer_model_or_fetch_org_catalog(tmp_path):
    api = DirectChat(tmp_path, "https://example.org/v1", "alias", "fake")
    api._http = Mock()
    with pytest.raises(ValueError):
        api.execute("models", {})
    api._http.open.assert_not_called()
    api._http.open.return_value = io.BytesIO(
        b'{"output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}'
    )
    assert api._reply([], "Hi") == ("ok", None)
