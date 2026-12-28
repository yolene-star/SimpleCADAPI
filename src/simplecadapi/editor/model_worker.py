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
        scratch = getattr(trace, "scratch", None)
        probe_task = trace.id if scratch and scratch.tested_probe() else None
        count = isolated_draft.save(
            path,
            before,
            sources(stage),
            request_id,
            probe_task=probe_task,
            drawing_id=trace.drawing_id,
        )
    except (OSError, ValueError) as error:
        trace.record("draft", action="save_failed", error=type(error).__name__)
        return "本轮草稿未能保存，正式版本未变。\n"
    if count:
        trace.saved_draft = True
        trace.record(
            "draft",
            action="saved",
            files=count,
            manifest_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        if trace.new_task and not trace.saved_checkpoint:
            safe_path(path.parent, "checkpoint.json").unlink(missing_ok=True)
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

    def capture(self, result, change):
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
        self.previous = change["previous"] if change else {}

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
                "previous": self.previous,
            }
            if trace.drawing_id and trace.drawing_id != request_id:
                saved["drawing"] = trace.drawing_id
            data = json.dumps(saved, allow_nan=False).encode()
            atomic_write(pending, data)
            trace.saved_checkpoint = True
            trace.record(
                "checkpoint",
                action="saved",
                revision=record["revision"],
                manifest_sha256=hashlib.sha256(data).hexdigest(),
            )
        return {
            k: record[k]
            for k in ("entry", "revision", "directory", "step", "step_sha256")
        }


def _recorded(root, task, kind, data):
    from .task_trace import read

    digest = hashlib.sha256(data).hexdigest()
    return any(
        e["event"] == kind
        and e.get("action") == "saved"
        and e.get("manifest_sha256") == digest
        for e in read(root, task)
    )


def _load_verified(pending, before, root):
    """Bind measurements to this thread, its unchanged base and the original run."""
    if pending.stat().st_size > MAX_SOURCE:
        raise ValueError("Invalid checkpoint size")
    data = pending.read_bytes()
    saved = json.loads(data)
    if saved["base"] != isolated_draft.baseline(pending, before):
        raise ValueError("Changed checkpoint baseline")
    task = saved["task"]
    record = saved["record"]
    folder = safe_path(pending.parent, task)
    if folder.relative_to(root).as_posix() != record["directory"]:
        raise ValueError("Unrelated checkpoint")
    if not _recorded(root, task, "checkpoint", data):
        raise ValueError("Unverified checkpoint")
    _verify(folder, record)
    return (
        saved["request"],
        record,
        sources(folder),
        saved["previous"],
        saved.get("drawing", saved["request"]),
    )


