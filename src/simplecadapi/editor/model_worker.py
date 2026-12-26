"""Isolated Agent execution. No host volume, daemon socket or provider environment."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path

from ..versioning.store import atomic_write, safe_path

IMAGE = "sca-agent-worker:local"
MAX_SOURCE = 16 * 1024 * 1024
MAX_STEP = 32 * 1024 * 1024


def environment(temp):
    env = {
        name: os.environ[name]
        for name in ("SystemRoot", "WINDIR", "SYSTEMDRIVE", "LANG", "LC_ALL")
        if name in os.environ
    }
    env.update(
        TEMP=str(temp),
        TMP=str(temp),
        TMPDIR=str(temp),
        HOME=str(temp),
        USERPROFILE=str(temp),
        SCA_JOBS="1",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        PYTHONIOENCODING="utf-8",
    )
    return env


def sources(root):
    result = {}
    size = 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".")
            and d not in {"__marimo__", "__pycache__", "node_modules"}
            and (Path(folder) / d).resolve() == Path(folder) / d
        ]
        for name in files:
            if not name.endswith(".py") or name.startswith("."):
                continue
            path = Path(folder) / name
            rel = path.relative_to(root).as_posix()
            safe_path(root, rel)
            size += path.stat().st_size
            if size > MAX_SOURCE or len(result) >= 1024:
                raise ValueError("Agent snapshot exceeds 16 MiB or 1024 Python files")
            result[rel] = base64.b64encode(path.read_bytes()).decode("ascii")
    return result


def isolated_turn(client, thread, trace, rows, text):
    """Only promote a complete, accepted turn. Never edit the live notebook."""
    from .local_agent import generate

    root = Path(client.root).resolve()
    key = hashlib.sha256(thread.encode()).hexdigest()
    history = root / ".sca-editor" / "isolated" / key
    if history.resolve() != history:
        raise ValueError("Linked isolated directory")
    history.mkdir(parents=True, exist_ok=True)
    pointer = safe_path(history, "current")
    base = root
    if pointer.exists():
        previous = pointer.read_text(encoding="ascii")
        if len(previous) != 32 or not all(c in "0123456789abcdef" for c in previous):
            raise ValueError("Invalid isolated revision")
        base = safe_path(history, previous)
        if not base.is_dir():
            raise ValueError("Missing isolated revision")
    with tempfile.TemporaryDirectory(dir=history) as tmp:
        stage = Path(tmp).resolve()
        for name, data in sources(base).items():
            atomic_write(safe_path(stage, name), base64.b64decode(data))
        trace.root = stage
        for chunk in generate(client, rows, text, trace=trace, stage=stage):
            if "tool" in chunk:
                event = json.loads(chunk["tool"])
                if event["name"] == "model_acceptance":
                    report = json.loads(event["text"])
                    if report["status"] in {"built", "checked"}:
                        artifact = safe_path(stage, report["step"])
                        if not artifact.is_file():
                            raise ValueError("Missing isolated STEP")
                        report["directory"] = (
                            (history / trace.id).relative_to(root).as_posix()
                        )
                        stage.rename(history / trace.id)
                        atomic_write(pointer, trace.id.encode("ascii"))
                        event["text"] = json.dumps(report, ensure_ascii=False)
                        chunk = {"tool": json.dumps(event, ensure_ascii=False)}
            yield chunk


def command(name):
    return [
        "docker",
        "run",
        "--name",
        name,
        "--pull=never",
        "--rm",
        "--init",
        "-i",
        "--network=none",
        "--read-only",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=64",
        "--cpus=2",
        "--memory=3g",
        "--memory-swap=3g",
        "--log-driver=none",
        "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=512m,mode=1777",
        IMAGE,
    ]


def _bounded_run(name, data, timeout):
    # A container memory limit alone does not cap the Docker client's output.
    limit = 48 * 1024 * 1024
    args = command(name)
    with tempfile.TemporaryFile() as request:
        request.write(data.encode("utf8"))
        request.seek(0)
        with subprocess.Popen(
            args, stdin=request, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        ) as proc:
            output = bytearray()

            def read():
                output.extend(proc.stdout.read(limit + 1))

            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            try:
                reader.join(timeout)
                if reader.is_alive():
                    raise TimeoutError(
                        f"CAD worker timed out after {timeout}s ({name})"
                    )
                if len(output) > limit:
                    raise ValueError("CAD worker output exceeded 48 MiB")
                proc.wait(timeout=5)
            except BaseException:
                proc.kill()
                proc.wait()
                removed = subprocess.run(
                    ["docker", "rm", "-f", name],
                    capture_output=True,
                    timeout=20,
                    check=False,
                )
                if removed.returncode and b"No such container" not in removed.stderr:
                    raise RuntimeError("Worker cleanup failed: " + name) from None
                raise
            return subprocess.CompletedProcess(
                args, proc.returncode, output.decode("utf8", "replace"), ""
            )


def execute(root, path, targets, timeout=180):
    name = "sca-worker-" + uuid.uuid4().hex
    data = json.dumps(
        {
            "files": sources(root),
            "entry": path.relative_to(root).as_posix(),
            "targets": targets,
        }
    )
    result = _bounded_run(name, data, timeout)
    if result.returncode:
        return result, None
    line = result.stdout.strip().splitlines()[-1:] or [""]
    if not line[0].startswith("SCA_DELIVERY "):
        raise ValueError("Missing isolated STEP result")
    step = base64.b64decode(line[0].removeprefix("SCA_DELIVERY "), validate=True)
    if not step.startswith(b"ISO-10303-21;") or len(step) > MAX_STEP:
        raise ValueError("Invalid isolated STEP result")
    result.stdout = result.stdout.rstrip().rsplit("\n", 1)[0]
    return result, step


def main():
    from .model_acceptance import rebuild

    data = json.load(sys.stdin)
    root = Path("/tmp/project")
    root.mkdir()
    for name, value in data["files"].items():
        path = safe_path(root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(value, validate=True))
    os.chdir(root)
    step = Path("/tmp/model.step")
    report = rebuild(safe_path(root, data["entry"]), data["targets"], step=step)
    if step.stat().st_size > MAX_STEP:
        raise ValueError("STEP exceeds 32 MiB")
    print("SCA_ACCEPTANCE " + json.dumps(report, allow_nan=False))
    print("SCA_DELIVERY " + base64.b64encode(step.read_bytes()).decode("ascii"))


if __name__ == "__main__":
    main()
