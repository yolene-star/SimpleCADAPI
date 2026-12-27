"""DirectChat isolation, plus opt-in tests against the real Docker worker."""

import os
import re
import subprocess
from unittest.mock import Mock

import pytest
from test_model_acceptance import PROMPT, WRITE, outcome, reply, route
from test_model_acceptance import RUN as FLANGE_RUN
from test_notebook_runtime import cell, notebook_text
from test_plate_requirements import send, setup

from simplecadapi.editor import model_worker
from simplecadapi.editor.physpace import CloudError

docker = pytest.mark.skipif(
    os.getenv("SCA_TEST_DOCKER") != "1",
    reason="Build the worker and set SCA_TEST_DOCKER=1",
)
RUN = ("run_model", {"path": "panel.py"})


def source(extra=""):
    return notebook_text(
        cell(
            extra
            + "\npanel = scad.make_part_rpart(part_id=scad.notebook_id(),body=scad.make_box_rsolid(10,20,5))",
            returns="panel",
        ),
        table='id = "panel"',
    )


def test_environment_and_snapshot(monkeypatch, tmp_path):
    monkeypatch.setenv("SCA_PRIVATE_MARKER", "private")
    monkeypatch.setenv("PYTHONPATH", "private")
    assert "private" not in model_worker.environment(tmp_path).values()
    (tmp_path / "part.py").write_text("x=1")
    (tmp_path / ".hidden.py").write_text("private")
    (tmp_path / ".env").write_text("private")
    (tmp_path / "__marimo__").mkdir()
    (tmp_path / "__marimo__" / "cache.py").write_text("private")
    assert list(model_worker.sources(tmp_path)) == ["part.py"]


def test_retry_exhaustion_discards_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    client, thread = setup(tmp_path)
    original = tmp_path / "panel.py"
    original.write_text("x=1")
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(
                ("read_file", {"path": "panel.py"}),
                ("edit_file", {"path": "panel.py", "old": "x=1", "new": "x=2"}),
            ),
            *[CloudError("INCOMPLETE_RESPONSE")] * 3,
        ]
    )
    with pytest.raises(CloudError, match="INCOMPLETE_RESPONSE"):
        send(client, thread, "修改", "req")
    assert client._agent_request.call_count == 5
    assert original.read_text() == "x=1"
    assert not list((tmp_path / ".sca-editor" / "isolated").rglob("current"))


@docker
def test_sca_limits_and_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    monkeypatch.setenv("SCA_PRIVATE_MARKER", "secret")
    marker = tmp_path / "private.txt"
    marker.write_text("private")
    client, thread = setup(tmp_path)
    client.on_model = Mock(side_effect=AssertionError("host kernel invoked"))
    checks = """
import os as _os
import socket as _socket
from pathlib import Path as _Path
assert _os.getuid() == 65534 and "SCA_PRIVATE_MARKER" not in _os.environ
try:
    _Path("private.txt").read_bytes()
except FileNotFoundError:
    pass
else:
    raise AssertionError("host file exposed")
assert not _Path("/var/run/docker.sock").exists()
assert _socket.if_nameindex() == [(1, "lo")]
try:
    _Path("/usr/local/worker-test.txt").write_text("blocked")
except OSError:
    pass
else:
    raise AssertionError("writable runtime")
try:
    _socket.create_connection(("192.0.2.1", 443),timeout=1)
except OSError:
    pass
else:
    raise AssertionError("network available")
"""
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(("write_file", {"path": "panel.py", "content": source(checks)}), RUN),
            reply(text="Done"),
        ]
    )
    parts = send(client, thread, "Create a box", "first")
    accepted = outcome(parts)
    assert accepted["status"] == "built", str(parts)[-3000:]
    folder = tmp_path / accepted["directory"]
    assert (folder / accepted["step"]).read_bytes().startswith(b"ISO-10303-21;")
    assert not (tmp_path / "panel.py").exists() and marker.read_text() == "private"
    pointer = folder.parent / "current"
    assert pointer.read_text() == folder.name
    client._agent_request = Mock(
        side_effect=[
            route(),
            reply(
                ("read_file", {"path": "panel.py"}),
                ("edit_file", {"path": "panel.py", "old": "10,20,5", "new": "-1,20,5"}),
                RUN,
            ),
            reply(text="Done"),
        ]
    )
    assert outcome(send(client, thread, "修改", "second"))["status"] == "failed"
    assert pointer.read_text() == folder.name
    assert "10,20,5" in (folder / "panel.py").read_text()


@docker
def test_timeout_cleanup(tmp_path):
    path = tmp_path / "panel.py"
    path.write_text(
        source("""import subprocess as _sp
import time as _time
_child = _sp.Popen(["sleep", "60"])
_time.sleep(60)""")
    )
    with pytest.raises(TimeoutError) as error:
        model_worker.execute(tmp_path, path, {}, timeout=15)
    name = re.search(r"sca-worker-[0-9a-f]+", str(error.value))[0]
    result = subprocess.run(
        ["docker", "ps", "-a", "--filter", "name=" + name, "--format", "{{.Names}}"],
        capture_output=True,
        check=True,
        timeout=15,
    )
    assert not result.stdout.strip()
    assert not list(tmp_path.glob("*.step"))


@docker
def test_flange_delivery(tmp_path, monkeypatch):
    from simplecadapi._cpp import _native

    monkeypatch.setenv("SCA_AGENT_EXECUTION", "docker")
    client, thread = setup(tmp_path)
    client._agent_request = Mock(
        side_effect=[route(), reply(WRITE, FLANGE_RUN), reply(text="Done")]
    )
    parts = send(client, thread, PROMPT, "first")
    accepted = outcome(parts)
    assert accepted["status"] == "checked", str(parts)[-3000:]
    step = tmp_path / accepted["directory"] / accepted["step"]
    shape = _native.import_step(step, require_valid=True)
    assert shape._bounds() == pytest.approx((-50, -50, 0, 50, 50, 30), abs=0.05)
    assert sum(c["feature"] == "pcd" and c["ok"] for c in accepted["checks"]) == 8
