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
from . import isolated_draft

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


def _save_draft(path, before, stage, request_id, trace):
    try:
        count = isolated_draft.save(path, before, sources(stage), request_id)
    except (OSError, ValueError) as error:
        trace.record("draft", action="save_failed", error=type(error).__name__)
        return "本轮草稿未能保存，正式版本未变。\n"
    if count:
        trace.record("draft", action="saved", files=count)
        return "已隔离保存本轮 Python 改动。发送“恢复失败草稿”继续，或发送“丢弃失败草稿”清除。\n"
    return ""


def _materialize(folder, files):
    for name, data in files.items():
        atomic_write(safe_path(folder, name), base64.b64decode(data, validate=True))


def _verify(folder, record):
    from .local_agent import source_revision

    if (
        not safe_path(folder, record["entry"]).is_file()
        or source_revision(folder) != record["revision"]
    ):
        raise ValueError("Isolated sources changed")
    artifact = safe_path(folder, record["step"])
    if (
        artifact.suffix != ".step"
        or artifact.stat().st_size > MAX_STEP
        or hashlib.sha256(artifact.read_bytes()).hexdigest() != record["step_sha256"]
    ):
        raise ValueError("Isolated STEP changed")


class _LatestBuild:
    """Freeze the complete run before allowing another tool to edit the stage."""

    def __init__(self, stage):
        self.stage = stage
        self.snapshot = None

    def capture(self, result):
        report = result["report"]
        record = {
            "entry": result["path"],
            "revision": result["revision"],
            **{
                k: report[k]
                for k in ("step", "step_sha256", "checks", "placement", "coverage")
                if k in report
            },
        }
        # The copy is hidden from both the file tools and the worker's source bundle.
        snapshot = tempfile.TemporaryDirectory(prefix=".frozen-", dir=self.stage)
        try:
            folder = Path(snapshot.name)
            files = sources(self.stage)
            for name in result.get("excluded_trials", ()):
                del files[name]
            _materialize(folder, files)
            step = safe_path(self.stage, record["step"])
            atomic_write(safe_path(folder, record["step"]), step.read_bytes())
            _verify(folder, record)
        except BaseException:
            snapshot.cleanup()
            raise
        self.close()
        self.snapshot = snapshot
        self.record = record

    def close(self):
        if self.snapshot:
            self.snapshot.cleanup()
            self.snapshot = None

    def publish(self, pointer, root, trace, before, request_id, report=None):
        """Only a successful final result is allowed to advance current."""
        if not self.snapshot:
            raise ValueError("Missing verified isolated build")
        dest = safe_path(pointer.parent, trace.id)
        record = dict(self.record, directory=dest.relative_to(root).as_posix())
        folder = Path(self.snapshot.name)
        _verify(folder, record)
        if report is not None and any(
            report[k] != record[k] for k in ("revision", "entry", "step", "step_sha256")
        ):
            raise ValueError("Final acceptance does not match the last verified build")
        folder.rename(dest)
        self.close()
        pending = safe_path(pointer.parent, "checkpoint.json")
        if report is not None:
            report["directory"] = record["directory"]
            atomic_write(pointer, trace.id.encode("ascii"))
            pending.unlink(missing_ok=True)
        else:
            saved = {
                "task": trace.id,
                "request": request_id,
                "base": isolated_draft.baseline(pending, before),
                "record": record,
            }
            atomic_write(pending, json.dumps(saved, allow_nan=False).encode())
            trace.record("checkpoint", action="saved", revision=record["revision"])
        return {
            k: record[k]
            for k in ("entry", "revision", "directory", "step", "step_sha256")
        }


def isolated_turn(client, thread, trace, rows, text):
    """Only promote a complete, accepted turn. Never edit the live notebook."""
    from .local_agent import generate

    root = Path(client.root).resolve()
    key = hashlib.sha256(thread.encode()).hexdigest()
    history = root / ".sca-editor" / "isolated" / key
    if history.resolve() != history:
        raise ValueError("Linked isolated directory")
    history.mkdir(parents=True, exist_ok=True)
    draft = safe_path(history, "draft.json")
    restore = isolated_draft.RESTORE.fullmatch(text.strip())
    discard = isolated_draft.DISCARD.fullmatch(text.strip())
    if (restore or discard) and not draft.exists():
        yield {"text": "本会话没有待恢复的失败草稿。\n"}
        return
    if discard:
        draft.unlink()
        trace.record("draft", action="discarded")
        yield {"text": "已丢弃本会话的失败草稿，正式版本未变。\n"}
        return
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
        before = sources(base)
        request_id = isolated_draft.prompt_id(text)
        updates = {}
        if restore:
            try:
                saved_id, updates = isolated_draft.load(
                    draft, before, stage, MAX_SOURCE
                )
            except (OSError, ValueError):
                trace.record("draft", action="rejected")
                yield {"text": "草稿损坏或基础源码已变化，无法恢复。正式版本未变。\n"}
                return
            original = isolated_draft.original_request(rows, saved_id)
            note = (restore[1] or "").strip()
            if not original and not note:
                yield {
                    "text": "上轮请求中断，请发送“恢复失败草稿，……”并补充原建模要求。\n"
                }
                return
            if original:
                request_id = saved_id
            text = original + "\n已恢复失败草稿，请继续修复并重新验证。\n" + note
            trace.restored_sources = set(updates)
            trace.record("draft", action="restored", files=len(updates))
        _materialize(stage, before | updates)
        trace.root = stage
        verified = _LatestBuild(stage)
        dirty = False
        notice = ""
        try:
            for chunk in generate(
                client,
                rows,
                text,
                trace=trace,
                stage=stage,
                on_verified=verified.capture,
            ):
                if "tool" not in chunk:
                    yield chunk
                    continue
                event = json.loads(chunk["tool"])
                if (
                    event["name"] in {"write_file", "edit_file"}
                    and event["state"] == "completed"
                ):
                    dirty = True
                if event["name"] == "model_acceptance":
                    report = json.loads(event["text"])
                    if report["status"] in {"built", "checked"}:
                        verified.publish(
                            pointer, root, trace, before, request_id, report
                        )
                        if restore:
                            draft.unlink(missing_ok=True)
                            trace.record("draft", action="promoted")
                    else:
                        if verified.snapshot:
                            report["checkpoint"] = verified.publish(
                                pointer, root, trace, before, request_id
                            )
                            notice = "已保留本轮最后通过检查的整机和 STEP，未替换正式版本。\n"
                        if dirty:
                            notice += _save_draft(
                                draft, before, stage, request_id, trace
                            )
                    event["text"] = json.dumps(report, ensure_ascii=False)
                    chunk = {"tool": json.dumps(event, ensure_ascii=False)}
                    dirty = False
                yield chunk
            if notice:
                yield {"text": notice}
        finally:
            # Interrupted replies may have written useful sources but no acceptance event.
            if verified.snapshot:
                try:
                    verified.publish(pointer, root, trace, before, request_id)
                finally:
                    verified.close()
            if dirty and stage.is_dir():
                _save_draft(draft, before, stage, request_id, trace)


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