def isolated_turn(client, thread, trace, rows, text):
    """Only promote a complete, accepted turn. Never edit the live notebook."""
    from .local_agent import POSITION_EDIT, generate

    root = Path(client.root).resolve()
    key = hashlib.sha256(thread.encode()).hexdigest()
    history = root / ".sca-editor" / "isolated" / key
    if history.resolve() != history:
        raise ValueError("Linked isolated directory")
    history.mkdir(parents=True, exist_ok=True)
    draft = safe_path(history, "draft.json")
    pending = safe_path(history, "checkpoint.json")
    resume = isolated_draft.RESUME.fullmatch(text.strip())
    dismiss = isolated_draft.DISMISS.fullmatch(text.strip())
    if (resume or dismiss) and not pending.exists():
        yield {"text": "本会话没有待恢复的已验证版本。\n"}
        return
    if dismiss:
        pending.unlink()
        trace.record("checkpoint", action="dismissed")
        yield {"text": "已取消本会话的版本恢复，保留历史验收记录和正式版本。\n"}
        return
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
        auto = not restore and isolated_draft.followup(text)
        trace.new_task = bool(
            not (restore or resume) and isolated_draft.NEW_TASK.search(text)
        )
        trace.saved_checkpoint = False
        trace.saved_draft = False
        # A retry has two separate inputs: the last edit and the initial drawing.
        # Store only their IDs and resolve both from this conversation.
        trace.drawing_id = None
        baseline = None
        resumed = None
        recovery = None
        if isolated_draft.retry(text) and not getattr(trace, "image_plate", None):
            recovery = isolated_draft.interrupted_turn(rows)
        recovery_kind = None
        if recovery:
            try:
                text, trace.image_plate = isolated_draft.resolve_interruption(
                    rows, recovery, before, pending, draft, MAX_SOURCE
                )
            except (KeyError, OSError, TypeError, ValueError):
                trace.record("continuation", action="rejected")
                yield {
                    "text": "中断任务的原始要求、源码或恢复记录已变化，请重新指定建模要求。正式版本未变。\n"
                }
                return
            recovery_kind = recovery["kind"]
            request_id = recovery["request"]
            trace.drawing_id = recovery.get("drawing")
            auto = False
            trace.new_task = bool(isolated_draft.NEW_TASK.search(text))
            trace.record("continuation", action="restored", source=recovery_kind)
            if recovery_kind == "request":
                yield {"text": "已恢复中断前的建模要求，本轮从原工作区继续。\n"}
        if resume or (auto and pending.exists()) or recovery_kind == "checkpoint":
            try:
                saved_id, record, files, previous_pose, drawing_id = _load_verified(
                    pending, before, root
                )
            except (OSError, KeyError, TypeError, ValueError):
                trace.record("checkpoint", action="rejected")
                yield {
                    "text": "已验证版本的源码、STEP 或基线与记录不符，无法恢复。正式版本未变。\n"
                }
                return
            updates = {k: v for k, v in files.items() if before.get(k) != v}
            baseline = record.get("placement", {}).get("static", {})
            note = (resume[1] or "").strip() if resume else text
            if (
                not note
                or isolated_draft.retry(note)
                or (recovery and saved_id == request_id)
            ):
                original = isolated_draft.original_request(rows, saved_id)
                if original:
                    request_id = saved_id
                    note = original
                    # Recheck the original displacement, never add it twice.
                    baseline = previous_pose
                    if not baseline and not pointer.exists():
                        trace.drawing_id = drawing_id
                else:
                    note = "请重新运行已恢复的整机，报告实际验收范围。"
            text = note
            resumed = {
                "kind": "checkpoint",
                "revision": record["revision"],
                "entry": record["entry"],
            }
            trace.record("checkpoint", action="restored", revision=record["revision"])
            yield {
                "text": f"已从本会话最近验证通过的整机副本继续（{record['revision'][:12]}），本轮需重新验收。\n"
            }
        elif (
            restore
            or (auto and draft.exists() and not pointer.exists())
            or recovery_kind == "draft"
        ):
            try:
                saved_id, updates, probe_task, drawing_id = isolated_draft.load(
                    draft, before, stage, MAX_SOURCE
                )
                if probe_task:
                    trace.tested_probe = _recorded(
                        root, probe_task, "draft", draft.read_bytes()
                    )
            except (OSError, ValueError, TypeError, KeyError):
                trace.record("draft", action="rejected")
                yield {"text": "草稿损坏或基础源码已变化，无法恢复。正式版本未变。\n"}
                return
            original = isolated_draft.original_request(rows, saved_id)
            note = (restore[1] or "").strip() if restore else text
            if not original and not note:
                yield {
                    "text": "上轮请求中断，请发送“恢复失败草稿，……”并补充原建模要求。\n"
                }
                return
            if (
                original
                and not recovery
                and (
                    isolated_draft.retry(note)
                    or (restore and not POSITION_EDIT.search(note))
                )
            ):
                request_id = saved_id
                # A bare retry carries no new design constraints. Keep the
                # drawing exact and let generate() add the restoration notice.
                note = (
                    original
                    if isolated_draft.retry(note) or not note
                    else (
                        original + "\n已恢复失败草稿，请继续修复并重新验证。\n" + note
                    )
                )
            text = note
            resumed = {"kind": "draft"}
            if not pointer.exists():
                baseline = {}
                trace.drawing_id = drawing_id
            trace.record("draft", action="restored", files=len(updates))
            yield {"text": "已从本会话隔离保存的失败草稿继续，草稿尚未通过验收。\n"}
        elif auto and not pointer.exists() and POSITION_EDIT.search(text):
            # A failed initial task can have a plan but no Python files.
            trace.drawing_id = isolated_draft.failed_drawing_id(rows)
            baseline = {}
        drawing = (
            isolated_draft.original_request(rows, trace.drawing_id)
            if trace.drawing_id
            else None
        )
        if (
            drawing
            and POSITION_EDIT.search(drawing)
            and not isolated_draft.NEW_TASK.search(drawing)
        ):
            prior = isolated_draft.failed_drawing_id(rows, before=trace.drawing_id)
            if prior:
                trace.drawing_id = prior
                drawing = isolated_draft.original_request(rows, prior)
        trace.restored_sources = set(updates)
        trace.restored_new = updates.keys() - before.keys()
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
                resumed=resumed,
                baseline=baseline,
                original=drawing,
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
                    if resumed:
                        report["resumed_from"] = resumed
                    if report["status"] in {"built", "checked"}:
                        verified.publish(
                            pointer, root, trace, before, request_id, report
                        )
                        if draft.exists():
                            draft.unlink(missing_ok=True)
                            trace.record("draft", action="promoted")
                    else:
                        if verified.snapshot:
                            report["checkpoint"] = verified.publish(
                                pointer, root, trace, before, request_id
                            )
                            notice = "已保留本轮最后通过检查的整机和 STEP，未替换正式版本。发送“恢复已验证版本”或直接提出修改要求即可继续。\n"
                        # An unchanged draft may have failed against a *new*
                        # position. Retrying must recheck that edit as well.
                        retry_move = (
                            resumed
                            and resumed["kind"] == "draft"
                            and report.get("failed_run")
                            and POSITION_EDIT.search(text)
                        )
                        if dirty or retry_move:
                            notice += _save_draft(
                                draft, before, stage, request_id, trace
                            )
                        if report.get("failed_run", {}).get("provider_interruption"):
                            # Never accidentally resume an older draft just because
                            # it happens to exist in the same conversation.
                            if trace.saved_checkpoint:
                                kind = "checkpoint"
                            elif trace.saved_draft:
                                kind = "draft"
                            else:
                                kind = resumed["kind"] if resumed else "request"
                            path = pending if kind == "checkpoint" else draft
                            report["continuation"] = isolated_draft.continuation(
                                path, before, request_id, trace.drawing_id, kind
                            )
                            notice += (
                                "发送“继续”可按原要求恢复并重新验收。未自动重发请求。\n"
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
