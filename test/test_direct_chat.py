import io
import json
from unittest.mock import Mock

import pytest

from simplecadapi.editor import deepseek_credentials
from simplecadapi.editor.direct_chat import DirectChat, connect_direct, endpoint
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


@pytest.mark.parametrize("suffix", ["/", "/v1/"])
def test_saved_deepseek_credential_skips_prompt(tmp_path, monkeypatch, suffix):
    load = Mock(return_value="saved-fixture")
    monkeypatch.setattr(deepseek_credentials, "load", load)
    monkeypatch.setattr("getpass.getpass", Mock(side_effect=AssertionError("unexpected prompt")))
    base = "https://api.deepseek.com" + suffix
    api = connect_direct(tmp_path, base, "deepseek-flash")
    load.assert_called_once_with(base.rstrip("/"))
    assert api.for_workspace(tmp_path / "second")._key == "saved-fixture"
    assert b"saved-fixture" not in api.db.read_bytes()


@pytest.mark.parametrize("base", [
    "https://api.deepseek.com.example.org",
    "https://api.deepseek.com:8443",
    "https://api.deepseek.com/proxy",
    "http://localhost:8000/v1",
    "https://example.org/v1",
])
def test_other_endpoints_never_open_deepseek_store(tmp_path, monkeypatch, base):
    monkeypatch.setattr(deepseek_credentials.ctypes, "WinDLL",
                        Mock(side_effect=AssertionError("unexpected credential access")), raising=False)
    monkeypatch.setattr("getpass.getpass", lambda _: "other-fixture")
    assert connect_direct(tmp_path, base, "deepseek-flash")._key == "other-fixture"


def test_prompt_does_not_implicitly_save(tmp_path, monkeypatch):
    monkeypatch.setattr(deepseek_credentials, "load", lambda _: None)
    monkeypatch.setattr(deepseek_credentials, "_save", Mock(side_effect=AssertionError("unexpected save")))
    monkeypatch.setattr("getpass.getpass", lambda _: " manual-fixture ")
    api = connect_direct(tmp_path, "https://api.deepseek.com", "deepseek-flash")
    assert api._key == "manual-fixture"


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


def test_live_summary_answer_and_atomic_retry(tmp_path):
    api = DirectChat(tmp_path, "https://example.org/v1", "alias", "fixture")
    api._http = Mock()
    thread = api.execute("create", {"title": "CAD"})["id"]
    msg = {"thread": thread, "text": "hello", "client_message_id": "a"}

    def sse(*events):
        return io.BytesIO(b"".join(b"data: " + json.dumps(e).encode() + b"\r\n\r\n" for e in events))

    part = {"type": "response.output_text.delta", "delta": "大"}
    api._http.open.return_value = sse(part)
    chunks = api.stream(msg)
    assert next(chunks) == {"text": "大"}
    with pytest.raises(CloudError, match="INCOMPLETE_RESPONSE"):
        next(chunks)
    assert not api.execute("messages", {"thread": thread})["items"]

    api._http.open.return_value = sse(
        {"type": "response.reasoning_summary_text.delta", "delta": "核对尺寸"},
        part, {"type": "response.output_text.delta", "delta": "小"},
        {"type": "response.completed", "response": {"model": "actual", "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "大小"}]}]}})
    chunks = api.stream(msg)
    assert next(chunks) == {"reasoning": "核对尺寸"}
    assert next(chunks) == {"text": "大"}
    assert next(chunks) == {"text": "小"}
    assert not api.execute("messages", {"thread": thread})["items"]
    result = list(chunks)[-1]
    assert result["done"] and result["items"][1]["model_name"] == "actual"
    assert [part["content"]["text"] for part in result["items"][1]["parts"]] == ["大小", "核对尺寸"]
    assert list(api.stream(msg)) == [{"done": True}]
    assert json.loads(api._http.open.call_args.args[0].data)["stream"] is True
    api._http.open.return_value = sse(
        {"choices": [{"delta": {"reasoning_content": "分析"}}]},
        {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]})
    events = list(api.stream(dict(msg, client_message_id="b")))
    assert events[:2] == [{"reasoning": "分析"}, {"text": "ok"}]
    assert "核对尺寸" not in str(json.loads(api._http.open.call_args.args[0].data))


def test_official_chat_endpoint_and_network_errors(tmp_path):
    import socket
    import ssl
    from urllib.error import URLError

    api = DirectChat(tmp_path, "https://api.deepseek.com", "deepseek-flash", "fixture")
    api._http = Mock()
    for exception, code in [
        (URLError(ssl.SSLCertVerificationError()), "TLS_CERTIFICATE_ERROR"),
        (URLError(socket.gaierror()), "DNS_ERROR"),
        (TimeoutError(), "CONNECTION_TIMEOUT"),
        (ConnectionResetError(), "CONNECTION_FAILED"),
    ]:
        api._http.open.side_effect = exception
        with pytest.raises(CloudError, match=code):
            api._reply([], "hello")
    api._http.open.side_effect = None
    api._http.open.return_value = io.BytesIO(b"data: broken\n\n")
    with pytest.raises(CloudError, match="INVALID_RESPONSE"):
        api._reply([], "hello")
    req = api._http.open.call_args.args[0]
    assert req.full_url == "https://api.deepseek.com/responses"
    assert json.loads(req.data)["input"][-1] == {"role": "user", "content": "hello"}
