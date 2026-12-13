"""The local chat adapter never needs a real key or a live account to test."""

import io
import json
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest
from starlette.testclient import TestClient

from simplecadapi.editor.physpace import PhySpace, org_url
from simplecadapi.editor.server import WorkspaceState, create_app


@pytest.mark.parametrize(
    "org",
    [
        "http://org.test",
        "https://user@org.test",
        "https://org.test/path",
        "https://org.test?x",
    ],
)
def test_origin_only(org):
    with pytest.raises(ValueError):
        org_url(org)


@pytest.fixture
def cloud(tmp_path):
    api = PhySpace("https://org.test/", "cad_sk_test")
    api._http = Mock()
    api._http.open.side_effect = lambda *args, **kw: io.BytesIO(b'{"items":[]}')
    with TestClient(
        create_app(WorkspaceState(tmp_path), cloud=api),
        base_url="http://localhost:9000",
        headers={"origin": "http://localhost:9000", "x-sca-chat": "1"},
    ) as client:
        yield client, api._http.open


def test_requests_are_scoped_and_local_only(cloud):
    c, send = cloud
    for headers in [
        {"origin": "https://other.test"},
        {"x-sca-chat": "0"},
        {"sec-fetch-site": "cross-site"},
    ]:
        assert (
            c.post("/api/physpace/threads", json={}, headers=headers).status_code == 403
        )
    assert c.post("/api/physpace/send", json={"thread": "../other"}).status_code == 400
    assert c.post("/api/physpace/delete", json={"thread": "a"}).status_code == 400
    send.assert_not_called()
    r = c.post(
        "/api/physpace/send",
        json={
            "thread": "th-1",
            "text": "hello",
            "client_message_id": "my-id",
            "local_file": "private.py",
        },
    )
    req = send.call_args.args[0]
    assert req.full_url == "https://org.test/v1/threads/th-1/messages"
    assert json.loads(req.data) == {"text": "hello", "client_message_id": "my-id"}
    assert req.get_header("Authorization") == "Bearer cad_sk_test"
    assert r.status_code == 200 and "cad_sk" not in r.text


def test_paging_and_errors(cloud):
    c, send = cloud
    assert c.post(
        "/api/physpace/messages", json={"thread": "tt", "after": 23}
    ).is_success
    assert send.call_args.args[0].full_url.endswith(
        "/tt/messages?after_seq=23&limit=100"
    )
    send.side_effect = HTTPError(
        "https://org.test", 401, "private", {}, io.BytesIO(b"secret")
    )
    r = c.post("/api/physpace/threads", json={})
    assert r.status_code == 502 and r.json() == {"error": "HTTP 401"}


def test_disconnected_by_default(tmp_path):
    with TestClient(create_app(WorkspaceState(tmp_path))) as c:
        assert c.post("/api/physpace/threads", json={}).json() == {
            "error": "NOT_CONFIGURED"
        }


def test_model_catalog_and_per_message_selection(cloud):
    c, send = cloud
    send.side_effect = lambda *a, **kw: io.BytesIO(b'{"models":[],"default":null}')
    assert c.post("/api/physpace/models", json={}).json() == {
        "models": [],
        "default": None,
    }
    request = send.call_args.args[0]
    assert request.full_url == "https://org.test/v1/models"
    assert request.get_method() == "GET"
    base = {"thread": "t", "client_message_id": "m", "text": "hello"}
    model = "provider/flash.v4"
    for fields in [
        {"model": model, "effort": "low"},
        {"model": model},
        {"model": "", "effort": ""},
    ]:
        assert c.post("/api/physpace/send", json={**base, **fields}).is_success
        assert json.loads(send.call_args.args[0].data) == {
            "text": "hello",
            "client_message_id": "m",
            **{k: v for k, v in fields.items() if v},
        }
    send.reset_mock()
    for bad in [
        {"model": "x" * 121},
        {"effort": "low"},
        {"model": model, "effort": "x" * 17},
        {"model": 42},
    ]:
        assert c.post("/api/physpace/send", json={**base, **bad}).status_code == 400
    send.assert_not_called()
