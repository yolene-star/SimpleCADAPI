"""Scripted chat with actual workspace files, delivery ZIP and STEP verification."""

import json
import zipfile
from unittest.mock import Mock

import pytest
from test_model_acceptance import reply, route
from test_plate_requirements import plate_source, send, setup

from simplecadapi.cli import run
from simplecadapi.editor.physpace import CloudError
from simplecadapi.editor.task_trace import read, sanitize
from simplecadapi.versioning.delivery import export
from simplecadapi.versioning.geometry import check
from simplecadapi.versioning.store import Store


def test_retries_and_export(tmp_path):
    client, thread = setup(tmp_path)
    other = client.execute("create", {"title": "unrelated"})["id"]
    client._agent_request = Mock(side_effect=CloudError("HTTP 401"))
    with pytest.raises(CloudError):
        send(client, other, "unrelated private prompt", "other")
    path = {"path": "plate.py"}
    content = plate_source(11) + "\n# " + "a" * 3500 + "ENDMARK\n"
    client._agent_request = Mock(
        side_effect=[
            CloudError("INCOMPLETE_RESPONSE"),
            route(),
            reply(("write_file", dict(path, content=content)), ("run_model", path)),
            reply(
                ("read_file", path),
                ("edit_file", dict(path, old="50-11", new="50-10")),
                ("run_model", path),
            ),
            reply(text="Done"),
        ]
    )
    prompt = "制作100×60×5 mm四孔板，孔径6，孔心距边10"
    send(client, thread, prompt, "one")
    tasks = run(["evidence", "--workspace", str(tmp_path)])[0]["tasks"]
    assert len(tasks) == 2
    by_id = {t["message"]: t for t in tasks}
    assert by_id["other"]["status"] == "failed"
    assert by_id["one"]["status"] == "checked"
    task = by_id["one"]["task"]
    events = read(tmp_path, task)
    assert events[-1]["repairs"] == events[-1]["failed_runs"] == 1
    assert [e["attempt"] for e in events if e["event"] == "provider"] == [1, 2, 1, 1, 1]
    model = tmp_path / "plate.py"
    check(model, tmp_path / "replay")
    store = Store(tmp_path, "plate.py")
    key = store.capture(
        {"plate.py": model.read_bytes()},
        {},
        "sig",
        (tmp_path / "replay/model.scapreview").read_bytes(),
    )
    delivery = tmp_path / "delivery.zip"
    export(store, key, delivery)
    out = tmp_path / "evidence.json"
    args = [
        "evidence",
        "--workspace",
        str(tmp_path),
        "--task",
        task,
        "--out",
        str(out),
        "--delivery",
        str(delivery),
    ]
    wrong = tmp_path / "wrong.zip"
    with zipfile.ZipFile(wrong, "w") as archive:
        archive.writestr(
            "manifest.json",
            json.dumps({"entry": "plate.py", "sources": {"plate.py": "other"}}),
        )
    with pytest.raises(ValueError, match="does not match"):
        run([*args[:-1], str(wrong)])
    assert not out.exists()
    assert run(args)[0]["delivery_verified"]
    raw = out.read_text(encoding="utf8")
    assert "unrelated" not in raw and "fixture" not in raw
    data = json.loads(raw)
    assert data["delivery"]["revision"] == key
    assert data["delivery"]["step_valid"]
    assert any(
        e.get("name") == "read_file" and "ENDMARK" in e["result"]
        for e in data["events"]
    )


def test_failed_tool_restart(tmp_path):
    client, thread = setup(tmp_path)
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(("write_file", {"path": "bad.py", "content": "x = ("})),
            reply(text="Done"),
        ]
    )
    send(client, thread, "Create model", "failed")
    setup(tmp_path)
    tasks = run(["evidence", "--workspace", str(tmp_path)])[0]["tasks"]
    assert tasks[0]["status"] == "failed"
    events = [e for e in read(tmp_path, tasks[0]["task"]) if e["event"] == "tool"]
    assert [e["name"] for e in events] == ["read_skill", "write_file"]
    event = events[1]
    assert not event["result"]["ok"] and event["arguments"]["path"] == "bad.py"
    with pytest.raises(ValueError):
        read(tmp_path, "../other")


def test_sanitize():
    data = sanitize(
        {
            "api_key": "private1",
            "a": [
                "Bearer private2",
                "password=private3",
                "D:/Users/private4/project",
                "/home/private5/log",
                "private6",
                "sk-private7",
            ],
        },
        "private6",
    )
    assert all("private" + str(i) not in json.dumps(data) for i in range(1, 8))


def test_interrupted_log_keeps_complete_events(tmp_path):
    client, thread = setup(tmp_path)
    client._agent_request = Mock(
        side_effect=[reply(("list_files", {})), reply(text="OK")]
    )
    send(client, thread, "files", "first")
    log = next((tmp_path / ".sca-editor" / "tasks").glob("*.jsonl"))
    log.write_bytes(log.read_bytes().rsplit(b"\n", 2)[0] + b'\n{"event":')
    tasks = run(["evidence", "--workspace", str(tmp_path)])[0]["tasks"]
    assert tasks[0]["status"] == "interrupted"
    assert any(e.get("name") == "list_files" for e in read(tmp_path, tasks[0]["task"]))
