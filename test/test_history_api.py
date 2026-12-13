"""History is scoped to the active notebook, including downloads and writes."""

import io
import json
import zipfile

import pytest
from starlette.testclient import TestClient

from simplecadapi.cli import build_parser
from simplecadapi.editor.server import WorkspaceState, create_app
from simplecadapi.versioning.restore import journal_path, recover
from simplecadapi.versioning.store import Conflict, Store


@pytest.fixture
def editor(tmp_path):
    notebook = tmp_path / "design.py"
    notebook.write_bytes(b"original")
    state = WorkspaceState(tmp_path, notebook)
    store = state.history.store()
    key = store.capture(
        {"design.py": b"original", "lib/child.py": b"child"}, {}, "sig", b"preview"
    )
    with TestClient(create_app(state)) as client:
        yield client, store, key


def test_history_rest_and_agent_editor_share_data(editor):
    client, store, key = editor
    listing = client.get("/api/history").json()
    assert listing["current"] == key
    assert listing["branches"] == [{"name": "main", "head": key}]
    assert client.get(f"/api/history/{key}/preview").content == b"preview"
    with zipfile.ZipFile(
        io.BytesIO(client.get(f"/api/history/{key}/sources").content)
    ) as archive:
        assert archive.read("lib/child.py") == b"child"
    assert client.post(
        "/api/history/annotate",
        json={"id": key, "summary": "adjust bore", "session": "lamp"},
    ).is_success
    assert client.get(f"/api/history/{key}").json()["session"] == "lamp"
    assert client.post(
        "/api/branches", json={"name": "thin", "expected": key}
    ).is_success
    assert client.patch(
        "/api/branches", json={"name": "thin", "newName": "folded"}
    ).is_success
    assert store.head("folded") == key
    stale = client.post(
        "/api/history/restore", json={"id": key, "expectedBranch": "thin"}
    )
    assert stale.status_code == 409
    assert (
        client.post(
            "/api/history/save", json={"expected": "stale", "name": "bad"}
        ).status_code
        == 409
    )


def test_restore_requires_dependency_confirmation(editor):
    client, store, key = editor
    child = store.root / "lib" / "child.py"
    child.parent.mkdir()
    child.write_bytes(b"other work")
    reply = client.post("/api/history/restore", json={"id": key})
    assert reply.json()["confirmFiles"] == ["lib/child.py"]
    assert child.read_bytes() == b"other work"


def test_agent_context_excludes_other_design_routes(editor):
    client, store, base = editor
    store.update(base, summary="Shared design")
    first = store.capture({"design.py": b"taller"}, {}, "a", b"one")
    store.update(first, request="Raise the shade")
    store.checkout(base, "main")
    other = store.capture({"design.py": b"wider"}, {}, "b", b"two")
    store.update(other, request="Widen the base")
    latest = store.capture({"design.py": b"widest"}, {}, "c", b"three")
    context = client.get(f"/api/history/{latest}").json()["context"]
    assert [item["id"] for item in context] == [base, other]
    assert context[-1]["request"] == "Widen the base"


def test_recover_interrupted_restore_never_overwrites_subsequent_edits(tmp_path):
    store = Store(tmp_path, "lamp.py")
    a = store.capture({"lamp.py": b"a"}, {}, "", b"one")
    b = store.capture({"lamp.py": b"b"}, {}, "", b"two")
    journal = journal_path(tmp_path)
    record = {
        "book": store.book,
        "before": store.get(b)["files"],
        "after": store.get(a)["files"],
        "from": [b, "main"],
        "to": [a, "main"],
    }
    journal.write_text(json.dumps(record))
    target = tmp_path / "lamp.py"
    target.write_bytes(b"external edit")
    with pytest.raises(Conflict):
        recover(tmp_path)
    assert target.read_bytes() == b"external edit"
    target.write_bytes(b"a")
    recover(tmp_path)
    assert target.read_bytes() == b"b"
    assert not journal.exists()
    journal.write_text(json.dumps(record))
    target.write_bytes(b"a")
    store.checkout(a, "main")
    recover(tmp_path)
    assert target.read_bytes() == b"a"


def test_failed_check_keeps_old_version(editor, monkeypatch):
    client, store, key = editor

    def failure(*_args):
        raise ValueError("broken geometry")

    monkeypatch.setattr("simplecadapi.versioning.validation.worker", failure)
    result = client.post("/api/inspection/check", json={"id": key})
    assert result.status_code == 400
    assert store.get(key)["kind"] == "auto"
    assert store.get(key)["check"]["valid"] is False
    assert store.list()["events"][0]["error"] == "broken geometry"


def test_agent_parser():
    parser = build_parser()
    for words, route in [
        (["history"], "history"),
        (["history", "show", "v"], "history/show"),
        (["version", "compare", "a", "b"], "history/compare"),
        (["version", "annotate", "v", "--summary", "note"], "history/annotate"),
        (["branch", "create", "--name", "light"], "branches/create"),
        (["branch", "switch", "main"], "branches/switch"),
    ]:
        assert parser.parse_args(words).route == route
