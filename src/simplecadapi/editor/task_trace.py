"""One append-only, sanitized task log per local Agent invocation."""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ..versioning.store import digest

_SECRET = re.compile(
    r"(?i)\b(?:api[_-]?key|access[_-]?token|password|secret|authorization|token|cookie)\b"
    r"""["']?\s*[:=]\s*["']?(?:bearer\s+)?[^\s"',;}]+"""
    r"|\bbearer\s+\S+|\b(?:sk-|ghp_|github_pat_)[\w-]+|https?://[^\s]+"
)
_PATH = re.compile(r"""(?i)(?:[a-z]:[\\/]|\\\\|(?<![\w.])/(?=[^/\s])|~/)[^\r\n"']*""")
_PRIVATE = re.compile(
    r"(?i)^(api[_-]?key|access[_-]?token|password|secret|authorization|token|cookie)$"
)


def sanitize(value, key=""):
    if isinstance(value, dict):
        return {
            sanitize(k, key): "[private]" if _PRIVATE.match(k) else sanitize(v, key)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [sanitize(v, key) for v in value]
    if isinstance(value, str):
        if key:
            value = value.replace(key, "[private]")
        return _PATH.sub("[path]", _SECRET.sub("[private]", value))
    return value


def directory(workspace):
    root = Path(workspace).resolve()
    path = root / ".sca-editor" / "tasks"
    if path.resolve() != path:
        raise ValueError("Linked task directory")
    return path


class Trace:
    def __init__(self, client, thread, message, prompt):
        self.root = Path(client.root).resolve()
        folder = directory(self.root)
        folder.mkdir(parents=True, exist_ok=True)
        self.id = uuid.uuid4().hex
        self.path = folder / (self.id + ".jsonl")
        self.key = client._key
        self.start = time.monotonic()
        self.record(
            "start",
            task=self.id,
            thread=thread,
            message=message,
            prompt=prompt,
            model=client.model,
            utc=datetime.now(timezone.utc).isoformat(),
        )

    def record(self, kind, **data):
        event = {
            "event": kind,
            "elapsed_s": round(time.monotonic() - self.start, 4),
            **sanitize(data, self.key),
        }
        with self.path.open("a", encoding="utf8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def tool(self, call, arguments, result, started):
        name = call["function"]["name"]
        files = {}
        if isinstance(arguments, dict) and isinstance(arguments.get("path"), str):
            sources = (
                result.get("report", {}).get("sources", [])
                if isinstance(result, dict)
                else []
            )
            for name_in in {arguments["path"], *sources}:
                try:
                    path = (self.root / name_in).resolve()
                    relative = path.relative_to(self.root)
                    if any(
                        p.startswith(".") for p in relative.parts
                    ) or path.suffix not in {".py", ".md"}:
                        continue
                    if path.is_file():
                        files[relative.as_posix()] = digest(path.read_bytes())
                except (ValueError, OSError):
                    continue
        self.record(
            "tool",
            name=name,
            call_id=call["id"],
            arguments=arguments,
            result=result,
            files=files,
            seconds=round(time.monotonic() - started, 4),
        )


def read(workspace, task):
    if not re.fullmatch("[a-f0-9]{32}", task):
        raise ValueError("Invalid task ID")
    path = directory(workspace) / (task + ".jsonl")
    if path.is_symlink():
        raise ValueError("Linked task log")
    # A crash can interrupt the final append. Only newline-terminated events
    # were committed, and earlier complete tool results are still usable.
    events = [json.loads(line) for line in path.read_bytes().split(b"\n")[:-1]]
    if not events or events[0].get("task") != task:
        raise ValueError("Task identity mismatch")
    return events


def export(workspace, task, out, delivery=None):
    events = read(workspace, task)
    bundle = {"task": task, "events": events}
    if delivery:
        import zipfile

        from ..versioning.delivery import verify

        runs = [e for e in events if e["event"] == "tool" and e["name"] == "run_model"]
        if not runs or events[-1].get("status") not in ("checked", "built"):
            raise ValueError("No accepted final model")
        last = runs[-1]
        try:
            with zipfile.ZipFile(delivery) as archive:
                manifest = json.loads(archive.read("manifest.json"))
        except (zipfile.BadZipFile, KeyError) as error:
            raise ValueError("Invalid delivery ZIP") from error
        if (
            not isinstance(manifest, dict)
            or manifest.get("entry") != last["result"]["path"]
            or manifest.get("sources") != last["files"]
        ):
            raise ValueError("Delivery does not match the accepted source files")
        verified = verify(delivery)
        bundle["delivery"] = {
            "revision": verified["revision"],
            "step_sha256": manifest["step_sha256"],
            "sources": manifest["sources"],
            "step_valid": verified["report"]["step_valid"],
        }
    with out.open("x", encoding="utf8") as f:
        json.dump(sanitize(bundle), f, ensure_ascii=False, indent=2)
    return {
        "task": task,
        "events": len(events),
        "delivery_verified": "delivery" in bundle,
    }


def traced(chunks, trace):
    status = "answered"
    failed_runs = repairs = 0
    pending = False
    try:
        for chunk in chunks:
            if "tool" in chunk:
                event = json.loads(chunk["tool"])
                name = event["name"]
                if name in ("model_acceptance", "plate_requirements", "fit_requirements", "image_plate"):
                    report = json.loads(event["text"])
                    trace.record(name, report=report)
                    if name == "model_acceptance":
                        status = report["status"]
                    elif not report["ready"]:
                        status = "clarification"
                elif name == "run_model" and event["state"] == "failed":
                    failed_runs += 1
                    pending = True
                elif (
                    pending
                    and name in ("write_file", "edit_file")
                    and event["state"] == "completed"
                ):
                    repairs += 1
                    pending = False
            yield chunk
    except (Exception, GeneratorExit) as exc:
        trace.record(
            "end",
            status="interrupted" if isinstance(exc, GeneratorExit) else "failed",
            error=type(exc).__name__,
            failed_runs=failed_runs,
            repairs=repairs,
        )
        raise
    trace.record("end", status=status, failed_runs=failed_runs, repairs=repairs)
